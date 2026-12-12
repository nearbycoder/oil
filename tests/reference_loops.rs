use oil_lang::{check::Cache, eval, format, report, syntax};
use serde_json::json;
use std::{
    fs,
    process::{Command, Stdio},
    time::{Duration, Instant},
};
use tempfile::tempdir;

const OIL: &str = env!("CARGO_BIN_EXE_oil");

// A regression that restarts the wrong loop must not hang a native or Wasm test.
fn run(cmd: &mut Command) -> Vec<u8> {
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
    let out = child.wait_with_output().unwrap();
    assert!(out.status.success(), "{cmd:?}: {}", out.status);
    out.stdout
}

#[test]
fn statements_are_contextual_and_format_stably() {
    let src = r#"enum E{N(u64)}
        fn break(continue:u64)->u64{continue}
        fn continue(break:u64)->u64{break}
        fn demo()->u64{
            for break in range(2){let x=if true{break}else{0};};
            for i in range(2){if i==0{// skip
            continue;};break};
            let n=fold i in range(2) with continue=4{continue};
            let x=match E.N(n){E.N(break){break}};
            let y=match ok(x){ok(continue){continue}err(break){break}};
            let break=y;
            let z=if true{break}else{0};
            continue(break(z))
        }
        fn tried()->result{let continue=try ok(7);ok(if true{continue}else{0})}
        fn check_read()->result needs{fs}{with break=read("file",1){ok(len(if true{break}else{""}))}}
        fn check_number()->unit needs{stdin}{for line,continue in lines(){let n=if true{continue}else{1};}}
    "#;
    let formatted = format::module(src).unwrap();
    assert!(
        formatted.contains("// skip\n            continue;\n        };"),
        "{formatted}"
    );
    assert!(formatted.contains("\n        break\n    }"), "{formatted}");
    assert!(formatted.contains("continue(break(z))"));
    assert_eq!(format::module(&formatted).unwrap(), formatted);
    let mut cache = Cache::new();
    let first = report(src, &mut cache, false);
    assert_eq!(first["ok"], true, "{first}");
    assert_eq!(
        first["definitions"][2]["calls"],
        json!(["break", "continue", "ok"])
    );
    assert_eq!(report(&formatted, &mut cache, true)["reused"], 6);
    let module = syntax::parse(&formatted).unwrap();
    assert_eq!(eval::run(&module, "demo", &[]).unwrap(), b"4");
    assert_eq!(eval::run(&module, "tried", &[]).unwrap(), b"ok(7)");
}

#[test]
fn forbidden_jumps_report_the_statement_even_in_unreachable_code() {
    let outside = "loop control outside loop";
    let fold = "loop control cannot cross fold";
    let pending = "loop control with pending operands";
    for jump in ["break", "continue"] {
        for (body, message) in [
            ("@", outside),
            ("while true { break }; @;", outside),
            ("while if true { @; false } else { true } {}", outside),
            ("for i in range(if true { @; 0 } else { 1 }) {}", outside),
            (
                "while false { let x = fold i in range(1) with a=0 { @; a }; }",
                fold,
            ),
            (
                "while true { let x = fold i in range(if true { @; 0 } else { 1 }) with a=0 { a }; }",
                fold,
            ),
            (
                "while true { let x = fold i in range(1) with a=if true { @; 0 } else { 1 } { a }; }",
                fold,
            ),
            (
                "while true { let x = 1 + if false { @; 0 } else { 2 }; }",
                pending,
            ),
            (
                "while true { let x = wrap_add(1, if true { @; 0 } else { 2 }); }",
                pending,
            ),
            (
                "while true { let x = f(1, if true { @; 0 } else { 2 }); }",
                pending,
            ),
            (
                r#"while true { let x = at("a", if true { @; 0 } else { 0 }); }"#,
                pending,
            ),
            (
                "while true { let x = P(y:1, x:if true { @; 0 } else { 2 }); }",
                pending,
            ),
            (
                "while true { let x = P(y:1, ..if true { @; p } else { p }); }",
                pending,
            ),
        ] {
            let prefix = "record P(x:u64,y:u64);fn f(x:u64,y:u64)->u64{x} fn g(p:P)->unit{";
            let source = format!("{prefix}{}}}", body.replace('@', jump));
            let result = report(&source, &mut Cache::new(), true);
            let err = &result["diagnostics"][0];
            assert_eq!(err["code"], "E025", "{source}: {result}");
            assert_eq!(err["message"], message, "{source}: {result}");
            assert_eq!(
                err["byte"],
                prefix.len() + body.find('@').unwrap(),
                "{source}"
            );
        }
        let src = format!("fn g()->unit{{while true{{{jump} 1;}}}}");
        let result = report(&src, &mut Cache::new(), true);
        let err = &result["diagnostics"][0];
        assert_eq!(err["code"], "E014", "{src}: {result}");
        assert_eq!(err["byte"], src.find(jump).unwrap());
    }
    for (source, code) in [
        ("fn g()->unit{while true{let x=break;}}", "E014"),
        ("fn g()->unit{while true{(continue)}}", "E014"),
        ("fn g()->unit{while true{if true{break}else{1}}}", "E020"),
        ("fn g()->unit{while false{continue;print(1)}}", "E030"),
        ("fn g()->unit{for i in range(0){break;let x=1/0;}}", "E041"),
        ("fn g()->unit{while true{break;g()}}", "E013"),
    ] {
        let result = report(source, &mut Cache::new(), true);
        assert_eq!(result["diagnostics"][0]["code"], code, "{source}: {result}");
    }
}

#[test]
fn eval_native_and_wasm_agree_on_nested_targets_and_skipped_work() {
    // spin() makes a missed transfer observable even in a pure function.
    let source = r#"
        record Point(x:u64,y:u64);
        enum Step { Skip(bool), Stop(u64) }
        fn spin()->unit{while true{continue; break}}
        export fn demo(n:u64)->u64{
            let p = Point(n, 1);
            for i in range(18446744073709551615) {break};
            for i in range(5) {
                let q = Point(..if i==0 {continue; p} else {p});
                while if i==1 {continue; false} else {true} {
                    match Step.Stop(q.x) {
                        Step.Stop(x) {break}
                        Step.Skip(b) {continue}
                    };
                    spin()
                };
                for j in range(if i==2 {continue; 1} else {1}) {break};
                if i==3 && if true {break; false} else {true} {spin()};
                spin()
            };
            for b in bytes("abc") {
                match ok(b) {
                    ok(x) {if x==97 {continue}; break}
                    err(e) {spin()}
                };
                spin()
            };
            wrap_add(n, fold k in range(2) with a=0 {
                for j in range(3) {
                    let x = wrap_add(if j==0 {continue; 0} else {j}, 1);
                    if x==2 {break};
                    spin()
                };
                wrap_add(a,1)
            })
        }
        fn main()->unit needs{stdout}{print(demo(40))}
    "#;
    let dir = tempdir().unwrap();
    let src = dir.path().join("main.oil");
    let exe = dir.path().join("main");
    let wasm = dir.path().join("demo.wasm");
    fs::write(&src, source).unwrap();
    let expected = run(Command::new(OIL).arg("eval").arg(&src).args(["demo", "40"]));
    assert_eq!(expected, b"42\n");
    run(Command::new(OIL).arg("build").arg(&src).arg("-o").arg(&exe));
    assert_eq!(run(&mut Command::new(exe)), expected);
    run(Command::new(OIL)
        .arg("build")
        .arg(&src)
        .args(["--target", "wasm", "-o"])
        .arg(&wasm));
    let script = r#"
        const mod = new WebAssembly.Module(require("fs").readFileSync(process.argv[1]));
        const {demo} = new WebAssembly.Instance(mod).exports;
        console.log(String(demo(40n)));
    "#;
    assert_eq!(
        run(Command::new("node").args(["-e", script]).arg(wasm)),
        expected
    );
    let module = syntax::parse(source).unwrap();
    assert_eq!(eval::run(&module, "spin", &[]).unwrap_err().code, "E070");
}

#[test]
fn native_retests_the_entire_condition_and_advances_each_source_once() {
    let dir = tempdir().unwrap();
    let src = dir.path().join("main.oil");
    let host = dir.path().join("host.h");
    let exe = dir.path().join("main");
    fs::write(
        &host,
        "static o_num o_step(void) { static o_num n; return n++; }",
    )
    .unwrap();
    fs::write(
        &src,
        r#"
        extern fn step()->u64 needs{native};
        fn poll()->bool needs{stdout}{write("?"); true}
        fn limit()->u64 needs{stdout}{write("/"); 18446744073709551615}
        fn main()->unit needs{native,stdout}{
            while poll() && step()<10 {
                let n=step();
                if n==1 {continue};
                if n==5 {break};
                write(n)
            };
            for i in range(limit()) {
                if i==0 {continue};
                if i==1 {continue};
                if i==4 {break};
                write(i)
            };
            for b in bytes("abcd"){
                if b==98 {continue};
                if b==100 {break};
                write(b)
            };
            for i in range(4) {
                while if i==1 {break;false} else {true} {break};
                write(i)
            }
        }
    "#,
    )
    .unwrap();
    run(Command::new(OIL)
        .arg("build")
        .arg(src)
        .arg("--host")
        .arg(host)
        .arg("-o")
        .arg(&exe));
    assert_eq!(run(&mut Command::new(exe)), b"??3?/2397990");
}

#[test]
fn native_exits_release_directories_and_preserve_buffered_input() {
    let dir = tempdir().unwrap();
    let src = dir.path().join("main.oil");
    let exe = dir.path().join("main");
    let input = dir.path().join("input");
    fs::write(&input, "no\ngo\nno\ngo\n\"skip\"\n\"json\"\nhead\ntail").unwrap();
    fs::write(
        &src,
        r#"
        fn first()->u64 needs{stdin,stdout}{
            for row in lines() {print(row); break};
            0
        }
        fn main()->unit needs{stdin,stdout,fs}{
            for i in range(100) {
                for entry in walk() { if equal(path(entry), "."){continue}; break };
                let r = with data=read("input",100) {
                    if i<99 {continue};
                    print(len(data));
                    break; ok(1)
                };
                print("unexpected")
            };
            for line, n in lines() {
                if contains(line, "go") {
                    if n==2 {continue};
                    print(n);
                    break
                }
            };
            for item in json_lines() {
                let s = string_or(item,"");
                if equal(s,"skip"){continue};
                print(s);
                break
            };
            let last = fold line,n in lines() with acc=first() {print(line); n};
            print(last)
        }
    "#,
    )
    .unwrap();
    run(Command::new(OIL).arg("build").arg(&src).arg("-o").arg(&exe));
    let output = run(Command::new("sh")
        .args(["-c", r#"ulimit -n 32 && exec "$1""#, "sh"])
        .arg(exe)
        .current_dir(dir.path())
        .stdin(fs::File::open(&input).unwrap()));
    let len = fs::metadata(input).unwrap().len();
    assert_eq!(
        output,
        format!("{len}\n4\njson\nhead\ntail\n1\n").as_bytes()
    );
}
