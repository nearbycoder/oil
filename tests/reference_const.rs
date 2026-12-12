use oil_lang::{check::Cache, emit, eval, format, report, syntax};
use serde_json::{Value, json};
use std::{fmt::Write, fs, process::Command};
use tempfile::tempdir;

const OIL: &str = env!("CARGO_BIN_EXE_oil");

fn run(cmd: &mut Command) -> Vec<u8> {
    let out = cmd.output().unwrap();
    assert!(out.status.success(), "{cmd:?}: {out:?}");
    out.stdout
}

fn reject(marked: &str, code: &str) -> Value {
    let source = marked.replace('@', "");
    let result = report(&source, &mut Cache::new(), true);
    let err = &result["diagnostics"][0];
    assert_eq!(err["code"], code, "{marked}: {result}");
    assert_eq!(err["byte"], marked.find('@').unwrap(), "{marked}: {result}");
    err.clone()
}

#[test]
fn every_operator_pair_uses_unsigned_precedence_and_left_associativity() {
    // Same independent matrix as bootstrap/tests/const/verify.py. Evaluate
    // both groupings explicitly and check the unparenthesized expression.
    type Op = (char, u8, fn(u64, u64) -> u64);
    let ops: [Op; 8] = [
        ('|', 1, |x, y| x | y),
        ('^', 2, |x, y| x ^ y),
        ('&', 3, |x, y| x & y),
        ('+', 4, |x, y| x + y),
        ('-', 4, |x, y| x - y),
        ('*', 5, |x, y| x * y),
        ('/', 5, |x, y| x / y),
        ('%', 5, |x, y| x % y),
    ];
    let mut source = String::from("const X:u64=1007;const Y:u64=14;const Z:u64=3;");
    for (a, p, first) in ops {
        for (b, q, second) in ops {
            let left = second(first(1007, 14), 3);
            let right = first(1007, second(14, 3));
            for (expr, n) in [
                (format!("X{a}Y{b}Z"), if p >= q { left } else { right }),
                (format!("(X{a}14){b}Z"), left),
                (format!("X{a}(Y{b}3)"), right),
            ] {
                let id = source.len();
                writeln!(source, "const R{id}:u64[{n}..={n}]={expr};").unwrap();
            }
        }
    }
    source.push_str("fn main()->unit{}");
    let result = report(&source, &mut Cache::new(), true);
    assert_eq!(result["ok"], true, "{result}");
    assert_eq!(result["count"], 1);
}

#[test]
fn unused_bad_initializers_and_ranges_fail_at_the_offending_token() {
    for (expr, code, msg) in [
        ("@18446744073709551616", "E002", "integer overflow"),
        (
            "(18446744073709551615@+1)*0",
            "E040",
            "possible addition overflow",
        ),
        ("2@-3+1", "E040", "possible underflow"),
        (
            "4294967296@*4294967296",
            "E040",
            "possible multiplication overflow",
        ),
        ("1@/(N-N)", "E041", "possible division by zero"),
        ("N@%0", "E041", "possible division by zero"),
        ("@wrap_add(1,2)", "E002", "call in constant expression"),
        ("@f()", "E002", "call in constant expression"),
        ("@false", "E002", "expected constant expression"),
        ("@-1", "E002", "expected constant expression"),
        ("1@==1", "E002", "expected unsigned constant operator"),
        ("1@&&1", "E002", "expected unsigned constant operator"),
        ("@A", "E014", "unknown constant"),
        ("@B", "E014", "unknown constant"),
    ] {
        let src = format!("const N:u64=2;const A:u64={expr};const B:u64=3;fn f()->u64{{0}}");
        assert_eq!(reject(&src, code)["message"], msg);
    }
    for (src, code) in [
        ("const A:@u8=1;", "E002"),
        ("const A:u64=1 @", "E002"),
        ("fn f()->unit{} @const A:u64=2;", "E002"),
        ("const @A:u64[N..=N+1]=1;", "E020"),
        ("const @A:u64[N..=N+1]=4;", "E020"),
        ("const A:u64[1..=@A]=1;", "E002"),
        ("record R(x:u64[N..=@N-1]);", "E002"),
        ("record R(x:u8[0..=@N*128]);", "E002"),
        ("fn f(n:u64)->u32[@n..=N]{0}", "E002"),
        ("fn f()->u64[0..=@f()]{0}", "E002"),
        ("fn f()->u16[0..=1@/(N-2)]{0}", "E041"),
        ("fn f()->unit{let x:u8[N@-3..=N]=1;}", "E040"),
        ("fn f()->unit{let @x:u8[N..=N+1]=1;}", "E020"),
        ("fn @f()->u64[N..=N]{0}", "E020"),
        ("fn f()->u64{N@-3}", "E040"),
        ("fn f()->u64{1@/(N-2)}", "E041"),
        ("record R(n:u64[0..=N-1]);fn f()->R{R(@N)}", "E020"),
        ("fn f(n:u8[N..=N])->u8{n}fn g()->u8{f(@1)}", "E020"),
    ] {
        reject(&format!("const N:u64=2;{src}fn main()->unit{{}}"), code);
    }
}

#[test]
fn module_and_binding_names_are_checked_but_labels_remain_independent() {
    for name in [
        "true",
        "false",
        "if",
        "while",
        "for",
        "fold",
        "match",
        "let",
        "try",
        "break",
        "continue",
        "some",
        "none",
        "ok",
        "err",
        "defer",
        "run",
        "recover",
        "and_then",
        "print",
        "write",
        "cell",
        "packed_get",
        "wrap_add",
        "len",
        "http_serve",
        "checked_at",
    ] {
        reject(&format!("const @{name}:u64=1;fn main()->unit{{}}"), "E010");
    }
    for decl in [
        "const @A:u64=2;",
        "record @A(x:u64);",
        "enum @A{X(u64)}",
        "fn @A()->u64{1}",
        "fn f(@A:u64)->u64{A}",
        "fn f()->unit{let @A=1;}",
        "fn f()->unit{for @A in range(2){}}",
        "fn f()->unit needs{stdin}{for line,@A in lines(){}}",
        "fn f()->u64{fold i in range(A) with @A=0{i}}",
        "fn f()->u64{match some(A){some(@A){0}none{0}}}",
        "fn f()->u64{match ok(A){ok(@A){0}err(e){e}}}",
        "fn f()->u64{match E.A(A){E.A(@A){0}}}",
        "fn f()->result{let @A=try ok(1);ok(A)}",
        r#"fn f()->result needs{fs}{with @A=read("x",A){ok(0)}}"#,
    ] {
        reject(
            &format!("const A:u64=1;enum E{{A(u64)}}{decl}fn main()->unit{{}}"),
            "E010",
        );
    }
    reject("record A(n:u64);const @A:u64=2;fn f()->unit{}", "E010");
    reject("enum A{N(u64)}const @A:u64=2;fn f()->unit{}", "E010");
    reject("const A:u64=2;fn f()->u64{@A()}", "E022");

    let src = "const Count:u64=3;record R(Count:u8[0..=Count]);
        enum E{Count(u64)}const count:u64=Count-1;
        fn f()->u64{let r=R(Count:count);match E.Count(r.Count){E.Count(n){n}}}";
    assert_eq!(report(src, &mut Cache::new(), true)["ok"], true);
    assert_eq!(
        eval::run(&syntax::parse(src).unwrap(), "f", &[]).unwrap(),
        b"2"
    );
}

#[test]
fn contextual_names_keep_their_other_meanings() {
    let source = r#"
        const fn:u64=1; const with:u64=fn+1; const range:u64=with+1;
        const needs:u64=range+1;
        fn f()->u64{
            for i in range(range){if i<needs{let x=i;}};
            if with<needs{range}else{fn}
        }
        fn g()->result needs{fs}{with b=read("x",with){ok(len(b))}}
    "#;
    let formatted = format::module(source).unwrap();
    assert!(formatted.contains("if with < needs {\n        range\n    } else {"));
    assert_eq!(format::module(&formatted).unwrap(), formatted);
    let checked = report(&formatted, &mut Cache::new(), true);
    assert_eq!(checked["ok"], true, "{checked}");
    let fs = syntax::parse(&formatted).unwrap();
    assert_eq!(eval::run(&fs, "f", &[]).unwrap(), b"3");
}

#[test]
fn the_limits_count_published_names_and_pending_operators() {
    let mut declarations = String::from("const C0:u64=1;");
    for n in 1..2048 {
        writeln!(declarations, "const C{n}:u64=C{}+1;", n - 1).unwrap();
    }
    let deep = format!("{}C2047{}", "(".repeat(512), ")".repeat(512));
    let f = format!("fn f()->u64[1..={deep}]{{C2047}}");
    let module = syntax::parse(&format!("{declarations}{f}")).unwrap();
    assert_eq!(eval::run(&module, "f", &[]).unwrap(), b"2048");
    assert_eq!(
        reject(&format!("{declarations}const @Extra:u64=0;{f}"), "E002")["message"],
        "too many constants"
    );
    for expr in [
        format!("{}@(1){}", "(".repeat(512), ")".repeat(512)),
        format!("{}1+1@*1{}", "(".repeat(511), ")".repeat(511)),
    ] {
        let src = format!("const X:u64={expr};fn f()->u64{{X}}");
        assert_eq!(
            reject(&src, "E002")["message"],
            "constant expression nesting limit"
        );
    }
    let long = format!(
        "const X:u64=0{};fn f()->u64[4096..=4096]{{X}}",
        "+1".repeat(4096)
    );
    assert_eq!(report(&long, &mut Cache::new(), true)["ok"], true);
}

#[test]
fn formatting_keeps_expressions_and_cached_checks_track_transitive_changes() {
    let src = "const WORD:u64=004;// size
        const CAP:u64[WORD..=(WORD+1)*4]=(WORD+1)*2;
        record Block(n:u16[WORD/2..=CAP-1]);
        fn id(n:u8[WORD/2..=CAP-1])->u8{n}
        fn test_size()->bool{let b=Block(9);id(b.n)==9}";
    let formatted = format::module(src).unwrap();
    assert!(formatted.contains("const WORD: u64 = 004;\n// size"));
    assert!(formatted.contains("const CAP: u64[WORD..=(WORD + 1) * 4] = (WORD + 1) * 2;"));
    assert!(formatted.contains("record Block(n: u16[WORD / 2..=CAP - 1]);"));
    assert_eq!(format::module(&formatted).unwrap(), formatted);
    let mut cache = Cache::new();
    let result = report(src, &mut cache, false);
    assert_eq!(result["ok"], true, "{result}");
    assert_eq!(
        result["constants"][1],
        json!({
            "name":"CAP","type":"u64[4..=20]","byte":src.find("CAP").unwrap(),"value":"10"
        })
    );
    assert_eq!(result["records"][0]["fields"][0]["type"], "u16[2..=9]");
    assert_eq!(result["definitions"][0]["params"][0]["type"], "u8[2..=9]");
    assert_eq!(result["definitions"][1]["calls"], json!(["Block", "id"]));
    assert_eq!(report(&formatted, &mut cache, true)["reused"], 2);
    for edit in [src.replace("004", "3"), src.replace("004", "1/0")] {
        let changed = report(&edit, &mut cache, true);
        assert_eq!(changed["ok"], false, "{changed}");
        assert_eq!(changed, report(&edit, &mut Cache::new(), true));
    }
    assert_eq!(report(src, &mut cache, true)["reused"], 2);
    assert_eq!(
        report(&src.replace("004", "5"), &mut cache, true)["reused"],
        0
    );
}

const DEFINITIONS: &str = "
    const ZERO:u64=1-1;
    const ONE:u64=3%2;
    const LIMIT:u64[ONE..=255]=ONE*3;
    const MAX:u64=6148914691236517205*3;";
const PROGRAM: &str = "
    record Row(n:u8[ZERO..=LIMIT], divisor:u64);
    enum Value{N(u64)}
    export fn score(x:u64)->u64{
        let r=Row(x%(LIMIT+ONE),x);
        let next=if LIMIT>r.n {Row(n:r.n+ONE,..r)}else{r};
        if ZERO==next.divisor {MAX}else{
            let q=MAX/next.divisor;
            match Value.N(next.n){
                Value.N(n) if n<LIMIT {LIMIT-n}
                Value.N(n) if ZERO!=n {q/n}
                Value.N(n){ZERO}
            }
        }
    }
    fn main()->unit needs{stdout}{
        for i in range(LIMIT+ONE){
            let index:u8[ZERO..=LIMIT]=i;
            print(score(index))
        };
        print(score(MAX))
    }";

#[test]
fn constant_reads_are_erased_and_eval_native_and_wasm_agree() {
    let source = format!("{DEFINITIONS}{PROGRAM}");
    let named = syntax::parse(&source).unwrap();
    let checked = report(&source, &mut Cache::new(), false);
    assert_eq!(checked["constants"][3]["value"], u64::MAX.to_string());
    let literal = syntax::parse(
        &PROGRAM
            .replace("ZERO", "0")
            .replace("ONE", "1")
            .replace("LIMIT", "3")
            .replace("MAX", &u64::MAX.to_string()),
    )
    .unwrap();
    for wasm in [false, true] {
        assert_eq!(
            emit::generate(&named, wasm).unwrap().source,
            emit::generate(&literal, wasm).unwrap().source,
        );
    }

    let mut expected = String::new();
    for (x, result) in [
        (0, u64::MAX),
        (1, 1),
        (2, u64::MAX / 6),
        (3, u64::MAX / 9),
        (u64::MAX, 0),
    ] {
        let actual = eval::run(&named, "score", &[x.to_string()]).unwrap();
        assert_eq!(actual, result.to_string().as_bytes());
        writeln!(expected, "{result}").unwrap();
    }
    let dir = tempdir().unwrap();
    let file = dir.path().join("main.oil");
    let wasm = dir.path().join("main.wasm");
    fs::write(&file, source).unwrap();
    assert_eq!(
        run(Command::new(OIL).arg("run").arg(&file)),
        expected.as_bytes()
    );
    run(Command::new(OIL)
        .arg("build")
        .arg(&file)
        .args(["--target", "wasm", "-o"])
        .arg(&wasm));
    let script = r#"
        const mod = new WebAssembly.Module(require("node:fs").readFileSync(process.argv[1]));
        const {score} = new WebAssembly.Instance(mod).exports;
        for (const x of [0n,1n,2n,3n,(1n<<64n)-1n])
            console.log(BigInt.asUintN(64,score(x)).toString());
    "#;
    assert_eq!(
        run(Command::new("node").args(["-e", script]).arg(&wasm)),
        expected.as_bytes()
    );
}

#[test]
fn only_dominated_direct_reads_get_the_guard_interval() {
    let prefix = "const Z:u64=1-1;const N:u64=3;
        record R(n:u8[Z..=N],d:u64);
        fn f(r:R,s:R,x:u64)->unit{";
    let good = "while Z<r.d{let q=10/r.d;break};
        if r.n!=N{let a:u8[Z..=N-1]=r.n;}else{let b:u8[N..=N]=r.n;};
        if x<N{let c:u8[1..=N]=x+1;}else{let d=x-N;};
        if N<=r.n{let e:u8[N..=N]=r.n;};
        let a:u8[1..=N]=(r.n|1);
        let b:u8[Z..=N]=(r.n^N);
        let c:u8[N..=N]=N%(N+1);";
    let src = format!("{prefix}{good}}}");
    let result = report(&src, &mut Cache::new(), true);
    assert_eq!(result["ok"], true, "{result}");
    for body in [
        "if r.d>Z{let q=1@/s.d;}",
        "if r.d>Z{let q=1@/r.n;}",
        "if r.d>Z{let q=1@/R(d:Z,..r).d;}",
        "if r.d>Z{let q=1/r.d;};let a=1@/r.d;",
        "if Z==r.d{let q=1@/r.d;}",
        "if Z<r.n+1{let q=1@/r.n;}",
        "if r.d>Z+Z{let q=1@/r.d;}",
        "if r.d>Z||true{let q=1@/r.d;}",
        "while Z<r.d{break};let q=1@/r.d;",
        "if r.d>Z{let last=fold i in range(N) with a=r{let q=1@/a.d;s};}",
        "if r.n==N+1{let q=1@/r.n;}",
        "if r.n==4{let q=1@/r.n;}",
        "if x>Z+Z{let q=1@/x;}",
    ] {
        reject(&format!("{prefix}{body}}}"), "E041");
    }
    for body in [
        "if x<Z{let q=x@+1;}",
        "if x>18446744073709551615{let q=x@-1;}",
        "if r.n>Z{if r.n>1{let q=r.n-2;};let b=r.n@-2;}",
    ] {
        reject(&format!("{prefix}{body}}}"), "E040");
    }
}

#[test]
fn imports_deduplicate_constants_preserve_origins_and_cannot_complete_a_declaration() {
    let dir = tempdir().unwrap();
    let main = dir.path().join("main.oil");
    let units = dir.path().join("units.oil");
    let checksum = dir.path().join("checksum.oil");
    let app = dir.path().join("app");
    let declarations = include_str!("../bootstrap/tests/const/protocol/units.oil");
    fs::write(&units, declarations).unwrap();
    fs::write(
        &checksum,
        include_str!("../bootstrap/tests/const/protocol/checksum.oil"),
    )
    .unwrap();
    fs::write(
        dir.path().join("frame.oil"),
        "use units;record Frame(length:u16[HEADER..=HEADER*2]);fn limit()->u64{LIMIT}",
    )
    .unwrap();
    let entry = "use frame;use checksum;const LIMIT:u64=MASK-HEADER;
        fn test_limit()->bool{checksum(MASK)==limit()}
        fn main()->unit needs{stdout}{print(limit())}";
    fs::write(&main, entry).unwrap();
    let checked: Value = serde_json::from_slice(&run(Command::new(OIL)
        .arg("check")
        .arg(&main)
        .arg("--json")))
    .unwrap();
    let constants = checked["constants"].as_array().unwrap();
    assert_eq!(constants.len(), 4);
    assert_eq!(constants[1]["file"], units.to_str().unwrap());
    assert_eq!(constants[1]["byte"], declarations.find("HEADER").unwrap());
    assert_eq!(constants[2]["file"], checksum.to_str().unwrap());
    assert_eq!(constants[3]["byte"], entry.find("LIMIT").unwrap());
    assert_eq!(
        run(Command::new(OIL).arg("eval").arg(&main).arg("limit")),
        b"65527\n"
    );
    run(Command::new(OIL).arg("test").arg(&main));
    let formatted = String::from_utf8(run(Command::new(OIL).arg("fmt").arg(&main))).unwrap();
    assert!(formatted.starts_with("use frame;\nuse checksum;\nconst LIMIT: u64 = MASK - HEADER;"));
    assert!(!formatted.contains("const WORD"));
    for (bad, caller, message) in [
        (
            "// λ\nconst N:u64=2;\nconst A:u64=N@-3;",
            "use units;fn main()->unit{}",
            "possible underflow",
        ),
        (
            "// λ\n@const N:u64=1+",
            "use units;2;fn main()->unit{}",
            "missing constant terminator",
        ),
        (
            "const N:u64=@LATER;",
            "use units;const LATER:u64=2;fn main()->unit{}",
            "unknown constant",
        ),
    ] {
        fs::write(&units, bad.replace('@', "")).unwrap();
        fs::write(&main, caller).unwrap();
        let output = Command::new(OIL)
            .arg("check")
            .arg(&main)
            .arg("--json")
            .output()
            .unwrap();
        assert_eq!(output.status.code(), Some(1));
        let result: Value = serde_json::from_slice(&output.stdout).unwrap();
        let err = &result["diagnostics"][0];
        assert_eq!(err["file"], units.to_str().unwrap());
        assert_eq!(err["byte"], bad.find('@').unwrap());
        assert_eq!(err["message"], message);
        for target in ["native", "wasm"] {
            let output = Command::new(OIL)
                .arg("build")
                .arg(&main)
                .args(["--target", target, "-o"])
                .arg(&app)
                .output()
                .unwrap();
            assert_eq!(output.status.code(), Some(1));
            assert!(String::from_utf8_lossy(&output.stderr).contains(message));
            assert!(!app.exists());
        }
    }
}
