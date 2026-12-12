use oil_lang::{check::Cache, eval, format, report, syntax};
use serde_json::{Value, json};
use std::{fs, process::Command};
use tempfile::tempdir;

const OIL: &str = env!("CARGO_BIN_EXE_oil");

fn success(cmd: &mut Command) -> Vec<u8> {
    let out = cmd.output().unwrap();
    assert!(
        out.status.success(),
        "{cmd:?}: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    out.stdout
}

#[test]
fn nested_updates_keep_names_and_track_forward_calls_in_the_cache() {
    let mut cache = Cache::new();
    for fields in ["x:u64,y:u64", "y:u64,x:u64"] {
        let src = format!(
            "record Point({fields},ok:bool);
             fn demo()->Point{{Point(y:next(),..Point(ok:true,..origin(),))}}
             fn next()->u64{{7}}
             fn origin()->Point{{Point(x:3,y:4,ok:false)}}"
        );
        let result = report(&src, &mut cache, false);
        assert_eq!(result["ok"], true, "{result}");
        assert_eq!(result["reused"], 0);
        assert_eq!(
            result["definitions"][0]["calls"],
            json!(["Point", "next", "origin"])
        );
        let bytes = eval::run(&syntax::parse(&src).unwrap(), "demo", &[]).unwrap();
        assert_eq!(
            serde_json::from_slice::<Value>(&bytes).unwrap(),
            json!({"x":3,"y":7,"ok":true})
        );

        for change in [
            src.replace("origin()->Point", "origin()->Point needs{stdout}"),
            src.replace("next()->u64", "next()->u64 needs{stdout}"),
        ] {
            let error = report(&change, &mut cache, true);
            assert_eq!(error["diagnostics"][0]["code"], "E030", "{error}");
        }
        assert_eq!(report(&src, &mut cache, true)["reused"], 3);
    }
}

#[test]
fn native_runs_overrides_then_base_once_even_when_discarded() {
    let dir = tempdir().unwrap();
    let file = dir.path().join("main.oil");
    fs::write(
        &file,
        r#"
        record Pair(x:u64,y:u64);
        fn main()->unit needs{stdout}{
            print(Pair(y:tick(2),x:tick(1),..base()).x);
            let p = Pair(..base(),);
            let q = Pair(y:tick(5),..Pair(x:tick(6),..p));
            print(q.x); print(q.y); print(p.x); print(p.y);
            print(Pair(y:tick(7),..base()).x)
        }
        fn base()->Pair needs{stdout}{write("B"); Pair(tick(3),tick(4))}
        fn tick(n:u64)->u64 needs{stdout}{write(n); n}
    "#,
    )
    .unwrap();
    assert_eq!(
        success(Command::new(OIL).arg("run").arg(file)),
        b"21B341\nB34566\n5\n3\n4\n7B343\n"
    );
}

#[test]
fn evaluator_visits_overrides_before_the_discarded_base() {
    let src = "
        record Pair(x:u64,y:u64);
        fn first()->u64{Pair(y:slow(), x:1, ..base()).x}
        fn second()->u64{Pair(y:2, x:1, ..base()).x}
        fn slow()->u64{while true{};2}
        fn base()->Pair{while true{};Pair(3,4)}";
    assert_eq!(report(src, &mut Cache::new(), true)["ok"], true);
    let module = syntax::parse(src).unwrap();
    for (name, start, end) in [
        ("first", "fn slow", "fn base"),
        ("second", "fn base", "Pair(3,4)"),
    ] {
        let err = eval::run(&module, name, &[]).unwrap_err();
        assert_eq!(err.code, "E070");
        assert!((src.find(start).unwrap()..src.find(end).unwrap()).contains(&err.at));
    }
}

#[test]
fn bounded_fold_and_conditional_base_agree_in_eval_native_and_wasm() {
    let dir = tempdir().unwrap();
    let file = dir.path().join("main.oil");
    let wasm = dir.path().join("main.wasm");
    fs::write(
        dir.path().join("digits.oil"),
        "record Digits(tens:u64[0..=9],enabled:bool,units:u64[0..=9]);",
    )
    .unwrap();
    fs::write(
        &file,
        "
        use digits;
        export fn score(n:u64)->u64[0..=99] {
            let p = Digits(1,true,2);
            let q = fold i in range(n%3) with state=p {
                Digits(units:(state.units+1)%10, ..state)
            };
            let r = Digits(tens:q.units, ..if n==0 { Digits(enabled:false,..q) } else { q });
            if r.enabled { r.tens*10+p.units } else { r.units }
        }
        fn main()->unit needs{stdout}{print(score(0));print(score(1));print(score(2))}
    ",
    )
    .unwrap();
    let mut expected = vec![];
    for n in ["0", "1", "2"] {
        expected.extend(success(
            Command::new(OIL).arg("eval").arg(&file).args(["score", n]),
        ));
    }
    assert_eq!(expected, b"2\n32\n42\n");
    assert_eq!(success(Command::new(OIL).arg("run").arg(&file)), expected);
    success(
        Command::new(OIL)
            .arg("build")
            .arg(file)
            .args(["--target", "wasm", "-o"])
            .arg(&wasm),
    );
    assert_eq!(
        success(
            Command::new("node")
                .args([
                    "-e",
                    r#"
        const mod = new WebAssembly.Module(require('node:fs').readFileSync(process.argv[1]));
        const {score} = new WebAssembly.Instance(mod).exports;
        for (const n of [0n,1n,2n]) console.log(String(score(n)));
    "#
                ])
                .arg(wasm)
        ),
        expected
    );
}

#[test]
fn formatting_keeps_two_dots_comments_and_a_final_comma() {
    let src = "record P(x:u64[0..=9],y:u64);fn f(p:P)->u64{P(y:007,. .P(. // copy\n.p),).x}";
    let formatted = format::module(src).unwrap();
    assert!(
        formatted.contains("P(y: 007, ..P(. // copy\n    .p),).x"),
        "{formatted}"
    );
    assert_eq!(format::module(&formatted).unwrap(), formatted);
    let mut cache = Cache::new();
    assert_eq!(report(src, &mut cache, true)["ok"], true);
    assert_eq!(report(&formatted, &mut cache, true)["reused"], 1);
}

#[test]
fn invalid_updates_report_syntax_type_and_effect_errors() {
    for (expr, code, message) in [
        ("R(1,..p)", "E023", "mixed record arguments"),
        ("R(x:1,true,..p)", "E023", "cannot mix"),
        ("R(1,ok:true,..p)", "E023", "cannot mix"),
        ("R(..p,ok:true)", "E023", "record update base must be last"),
        ("R(..p,..p)", "E023", "record update base must be last"),
        ("R(x:1,..p,2)", "E023", "record update base must be last"),
        ("R(x:1,..)", "E002", "base expression"),
        ("R(..,)", "E002", "base expression"),
        ("R(x:1)", "E023", "missing fields"),
        ("R(x:1,x:2,..p)", "E023", "duplicate field 'x'"),
        ("R(z:1,..p)", "E023", "unknown field 'z'"),
        ("R(x:3,..p)", "E020", "expected u64[0..=2]"),
        ("R(ok:1,..p)", "E020", "expected bool"),
        (
            "R(ok:true,x:1,..Other(1,true))",
            "E020",
            "record update base type mismatch",
        ),
        ("R(..p.x)", "E020", "record update base type mismatch"),
        ("R(..absent)", "E014", "unknown binding"),
        ("R(x:argc(),..p)", "E030", "undeclared effect"),
        ("R(x:1,ok:true,..read_p())", "E030", "undeclared effect"),
        ("R(..f(p))", "E013", "recursive call cycle"),
        ("g(..p)", "E002", "record constructor"),
        ("len(..p)", "E002", "record constructor"),
    ] {
        let src = format!(
            "record R(x:u64[0..=2],ok:bool);record Other(x:u64[0..=2],ok:bool);
             fn f(p:R)->R{{{expr}}}
             fn g(p:R)->R{{p}}
             fn read_p()->R needs{{args}}{{R(0,true)}}"
        );
        let result = report(&src, &mut Cache::new(), true);
        let error = &result["diagnostics"][0];
        assert_eq!(error["code"], code, "{expr}: {result}");
        assert!(
            error["message"].as_str().unwrap().contains(message),
            "{expr}: {result}"
        );
    }
}
