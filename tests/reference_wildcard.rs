use oil_lang::{check::Cache, eval, format, report, syntax};
use serde_json::{Value, json};
use std::{fs, process::Command};
use tempfile::tempdir;

const OIL: &str = env!("CARGO_BIN_EXE_oil");

fn run(cmd: &mut Command) -> Vec<u8> {
    let output = cmd.output().unwrap();
    assert!(
        output.status.success(),
        "{cmd:?}: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    output.stdout
}

fn native(src: &str) -> Vec<u8> {
    let dir = tempdir().unwrap();
    let path = dir.path().join("main.oil");
    fs::write(&path, src).unwrap();
    run(Command::new(OIL).arg("run").arg(path))
}

fn reject(src: &str, code: &str) -> Value {
    let mut result = report(src, &mut Cache::new(), true);
    assert_eq!(result["diagnostics"][0]["code"], code, "{src}: {result}");
    result["diagnostics"][0].take()
}

#[test]
fn only_one_bare_final_wildcard_can_cover_remaining_cases() {
    for (arms, code, token, message) in [
        ("_(n){}", "E002", "(", "wildcard arm takes no payload"),
        (
            "_ if true{}",
            "E002",
            "if",
            "wildcard arm cannot have a guard",
        ),
        (
            "E.A(n) if true{} _{} _{}",
            "E024",
            "_",
            "duplicate wildcard arm",
        ),
        ("_{} E.B(b){}", "E024", "E.B", "wildcard arm must be last"),
        (
            "E.A(n) if false{} _{} E.B(b) if b{}",
            "E024",
            "E.B",
            "wildcard arm must be last",
        ),
        (
            "E.A(n) if true{} E.B(b){} E.A(m){} _{}",
            "E024",
            "_",
            "unreachable wildcard arm",
        ),
        (
            "E.A(n){} E.A(m) if true{} _{}",
            "E024",
            "E.A",
            "duplicate match arm for 'E.A'",
        ),
        (
            "E.A(n) if true{} E.B(b){}",
            "E024",
            "match",
            "non-exhaustive match, missing 'E.A'",
        ),
    ] {
        let src = format!(
            "enum E{{A(u64),B(bool)}} // λ\nfn f(e:E)->unit{{match e{{_{{}}}};match e{{{arms}}}}}"
        );
        let err = reject(&src, code);
        assert_eq!(err["byte"], src.rfind(token).unwrap(), "{err}");
        assert_eq!(err["message"], message);
    }
}

#[test]
fn wildcards_require_enums_and_cannot_replace_or_follow_named_option_or_result_arms() {
    for expression in [
        "match 1{_{}}",
        "match some(true){_{}}",
        "match opt{none{} _{}}",
        "match opt{some(x){} _{}}",
        "match opt{some(x){} none{} _{}}",
        "match r{_{}}",
        "match ok(1){ok(x){} _{}}",
        "match err(1){ok(x){} err(e){} _{}}",
    ] {
        let src = format!("fn f(r:result,opt:option<u64>)->unit{{{expression}}}");
        let err = reject(&src, "E024");
        assert_eq!(err["message"], "wildcard arm requires enum");
        assert_eq!(err["byte"], src.find('_').unwrap());
    }
}

#[test]
fn fallback_is_checked_in_the_outer_scope_and_participates_in_range_joins() {
    for (expression, code) in [
        ("match e{_{_}}", "E014"),
        ("match e{E.A(n) if n>0{n} _{n}}", "E014"),
        ("match e{E.A(n){n} _{false}}", "E020"),
        ("match e{Other.A(n){n} _{1}}", "E020"),
        ("match e{E.A(n) if true{n} _{print(1);0}}", "E030"),
        ("match e{_{f(e,d)}}", "E013"),
        ("match e{E.A(n) if d>0{n/d} _{42/d}}", "E041"),
        ("match e{E.A(n) if d==0{n} _{42/d}}", "E041"),
        ("42/match e{E.A(n) if n==1{n} _{0}}", "E041"),
        (
            "let x=match e{E.A(n){some(1)} _{some(0)}};match x{some(k){1/k}none{0}}",
            "E041",
        ),
        ("let x=match e{E.A(n){some(1)} _{none}};0", "E020"),
    ] {
        let src = format!(
            "enum E{{A(u64),B(bool)}}enum Other{{A(u64)}}fn f(e:E,d:u64)->u64{{{expression}}}"
        );
        reject(&src, code);
    }
}

#[test]
fn formatting_and_cache_keep_the_wildcard_distinct_from_an_underscore_binding() {
    let src = "enum E{A(u64)}fn f()->u64{match E.A(0){E.A(_)if _>0{_}_{// fallback\nanswer()}}}
        fn answer()->u64{42}";
    let formatted = format::module(src).unwrap();
    assert!(formatted.contains(
        "E.A(_) if _ > 0 {\n            _\n        }\n        _ {\n            // fallback"
    ));
    assert_eq!(format::module(&formatted).unwrap(), formatted);
    let mut cache = Cache::new();
    let checked = report(src, &mut cache, false);
    assert_eq!(checked["ok"], true, "{checked}");
    assert_eq!(checked["definitions"][0]["calls"], json!(["answer"]));
    assert_eq!(report(&formatted, &mut cache, true)["reused"], 2);
    let changed = src.replace("u64{42}", "u64 needs{args}{argc()}");
    assert_eq!(
        report(&changed, &mut cache, true)["diagnostics"][0]["code"],
        "E030"
    );
    let module = syntax::parse(&formatted).unwrap();
    assert_eq!(eval::run(&module, "f", &[]).unwrap(), b"42");
}

#[test]
fn native_dispatch_runs_the_subject_once_and_only_the_selected_guards_in_order() {
    // The reference stores one scalar per variant. Represent labels by their length.
    let src = r#"
        enum Event { Number(u64), Label(u64), Flag(bool), Data(bool) }
        fn subject(event:Event)->Event needs{stdout}{write(">");event}
        fn trace(name:bytes,hit:bool)->bool needs{stdout}{write(name);hit}
        fn describe(event:Event)->bytes needs{stdout}{
            match subject(event) {
                Event.Number(n) if trace("A",n==0) { "zero" }
                Event.Label(s) if trace("L",s==0) { "empty" }
                Event.Number(n) if n<10 && trace("B",n==5) { "five" }
                Event.Flag(b) if trace("F",b) { "on" }
                Event.Label(s) { "text" }
                Event.Number(n) if trace("C",n<10) { "small" }
                _ { write("*"); "other" }
            }
        }
        fn number(event:Event)->u64{match event{Event.Number(n){n} _{0}}}
        fn main()->unit needs{stdout}{
            print(describe(Event.Number(0)));
            print(describe(Event.Number(5)));
            print(describe(Event.Number(7)));
            print(describe(Event.Number(12)));
            print(describe(Event.Label(0)));
            print(describe(Event.Label(4)));
            print(describe(Event.Flag(true)));
            print(describe(Event.Flag(false)));
            print(describe(Event.Data(true)));
            print(number(Event.Number(42)));
            print(number(Event.Flag(true)));
            let _="outer";
            print(match subject(Event.Number(0)){_{_}})
        }
    "#;
    assert_eq!(
        native(src),
        b">Azero\n>ABfive\n>ABCsmall\n>AC*other\n>Lempty\n>Ltext\n>Fon\n>F*other\n>*other\n42\n0\n>outer\n"
    );
}

#[test]
fn eval_native_and_wasm_agree_on_nested_guards_proofs_and_fallback_values() {
    let src = r#"
        enum Input { Count(u64), Flag(bool) }
        enum Mode { Use(bool), Default(u64) }
        fn choose(value:Input,mode:Mode)->option<bytes>{
            match value {
                Input.Flag(b) if match mode {Mode.Use(on) if on {b} _{false}} {some("yes")}
                Input.Count(n) if n==0 {some("zero")}
                _ {match mode {Mode.Default(n) if n>0 {some("default")} _{none}}}
            }
        }
        fn divisor(value:Input,backup:u8[0..=8])->u8[1..=8]{
            if backup>0 {
                match value {
                    Input.Count(n) if n==2 {n}
                    Input.Flag(b) if backup==1 {8}
                    _ {backup}
                }
            }else{1}
        }
        fn quotient(value:Input)->result{
            match value{Input.Count(n) if n>0 {ok(84/n)} _ {err(10)}}
        }
        export fn score(i:u64)->u64{
            let value = if i<2 {Input.Flag(i==1)} else {Input.Count(wrap_sub(i,2))};
            let mode = if i<2 {Mode.Use(true)} else {Mode.Default(i%2)};
            let length = match choose(value,mode){some(s){len(s)} none{0}};
            let amount = match quotient(value){ok(q){q} err(e){e}};
            wrap_add(wrap_add(length,amount),64/divisor(value,4))
        }
        fn main()->unit needs{stdout}{
            for i in range(6){print(score(i))};
            print(score(18446744073709551615))
        }
    "#;
    let checked = report(src, &mut Cache::new(), true);
    assert_eq!(checked["ok"], true, "{checked}");
    let module = syntax::parse(src).unwrap();
    let mut expected = vec![];
    for i in [0, 1, 2, 3, 4, 5, u64::MAX] {
        expected.extend(eval::run(&module, "score", &[i.to_string()]).unwrap());
        expected.push(b'\n');
    }
    assert_eq!(expected, b"26\n29\n30\n107\n74\n51\n23\n");
    assert_eq!(native(src), expected);

    let dir = tempdir().unwrap();
    let file = dir.path().join("main.oil");
    let wasm = dir.path().join("main.wasm");
    fs::write(&file, src).unwrap();
    run(Command::new(OIL)
        .arg("build")
        .arg(file)
        .args(["--target", "wasm", "-o"])
        .arg(&wasm));
    let script = r#"
        const mod = new WebAssembly.Module(require("node:fs").readFileSync(process.argv[1]));
        const {score} = new WebAssembly.Instance(mod).exports;
        for (const i of [0n,1n,2n,3n,4n,5n,(1n<<64n)-1n]) console.log(String(score(i)));
    "#;
    assert_eq!(
        run(Command::new("node").args(["-e", script]).arg(wasm)),
        expected
    );
}

#[test]
fn fallback_respects_loop_targets_and_operand_barriers() {
    let src = r#"
        enum Step { Visit(u64), Stop(bool) }
        fn main()->unit needs{stdout}{
            for i in range(2000000) {
                let step=if i<1999999 {Step.Visit(i)} else {Step.Stop(true)};
                match step {
                    Step.Visit(continue) if continue==1999998 {print(continue)}
                    _ {if i<1999998 {continue}; break}
                };
                print(7)
            };
            print(total())
        }
        fn total()->u64 {
            fold i in range(6) with sum=0 {
                wrap_add(sum,match Step.Visit(i){Step.Visit(n) if n%2==0 {n} _{1}})
            }
        }
    "#;
    let checked = report(src, &mut Cache::new(), true);
    assert_eq!(checked["ok"], true, "{checked}");
    let module = syntax::parse(src).unwrap();
    assert_eq!(eval::run(&module, "total", &[]).unwrap(), b"9");
    assert_eq!(native(src), b"1999998\n7\n9\n");

    let expr = "match E.A(i){E.A(n) if n>1{n} _{continue;0}}";
    for (body, message) in [
        (
            "for i in range(3){let x=wrap_add(i,@);}",
            "loop control with pending operands",
        ),
        (
            "let x=fold i in range(3) with a=0{@};",
            "loop control cannot cross fold",
        ),
        ("let i=0;let x=@;", "loop control outside loop"),
    ] {
        let src = format!(
            "enum E{{A(u64)}}fn f()->unit{{{}}}",
            body.replace('@', expr)
        );
        let err = reject(&src, "E025");
        assert_eq!(err["message"], message);
        assert_eq!(err["byte"], src.find("continue").unwrap());
    }
}

#[test]
fn evaluator_preserves_jumps_and_laziness_but_always_evaluates_the_subject() {
    let src = "
        enum E { A(u64), B(bool) }
        fn spin()->E{while true{};E.B(false)}
        fn first()->u64{match E.A(42){E.A(n) if true {n} _{let x=spin();0}}}
        fn second()->u64{
            for i in range(3) {
                match E.A(i) { _{if i==0 {continue}; break} };
                let x=spin();
            };
            let _=42;match E.B(true){_{_}}
        }
        fn third()->u64{match spin(){_{0}}}";
    let checked = report(src, &mut Cache::new(), true);
    assert_eq!(checked["ok"], true, "{checked}");
    let module = syntax::parse(src).unwrap();
    assert_eq!(eval::run(&module, "first", &[]).unwrap(), b"42");
    assert_eq!(eval::run(&module, "second", &[]).unwrap(), b"42");
    assert_eq!(eval::run(&module, "third", &[]).unwrap_err().code, "E070");
}

#[test]
fn zero_through_eight_guard_chains_share_one_fallback_for_full_width_values() {
    use std::fmt::Write;

    let tags = [2, 5, 0, 4, 1, 7, 6, 3];
    let variants = (0..tags.len())
        .map(|i| format!("V{i}(u64)"))
        .collect::<Vec<_>>()
        .join(",");
    let mut src = format!("enum Packet{{{variants}}}\n");
    let mut calls = String::new();
    let mut expected = String::new();
    for count in 0..=tags.len() {
        let seen = &tags[..count];
        writeln!(
            src,
            "fn choose{count}(p:Packet,mode:u64)->Packet{{match p{{"
        )
        .unwrap();
        for i in seen {
            writeln!(src, "Packet.V{i}(n) if mode==0 {{Packet.V{i}(n)}}").unwrap();
        }
        for i in seen.iter().rev() {
            writeln!(src, "Packet.V{i}(n) if mode==1 {{Packet.V0(n)}}").unwrap();
        }
        src.push_str("_ {match p{_ {Packet.V7(42)}}} }}\n");
        for i in 0..8 {
            let n = u64::MAX - i;
            for mode in 0..3 {
                writeln!(calls, "show(choose{count}(Packet.V{i}({n}),{mode}));").unwrap();
                let (tag, value) = match (seen.contains(&i), mode) {
                    (true, 0) => (i, n),
                    (true, 1) => (0, n),
                    _ => (7, 42),
                };
                writeln!(expected, "{tag}\n{value}").unwrap();
            }
        }
    }
    src.push_str("fn show(p:Packet)->unit needs{stdout}{match p{");
    for i in tags {
        writeln!(src, "Packet.V{i}(n){{print({i});print(n)}}").unwrap();
    }
    src.push_str("}}\nfn main()->unit needs{stdout}{\n");
    src.push_str(&calls);
    src.push('}');
    assert_eq!(native(&src), expected.as_bytes());
}
