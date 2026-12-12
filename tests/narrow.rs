use oil_lang::{check::Cache, emit, eval, format, report, syntax};
use std::{fs, process::Command};
use tempfile::tempdir;

const PACKET: &str = "
    record Packet(kind:u8,count:u16,length:u32);
    fn main()->u8 needs{stdout}{
        let p=Packet(length:4294967295,kind:255,count:65535);
        let q=Packet(kind:next(p.kind),..p);
        let d:u8=7;
        let byte:u8[7..=7]=d;
        print(q.kind);print(p.kind+p.count);print(quotient(q.length,byte));
        print(q.length*p.length);print(low(18446744073709551615));0
    }
    fn next(n:u8)->u8{if n<255{n+1}else{0}}
    fn quotient(n:u32,d:u8[1..=255])->u32{n/d}
    export fn low(n:u64)->u16{n&65535}
";

#[test]
fn full_word_arithmetic_and_emission_match_explicit_ranges() {
    let ranges = PACKET
        .replace("u8[", "u64[")
        .replace("u8", "u64[0..=255]")
        .replace("u16", "u64[0..=65535]")
        .replace("u32", "u64[0..=4294967295]");
    let generate = |src: &str, wasm| {
        let checked = report(src, &mut Cache::new(), true);
        assert_eq!(checked["ok"], true, "{checked}");
        emit::generate(&syntax::parse(src).unwrap(), wasm)
            .unwrap()
            .source
    };
    for wasm in [false, true] {
        assert_eq!(generate(PACKET, wasm), generate(&ranges, wasm));
    }
    let dir = tempdir().unwrap();
    let path = dir.path().join("main.oil");
    fs::write(&path, PACKET).unwrap();
    let out = Command::new(env!("CARGO_BIN_EXE_oil"))
        .arg("run")
        .arg(path)
        .output()
        .unwrap();
    assert!(out.status.success(), "{out:?}");
    assert_eq!(
        out.stdout,
        b"0\n65790\n613566756\n18446744065119617025\n65535\n"
    );
}

#[test]
fn formatting_and_reports_preserve_widths_and_refinements() {
    let formatted = format::module(PACKET).unwrap();
    assert!(formatted.contains("record Packet(kind: u8, count: u16, length: u32);"));
    assert!(formatted.contains("let byte: u8[7..=7] = d;"));
    assert!(formatted.contains("fn quotient(n: u32, d: u8[1..=255]) -> u32"));
    assert_eq!(format::module(&formatted).unwrap(), formatted);

    let mut cache = Cache::new();
    let result = report(PACKET, &mut cache, false);
    assert_eq!(result["ok"], true, "{result}");
    assert_eq!(result["records"][0]["fields"][1]["type"], "u16");
    assert_eq!(result["definitions"][2]["params"][1]["type"], "u8[1..=255]");
    assert_eq!(result["definitions"][2]["returns"], "u32");
    assert_eq!(report(&formatted, &mut cache, true)["reused"], 4);
}

#[test]
fn eval_and_parser_check_both_endpoints_at_each_width() {
    for bits in [8, 16, 32] {
        let past = 1u64 << bits;
        let max = past - 1;
        let ty = format!("u{bits}");
        let src = format!("fn id(n:{ty}[1..={max}])->{ty}{{n}}");
        let module = syntax::parse(&src).unwrap();
        for n in [1, max] {
            assert_eq!(
                eval::run(&module, "id", &[n.to_string()]).unwrap(),
                n.to_string().as_bytes()
            );
        }
        for n in [0, past] {
            let err = eval::run(&module, "id", &[n.to_string()]).unwrap_err();
            assert_eq!(err.code, "E020");
            assert!(err.message.contains(&format!("{ty}[1..={max}]")));
        }
        for range in [format!("{past}..={past}"), format!("1..={past}")] {
            let source = format!("fn id(n:{ty}[{range}])->{ty}{{n}}");
            let error = syntax::parse(&source).err().unwrap();
            assert_eq!(error.at, source.find(&past.to_string()).unwrap());
            assert_eq!(error.message, "integer bound exceeds type");
        }
    }
}

#[test]
fn annotations_require_proof_and_unrestricted_interfaces_stay_unrestricted() {
    for (src, code) in [
        ("fn f(x:u9)->u64{x}", "E002"),
        ("fn f(x:u16[5..=4])->u16{x}", "E002"),
        ("fn f()->u8{256}", "E020"),
        ("fn f()->u32{4294967296}", "E020"),
        ("fn f(x:u16)->u8{x}", "E020"),
        ("fn f(x:u8)->u8{x+1}", "E020"),
        ("fn f(x:u8)->u8{x-1}", "E040"),
        ("fn f(x:u32)->u64{x*x*2}", "E040"),
        ("fn f(x:u16)->u64{1/x}", "E041"),
        ("fn f(x:u64)->unit{let y:u16=x;}", "E020"),
        ("fn f()->unit{let y:u16[1..=9]=0;}", "E020"),
        ("fn f()->unit{let y:u8=true;}", "E020"),
        ("fn f()->u8{g(256)}fn g(n:u8)->u8{n}", "E020"),
        ("fn f()->u8{g()}fn g()->u64{1}", "E020"),
        ("record R(n:u8);fn f()->R{R(256)}", "E020"),
        ("record R(n:u16);fn f(p:R)->R{R(n:65536,..p)}", "E020"),
        ("enum E{N(u8)}fn f()->unit{}", "E002"),
        ("fn f()->result<u8,u64>{ok(1)}", "E002"),
        ("fn f(x:u8)->u8{match ok(x){ok(n){n}err(e){0}}}", "E020"),
        ("fn f(x:u8)->u8{fold i in range(0) with n=x{n}}", "E020"),
        ("fn main()->u16{0}", "E011"),
        ("export fn f(x:u8)->u64{x}", "E012"),
        ("extern fn f(x:u16)->u64 needs{native};", "E090"),
        ("extern fn f()->u32 needs{native};", "E090"),
    ] {
        let result = report(src, &mut Cache::new(), true);
        assert_eq!(result["diagnostics"][0]["code"], code, "{src}: {result}");
    }
}
