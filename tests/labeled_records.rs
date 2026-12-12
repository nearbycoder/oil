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
fn reordering_same_typed_fields_preserves_the_result_and_invalidates_the_cache() {
    let mut cache = Cache::new();
    for fields in ["time:u64,elapsed:u64", "elapsed:u64,time:u64"] {
        let src = format!(
            "record Sample({fields},success:bool);
             fn duration()->u64{{14}}
             fn sample()->Sample{{Sample(elapsed:duration(),success:true,time:100,)}}"
        );
        let result = report(&src, &mut cache, false);
        assert_eq!(result["ok"], true, "{result}");
        assert_eq!(result["reused"], 0);
        assert_eq!(
            result["definitions"][1]["calls"],
            json!(["Sample", "duration"])
        );
        let module = syntax::parse(&src).unwrap();
        let bytes = eval::run(&module, "sample", &[]).unwrap();
        assert_eq!(
            serde_json::from_slice::<Value>(&bytes).unwrap(),
            json!({"time":100,"elapsed":14,"success":true})
        );
        let changed = src.replace("u64{14}", "bool{false}");
        let error = report(&changed, &mut cache, false);
        assert_eq!(error["diagnostics"][0]["code"], "E020", "{error}");
        assert_eq!(report(&src, &mut cache, true)["reused"], 2);
    }
}

#[test]
fn native_evaluates_every_field_once_in_source_order_before_projection() {
    let dir = tempdir().unwrap();
    let file = dir.path().join("main.oil");
    fs::write(
        &file,
        r#"
        record Pair(x:u64, y:u64);
        record Sample(time:u64, elapsed:u64, success:bool);
        fn tick(n:u64)->u64 needs{stdout}{write(n); write(" "); n}
        fn main()->unit needs{stdout}{
            let s = Sample(elapsed: Pair(y:tick(7), x:tick(14)).x,
                           success: tick(1) == 1, time: tick(100),);
            print(s.time); print(s.elapsed); print(s.success);
            print(Pair(tick(2), tick(3),).y)
        }
    "#,
    )
    .unwrap();
    assert_eq!(
        success(Command::new(OIL).arg("run").arg(file)),
        b"7 14 1 100 100\n14\ntrue\n2 3 3\n"
    );
}

#[test]
fn evaluator_spends_its_fuel_on_the_first_written_field() {
    let src = "
        record Pair(x:u64, y:u64);
        fn f()->Pair{
            Pair(y: fold i in range(1000000) with n=0 {i},
                 x: fold j in range(1000000) with m=0 {j})
        }";
    assert_eq!(report(src, &mut Cache::new(), true)["ok"], true);
    let err = eval::run(&syntax::parse(src).unwrap(), "f", &[]).unwrap_err();
    assert_eq!(err.code, "E070");
    assert!((src.find("y: fold").unwrap()..src.find("x: fold").unwrap()).contains(&err.at));
}

#[test]
fn imported_fields_keep_their_bounds_in_eval_and_wasm() {
    let dir = tempdir().unwrap();
    let file = dir.path().join("main.oil");
    let wasm = dir.path().join("main.wasm");
    fs::write(
        dir.path().join("digits.oil"),
        "record Digits(high:u64[1..=9], enabled:bool, low:u64[0..=9]);",
    )
    .unwrap();
    fs::write(
        &file,
        "
        use digits;
        export fn score(n:u64)->u64[0..=99] {
            let d = Digits(low:n%10, high:1+n%9, enabled:n!=0);
            if d.enabled { d.high*10 + d.low } else { 0 }
        }",
    )
    .unwrap();
    assert_eq!(
        success(
            Command::new(OIL)
                .arg("eval")
                .arg(&file)
                .args(["score", "23"])
        ),
        b"63\n"
    );
    success(
        Command::new(OIL)
            .arg("build")
            .arg(file)
            .args(["--target", "wasm", "-o"])
            .arg(&wasm),
    );
    success(
        Command::new("node")
            .args([
                "-e",
                r#"
        const mod = new WebAssembly.Module(require('fs').readFileSync(process.argv[1]));
        const { score } = new WebAssembly.Instance(mod).exports;
        const assert = require('node:assert/strict');
        assert.equal(score(0n), 0n);
        assert.equal(score(23n), 63n);
        assert.equal(score(89n), 99n);
    "#,
            ])
            .arg(wasm),
    );
}

#[test]
fn formatting_preserves_label_order_comments_and_trailing_comma() {
    let src = "record R(enum:u64,fast:bool);fn go()->R{R(fast:true,// first\nenum:(007 +3),)}";
    let formatted = format::module(src).unwrap();
    assert!(formatted.contains("R(fast: true, // first\n    enum: (007 + 3),)"));
    assert_eq!(format::module(&formatted).unwrap(), formatted);
    let mut cache = Cache::new();
    assert_eq!(report(src, &mut cache, true)["ok"], true);
    assert_eq!(report(&formatted, &mut cache, true)["reused"], 1);
}

#[test]
fn invalid_labels_point_to_the_conflict_or_incomplete_constructor() {
    for (args, at, message) in [
        ("y:2,x:1,x:3", "x:3", "duplicate field 'x'"),
        ("y:2,z:1", "z:1", "unknown field 'z'"),
        ("y:2,", "R(y:2", "missing fields 'x', 'ok'"),
        ("x:1,2,true", "2,true", "cannot mix"),
        ("1,y:2,true", "y:2", "cannot mix"),
    ] {
        let src = format!("record R(x:u64,y:u64,ok:bool); // λ\nfn f()->R{{R({args})}}");
        let result = report(&src, &mut Cache::new(), true);
        let err = &result["diagnostics"][0];
        assert_eq!(err["code"], "E023", "{src}: {err}");
        assert_eq!(err["byte"], src.rfind(at).unwrap(), "{src}: {err}");
        assert!(err["message"].as_str().unwrap().contains(message), "{err}");
    }
}

#[test]
fn labels_enforce_the_declared_type_and_range_and_keep_expression_checks() {
    for (expr, code) in [
        ("R(high:2,low:10,ok:true)", "E020"),
        ("R(high:10,low:4,ok:true)", "E020"),
        ("R(ok:1,high:10,low:true)", "E020"),
        ("R(ok:true,low:1,high:n)", "E020"),
        ("R(ok:true,low:1,high:n+1)", "E040"),
        ("R(ok:true,low:1,high:argc())", "E030"),
        ("R(ok:f(n).ok,low:1,high:10)", "E013"),
        ("R(1,10)", "E022"),
        ("R(1,10,true,4)", "E022"),
        ("R(low:1,high:10,ok:)", "E002"),
        ("f(n:1)", "E002"),
        ("len(data:\"abc\")", "E002"),
    ] {
        let src =
            format!("record R(low:u64[0..=3],high:u64[10..=12],ok:bool);fn f(n:u64)->R{{{expr}}}");
        let result = report(&src, &mut Cache::new(), true);
        assert_eq!(result["diagnostics"][0]["code"], code, "{src}: {result}");
    }
}
