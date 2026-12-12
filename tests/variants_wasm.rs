use std::{fs, process::Command};
use tempfile::tempdir;

const OIL: &str = env!("CARGO_BIN_EXE_oil");

#[test]
fn wasm_keeps_imported_variants_behind_scalar_exports() {
    let dir = tempdir().unwrap();
    let entry = dir.path().join("main.oil");
    let wasm = dir.path().join("main.wasm");
    fs::write(
        dir.path().join("reading.oil"),
        "enum Reading { Flag(bool), Count(u64), Error(u64) }
         fn classify(n: u64) -> Reading {
             if n < 2 { Reading.Flag(n == 1) } else {
                 if n == 2 { Reading.Error(7) } else { Reading.Count(n) }
             }
         }",
    )
    .unwrap();
    fs::write(
        &entry,
        "use reading;
         fn value(r: Reading) -> u64 {
             match r {
                 Reading.Error(code) { code }
                 Reading.Count(n) { n }
                 Reading.Flag(b) { if b { 11 } else { 10 } }
             }
         }
         export fn read(n: u64) -> u64 { value(classify(n)) }
         export fn flagged(n: u64) -> bool {
             match classify(n) {
                 Reading.Count(numeric) { false }
                 Reading.Flag(b) { b }
                 Reading.Error(code) { false }
             }
         }",
    )
    .unwrap();
    assert!(
        Command::new(OIL)
            .arg("build")
            .arg(&entry)
            .args(["--target", "wasm", "-o"])
            .arg(&wasm)
            .status()
            .unwrap()
            .success()
    );
    let script = r#"
        const assert = require("node:assert/strict");
        const mod = new WebAssembly.Module(require("node:fs").readFileSync(process.argv[1]));
        assert.deepEqual(WebAssembly.Module.imports(mod), []);
        const { read, flagged } = new WebAssembly.Instance(mod).exports;
        const max = (1n << 64n) - 1n;
        for (const [n, expected] of [[0n, 10n], [1n, 11n], [2n, 7n], [max, max]]) {
            assert.equal(BigInt.asUintN(64, read(n)), expected);
            assert.equal(flagged(n), Number(n === 1n));
        }
    "#;
    assert!(
        Command::new("node")
            .args(["-e", script])
            .arg(wasm)
            .status()
            .unwrap()
            .success()
    );
}

#[test]
fn eval_rejects_enum_arguments_by_declared_name() {
    let dir = tempdir().unwrap();
    let entry = dir.path().join("main.oil");
    fs::write(
        &entry,
        "enum Reading { Flag(bool), Count(u64) }
         fn identity(r: Reading) -> Reading { r }",
    )
    .unwrap();
    let out = Command::new(OIL)
        .arg("eval")
        .arg(entry)
        .args(["identity", "Reading.Flag(true)"])
        .output()
        .unwrap();
    assert_eq!(out.status.code(), Some(1));
    let diagnostic = String::from_utf8(out.stderr).unwrap();
    assert!(diagnostic.contains("E020"), "{diagnostic}");
    assert!(
        diagnostic.lines().next().unwrap().contains("Reading"),
        "{diagnostic}"
    );
}
