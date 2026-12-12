use serde_json::Value;
use std::{fs, path::Path, process::Command};
use tempfile::tempdir;

fn report(command: &str, path: &Path) -> Value {
    let output = Command::new(env!("CARGO_BIN_EXE_oil"))
        .arg(command)
        .arg(path)
        .arg("--json")
        .output()
        .unwrap();
    let result: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(
        output.status.code(),
        Some(if result["ok"] == true { 0 } else { 1 })
    );
    result
}

fn reject(command: &str, entry: &Path, file: &Path, at: usize, message: &str) {
    let result = report(command, entry);
    assert_eq!(result["ok"], false, "{result}");
    let d = &result["diagnostics"][0];
    assert_eq!(d["file"], file.to_str().unwrap(), "{result}");
    assert_eq!(d["code"], "E002");
    assert_eq!(d["message"], message);
    let text = fs::read_to_string(file).unwrap();
    let prefix = &text[..at];
    assert_eq!(d["byte"], at);
    assert_eq!(d["line"], prefix.matches('\n').count() + 1);
    assert_eq!(
        d["column"],
        prefix.rsplit('\n').next().unwrap().chars().count() + 1
    );
}

#[test]
fn an_unclosed_import_points_to_its_opener() {
    let dir = tempdir().unwrap();
    let main = dir.path().join("main.oil");
    let price = dir.path().join("price.oil");
    fs::write(dir.path().join("types.oil"), "record T(n:u64);").unwrap();
    fs::write(
        &main,
        "use price;\nfn main()->unit needs{stdout}{print(price(5))}",
    )
    .unwrap();
    for (body, opener) in [
        ("fn price(x:u64)->u64{x", '{'),
        ("// λ\nfn price(x:u64)->u64{let s=\"}\";x // }", '{'),
        (
            "use types;\nfn price(x:u64)->u64{let s=\"😀é\";(x // )",
            '(',
        ),
        ("fn price(x:u64[0..=9", '['),
    ] {
        fs::write(&price, body).unwrap();
        let at = body.rfind(opener).unwrap();
        for cmd in ["check", "test"] {
            reject(cmd, &main, &price, at, &format!("unclosed {opener}"));
        }
    }
}

#[test]
fn a_caller_cannot_finish_an_imported_declaration() {
    let dir = tempdir().unwrap();
    let main = dir.path().join("main.oil");
    let types = dir.path().join("types.oil");
    let binary = dir.path().join("app");
    for (body, tail, opener) in [
        ("record R(n:u64", ");", '('),
        ("record R(n:u64[0..=9", "]);", '['),
        ("enum Price { Value(u64)", "}", '{'),
    ] {
        fs::write(&types, body).unwrap();
        fs::write(&main, format!("use types;\n{tail} fn main()->unit{{}}")).unwrap();
        let at = body.find(opener).unwrap();
        let message = format!("unclosed {opener}");
        reject("check", &main, &types, at, &message);
        let out = Command::new(env!("CARGO_BIN_EXE_oil"))
            .arg("build")
            .arg(&main)
            .arg("-o")
            .arg(&binary)
            .output()
            .unwrap();
        assert_eq!(out.status.code(), Some(1));
        let expected = format!("types.oil:1:{}  E002  {message}", at + 1);
        assert!(String::from_utf8_lossy(&out.stderr).contains(&expected));
        assert!(!binary.exists());
    }
}

#[test]
fn mismatched_and_extra_closers_are_local_and_non_code_is_ignored() {
    let dir = tempdir().unwrap();
    let main = dir.path().join("main.oil");
    let dep = dir.path().join("dep.oil");
    fs::write(&main, "use dep; fn main()->unit{}").unwrap();
    for (body, msg) in [
        ("fn f()->u64{(7}", "mismatched delimiter"),
        ("fn f()->u64{7}}", "unexpected closing delimiter"),
    ] {
        fs::write(&dep, body).unwrap();
        reject("check", &main, &dep, body.len() - 1, msg);
    }
    fs::write(&dep, r#"fn f()->bytes{"\"})]"} // [[("#).unwrap();
    let result = report("check", &main);
    assert_eq!(result["ok"], true, "{result}");
}

#[test]
fn standalone_diagnostics_still_come_from_the_parser() {
    let dir = tempdir().unwrap();
    let file = dir.path().join("standalone.oil");
    for body in [
        "fn price(x:u64)->u64{x",
        "// use price;\nfn price(x:u64)->u64{x",
    ] {
        fs::write(&file, body).unwrap();
        reject(
            "check",
            &file,
            &file,
            body.len(),
            "expected ';', found 'end of input'",
        );
    }
}
