use oil_lang::{check::Cache, eval, format, report, syntax};
use serde_json::{Value, json};
use std::{fs, process::Command};
use tempfile::tempdir;

const OIL: &str = env!("CARGO_BIN_EXE_oil");
const FIND: &str = include_str!("../bootstrap/tests/option/pass/find.oil");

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
fn seed_examples_evaluate_the_subject_and_payload_once_and_keep_zero() {
    assert_eq!(
        native(include_str!(
            "../bootstrap/tests/option/pass/evaluation.oil"
        )),
        include_bytes!("../bootstrap/tests/option/pass/evaluation.out")
    );
    // The reference already reserves starts_with(bytes, bytes).
    let src = FIND.replace("starts_with", "starts_at_zero");
    assert_eq!(
        native(&src),
        include_bytes!("../bootstrap/tests/option/pass/find.out")
    );
    let module = syntax::parse(&src).unwrap();
    for (input, answer) in [("", "none"), ("abc", "some(0)"), ("baa", "some(1)")] {
        assert_eq!(
            eval::run(&module, "find", &[input.into(), "97".into()]).unwrap(),
            answer.as_bytes()
        );
    }
}

#[test]
fn mixed_full_width_payloads_are_distinct_from_results() {
    // The native mixed fixture also uses typed results. Express its two
    // error cases with the reference's numeric result and a nominal enum.
    let src = r#"
        enum Status { Code(u64), Retry(bool) }
        fn main()->unit needs{stdout}{
            let max=18446744073709551615;
            report(some(max),err(max),some(false),Status.Code(max),some(""));
            report(some(9223372036854775808),ok(max),none,Status.Retry(true),some("abc"));
            report(none,err(0),some(true),Status.Code(0),none);
            report(some(0),ok(0),none,Status.Retry(false),some("x"))
        }
        fn convert(value:option<u64>)->result{
            match value{some(n){ok(n)}none{err(0)}}
        }
        fn report(value:option<u64>,status:result,flag:option<bool>,typed:Status,text:option<bytes>)->unit needs{stdout}{
            match convert(value){ok(n){print(n)}err(e){print("absent")}};
            match status{ok(n){write("ok ");print(n)}err(e){write("err ");print(e)}};
            match flag{none{print("no flag")}some(b){print(if b{"on"}else{"off"})}};
            match typed{Status.Retry(b){print(if b{"retry"}else{"stop"})}Status.Code(n){print(n)}};
            match text{some(s){print(len(s))}none{print("no text")}}
        }
    "#;
    assert_eq!(
        native(src),
        include_bytes!("../bootstrap/tests/option/pass/mixed.out")
    );
}

#[test]
fn exhaustiveness_and_duplicate_diagnostics_name_the_pattern_and_site() {
    for (arms, pattern, token) in [
        ("some(n) {}", "none", "match"),
        ("none {}", "some", "match"),
        ("some(n) {} none {} some(m) {}", "some", "some(m)"),
        ("none {} none {}", "none", "none"),
    ] {
        let src = format!("// λ\nfn f()->unit{{match some(1){{{arms}}}}}");
        let err = reject(&src, "E024");
        let message = if token == "match" {
            format!("non-exhaustive match, missing '{pattern}'")
        } else {
            format!("duplicate match arm for '{pattern}'")
        };
        assert_eq!(err["message"], message);
        assert_eq!(err["byte"], src.rfind(token).unwrap());
        assert_eq!(err["line"], 2);
    }
    for arms in [
        "some() {} none {}",
        "some(a,b) {} none {}",
        "none() {} some(x) {}",
        "some(a) {} err(e) {}",
        "some(n) if true {} none {}",
        "none if false {} some(n) {}",
    ] {
        reject(&format!("fn f()->unit{{match some(1){{{arms}}}}}"), "E002");
    }
    let src = "fn f()->bool{match some(1){none{false}some(n){n}}}";
    let err = reject(src, "E020");
    assert_eq!(err["byte"], src.find("{n}").unwrap());
    assert_eq!(err["message"], "expected bool, found u64[1..=1]");
}

#[test]
fn annotations_constructors_boundaries_and_effects_are_checked() {
    for payload in [
        "u8",
        "u16",
        "u32",
        "u64[0..=18446744073709551615]",
        "unit",
        "result",
        "option<bool>",
        "R",
        "E",
        "slice",
        "request",
        "json",
    ] {
        let src = format!("record R(x:u64);enum E{{N(u64)}}fn f()->option<{payload}>{{none}}");
        let err = reject(&src, "E002");
        assert_eq!(err["message"], "invalid option payload type");
        assert_eq!(err["byte"], src.find('<').unwrap() + 1);
    }
    for (src, code) in [
        ("record R(x:option<option<bool>>);fn f()->unit{}", "E002"),
        ("enum E{X(option<bool>)}fn f()->unit{}", "E002"),
        ("fn some()->unit{}", "E010"),
        ("fn none()->unit{}", "E010"),
        ("fn f()->option<u64>{some()}", "E022"),
        ("fn f()->option<u64>{some(1,)}", "E022"),
        ("fn f()->option<u64>{some(1,2)}", "E022"),
        ("fn f()->option<u64>{none()}", "E022"),
        ("fn f()->option<bool>{some(some(false))}", "E020"),
        ("fn f()->option<u64>{some(ok(1))}", "E020"),
        ("fn f()->option<u64>{some(if true{})}", "E020"),
        ("fn f()->option<bool>{some(1)}", "E020"),
        ("fn f()->unit{let x:option<u64>=some(false);}", "E020"),
        ("fn f()->result{let n=try some(1);ok(n)}", "E020"),
        ("fn f()->option<u64>{let n=try ok(1);some(n)}", "E020"),
        ("fn f()->unit{match some(1){ok(x){}err(e){}}}", "E020"),
        ("fn f()->unit{match ok(1){some(x){}none{}}}", "E020"),
        (
            "fn f()->unit{match some(1){some(x){}none{print(1)}}}",
            "E030",
        ),
        ("fn f()->option<u64>{some(argc())}", "E030"),
        ("fn f()->unit{match some(1){some(x){}none{f()}}}", "E013"),
        ("fn f()->bool{some(1)==some(1)}", "E020"),
        ("fn f()->unit needs{stdout}{print(some(1))}", "E020"),
        ("fn f(x:u64)->u64{match some(0){some(x){x}none{0}}}", "E010"),
        ("fn f()->u64{match some(0){some(n){n}none{n}}}", "E014"),
        ("fn f()->u64{match some(0){some(n){n}none{true}}}", "E020"),
        (
            "fn f()->unit{let x=fold i in range(1) with s=some(1){some(true)};}",
            "E020",
        ),
        ("fn main()->option<bool>{none}", "E011"),
        ("export fn f()->option<u64>{none}", "E012"),
        ("export fn f(x:option<u64>)->u64{0}", "E012"),
        ("extern fn f()->option<bytes> needs{native};", "E090"),
        ("extern fn f(x:option<bool>)->u64 needs{native};", "E090"),
    ] {
        reject(src, code);
    }
    let src = "fn f(x:option<bytes>)->unit{}fn g()->unit{f(some(false))}";
    let err = reject(src, "E020");
    assert_eq!(err["message"], "expected option<bytes>, found option<bool>");
    assert_eq!(err["byte"], src.find("some").unwrap());
}

#[test]
fn none_requires_local_context_and_does_not_leak_into_subexpressions() {
    for expr in [
        "none",
        "if true{some(0)}else{none}",
        "if false{none}else{some(1)}",
        "match some(1){some(n){some(n)}none{none}}",
        "fold i in range(2) with state=none{some(i)}",
        "match none{some(n){some(n)}none{some(1)}}",
        "some(none)",
    ] {
        let src = format!("fn f()->option<u64>{{let x={expr};some(0)}}");
        let err = reject(&src, "E020");
        assert_eq!(err["message"], "cannot infer option payload");
        assert!(err["help"].as_str().unwrap().contains("option<u64>"));
    }
}

#[test]
fn numeric_proofs_survive_construction_and_widen_at_joins_calls_and_folds() {
    let src = "
        fn f(flag:bool,d:u8[2..=4])->u8{
            let v:option<u64>=if flag{some(7)}else{some(d)};
            match v{some(x){42/x}none{0}}
        }
        fn main()->unit needs{stdout}{print(f(false,2));print(f(true,4))}";
    assert_eq!(native(src), b"21\n6\n");
    for expr in [
        "if true{some(7)}else{some(0)}",
        "match some(7){some(n){some(n)}none{some(0)}}",
        "fold i in range(1) with a=some(7){some(i)}",
        "make()",
    ] {
        let src = format!(
            "fn make()->option<u64>{{some(7)}}fn f()->u64{{let v={expr};match v{{some(n){{42/n}}none{{0}}}}}}"
        );
        reject(&src, "E041");
    }
    reject(
        "fn f(x:option<u64>)->u64{match x{some(n){n+1}none{0}}}",
        "E040",
    );
    reject(
        "fn f()->option<u64>{fold i in range(2) with a=some(1){match a{some(n){some(1/n)}none{none}}}}",
        "E041",
    );
}

#[test]
fn borrowed_iterators_cannot_escape_through_option_state() {
    for (source, view, effect) in [
        ("lines()", "x", "stdin"),
        ("json_lines()", "string_or(x,\"\")", "stdin"),
        ("walk()", "path(x)", "fs"),
    ] {
        let src = format!(
            "fn f()->option<bytes> needs{{{effect}}}{{fold x in {source} with a=none{{some({view})}}}}"
        );
        reject(&src, "E021");
    }
    reject(
        r#"fn f()->option<bytes> needs{fs}{with data=read("x",1){some(data)}}"#,
        "E020",
    );
}

#[test]
fn a_stream_fold_can_consume_a_byte_option_and_retain_a_number() {
    let dir = tempdir().unwrap();
    let file = dir.path().join("main.oil");
    let input = dir.path().join("input");
    fs::write(
        &file,
        r#"
        fn first()->option<u64> needs{stdin}{
            fold line,n in lines() with state=none{
                if contains(line,"hit"){
                    match state{
                        none{match some(line){some(s){some(wrap_add(n,len(s)))}none{none}}}
                        some(prev){state}
                    }
                }else{state}
            }
        }
        fn main()->unit needs{stdin,stdout}{
            match first(){some(n){print(n)}none{print("-")}}
        }
    "#,
    )
    .unwrap();
    for (text, expected) in [("miss\nhit\nhit again\n", "5\n"), ("miss\n", "-\n")] {
        fs::write(&input, text).unwrap();
        assert_eq!(
            run(Command::new(OIL)
                .arg("run")
                .arg(&file)
                .stdin(fs::File::open(&input).unwrap())),
            expected.as_bytes()
        );
    }
}

#[test]
fn formatting_and_cache_distinguish_type_arguments_from_comparisons() {
    let src = r#"record Checks(low:bool,high:bool);
        fn decide(option:u64)->option < bool >{
            let checks=Checks(low:option<3,high:option>=5);
            let absent:option< // keep
            bool>=none;
            let flag:option<bool>=if checks.low{absent}else{some(accept(checks.high))};
            match flag{none{(none)}some(continue){some(continue)}}
        }
        fn accept(b:bool)->bool{!b}
        fn relay(x:option<bool>)->option<bool>{x}
        fn main()->unit needs{stdout}{
            for i in range(6){match relay(decide(i)){none{print("-")}some(b){print(b)}}}
        }"#;
    let formatted = format::module(src).unwrap();
    for text in [
        "Checks(low: option < 3, high: option >= 5)",
        "fn decide(option: u64) -> option<bool>",
        "let absent: option< // keep\n    bool> = none;",
        "let flag: option<bool> = if checks.low",
        "some(continue) {",
        "none {",
    ] {
        assert!(formatted.contains(text), "{text} in {formatted}");
    }
    assert_eq!(format::module(&formatted).unwrap(), formatted);
    let mut cache = Cache::new();
    let checked = report(src, &mut cache, false);
    assert_eq!(checked["ok"], true, "{checked}");
    let defs = &checked["definitions"];
    assert_eq!(defs[0]["returns"], "option<bool>");
    assert_eq!(defs[0]["calls"], json!(["Checks", "accept", "some"]));
    assert_eq!(defs[2]["params"][0]["type"], "option<bool>");
    assert_eq!(report(&formatted, &mut cache, true)["reused"], 4);
    let changed = src.replace("bool{!b}", "bool needs{args}{!b}");
    let result = report(&changed, &mut cache, true);
    assert_eq!(result["diagnostics"][0]["code"], "E030", "{result}");
    assert_eq!(report(src, &mut cache, true)["reused"], 4);
    assert_eq!(native(&formatted), b"-\n-\n-\ntrue\ntrue\nfalse\n");
}

#[test]
fn eval_accepts_and_displays_options_without_losing_byte_values() {
    let src = r#"
        fn number(x:option<u64>)->option<u64>{x}
        fn flag(x:option<bool>)->option<bool>{x}
        fn text(x:option<bytes>)->option<bytes>{x}
        fn split()->option<bytes>{some(take("é",1))}
        fn names(some:u64,none:bool)->option<bool>{some(none && some==1)}
        fn lazy(x:option<u64>)->u64{match x{none{while true{};0}some(n){n}}}
    "#;
    let module = syntax::parse(src).unwrap();
    let checked = report(src, &mut Cache::new(), true);
    assert_eq!(checked["ok"], true, "{checked}");
    for (name, arg) in [
        ("number", "some(18446744073709551615)"),
        ("number", "some(0)"),
        ("flag", "some(false)"),
        ("text", r#"some("")"#),
        ("text", r#"some("a\n\"b")"#),
        ("text", "some([195])"),
    ] {
        for input in [arg, "none"] {
            assert_eq!(
                eval::run(&module, name, &[input.into()]).unwrap(),
                input.as_bytes()
            );
        }
    }
    assert_eq!(eval::run(&module, "split", &[]).unwrap(), b"some([195])");
    assert_eq!(
        eval::run(&module, "names", &["1".into(), "true".into()]).unwrap(),
        b"some(true)"
    );
    assert_eq!(
        eval::run(&module, "lazy", &["some(7)".into()]).unwrap(),
        b"7"
    );
    for (name, arg) in [
        ("number", "some(18446744073709551616)"),
        ("flag", "some(1)"),
        ("text", "some(false)"),
        ("text", "some([256])"),
        ("text", "none()"),
    ] {
        assert_eq!(
            eval::run(&module, name, &[arg.into()]).unwrap_err().code,
            "E020"
        );
    }
}

#[test]
fn eval_native_and_wasm_agree_on_nested_folds_guards_and_result_arms() {
    let src = r#"
        enum Input { Number(u64) }
        fn flag(v:Input)->option<bool>{
            match v{
                Input.Number(n) if n==0 {none}
                Input.Number(n) {match ok(n){ok(x){some(x==1)}err(e){none}}}
            }
        }
        fn label(n:u64,flag:option<bool>)->option<bytes>{
            fold b in bytes("ab") with label=none{
                if b==97{
                    match flag{
                        some(on){some(if on{""}else{skip("xyz",n)})}
                        none{none}
                    }
                }else{label}
            }
        }
        fn select(x:option<u64>)->u64{match x{some(n){n}none{33}}}
        export fn score(n:u64)->u64{
            let view=label(n,if n==0{none}else{flag(Input.Number(n))});
            let stored=fold i in range(1) with state=some(n){
                if n==3{none}else{state}
            };
            match view{
                none{88}
                some(s){
                    if n==1 && len(s)==0{11}else{
                        select(fold j in range(2) with t=none{if j==0{stored}else{t}})
                    }
                }
            }
        }
        fn main()->unit needs{stdout}{
            for i in range(4){print(score(i))};
            print(score(18446744073709551615))
        }
    "#;
    let checked = report(src, &mut Cache::new(), true);
    assert_eq!(checked["ok"], true, "{checked}");
    let module = syntax::parse(src).unwrap();
    let mut expected = vec![];
    for n in [0, 1, 2, 3, u64::MAX] {
        expected.extend(eval::run(&module, "score", &[n.to_string()]).unwrap());
        expected.push(b'\n');
    }
    assert_eq!(expected, b"88\n11\n2\n33\n18446744073709551615\n");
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
        const mod = new WebAssembly.Module(require("fs").readFileSync(process.argv[1]));
        const {score} = new WebAssembly.Instance(mod).exports;
        for (const n of [0n,1n,2n,3n,(1n<<64n)-1n])
            console.log(String(BigInt.asUintN(64, score(n))));
    "#;
    assert_eq!(
        run(Command::new("node").args(["-e", script]).arg(wasm)),
        expected
    );
}

#[test]
fn jumps_in_option_arms_obey_the_enclosing_target_and_operand_barriers() {
    let src = "
        fn main()->unit needs{stdout}{
            for i in range(5){
                let x:option<u64>=if i==0{none}else{some(i)};
                match x{none{continue}some(n){if n==3{break};print(n)}};
                print(9)
            }
        }";
    assert_eq!(native(src), b"1\n9\n2\n9\n");
    for (body, message) in [
        (
            "let x=fold i in range(1) with a=some(1){match a{some(n){some(n)}none{break;a}}};",
            "loop control cannot cross fold",
        ),
        (
            "let x=take_two(1,if true{break;none}else{some(0)});",
            "loop control with pending operands",
        ),
    ] {
        let src = format!(
            "fn take_two(n:u64,x:option<u64>)->unit{{}}fn f()->unit{{while true{{{body}}}}}"
        );
        let err = reject(&src, "E025");
        assert_eq!(err["message"], message);
        assert_eq!(err["byte"], src.find("break").unwrap());
    }
}

#[test]
fn result_matches_permit_the_error_arm_first_and_require_both_tags() {
    let src = r#"
        fn read(r: result) -> u64 {
            match r { err(e) { wrap_add(e, 10) } ok(n) { n } }
        }
        fn main() -> unit needs { stdout } {
            print(read(err(5)));
            print(read(ok(3)));
        }
    "#;
    assert_eq!(native(src), b"15\n3\n");
    reject(&src.replace("ok(n)", "err(n)"), "E002");
    reject(&src.replace("ok(n) { n }", ""), "E002");
}
