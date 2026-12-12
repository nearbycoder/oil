use oil_lang::{check::Cache, eval, format, report, syntax};
use serde_json::{Value, json};
use std::{fs, process::Command};
use tempfile::tempdir;

const OIL: &str = env!("CARGO_BIN_EXE_oil");

fn run(cmd: &mut Command) -> Vec<u8> {
    let output = cmd.output().unwrap();
    assert!(
        output.status.success(),
        "{cmd:?}: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    output.stdout
}

fn reject(src: &str, code: &str) -> Value {
    let mut result = report(src, &mut Cache::new(), true);
    assert_eq!(result["diagnostics"][0]["code"], code, "{src}: {result}");
    result["diagnostics"][0].take()
}

#[test]
fn labels_and_projections_preserve_option_types_across_formatting_and_cache_hits() {
    let src = r#"
        record Info(record:bool,none:option < bool >,n:option<u64>,name:option< // view
        bytes>,id:u8);
        fn make(option:u64)->Info{
            let row:Info=Info(name:some(take("é",option)),n:some(18446744073709551615),
                none:some(false),record:option<3,id:7);
            Info(..row)
        }
        fn edit(none:option<bool>)->Info{
            let old=make(1);
            let saved:option<bytes>=old.name;
            Info(none:none,n:some(0),name:saved,..old)
        }
        fn clear()->Info{Info(n:none,name:(none),..edit(none))}
    "#;
    let formatted = format::module(src).unwrap();
    assert!(formatted.contains(
        "record Info(record: bool, none: option<bool>, n: option<u64>, name: option< // view"
    ));
    assert!(formatted.contains("record: option < 3"));
    assert_eq!(format::module(&formatted).unwrap(), formatted);
    let mut cache = Cache::new();
    let info = report(src, &mut cache, false);
    assert_eq!(info["ok"], true, "{info}");
    assert_eq!(
        info["records"][0]["fields"],
        json!([
            {"name":"record","type":"bool"}, {"name":"none","type":"option<bool>"},
            {"name":"n","type":"option<u64>"}, {"name":"name","type":"option<bytes>"},
            {"name":"id","type":"u8"}
        ])
    );
    assert_eq!(
        info["definitions"][1]["calls"],
        json!(["Info", "make", "some"])
    );
    assert_eq!(report(&formatted, &mut cache, true)["reused"], 3);
    let changed = src.replacen("option<u64>", "option<bool>", 1);
    assert_eq!(
        report(&changed, &mut cache, true)["diagnostics"][0]["code"],
        "E020"
    );
    assert_eq!(report(src, &mut cache, true)["reused"], 3);

    let module = syntax::parse(&formatted).unwrap();
    let row = |name, args: &[String]| {
        serde_json::from_slice::<Value>(&eval::run(&module, name, args).unwrap()).unwrap()
    };
    assert_eq!(
        row("make", &["0".into()]),
        json!({
            "record":true,"none":"some(false)","n":"some(18446744073709551615)",
            "name":r#"some("")"#,"id":7
        })
    );
    assert_eq!(row("make", &["2".into()])["name"], r#"some("é")"#);
    assert_eq!(
        row("edit", &["some(true)".into()]),
        json!({
            "record":true,"none":"some(true)","n":"some(0)","name":"some([195])","id":7
        })
    );
    assert_eq!(
        row("clear", &[]),
        json!({
            "record":true,"none":"none","n":"none","name":"none","id":7
        })
    );
}

#[test]
fn native_evaluates_overrides_and_discarded_bases_once_in_written_order() {
    assert_eq!(
        run(Command::new(OIL).args(["run", "bootstrap/tests/record-options/pass/effects.oil"])),
        include_bytes!("../bootstrap/tests/record-options/pass/effects.out")
    );
    // The reference has unsigned neighbors only. Keep all eight words and
    // the same positional, labeled, conditional and nested updates.
    let src = include_str!("../bootstrap/tests/record-options/pass/updates.oil")
        .replace("i64[-10..=10]", "u8[0..=10]")
        .replace("-10", "0");
    let expected =
        include_str!("../bootstrap/tests/record-options/pass/updates.out").replace("-10", "0");
    let dir = tempdir().unwrap();
    let path = dir.path().join("main.oil");
    fs::write(&path, src).unwrap();
    assert_eq!(
        run(Command::new(OIL).arg("run").arg(path)),
        expected.as_bytes()
    );
}

#[test]
fn none_binding_in_a_fallible_match_stays_distinct_from_an_absent_field() {
    let dir = tempdir().unwrap();
    let path = dir.path().join("main.oil");
    fs::write(
        &path,
        r#"
        record Row(n:option<u64>);
        enum Input { Fallback(u64) }
        fn read(row:Row)->result{
            let none=try match Input.Fallback(7){
                Input.Fallback(x){match row.n{some(n){ok(n)}none{err(x)}}}
            };
            ok(none)
        }
        fn main()->unit needs{stdout}{
            match read(Row(none)){ok(n){print(99)}err(e){print(e)}};
            match read(Row(some(0))){ok(n){print(n)}err(e){print(99)}}
        }
    "#,
    )
    .unwrap();
    assert_eq!(run(Command::new(OIL).arg("run").arg(path)), b"7\n0\n");
}

#[test]
fn eval_native_and_wasm_agree_on_tag_changes_aliases_and_full_width_projections() {
    let src = r#"
        record Row(n:option<u64>,id:u64,text:option<bytes>,ready:option<bool>,d:u8);
        enum Mode{Keep(bool),Clear(u64)}
        fn update(old:Row,mode:Mode)->Row{
            Row(ready:fold i in range(old.id%2) with b=none{some(false)},
                text:match mode{
                    Mode.Keep(flag) if flag{old.text}
                    _{none}
                },
                n:if old.id==0{none}else{some(old.id)},..old)
        }
        fn value(r:Row)->u64{
            match r.n{
                none{42}
                some(n){match r.text{
                    none{if r.d>0{80/r.d}else{0}}
                    some(s){match r.ready{
                        some(flag){if flag{0}else{n}}
                        none{len(s)}
                    }}
                }}
            }
        }
        export fn score(n:u64)->u64{
            let old=Row(some(0),n,some("oil"),some(true),4);
            let mode=if n==2{Mode.Clear(n)}else{Mode.Keep(true)};
            let row=fold i in range(2) with r=old{update(Row(..r),mode)};
            if value(old)==0{value(row)}else{88}
        }
        fn main()->unit needs{stdout}{
            for i in range(5){print(score(i))};
            print(score(18446744073709551615))
        }
    "#;
    let result = report(src, &mut Cache::new(), true);
    assert_eq!(result["ok"], true, "{result}");
    let module = syntax::parse(src).unwrap();
    let mut expected = vec![];
    for n in [0, 1, 2, 3, 4, u64::MAX] {
        expected.extend(eval::run(&module, "score", &[n.to_string()]).unwrap());
        expected.push(b'\n');
    }
    assert_eq!(expected, b"42\n1\n20\n3\n3\n18446744073709551615\n");
    let dir = tempdir().unwrap();
    let source = dir.path().join("main.oil");
    let wasm = dir.path().join("main.wasm");
    fs::write(&source, src).unwrap();
    assert_eq!(run(Command::new(OIL).arg("run").arg(&source)), expected);
    run(Command::new(OIL)
        .arg("build")
        .arg(source)
        .args(["--target", "wasm", "-o"])
        .arg(&wasm));
    let script = r#"
        const mod = new WebAssembly.Module(require('node:fs').readFileSync(process.argv[1]));
        const {score} = new WebAssembly.Instance(mod).exports;
        for (const n of [0n,1n,2n,3n,4n,(1n<<64n)-1n])
            console.log(String(BigInt.asUintN(64, score(n))));
    "#;
    assert_eq!(
        run(Command::new("node").args(["-e", script]).arg(wasm)),
        expected
    );
}

#[test]
fn invalid_fields_labels_updates_and_stale_proofs_are_rejected() {
    for field in [
        "bytes",
        "unit",
        "result",
        "option<u8>",
        "option<u64[1..=5]>",
        "option<i64>",
        "option<option<bool>>",
        "option<result>",
        "option<Row>",
        "option<T>",
        "Row",
    ] {
        reject(
            &format!("record Row(x:u64);record Bad(v:{field});fn main()->unit{{}}"),
            "E002",
        );
    }
    let decl = "record R(n:option<u64>,b:option<bool>,s:option<bytes>,d:u8);";
    for (expr, code) in [
        ("R(some(true),none,none,1)", "E020"),
        ("R(n:none,b:none,s:some(0),d:1)", "E020"),
        ("R(n:old.b,..old)", "E020"),
        ("R(s:ok(1),..old)", "E020"),
        ("R(b:false,..old)", "E020"),
        ("R(n:some(none),..old)", "E020"),
        ("R(d:256,..old)", "E020"),
        ("R(n:none,..old.n)", "E020"),
        ("R(n:none,n:none,..old)", "E023"),
        ("R(n:none,none,none,1)", "E023"),
        ("R(n:none,b:none,d:1)", "E023"),
        ("R(n:none,..old,b:none)", "E023"),
        ("R(none,none,none)", "E022"),
        ("R(n:some(argc()),..old)", "E030"),
    ] {
        let src = format!("{decl}fn f(old:R)->R{{{expr}}}");
        let diag = reject(&src, code);
        if expr == "R(n:old.b,..old)" {
            assert_eq!(diag["byte"], src.find("old.b").unwrap());
            assert_eq!(diag["help"], "Check field 'R.n'.");
        }
    }
    for (body, code) in [
        ("fn f(r:R)->option<bool>{r.n}", "E020"),
        ("fn f(r:R)->unit{let v:option<u64>=r.b;}", "E020"),
        ("fn f(r:R)->result{let n=try r.n;ok(n)}", "E020"),
        ("fn f(r:R)->u64{match r.n{some(n){n}}}", "E024"),
        ("fn f(r:R)->u64{match r.n{some(n){n+1}none{0}}}", "E040"),
        (
            "fn f(r:R)->u64{if r.d>0{let q=R(n:none,d:0,..r);8/q.d}else{0}}",
            "E041",
        ),
        (
            "fn f(r:R)->u64{match R(n:some(7),..r).n{some(n){42/n}none{0}}}",
            "E041",
        ),
        (
            "fn f(r:R)->unit{while true{let q=R(b:none,n:if true{break;none}else{r.n},..r);}}",
            "E025",
        ),
        (
            "fn f(r:R)->unit{while true{let q=R(s:none,..if true{continue;r}else{r});}}",
            "E025",
        ),
    ] {
        reject(&format!("{decl}{body}"), code);
    }
    reject(
        include_str!("../bootstrap/tests/record-options/fail/field-guard.oil"),
        "E041",
    );
    reject(
        include_str!("../bootstrap/tests/record-options/fail/field-bound.oil"),
        "E020",
    );
}

#[test]
fn borrowed_views_cannot_escape_through_copied_or_updated_records() {
    let decl = "record R(n:u64,text:option<bytes>);";
    for (source, view, effect) in [
        ("lines()", "x", "stdin"),
        ("json_lines()", r#"string_or(x,"")"#, "stdin"),
        ("walk()", "path(x)", "fs"),
    ] {
        let src = format!(
            r#"{decl}
            fn empty()->R{{R(0,none)}}
            fn f()->R needs{{{effect}}}{{
                fold x in {source} with a=empty(){{
                    let borrowed=R(text:some({view}),..a);
                    R(..borrowed)
                }}
            }}"#
        );
        let err = reject(&src, "E021");
        assert_eq!(err["byte"], src.rfind("empty()").unwrap());
    }
    reject(
        &format!(r#"{decl} fn f()->R needs{{fs}}{{with data=read("file",1){{R(0,some(data))}}}}"#),
        "E020",
    );

    // The view is valid inside one iteration. Its length and a bool can
    // safely survive in a different row after the input buffer is reused.
    let src = r#"
        record View(s:option<bytes>);
        record Count(n:option<u64>,seen:option<bool>);
        fn main()->unit needs{stdin,stdout}{
            let row=fold x in lines() with a=Count(none,none){
                let v=View(some(x));
                match v.s{
                    some(s){Count(n:some(len(s)),seen:some(true),..a)}
                    none{a}
                }
            };
            match row.n{some(n){print(n)}none{print("-")}}
        }
    "#;
    let dir = tempdir().unwrap();
    let file = dir.path().join("main.oil");
    let input = dir.path().join("input");
    fs::write(&file, src).unwrap();
    fs::write(&input, "first\nlast\n").unwrap();
    assert_eq!(
        run(Command::new(OIL)
            .arg("run")
            .arg(file)
            .stdin(fs::File::open(input).unwrap())),
        b"4\n"
    );
}

#[test]
fn budgets_count_embedded_tags_and_release_local_slots_at_scope_exit() {
    let wide = "record W(a:option<u64>,b:option<bool>,c:option<bytes>,d:option<u64>);";
    for fields in [
        "a:option<u64>,b:option<bool>,c:option<bytes>,d:option<u64>,e:u8",
        "a:u8,b:u8,c:u8,d:u8,e:u8,f:u8,g:u8,h:option<bool>",
        "a:option<bool>,b:option<bool>,c:option<bool>,d:option<bool>,e:option<bool>",
    ] {
        let src = format!("record Bad({fields});fn main()->unit{{}}");
        assert_eq!(reject(&src, "E002")["message"], "too many record words");
    }
    let copies = (0..6).map(|i| format!("let x{i}=a;")).collect::<String>();
    let src = format!(
        "{wide}
        record Six(a:option<bytes>,b:option<u64>,c:option<bool>);
        fn fits(a:W,b:Six,r:result,o:option<u64>)->W{{a}}
        fn full(a:W,b:W)->W{{if true{{{copies}x5}}else{{{copies}x5}}}}"
    );
    assert_eq!(report(&src, &mut Cache::new(), true)["ok"], true);
    let extra = src.replace("a:W,b:W", "a:W,b:W,extra:bool");
    assert_eq!(reject(&extra, "E022")["message"], "too many argument slots");
    let overflow = src.replace("x5}", "let extra=0;x5}");
    assert_eq!(
        reject(&overflow, "E022")["message"],
        "too many local slots (limit 64)"
    );
    // 56 live words, two range slots and six initializer words. The
    // initializer's local is gone before the accumulator is bound.
    let range = format!(
        "{src}
        fn folded(a:W,b:W)->Six{{
            let c=a;let d=a;let e=a;let f=a;let g=a;
            fold i in range(1) with row=if true{{
                let init=Six(none,none,none);init
            }}else{{Six(none,none,none)}}{{row}}
        }}"
    );
    assert_eq!(report(&range, &mut Cache::new(), true)["ok"], true);
    reject(&range.replace(";init", ";let extra=0;init"), "E022");

    // Existing reference tools such as ogrep have wider scalar-only records.
    let scalar = "record S(a:u64,b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64,i:u64);fn f(s:S)->S{s}";
    assert_eq!(report(scalar, &mut Cache::new(), true)["ok"], true);
}
