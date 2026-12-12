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

fn reject(src: &str, code: &str) -> Value {
    let mut result = report(src, &mut Cache::new(), true);
    assert_eq!(result["diagnostics"][0]["code"], code, "{src}: {result}");
    result["diagnostics"][0].take()
}

#[test]
fn each_tag_requires_one_final_unguarded_arm() {
    let prefix = "enum V{N(u64),B(bool)} fn f(v:V)->unit{match v{";
    for arms in [
        "V.N(n) if true {} V.B(b) {}",
        "V.N(n) if n==0 {} V.B(b) {} V.N(m) if m!=0 {}",
    ] {
        let src = format!("{prefix}{arms}}}}}");
        let err = reject(&src, "E024");
        assert_eq!(err["byte"], src.find("match").unwrap());
        assert_eq!(err["message"], "non-exhaustive match, missing 'V.N'");
    }
    for arms in [
        "V.N(n) {} V.B(b) {} V.N(m) if m==1 {}",
        "V.N(n) {} V.B(b) if b {} V.N(m) if false {} V.B(b) {}",
        "V.N(n) if n==0 {} V.N(n) {} V.N(m) {} V.B(b) {}",
    ] {
        let src = format!("{prefix}{arms}}}}}");
        let err = reject(&src, "E024");
        assert_eq!(err["byte"], src.find("V.N(m)").unwrap());
        assert_eq!(err["message"], "duplicate match arm for 'V.N'");
    }
}

#[test]
fn guards_and_bodies_are_checked_in_isolated_scopes_even_when_unreachable() {
    for (expr, code) in [
        ("match v{V.N(n) if {} V.N(m){0}}", "E002"),
        ("match v{V.N(n) if n {1} V.N(m){0}}", "E020"),
        ("match v{V.N(d) if true {1} V.N(m){0}}", "E010"),
        (
            "match v{V.N(n) if true {1} V.N(m) if n==1 {2} V.N(k){0}}",
            "E014",
        ),
        ("match v{V.N(n) if false {true} V.N(m){0}}", "E020"),
        (
            "match v{V.N(n) if false && argc()!=0 {1} V.N(m){0}}",
            "E030",
        ),
        ("match v{V.N(n) if false {print(n);1} V.N(m){0}}", "E030"),
        ("match v{V.N(n) if f(v,n)==0 {1} V.N(m){0}}", "E013"),
        ("match v{V.N(n) if n!=0 || true {10/n} V.N(m){1}}", "E041"),
        ("match v{V.N(n) if n!=0 {10/n} V.N(n){10/n}}", "E041"),
        ("match v{V.N(n) if n==0 {1} V.N(n){10/n}}", "E041"),
        (
            "match v{V.N(n) if d>0 {10/d} V.N(m) if m/d>1 {2} V.N(k){0}}",
            "E041",
        ),
        (
            "10/match v{V.N(n) if n==0 {1} V.N(n) if n==1 {0} V.N(n){2}}",
            "E041",
        ),
        ("let x=match v{V.N(n) if n==0 {1} V.N(m){2}}; n", "E014"),
        ("match ok(d){ok(n) if n>0 {n} err(e){e}}", "E002"),
        ("match ok(d){ok(n){n} err(e) if true {e}}", "E002"),
    ] {
        reject(
            &format!("enum V{{N(u64)}} fn f(v:V,d:u64)->u64{{{expr}}}"),
            code,
        );
    }
}

#[test]
fn formatting_preserves_nested_guards_contextual_bindings_and_dependencies() {
    let src = "enum V{B(bool)}fn f()->bool{match V.B(true){
        V.B(b)if(accept(b)) {// accepted
        b}
        V.B(continue)if match(V.B(continue)){
            V.B(b)if b{continue}V.B(b){false}
        }{continue}
        V.B(break)if if true{break}else{false}{break}
        V.B(other){false}}}
        fn accept(b:bool)->bool{!b}";
    let formatted = format::module(src).unwrap();
    assert!(formatted.contains("V.B(b) if (accept(b)) {\n            // accepted"));
    assert!(formatted.contains("V.B(continue) if match (V.B(continue)) {"));
    assert!(formatted.contains("}\n        V.B(break) if if true {"));
    assert_eq!(format::module(&formatted).unwrap(), formatted);
    let mut cache = Cache::new();
    let checked = report(src, &mut cache, false);
    assert_eq!(checked["ok"], true, "{checked}");
    assert_eq!(checked["definitions"][0]["calls"], json!(["accept"]));
    assert_eq!(report(&formatted, &mut cache, true)["reused"], 2);
    let changed = src.replace("bool{!b}", "bool needs{args}{!b}");
    let error = report(&changed, &mut cache, true);
    assert_eq!(error["diagnostics"][0]["code"], "E030", "{error}");
    let module = syntax::parse(&formatted).unwrap();
    assert_eq!(eval::run(&module, "f", &[]).unwrap(), b"true");
}

#[test]
fn native_dispatch_evaluates_only_the_selected_guards_in_order() {
    let src = r#"
        enum Event { Number(u64), Label(u64), Flag(bool) }
        fn subject(event:Event)->Event needs{stdout}{write(">"); event}
        fn test(label:bytes, condition:bool)->bool needs{stdout}{write(label); condition}
        fn describe(event:Event)->bytes needs{stdout}{
            match subject(event) {
                Event.Number(n) if test("A", n==0) { write("!"); "zero" }
                Event.Label(s) if test("X", s==0) { "empty" }
                Event.Number(n) if n<10 && test("B", n==5) { "five" }
                Event.Flag(b) if b || test("F",false) { write(b); ":on" }
                Event.Number(value) if test("C", value<10) { "small" }
                Event.Label(value) { "text" }
                Event.Number(value) { write(value); "large" }
                Event.Flag(value) { "off" }
            }
        }
        fn main()->unit needs{stdout}{
            print(describe(Event.Number(0)));
            print(describe(Event.Number(5)));
            print(describe(Event.Number(6)));
            print(describe(Event.Number(12)));
            print(describe(Event.Label(0)));
            print(describe(Event.Label(1)));
            print(describe(Event.Flag(true)));
            print(describe(Event.Flag(false)))
        }
    "#;
    let dir = tempdir().unwrap();
    let file = dir.path().join("main.oil");
    fs::write(&file, src).unwrap();
    assert_eq!(
        run(Command::new(OIL).arg("run").arg(file)),
        b">A!zero\n>ABfive\n>ABCsmall\n>AC12large\n>Xempty\n>Xtext\n>true:on\n>Foff\n"
    );
}

#[test]
fn eval_native_and_wasm_agree_on_nested_guards_ranges_and_record_updates() {
    let src = r#"
        record Row(d:u8[1..=8],value:u64);
        enum V { Number(u64), Flag(bool) }
        fn read(input:V, enabled:V)->result {
            match input {
                V.Number(n) if match enabled {
                    V.Flag(b) if b { n==0 }
                    V.Flag(other) { true }
                    V.Number(m) { false }
                } { err(90) }
                V.Flag(b) if b { ok(11) }
                V.Number(n) if 0<n {
                    match enabled {
                        V.Flag(b) if b { ok(84/n) }
                        V.Flag(other) { err(91) }
                        V.Number(m) { err(92) }
                    }
                }
                V.Flag(other) { err(10) }
                V.Number(other) { err(93) }
            }
        }
        export fn score(i:u64)->u64 {
            let v = if i<2 { V.Flag(i==1) } else { V.Number(i) };
            let row = match read(v,V.Flag(i!=3)) {
                ok(x) { Row(8,x) }
                err(e) { Row(8,e) }
            };
            let d:u8[1..=8] = match V.Number(i) {
                V.Number(n) if n==0 { 1 }
                V.Number(n) if n==4 { n }
                V.Number(n) if i==2 { i }
                V.Number(n) { row.d }
                V.Flag(b) { 3 }
            };
            let updated = Row(d:d,..row);
            wrap_add(updated.value,64/updated.d)
        }
        fn main()->unit needs{stdout}{
            for i in range(6) { print(score(i)) };
            print(score(18446744073709551615))
        }
    "#;
    let checked = report(src, &mut Cache::new(), true);
    assert_eq!(checked["ok"], true, "{checked}");
    let module = syntax::parse(src).unwrap();
    let mut expected = vec![];
    for n in [0, 1, 2, 3, 4, 5, u64::MAX] {
        expected.extend(eval::run(&module, "score", &[n.to_string()]).unwrap());
        expected.push(b'\n');
    }
    assert_eq!(expected, b"74\n19\n74\n98\n37\n24\n8\n");
    let dir = tempdir().unwrap();
    let file = dir.path().join("main.oil");
    let wasm = dir.path().join("main.wasm");
    fs::write(&file, src).unwrap();
    assert_eq!(run(Command::new(OIL).arg("run").arg(&file)), expected);
    run(Command::new(OIL)
        .arg("build")
        .arg(&file)
        .args(["--target", "wasm", "-o"])
        .arg(&wasm));
    let script = r#"
        const mod = new WebAssembly.Module(require("node:fs").readFileSync(process.argv[1]));
        const { score } = new WebAssembly.Instance(mod).exports;
        for (const n of [0n,1n,2n,3n,4n,5n,(1n<<64n)-1n]) console.log(String(score(n)));
    "#;
    assert_eq!(
        run(Command::new("node").args(["-e", script]).arg(wasm)),
        expected
    );
}

#[test]
fn transfers_from_guards_and_bodies_respect_loop_targets_and_barriers() {
    let src = r#"
        enum Step { Visit(u64) }
        fn main()->unit needs{stdout}{
            for i in range(7) {
                match Step.Visit(i) {
                    Step.Visit(n) if if n==0 { continue; false } else { false } { print(0) }
                    Step.Visit(n) if n==1 { continue }
                    Step.Visit(n) if if n==4 { break; false } else { n==2 } { print(n) }
                    Step.Visit(n) { print(9) }
                };
                print(7)
            };
            let total = fold i in range(6) with sum=0 {
                wrap_add(sum,match Step.Visit(i) {
                    Step.Visit(n) if n%2==0 { n }
                    Step.Visit(n) { 0 }
                })
            };
            print(total)
        }
    "#;
    let dir = tempdir().unwrap();
    let file = dir.path().join("main.oil");
    fs::write(&file, src).unwrap();
    assert_eq!(
        run(Command::new(OIL).arg("run").arg(file)),
        b"2\n7\n9\n7\n6\n"
    );

    let guarded = "match S.N(i){S.N(n) if if n==0 {continue;false} else {true} {n} S.N(n){0}}";
    for (body, message) in [
        (
            "for i in range(3){let x=wrap_add(i,@);}",
            "loop control with pending operands",
        ),
        (
            "let x=fold i in range(3) with a=0 {@};",
            "loop control cannot cross fold",
        ),
        ("let i=0;let x=@;", "loop control outside loop"),
    ] {
        let src = format!(
            "enum S{{N(u64)}} fn f()->unit{{{}}}",
            body.replace('@', guarded)
        );
        let err = reject(&src, "E025");
        assert_eq!(err["message"], message);
        assert_eq!(err["byte"], src.find("continue").unwrap());
    }
}

#[test]
fn evaluator_skips_unrelated_guards_and_propagates_jumps_and_errors() {
    let src = "
        enum V { N(u64), B(bool) }
        fn spin()->bool{while true{};true}
        fn f()->u64{
            for i in range(3) {
                match V.N(i) {
                    V.B(b) if spin() {}
                    V.N(n) if if n==0 {continue;false} else {true} {break}
                    V.N(n) if spin() {}
                    V.N(n) {let bad=spin();}
                    V.B(b) {}
                };
                let bad=spin();
            };
            42
        }
        fn g()->bool{
            match V.B(true) {
                V.B(b) if spin() {b}
                V.B(b) {false}
                V.N(n) {false}
            }
        }";
    let checked = report(src, &mut Cache::new(), true);
    assert_eq!(checked["ok"], true, "{checked}");
    let module = syntax::parse(src).unwrap();
    assert_eq!(eval::run(&module, "f", &[]).unwrap(), b"42");
    assert_eq!(eval::run(&module, "g", &[]).unwrap_err().code, "E070");
}
