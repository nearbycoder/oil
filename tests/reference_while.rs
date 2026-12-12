use oil_lang::{check::Cache, format, report};
use serde_json::{Value, json};
use std::{
    fs,
    process::{Command, Output, Stdio},
    time::{Duration, Instant},
};
use tempfile::tempdir;

const OIL: &str = env!("CARGO_BIN_EXE_oil");

#[test]
fn while_guards_refine_only_the_body_and_format_stably() {
    let src = "fn f(d:u64,i:u64,v:bytes)->unit{while(d!=0&&i<len(v)){// guard\nlet n=at(v,i)/d;}}";
    let formatted = format::module(src).unwrap();
    assert!(formatted.contains("while (d != 0 && i < len(v)) {"));
    assert!(formatted.contains("// guard"));
    assert_eq!(format::module(&formatted).unwrap(), formatted);
    let result = report(&formatted, &mut Cache::new(), false);
    assert_eq!(result["ok"], true, "{result}");

    for (source, code) in [
        ("fn while()->unit{}", "E002"),
        ("fn f()->unit{while false{} else{}}", "E002"),
        ("fn f()->unit{while false{} while false{}}", "E002"),
        ("fn f()->unit{while 1{}}", "E020"),
        ("fn f()->unit{while false{42}}", "E020"),
        ("fn f()->bool{while false{}}", "E020"),
        ("fn f(d:u64)->u64{while d!=0{};1/d}", "E041"),
        ("fn f()->u64{while false{let x=1;};x}", "E014"),
        ("fn f()->unit{while argc()>0{}}", "E030"),
        ("fn f()->unit{while false{print(1)}}", "E030"),
        (
            "fn f()->unit needs{stdin}{for x in lines(){while false{for y in lines(){}}}}",
            "E031",
        ),
        ("fn f()->bool{while f(){};false}", "E013"),
        ("fn f()->unit{while false{g()}} fn g()->unit{f()}", "E013"),
    ] {
        let result = report(source, &mut Cache::new(), false);
        assert_eq!(result["diagnostics"][0]["code"], code, "{source}: {result}");
    }
}

#[test]
fn while_tracks_dependencies_in_both_condition_and_body() {
    let src = "fn f()->unit{while more(){step()}} fn more()->bool{false} fn step()->unit{}";
    let mut cache = Cache::new();
    let result = report(src, &mut cache, false);
    assert_eq!(result["definitions"][0]["calls"], json!(["more", "step"]));
    for change in [
        src.replace("bool{false}", "bool needs{args}{false}"),
        src.replace("unit{}", "unit needs{stdout}{}"),
    ] {
        let result = report(&change, &mut cache, false);
        assert_eq!(result["diagnostics"][0]["code"], "E030", "{result}");
    }
}

// Keep regressions in either the interpreter or generated loop from hanging CI.
fn run_bounded(cmd: &mut Command) -> Output {
    let mut child = cmd.stdout(Stdio::piped()).spawn().unwrap();
    let deadline = Instant::now() + Duration::from_secs(10);
    while child.try_wait().unwrap().is_none() {
        if Instant::now() >= deadline {
            let _ = child.kill();
            let _ = child.wait();
            panic!("timed out running {cmd:?}");
        }
        std::thread::sleep(Duration::from_millis(10));
    }
    child.wait_with_output().unwrap()
}

#[test]
fn interpreter_exhausts_fuel_then_runs_the_next_test() {
    let dir = tempdir().unwrap();
    let src = dir.path().join("suite.oil");
    fs::write(
        &src,
        "fn test_spin()->bool{while true{};true}
         fn test_skip()->bool{while false{while true{}};true}",
    )
    .unwrap();
    let output = run_bounded(Command::new(OIL).arg("test").arg(src).arg("--json"));
    assert_eq!(output.status.code(), Some(1));
    let result: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(result["tests"][0]["diagnostic"]["code"], "E070");
    assert_eq!(result["tests"][1]["ok"], true);
}

#[test]
fn native_rechecks_effectful_conditions_before_each_iteration() {
    let dir = tempdir().unwrap();
    let src = dir.path().join("main.oil");
    let host = dir.path().join("host.h");
    let exe = dir.path().join("main");
    fs::write(
        &host,
        "static o_bool o_step(o_num limit) {
            static o_num n;
            if (n >= limit) return 0;
            ++n;
            return 1;
        }",
    )
    .unwrap();
    fs::write(
        &src,
        r#"extern fn step(limit:u64)->bool needs{native};
        fn more(limit:u64)->bool needs{native,stdout}{write("?");step(limit)}
        fn main()->unit needs{native,stdout}{
            for i in range(3) {
                while more(i * 2) {write(i)}
            }
        }"#,
    )
    .unwrap();
    assert!(
        Command::new(OIL)
            .arg("build")
            .arg(src)
            .arg("--host")
            .arg(host)
            .arg("-o")
            .arg(&exe)
            .status()
            .unwrap()
            .success()
    );
    let output = run_bounded(&mut Command::new(exe));
    assert!(output.status.success());
    assert_eq!(output.stdout, b"??1?1??2?2?");
}
