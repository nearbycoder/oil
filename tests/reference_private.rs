use oil_lang::{check, emit, eval, format, report, syntax};
use serde_json::{Value, json};
use std::{fs, path::Path, process::Command};
use tempfile::tempdir;

const OIL: &str = env!("CARGO_BIN_EXE_oil");

fn run(cmd: &mut Command) -> Vec<u8> {
    let out = cmd.output().unwrap();
    assert!(out.status.success(), "{cmd:?}: {out:?}");
    out.stdout
}

fn machine(cmd: &str, entry: &Path, ok: bool) -> Value {
    let out = Command::new(OIL)
        .arg(cmd)
        .arg(entry)
        .arg("--json")
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(if ok { 0 } else { 1 }), "{out:?}");
    let report: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(report["ok"], ok, "{report}");
    report
}

fn reject(entry: &Path, file: &Path, at: usize, code: &str) {
    let src = fs::read_to_string(file).unwrap();
    let prefix = &src[..at];
    for cmd in ["check", "test"] {
        let result = machine(cmd, entry, false);
        let err = &result["diagnostics"][0];
        assert_eq!(err["code"], code, "{result}");
        assert_eq!(err["file"], file.to_str().unwrap(), "{result}");
        assert_eq!(err["byte"], at, "{result}");
        assert_eq!(err["line"], prefix.matches('\n').count() + 1);
        assert_eq!(
            err["column"],
            prefix.rsplit('\n').next().unwrap().chars().count() + 1
        );
    }
}

#[test]
fn private_is_contextual_and_formatting_preserves_visibility_and_hashes() {
    let src = "private fn private(private:u64)->u64{wrap_add(private,1)}
        fn demo()->u64{let private=private(41);private}";
    let formatted = format::module(src).unwrap();
    assert!(formatted.starts_with("private fn private(private: u64) -> u64 {"));
    assert_eq!(format::module(&formatted).unwrap(), formatted);
    let mut cache = check::Cache::new();
    let info = report(src, &mut cache, false);
    let defs = &info["definitions"];
    assert_eq!(defs[0]["name"], "private");
    assert_eq!(defs[0]["private"], true);
    assert_eq!(defs[0]["export"], false);
    assert_eq!(defs[1]["private"], false);
    assert_eq!(defs[1]["calls"], json!(["private"]));
    assert_eq!(report(&formatted, &mut cache, true)["reused"], 2);
    assert_eq!(
        report(src.strip_prefix("private ").unwrap(), &mut cache, true)["reused"],
        0
    );
    let module = syntax::parse(&formatted).unwrap();
    assert_eq!(eval::run(&module, "demo", &[]).unwrap(), b"42");
}

// The native fixture uses a generic pick and a function-valued parameter.
// Here each scalar export calls the local adjust directly.
#[test]
fn imports_bind_forward_calls_in_eval_native_and_wasm() {
    let dir = tempdir().unwrap();
    let entry = dir.path().join("main.oil");
    let left = dir.path().join("left.oil");
    let right = dir.path().join("right.oil");
    let wasm = dir.path().join("app.wasm");
    let main = include_str!("../bootstrap/tests/private-functions/main.oil");
    let a = "fn private(private:u64)->u64{wrap_add(private,1)}
        export fn left(x:u64)->u64{adjust(x)}
        private fn adjust(x:u64)->u64{pick(wrap_add(x,1),x)}
        private fn pick(a:u64,b:u64)->u64{a}";
    let b = "use left; // λ
        const FACTOR:u64=2;
        private fn pick(a:u64,b:u64)->u64{b}
        export fn right(x:u64)->u64{adjust(x)}
        private fn adjust(x:u64)->u64{pick(x,wrap_mul(x,FACTOR))}";
    fs::write(&left, a).unwrap();
    fs::write(&right, b).unwrap();
    fs::write(&entry, main).unwrap();
    let checked = machine("check", &entry, true);
    let defs = checked["definitions"].as_array().unwrap();
    assert_eq!(defs.len(), 8);
    for (file, src, caller) in [(&left, a, "left"), (&right, b, "right")] {
        let local = |name: &str| {
            defs.iter()
                .find(|d| d["file"] == file.to_str().unwrap() && d["name"] == name)
                .unwrap()
        };
        assert_eq!(local("pick")["private"], true);
        assert_eq!(local("adjust")["byte"], src.find("fn adjust").unwrap() + 3);
        assert_eq!(local(caller)["calls"], json!(["adjust"]));
    }
    assert_eq!(run(Command::new(OIL).arg("run").arg(&entry)), b"22\n42\n");
    for (name, expected) in [("left", "22\n"), ("right", "42\n")] {
        assert_eq!(
            run(Command::new(OIL).arg("eval").arg(&entry).args([name, "21"])),
            expected.as_bytes()
        );
    }
    let hidden = Command::new(OIL)
        .arg("eval")
        .arg(&entry)
        .args(["adjust", "21"])
        .output()
        .unwrap();
    assert_eq!(hidden.status.code(), Some(1));
    let diagnostic = String::from_utf8(hidden.stderr).unwrap();
    assert!(diagnostic.starts_with(&format!("{}:1:1  E014", entry.display())));
    assert!(diagnostic.contains("unknown function 'adjust'"));
    run(Command::new(OIL)
        .arg("build")
        .arg(&entry)
        .args(["--target", "wasm", "-o"])
        .arg(&wasm));
    let script = r#"
        const assert = require("node:assert/strict");
        const mod = new WebAssembly.Module(require("node:fs").readFileSync(process.argv[1]));
        const api = new WebAssembly.Instance(mod).exports;
        assert.deepEqual(Object.keys(api).filter(k => typeof api[k] === "function").sort(), ["left", "right"]);
        assert.equal(api.left(21n), 22n);
        assert.equal(api.right(21n), 42n);
    "#;
    run(Command::new("node").args(["-e", script]).arg(wasm));
    let formatted = run(Command::new(OIL).arg("fmt").arg(&right));
    assert_eq!(formatted, format::module(b).unwrap().as_bytes());
    fs::write(&right, formatted).unwrap();
    run(Command::new(OIL).arg("fmt").arg(&right).arg("--check"));
    let rechecked = machine("check", &entry, true);
    for (before, after) in defs
        .iter()
        .zip(rechecked["definitions"].as_array().unwrap())
    {
        assert_eq!(before["hash"], after["hash"]);
    }
}

#[test]
fn nested_calls_restore_the_caller_and_test_discovery_uses_each_definition() {
    let dir = tempdir().unwrap();
    let entry = dir.path().join("main.oil");
    let dep = dir.path().join("dep.oil");
    fs::write(
        &dep,
        "fn other()->u64{f()} private fn f()->u64{7}
        private fn test_same()->bool{f()==7}",
    )
    .unwrap();
    let src = "use dep;
        private fn f()->u64{3}
        private fn test_same()->bool{false}
        fn sum()->u64{wrap_add(other(),f())}";
    fs::write(&entry, src).unwrap();
    assert_eq!(
        run(Command::new(OIL).arg("eval").arg(&entry).arg("sum")),
        b"10\n"
    );
    assert_eq!(
        run(Command::new(OIL).arg("eval").arg(&entry).arg("f")),
        b"3\n"
    );
    let result = machine("test", &entry, false);
    assert_eq!(result["passed"], 1);
    assert_eq!(result["failed"], 1);
    assert_eq!(result["tests"][0]["file"], dep.to_str().unwrap());
    assert_eq!(result["tests"][1]["file"], entry.to_str().unwrap());
    assert_eq!(result["tests"][1]["diagnostic"]["code"], "E081");
}

#[test]
fn dependencies_and_cache_follow_only_the_visible_definition() {
    let left = "fn left()->u64{f()} private fn f()->u64{right()}\n";
    let right = "fn right()->u64{f()} private fn f()->u64{5}";
    let mut cache = check::Cache::new();
    let mut check = |a: &str, b: &str| {
        let src = format!("{a}{b}");
        let module = syntax::parse_with_files(&src, |at| usize::from(at >= a.len())).unwrap();
        check::check(&module, &mut cache)
    };
    let first = check(left, right).unwrap();
    assert_eq!(first.hashes.len(), 4);
    assert_eq!(check(left, right).unwrap().reused, 4);
    assert_eq!(
        check(&left.replace("{right()}", "{6}"), right)
            .unwrap()
            .reused,
        2
    );
    assert_eq!(
        check(left, &right.replace("{5}", "{left()}"))
            .err()
            .unwrap()
            .code,
        "E013"
    );
    let caller = "fn left()->u64{f()}\n";
    let hidden = check(caller, right).err().unwrap();
    assert_eq!(
        (hidden.code, hidden.at),
        ("E014", caller.find("f()").unwrap())
    );
    let wrong = check(left, &right.replace("f()->u64{5}", "f()->bool{true}"))
        .err()
        .unwrap();
    assert_eq!(wrong.code, "E020");
    assert_eq!(wrong.at, left.len() + 3);
}

#[test]
fn hidden_calls_and_handlers_fail_in_the_callers_file() {
    let dir = tempdir().unwrap();
    let entry = dir.path().join("entry.oil");
    let owner = dir.path().join("owner.oil");
    let caller = dir.path().join("caller.oil");
    let out = dir.path().join("app");
    let helpers = r#"private fn hidden()->u64{1}
        private fn handle(req:request)->response{http_text(200,"ok")}"#;
    for (body, code) in [
        (r#"fn bad()->u64{let x="λ";@hidden()}"#, "E014"),
        (
            "fn bad()->result needs{network}{http_serve(0,@handle)}",
            "E092",
        ),
    ] {
        let src = format!("// λ\nconst N:u64=1;\n{body}");
        fs::write(&caller, src.replace('@', "")).unwrap();
        fs::write(&owner, helpers).unwrap();
        for imports in ["use caller;use owner;", "use owner;use caller;"] {
            fs::write(&entry, format!("{imports} fn main()->unit{{}}")).unwrap();
            reject(&entry, &caller, src.find('@').unwrap(), code);
        }
        for target in ["native", "wasm"] {
            let result = Command::new(OIL)
                .arg("build")
                .arg(&entry)
                .args(["--target", target, "-o"])
                .arg(&out)
                .output()
                .unwrap();
            assert_eq!(result.status.code(), Some(1));
            assert!(String::from_utf8_lossy(&result.stderr).contains(code));
            assert!(!out.exists());
        }
        fs::write(&owner, helpers.replace("private ", "")).unwrap();
        machine("check", &entry, true);
    }
}

#[test]
fn http_callbacks_use_their_own_effects_and_symbols() {
    let a = r#"fn listen()->result needs{network}{http_serve(0,handle)}
        private fn handle(req:request)->response{http_text(200,"a")}
    "#;
    let b = r#"fn other()->result needs{network,stdout}{http_serve(0,handle)}
        private fn handle(req:request)->response needs{stdout}{print(1);http_text(200,"b")}
        fn main()->unit{}"#;
    let parse = |b: &str| {
        syntax::parse_with_files(&format!("{a}{b}"), |at| usize::from(at >= a.len())).unwrap()
    };
    let code = emit::generate(&parse(b), false).unwrap().source;
    assert!(code.contains("(o_http_handler){f_0_handle, 0}"));
    assert!(code.contains("(o_http_handler){f_1_handle, 1}"));
    let missing = b.replace("network,stdout", "network");
    let bad = parse(&missing);
    let err = check::check(&bad, &mut check::Cache::new()).err().unwrap();
    assert_eq!(err.code, "E030");
    assert_eq!(err.at, a.len() + missing.find("http_serve").unwrap());
}

#[test]
fn private_main_duplicates_and_mixed_visibility_are_rejected_at_the_name() {
    for (src, code) in [
        ("private fn @main()->unit{}", "E011"),
        ("private fn f()->unit{}private fn @f()->unit{}", "E010"),
        ("private fn @len()->u64{1}", "E010"),
        ("record R(n:u64);private fn @R()->u64{1}", "E010"),
        ("const N:u64=1;private fn @N()->u64{1}", "E010"),
        ("export @private fn f()->u64{1}", "E002"),
        ("private @export fn f()->u64{1}", "E002"),
        ("private @extern fn f()->u64 needs{native};", "E002"),
    ] {
        let result = report(&src.replace('@', ""), &mut check::Cache::new(), true);
        let err = &result["diagnostics"][0];
        assert_eq!(err["code"], code, "{result}");
        assert_eq!(err["byte"], src.find('@').unwrap(), "{result}");
    }
    let dir = tempdir().unwrap();
    let entry = dir.path().join("main.oil");
    let dep = dir.path().join("dep.oil");
    let local = "private fn f()->u64{0}";
    for shared in [
        "fn f()->u64{1}",
        "export fn f()->u64{1}",
        "extern fn f()->u64 needs{native};",
    ] {
        for (a, b) in [(shared, local), (local, shared)] {
            fs::write(&dep, a).unwrap();
            let src = format!("use dep;\n{b}");
            fs::write(&entry, &src).unwrap();
            reject(&entry, &entry, src.find("fn f").unwrap() + 3, "E010");
        }
    }
}

#[test]
fn imports_cannot_split_a_declaration_or_inherit_another_files_scope() {
    let dir = tempdir().unwrap();
    let entry = dir.path().join("entry.oil");
    let dep = dir.path().join("dep.oil");
    for (head, tail) in [
        ("@private", "fn f()->unit{}"),
        ("@private fn", "f()->unit{}"),
        ("@private fn", "fn f()->unit{}"),
        ("@private fn f()->unit needs{stdout}", "{print(1)}"),
        ("private fn secret()->u64{33} @fn leak()->u64", "{secret()}"),
    ] {
        let src = format!("// λ\n{head}");
        fs::write(&dep, src.replace('@', "")).unwrap();
        fs::write(&entry, format!("use dep;{tail}fn main()->unit{{}}")).unwrap();
        reject(&entry, &dep, src.find('@').unwrap(), "E002");
    }
}
