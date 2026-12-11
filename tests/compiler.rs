use serde_json::{Value, json};
use std::{
    fs,
    io::Write,
    path::Path,
    process::{Command, Output, Stdio},
};
use tempfile::tempdir;

fn oil(args: &[&str], input: &str) -> Output {
    let mut child = Command::new(env!("CARGO_BIN_EXE_oil"))
        .args(args)
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(input.as_bytes())
        .unwrap();
    child.wait_with_output().unwrap()
}
fn success(out: Output) -> String {
    assert!(
        out.status.success(),
        "{}",
        String::from_utf8_lossy(&out.stderr)
    );
    String::from_utf8(out.stdout).unwrap()
}
fn reject(source: &str, code: &str) {
    let out = oil(&["check", "-", "--json"], source);
    assert_eq!(out.status.code(), Some(1), "{source}");
    let r: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(r["diagnostics"][0]["code"], code, "{source}: {r}");
}

#[test]
fn statically_rejected_programs() {
    for (source, code) in [
        ("fn f(x:u64)->u64{x+1}", "E040"),
        ("fn f(x:u64)->u64{x-1}", "E040"),
        ("fn f(x:u64)->u64{x*2}", "E040"),
        ("fn f()->u64{18446744073709551615+1}", "E040"),
        ("fn f(x:u64)->u64{1/x}", "E041"),
        ("fn f(x:u64)->u64{1%x}", "E041"),
        ("fn f(x:u64)->u64{if x==0{100/x}else{0}}", "E041"),
        ("fn f(x:u64)->u64{let a=if x!=0{1/x}else{0};a/x}", "E041"),
        ("fn f(b:bytes,i:u64)->u64{at(b,i)}", "E042"),
        (
            "fn f(b:bytes,i:u64)->u64{if i<=len(b){at(b,i)}else{0}}",
            "E042",
        ),
        (
            "fn f(a:bytes,b:bytes,i:u64)->u64{if i<len(a){at(b,i)}else{0}}",
            "E042",
        ),
        ("fn f()->u64{at(\"abc\",3)}", "E042"),
        ("fn f()->u64{fold i in range(2) with n=0{n+1}}", "E040"),
        ("fn f()->bool{1}", "E020"),
        ("fn f()->u64[0..=2]{3}", "E020"),
        ("fn f(n:u64[1..=5])->u64{8/n}fn g()->u64{f(0)}", "E020"),
        ("fn f()->u64{if true{1}else{false}}", "E020"),
        ("fn f()->u64{1; 3}", "E020"),
        (
            "fn f()->bytes needs {stdin}{fold x in lines() with a=\"\"{x}}",
            "E021",
        ),
        ("fn f()->u64{len()}", "E022"),
        ("fn f()->unit{print(42)}", "E030"),
        (
            "fn f()->unit needs {stdout}{print(1)}fn g()->unit{f()}",
            "E030",
        ),
        ("fn f(e:entry)->u64{blocks512(e)}", "E030"),
        (
            "fn f()->unit needs {stdin}{for x in lines(){for y in lines(){}}}",
            "E031",
        ),
        ("fn f()->unit{g()}fn g()->unit{f()}", "E013"),
        ("fn f(x:u64)->u64{let x=0;x}", "E010"),
        ("fn main()->u64{0}", "E011"),
        ("export fn f(x:u64[1..=5])->u64{1/x}", "E012"),
        ("export fn f()->u64 needs {stdout}{print(5);4}", "E012"),
        ("fn f()->u64{secret}", "E014"),
        ("fn f()->u64{18446744073709551616}", "E002"),
        ("fn f()->bytes{\"unterminated}", "E001"),
    ] {
        reject(source, code)
    }
}

#[test]
fn proofs_and_spans() {
    let good = r#"
        fn divide(a:u64,b:u64)->bool{ b != 0 && a/b >= 42 }
        fn guard(i:u64,view:bytes)->u64[0..=255]{if i>=len(view){0}else{at(view,i)}}
        fn bump(n:u64)->u64{if n < 18446744073709551615 {n+1}else{n}}
        fn dec(n:u64)->u64{if n>0{n-1}else{0}}
        fn test()->u64{at("é",1)}
    "#;
    success(oil(&["check", "-"], good));
    let bad = "// λ\nfn f(x:u64)->u64{\n    1 / x\n}";
    let out = oil(&["check", "-", "--json"], bad);
    let report: Value = serde_json::from_slice(&out.stdout).unwrap();
    let err = &report["diagnostics"][0];
    assert_eq!(err["line"], 3);
    assert_eq!(err["column"], 7);
    assert_eq!(err["byte"], bad.rfind('/').unwrap());
    assert!(err["help"].as_str().unwrap().contains("Guard"));
}

#[test]
fn session_rechecks_only_affected_definitions_and_recovers() {
    let src = "fn a()->u64{1} fn b()->u64{a()} fn c()->u64{b()} fn d()->bool{true}";
    let mut input = String::from("malformed\n");
    for (id, s) in [
        src.into(),
        format!("// no change\n{src}"),
        src.replace("{1}", "{2}"),
        src.replace("a()->u64{1}", "a()->bool{false}"),
        src.replace("{1}", "{2}"),
    ]
    .iter()
    .enumerate()
    {
        input.push_str(&format!("{}\n", json!({"id":id,"source":s})));
    }
    let out = success(oil(&["serve"], &input));
    let rs: Vec<Value> = out
        .lines()
        .map(|s| serde_json::from_str(s).unwrap())
        .collect();
    assert_eq!(rs[0]["ok"], false);
    assert_eq!(rs[1]["reused"], 0);
    assert_eq!(rs[2]["reused"], 4);
    assert_eq!(rs[3]["reused"], 1);
    assert_ne!(
        rs[2]["definitions"][2]["hash"],
        rs[3]["definitions"][2]["hash"]
    );
    assert_eq!(rs[4]["ok"], false);
    assert_eq!(rs[5]["reused"], 4);
    assert_eq!(rs[5]["id"], 4);
}

#[test]
fn format_is_stable_and_keeps_comments() {
    for src in [
        "fn f ( x : u64 )->u64{let y=x%3; // keep this\ny+2}",
        "fn main()->unit needs // effect\n {stdout}{print(\"a//b\")}",
    ] {
        let formatted = success(oil(&["fmt", "-"], src));
        assert!(formatted.contains("//"));
        assert_eq!(formatted, success(oil(&["fmt", "-"], &formatted)));
        success(oil(&["check", "-"], &formatted));
    }
    for dir in ["examples", "bench/programs"] {
        for file in fs::read_dir(dir).unwrap() {
            let path = file.unwrap().path();
            if path.extension().and_then(|e| e.to_str()) == Some("oil") {
                let src = fs::read_to_string(path).unwrap();
                assert_eq!(success(oil(&["fmt", "-"], &src)), src);
                success(oil(&["check", "-"], &src));
            }
        }
    }
}

fn build(src: &str, path: &Path, wasm: bool) {
    success(oil(
        &[
            "build",
            "-",
            "-o",
            path.to_str().unwrap(),
            "--target",
            if wasm { "wasm" } else { "native" },
        ],
        src,
    ));
}
#[test]
fn eval_native_wasm_agree_at_boundaries() {
    let dir = tempdir().unwrap();
    let module = dir.path().join("test.wasm");
    let source = r#"
        export fn test(x:u64)->u64{
            let q=if x==0{42}else{18446744073709551615/x};
            let r=fold i in range(7) with n=q{wrap_mul(n ^ i, 397)};
            wrap_add(r, at("oil", 2))
        }
        fn main()->unit needs {stdout}{
            print(test(0));print(test(1));print(test(9223372036854775808));print(test(18446744073709551615))
        }
    "#;
    let mut expected = String::new();
    for n in [0, 1, 1u64 << 63, u64::MAX] {
        let q = u64::MAX.checked_div(n).unwrap_or(42);
        let r = (0..7).fold(q, |acc, i| (acc ^ i).wrapping_mul(397));
        let value = format!("{}\n", r.wrapping_add(108));
        assert_eq!(
            success(oil(&["eval", "-", "test", &n.to_string()], source)),
            value
        );
        expected.push_str(&value);
    }
    assert_eq!(success(oil(&["run", "-"], source)), expected);
    build(source, &module, true);
    let script = r#"const m=new WebAssembly.Module(require("fs").readFileSync(process.argv[1]));
        if(WebAssembly.Module.imports(m).length) throw Error("unexpected host imports");
        const {test}=new WebAssembly.Instance(m).exports;
        for(const n of [0n,1n,1n<<63n,(1n<<64n)-1n])console.log(BigInt.asUintN(64,test(n)).toString())"#;
    let js = Command::new("node")
        .args(["-e", script])
        .arg(module)
        .output()
        .unwrap();
    assert_eq!(success(js), expected);
}

#[test]
fn checked_entry_and_sequenced_effects() {
    let src = "fn f(n:u64[1..=9])->u64{9/n}";
    assert!(!oil(&["eval", "-", "f", "0"], src).status.success());
    let src = r#"
        fn log(n:u64)->u64 needs {stdout}{write(n);n}
        fn main()->unit needs {stdout}{
            print(wrap_add(log(1),log(2)));
            print(false && log(4)==4);
            print(if true {false}else{true});
            print(decimal_or("18446744073709551616",7));
            print(field("a::b::c","::",1))
        }"#;
    assert_eq!(
        success(oil(&["run", "-"], src)),
        "123\nfalse\nfalse\n7\nb\n"
    );
}

fn filter_input(path: &Path, bytes: &[u8]) -> Output {
    pipe_args(path, &[], bytes)
}
fn pipe_args(path: &Path, args: &[&str], bytes: &[u8]) -> Output {
    let mut input = tempfile::tempfile().unwrap();
    input.write_all(bytes).unwrap();
    std::io::Seek::rewind(&mut input).unwrap();
    Command::new(path).args(args).stdin(input).output().unwrap()
}

#[test]
fn fused_filter_matches_reference_on_chunks_and_binary_data() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("filter");
    let mut input = vec![b'q'; 65535];
    input.extend_from_slice(b"fn \nafn fn \n\0\nf\nn \n");
    input.extend(vec![b'z'; 160000]);
    input.extend_from_slice(b"fn \n");
    for i in 0..9000 {
        input.extend(vec![b'a'; i % 99]);
        if i % 5 == 0 {
            input.extend_from_slice(b"fn ")
        }
        input.extend_from_slice(b"fnx\n");
    }
    input.extend_from_slice(b"last fn ");
    let good: Vec<_> = input
        .split(|b| *b == b'\n')
        .filter(|s| s.windows(3).any(|w| w == b"fn "))
        .collect();
    build(include_str!("../bench/programs/ogrep.oil"), &path, false);
    assert_eq!(
        success(pipe_args(&path, &["-F", "-c", "fn "], &input)),
        format!("{}\n", good.len())
    );
    let empty = pipe_args(&path, &["-c", "fn "], b"");
    assert_eq!(empty.status.code(), Some(1));
    assert!(empty.stdout.is_empty());
    assert_eq!(
        success(pipe_args(&path, &["-n", "a"], b"b\na\nxa")),
        "2:a\n3:xa\n"
    );
    assert_eq!(success(pipe_args(&path, &["-v", "a"], b"b\na\nxa")), "b\n");
    assert_eq!(filter_input(&path, b"").status.code(), Some(2));
    build(
        r#"fn main()->unit needs{stdin,stdout}{for x in lines(){if contains(x,"fn "){print(x)}}}"#,
        &path,
        false,
    );
    let mut expected = good.join(&b'\n');
    expected.push(b'\n');
    assert_eq!(filter_input(&path, &input).stdout, expected);
}

#[test]
fn failed_build_does_not_damage_existing_files() {
    let dir = tempdir().unwrap();
    let file = dir.path().join("test.oil");
    let path = file.to_str().unwrap();
    let source = "fn main()->unit{}";
    fs::write(path, source).unwrap();
    assert!(!oil(&["build", path, "-o", path], "").status.success());
    assert!(
        !oil(&["build", "-", "-o", path], "fn main()->unit{missing()}")
            .status
            .success()
    );
    assert_eq!(fs::read_to_string(path).unwrap(), source)
}

#[test]
fn walk_stays_physical_and_counts_hard_links_per_name() {
    use std::os::unix::{fs::MetadataExt, fs::symlink};
    let tmp = tempdir().unwrap();
    let path = tmp.path();
    let tree = path.join("root");
    fs::create_dir_all(tree.join("src")).unwrap();
    fs::write(tree.join("src/λ.rs"), "fn foo() {}").unwrap();
    fs::hard_link(tree.join("src/λ.rs"), tree.join(".copy.rs")).unwrap();
    symlink(".", tree.join("cycle.rs")).unwrap();
    let files = [".", "src", "src/λ.rs", ".copy.rs", "cycle.rs"];
    let blocks: u64 = files
        .iter()
        .map(|s| fs::symlink_metadata(tree.join(s)).unwrap().blocks())
        .sum();
    let exe = path.join("test");
    build(include_str!("../bench/programs/odu.oil"), &exe, false);
    assert_eq!(
        success(Command::new(&exe).current_dir(&tree).output().unwrap()),
        format!("{}\t.\n", blocks.div_ceil(2))
    );
    build(include_str!("../bench/programs/ofd.oil"), &exe, false);
    let out = success(Command::new(&exe).current_dir(&tree).output().unwrap());
    let mut names = out.lines().collect::<Vec<_>>();
    names.sort();
    assert_eq!(names, ["./.copy.rs", "./src/λ.rs"]);
}

#[test]
fn json_records_validate_and_reuse_buffers() {
    let tmp = tempdir().unwrap();
    let exe = tmp.path().join("names");
    build(include_str!("../bench/programs/ojq.oil"), &exe, false);
    let long = "x".repeat(130000);
    let data = format!(
        "{{}}\n{{\"user\":{{\"name\":\"{long}\"}}}}\n{{\"user\":{{\"name\":\"a\\u0020b\"}}}}"
    );
    assert_eq!(
        success(filter_input(&exe, data.as_bytes())),
        format!("null\n{long}\na b\n")
    );
    let invalid = filter_input(&exe, b"{bad}\n");
    assert_eq!(invalid.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&invalid.stderr).contains("invalid JSON"));
}

#[test]
fn wasm_hosts_use_the_compiled_examples() {
    let tmp = tempdir().unwrap();
    let flight = tmp.path().join("flight.wasm");
    let server = tmp.path().join("server.wasm");
    build(include_str!("../examples/flight.oil"), &flight, true);
    build(include_str!("../examples/server.oil"), &server, true);
    success(
        Command::new("node")
            .arg("tests/hosts.mjs")
            .arg(flight)
            .arg(server)
            .output()
            .unwrap(),
    );
}

#[test]
fn result_requires_both_arms() {
    reject("fn f()->u64{match ok(1){ok(n){n}}}", "E002");
    reject("fn f()->u64{match err(2){ok(x){x}err(n){false}}}", "E020");
    reject("fn f()->u64{match 1{ok(x){x}err(n){n}}}", "E020");
    let src = include_str!("../examples/quota.oil");
    assert_eq!(success(oil(&["run", "-"], src)), "90\n0\n");
    assert_eq!(
        success(oil(&["eval", "-", "charge", "10", "20"], src)),
        "err(1)\n"
    );
    let d = tempdir().unwrap();
    build(src, &d.path().join("quota.wasm"), true);
}

#[test]
fn arithmetic_errors_are_values() {
    for (op, a, b, expected) in [
        ("add", u64::MAX, 1, 1),
        ("sub", 0, 1, 1),
        ("mul", u64::MAX, 2, 1),
        ("div", 10, 0, 2),
        ("div", 100, 4, 25),
        ("mul", 0, u64::MAX, 0),
        ("add", u64::MAX, 0, u64::MAX),
    ] {
        let src = format!(
            "export fn answer()->u64{{match checked_{op}({a},{b}){{ok(x){{x}} err(c){{c}}}}}} fn main()->unit needs{{stdout}}{{print(answer())}}"
        );
        for args in [&["eval", "-", "answer"][..], &["run", "-"][..]] {
            assert_eq!(success(oil(args, &src)), format!("{expected}\n"));
        }
    }
}

#[test]
fn typed_decimal_errors() {
    let d = tempdir().unwrap();
    let path = d.path().join("parse");
    build(include_str!("../examples/parse.oil"), &path, false);
    assert_eq!(
        success(filter_input(
            &path,
            b"002\n+3\n18446744073709551615\n18446744073709551616\n\n"
        )),
        "2\ninvalid\n18446744073709551615\noverflow\ninvalid\n"
    );
    assert_eq!(
        success(oil(
            &["eval", "-", "n", "-9"],
            "fn n(s:bytes)->result{parse_u64(s)}"
        )),
        "err(3)\n"
    );
}

#[test]
fn fallible_bindings_stop_at_first_failure() {
    let src = include_str!("../examples/invoice.oil");
    assert_eq!(
        success(oil(&["eval", "-", "price", "x,18446744073709551616"], src)),
        "err(3)\n"
    );
    reject("fn f()->u64{let n=try ok(3);n}", "E020");
    reject("fn f()->result{let n=try 3;ok(n)}", "E020");
    let tmp = tempdir().unwrap();
    let file = tmp.path().join("invoice");
    build(src, &file, false);
    assert_eq!(
        success(filter_input(&file, b"5,6\nbad,0\n18446744073709551615,2\n")),
        "30\nbad row\noverflow\n"
    );
}

#[test]
fn borrowed_views_clamp_even_huge_indexes() {
    let src = r#"fn demo()->u64{
        let data=take("oil",18446744073709551615);
        match checked_at(skip(data,18446744073709551615),0){ok(b){b}err(code){code}}
    } fn main()->unit needs{stdout}{print(demo())}"#;
    assert_eq!(success(oil(&["run", "-"], src)), "4\n");
    assert_eq!(success(oil(&["eval", "-", "demo"], src)), "4\n");
    let router = include_str!("../examples/router.oil");
    assert_eq!(
        success(oil(&["eval", "-", "route", "GET /health HTTP/1.1"], router)),
        "200\n"
    );
}
#[test]
fn local_annotations_constrain_without_widening() {
    let src = "fn demo()->u64{let n:u64=2;let q:u64[1..=10]=10/n;q+1}";
    assert_eq!(success(oil(&["eval", "-", "demo"], src)), "6\n");
    reject("fn f()->u64{let n:bool=1;n}", "E020");
    reject("fn f(n:u64)->u64{let x:u64[0..=2]=n;x}", "E020");
}

#[test]
fn guards_allow_only_dominated_differences() {
    success(oil(
        &["check", "-"],
        "fn f(x:u64,y:u64)->u64{if x<y{y-x}else{x-y}} fn g(x:u64)->bool{0<x && 5/x>0}",
    ));
    success(oil(
        &["check", "-"],
        "fn f(i:u64,v:bytes)->u64{if len(v)>i{at(v,i)}else{0}}",
    ));
    reject("fn f(x:u64,y:u64)->u64{if x<y{x-y}else{0}}", "E040");
    reject(
        "fn f(x:u64,y:u64)->u64{let a=if x>=y{x-y}else{0};x-y}",
        "E040",
    );
}
#[test]
fn records_preserve_field_refinements() {
    let src = include_str!("../examples/vector.oil");
    assert_eq!(
        success(oil(&["eval", "-", "offset", "1023", "4"], src)),
        "6148\n"
    );
    assert_eq!(success(oil(&["run", "-"], src)), "6148\n");
    let d = tempdir().unwrap();
    build(src, &d.path().join("point.wasm"), true);
    reject("record P(x:u64[0..=3]); fn f()->P{P(7)}", "E020");
    reject("record P(x:u64);fn f()->u64{P(7).y}", "E023");
    reject("record P(x:u64);record Q(x:u64);fn f()->P{Q(0)}", "E020");
}

#[test]
fn fold_carries_multiple_fields_without_aliases() {
    let src = include_str!("../examples/telemetry.oil");
    let stats: Value =
        serde_json::from_str(&success(oil(&["eval", "-", "analyze", "abc"], src))).unwrap();
    assert_eq!(stats, json!({"samples":3,"peak":99,"total":294}));
    let d = tempdir().unwrap();
    let exe = d.path().join("stats");
    build(src, &exe, false);
    assert_eq!(success(filter_input(&exe, b"one\nfour\n")), "2\n4\n7\n");
    reject(
        "record P(x:u64); fn f()->P{fold x in range(1) with n=P(0){x}}",
        "E020",
    );
}

#[test]
fn modules_report_the_original_file_and_protect_sources() {
    let root = tempdir().unwrap();
    let entry = root.path().join("main.oil");
    let dep = root.path().join("limit.oil");
    let file = entry.to_str().unwrap();
    fs::write(
        &entry,
        "use limit; fn main()->unit needs{stdout}{print(cap(8))}",
    )
    .unwrap();
    fs::write(&dep, "// library\nfn cap(n:u64)->u64{n+1}").unwrap();
    let result = oil(&["check", file, "--json"], "");
    let r: Value = serde_json::from_slice(&result.stdout).unwrap();
    assert_eq!(r["diagnostics"][0]["file"], dep.to_str().unwrap());
    assert_eq!(r["diagnostics"][0]["line"], 2);
    fs::write(&dep, "fn cap(n:u64)->u64{n%3}").unwrap();
    assert_eq!(success(oil(&["run", file], "")), "2\n");
    assert!(
        !oil(&["build", file, "-o", dep.to_str().unwrap()], "")
            .status
            .success()
    );
    assert!(success(oil(&["fmt", file], "")).starts_with("use limit;"));
    fs::write(&dep, "use main;").unwrap();
    assert!(!oil(&["check", file], "").status.success());
    assert_eq!(
        success(oil(&["run", "examples/modules/main.oil"], "")),
        "100\n"
    );
}
#[test]
fn arguments_are_declared_borrowed_and_bounded() {
    reject("fn f()->bytes{arg(0)}", "E030");
    reject("fn f()->u64{argc()}", "E030");
    let data = success(oil(
        &["run", "-", "--", "hello world", "", "--", "油"],
        include_str!("../examples/arguments.oil"),
    ));
    assert_eq!(data, "hello world\n\n--\n油\n");
    let src = "fn main()->unit needs{args,stdout}{print(argc());print(arg(18446744073709551615));print(arg(argc()))}";
    assert_eq!(success(oil(&["run", "-"], src)), "0\n\n\n");
    assert_eq!(success(oil(&["run", "-", "--", "x"], src)), "1\n\n\n");
    let spec: Value = serde_json::from_slice(&oil(&["describe"], "").stdout).unwrap();
    for name in ["arg", "argc"] {
        assert!(
            spec["builtins"]
                .as_array()
                .unwrap()
                .iter()
                .any(|b| b["name"] == name && b["needs"] == json!(["args"]))
        );
    }
}
#[test]
fn status_codes_fit_the_os_abi() {
    reject("fn main()->u64[0..=256]{0}", "E011");
    reject("fn main()->u64[0..=2]{3}", "E020");
    let result = oil(
        &["run", "-"],
        "fn main()->u64[1..=255] needs{stdout}{print(7);255}",
    );
    assert_eq!(result.status.code(), Some(255));
    assert_eq!(result.stdout, b"7\n");
    let tmp = tempdir().unwrap();
    let exe = tmp.path().join("status");
    build(include_str!("../examples/status.oil"), &exe, false);
    for (args, expected) in [(vec!["3"], 0), (vec![""], 1), (vec![], 2)] {
        assert_eq!(
            Command::new(&exe).args(args).status().unwrap().code(),
            Some(expected)
        );
    }
}
#[test]
fn a_dynamic_filter_never_crosses_a_line_or_hoists_its_own_input() {
    let tmp = tempdir().unwrap();
    let exe = tmp.path().join("filter");
    build(
        r#"fn main()->unit needs{args,stdin,stdout}{
        let pat=arg(0);
        for line in lines(){if contains(line,pat){print(line)}}
    }"#,
        &exe,
        false,
    );
    let data = b"a\nb\nab\nabb\n";
    assert!(pipe_args(&exe, &["a\nb"], data).stdout.is_empty());
    assert_eq!(pipe_args(&exe, &["ab"], data).stdout, b"ab\nabb\n");
    assert_eq!(pipe_args(&exe, &[""], data).stdout, data);
    build(
        r#"fn main()->unit needs{stdin,stdout}{
        for line in lines(){if contains(line,line){print(line)}}
    }"#,
        &exe,
        false,
    );
    assert_eq!(filter_input(&exe, data).stdout, data);
}
#[test]
fn scoped_files_distinguish_io_and_size_failures_and_cannot_escape() {
    reject(r#"fn f()->result{with x=read("a",2){ok(len(x))}}"#, "E030");
    reject(
        r#"fn f()->bytes needs{fs}{with x=read("a",2){skip(x,1)}}"#,
        "E020",
    );
    reject(
        r#"fn f()->bytes needs{fs}{with x=read("a",2){id(x)}}fn id(y:bytes)->bytes{y}"#,
        "E020",
    );
    let dir = tempdir().unwrap();
    let file = dir.path().join("data");
    let program = dir.path().join("size");
    build(include_str!("../examples/file.oil"), &program, false);
    let invoke = |limit: &str| {
        Command::new(&program)
            .arg(&file)
            .arg(limit)
            .output()
            .unwrap()
    };
    assert_eq!(invoke("1").status.code(), Some(5));
    fs::write(&file, b"").unwrap();
    assert_eq!(success(invoke("0")), "0\n");
    fs::write(&file, vec![b'x'; 65537]).unwrap();
    assert_eq!(invoke("65536").status.code(), Some(6));
    assert_eq!(success(invoke("65537")), "65537\n");
    assert_eq!(success(invoke("18446744073709551615")), "65537\n");
    let check = r#"fn f(p:bytes)->result needs{fs,stdout}{
        with view=read(p,100000){ print(len(view)); let n=try checked_at(view,65536);ok(n) }
    }
    fn main()->unit needs{args,fs,stdout}{
        match f(arg(0)){ok(n){print(n)}err(e){print(e)}}
        ;match f("bad\u0000path"){ok(n){print(n)}err(e){print(e)}}
    }"#;
    build(check, &program, false);
    assert_eq!(success(invoke("0")), "65537\n120\n5\n");
}
#[test]
fn agent_tests_run_all_cases_and_never_execute_effects() {
    let src = include_str!("../examples/tests.oil");
    assert_eq!(success(oil(&["test", "-"], src)).lines().count(), 3);
    assert_eq!(success(oil(&["fmt", "-", "--check"], src)), "");
    assert_eq!(
        oil(&["fmt", "-", "--check"], src.trim()).status.code(),
        Some(1)
    );
    let mixed = r#"
        fn test_false()->bool{false}
        fn test_print()->bool needs{stdout}{print(42);true}
        fn test_arg(x:u64)->bool{true}
        fn test_ok()->bool{true}"#;
    let out = oil(&["test", "-", "--json"], mixed);
    assert_eq!(out.status.code(), Some(1));
    let r: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(r["schema"], "oil.test.v1");
    assert_eq!(r["passed"], 1);
    assert_eq!(r["failed"], 3);
    assert_eq!(r["tests"][1]["diagnostic"]["code"], "E080");
    for (bad, code) in [
        ("fn x()->bool{true}", "E082"),
        ("fn test_x()->bool{1/0==0}", "E041"),
    ] {
        let out = oil(&["test", "-", "--json"], bad);
        let r: Value = serde_json::from_slice(&out.stdout).unwrap();
        assert_eq!(r["diagnostics"][0]["code"], code);
    }
    let dir = tempdir().unwrap();
    let main = dir.path().join("root.oil");
    let dep = dir.path().join("math.oil");
    fs::write(&main, "use math;\nfn test_other()->bool{true}").unwrap();
    fs::write(&dep, src).unwrap();
    let r: Value =
        serde_json::from_slice(&oil(&["test", main.to_str().unwrap(), "--json"], "").stdout)
            .unwrap();
    assert_eq!(r["passed"], 4);
    assert_eq!(r["tests"][0]["file"], dep.to_str().unwrap());
}
#[test]
fn line_indices_include_skips_empty_lines_and_unterminated_tails() {
    let dir = tempdir().unwrap();
    let exe = dir.path().join("numbered");
    build(include_str!("../bench/programs/ogrep.oil"), &exe, false);
    let mut data = vec![];
    let mut expected = vec![];
    for i in 1..=24001 {
        let mut line = vec![b'x'; (i * 173) % 151];
        if i % 113 == 0 {
            line.extend(vec![b'_'; 2047]);
        }
        if i % 7 == 0 {
            line.extend(b"fnx");
        }
        if i % 17 == 0 || i == 24001 {
            line.extend(b"fn \0fn ");
            expected.extend(format!("{i}:").bytes());
            expected.extend(&line);
            expected.push(b'\n');
        }
        data.extend(line);
        if i != 24001 {
            data.push(b'\n');
        }
    }
    let out = pipe_args(&exe, &["-n", "fn "], &data);
    assert!(out.status.success());
    assert_eq!(out.stdout.len(), expected.len());
    assert!(out.stdout == expected);
    build(
        "fn main()->unit needs{stdin,stdout}{for row,i in lines(){print(100/i)}}",
        &exe,
        false,
    );
    assert_eq!(
        success(filter_input(&exe, b"\nhello\nlast")),
        "100\n50\n33\n"
    );
    reject("fn f()->unit needs{stdin}{for x,x in lines(){}}", "E010");
    assert!(
        !oil(&["check", "-"], "fn f()->unit{for b,n in bytes(\"a\"){}}")
            .status
            .success()
    );
    let numbers = "fn main()->unit needs{stdout}{print(0);print(18446744073709551615)}";
    assert_eq!(
        success(oil(&["run", "-"], numbers)),
        "0\n18446744073709551615\n"
    );
}
#[test]
fn native_signatures_cannot_claim_purity_or_assume_foreign_bounds() {
    reject("extern fn data()->bytes;", "E090");
    reject("extern fn limit()->u64[1..=255] needs{native};", "E090");
    reject("extern fn main()->u64 needs{native};", "E090");
    reject(
        "extern fn f(x:bytes)->u64 needs{native};fn g()->u64{f(\"a\")}",
        "E030",
    );
    let src = "extern fn f(x:bytes)->u64 needs{native};fn g()->u64 needs{native}{f(\"a\")}";
    let data: Value = serde_json::from_str(&success(oil(&["check", "-", "--json"], src))).unwrap();
    assert_eq!(data["definitions"][0]["external"], true);
    assert_eq!(data["definitions"][1]["external"], false);
    assert!(!oil(&["eval", "-", "g"], src).status.success());
}
#[test]
fn linking_a_host_is_explicit_and_type_checked() {
    let tmp = tempdir().unwrap();
    let exe = tmp.path().join("cli");
    let header = tmp.path().join("host.h");
    fs::write(&header, "static o_num o_total(o_bytes x){return x.n;}").unwrap();
    let src = r#"extern fn total(x:bytes)->u64 needs {native};
        fn main()->unit needs{stdout,native}{print(total("油"))}"#;
    let cmd = [
        "build",
        "-",
        "-o",
        exe.to_str().unwrap(),
        "--host",
        header.to_str().unwrap(),
        "--lib",
        "m",
    ];
    assert!(!oil(&cmd[..4], src).status.success());
    success(oil(&cmd, src));
    assert_eq!(success(Command::new(&exe).output().unwrap()), "3\n");
    fs::write(&header, "static o_bool o_total(o_bytes x){return 1;}").unwrap();
    assert!(!oil(&cmd, src).status.success());
    assert_eq!(success(Command::new(&exe).output().unwrap()), "3\n");
}
