use oil_lang::{emit, format, syntax};
use std::{fs, path::Path, process::Command};
use tempfile::tempdir;

const CLI: &str = env!("CARGO_BIN_EXE_oil");
const LIB: &str = include_str!("../lib/float32.oil");
const PAIR: &str = r#"
    use float32;
    const MASK: u64 = 4294967295;
    record Answer(add:u32, sub:u32, mul:u32, div:u32,
                  soft_add:u32, soft_sub:u32, soft_mul:u32, soft_div:u32);
    record Terms(product:u32, quotient:u32, delta:u32);
    private fn terms(a:u32,b:u32)->Terms {
        let p = f32_native_mul(a,b);
        let q = f32_native_div(a,b);
        Terms(p,q,f32_native_sub(p,q))
    }
    private fn combine(a:u32,b:u32)->Terms {
        let t = terms(a,b);
        Terms(delta:f32_native_add(t.delta,f32_native_sub(a,b)), ..t)
    }
    export native fn chain(x:u64,y:u64)->Terms { combine(x & MASK, y & MASK) }
    export fn observe(x:u64,y:u64)->u32 {
        let p = f32_native_mul(x & MASK, y & MASK);
        if p == F32_NAN { 42 } else { p & F32_SIGN }
    }
    private fn evaluate(x:u32,y:u32)->Answer {
        Answer(f32_native_add(x,y),f32_native_sub(x,y),f32_native_mul(x,y),f32_native_div(x,y),
               f32_add(x,y),f32_sub(x,y),f32_mul(x,y),f32_div(x,y))
    }
    export native fn pair(a:u64,b:u64)->Answer { evaluate(a & MASK,b & MASK) }
    export fn total(a:u64,b:u64)->u32 { f32_native_add(a & MASK,b & MASK) }
    export fn unchanged(x:u64)->u64 { x }
    fn test_bits()->bool { total(F32_ONE,864026624)==F32_ONE && pair(1,3).div==1051372203 }
"#;

fn run(cmd: &mut Command) -> String {
    let out = cmd.output().unwrap();
    assert!(out.status.success(), "{cmd:?}: {out:?}");
    String::from_utf8(out.stdout).unwrap()
}

fn build(source: &Path, target: &str, output: &Path) {
    run(Command::new(CLI)
        .arg("build")
        .arg(source)
        .args(["--target", target, "-o"])
        .arg(output));
}

#[test]
fn arithmetic_and_forwarders_match_the_bootstrap_source() {
    // Keep the pure arithmetic in sync while leaving signed conversion
    // records and the bootstrap-only leading_zeros intrinsic out of this profile.
    let soft = include_str!("../bootstrap/lib/float32/float32.oil")
        .split_once("fn f32_from_u64(")
        .unwrap()
        .0
        .lines()
        .filter(|s| !s.starts_with("record "))
        .collect::<Vec<_>>()
        .join("\n")
        .replace("leading_zeros(", "_f32_leading_zeros(");
    let native = include_str!("../bootstrap/lib/float32/native.oil");
    let (body, rest) = LIB.split_once("private fn _f32_leading_zeros").unwrap();
    let (_, forwarders) = rest.split_once("fn f32_native_add").unwrap();
    let tokens = |text: &str| {
        syntax::lex(text)
            .unwrap()
            .into_iter()
            .filter(|t| !t.text.starts_with("//"))
            .map(|t| t.text.to_owned())
            .collect::<Vec<_>>()
    };
    assert_eq!(tokens(body), tokens(&soft));
    assert_eq!(
        tokens(&format!("fn f32_native_add{forwarders}")),
        tokens(native)
    );
    assert_eq!(format::module(LIB).unwrap(), LIB);
}

#[test]
fn only_verified_dependencies_in_object_builds_can_use_hardware() {
    let caller = "
        export fn sum(x:u64,y:u64)->u32 { f32_native_add(x&4294967295,y&4294967295) }
        fn main()->unit needs{stdout}{print(sum(1,2))}
    ";
    let emit = |module: &str, target| {
        let fs = syntax::parse(&format!("{module}\n{caller}")).unwrap();
        emit::generate_target(&fs, target, None).unwrap().source
    };
    use emit::Target::*;
    for target in [Wasm, Header, Native] {
        assert!(!emit(LIB, target).contains("O_BINARY32_SSE"));
    }
    let altered_spacing = LIB.replace("f32_add(a, b)", "f32_add( a, // first\n b )");
    assert!(emit(&altered_spacing, Object).contains("b32_sum("));
    for (old, new) in [
        ("f32_add(a, b)", "f32_add(b, a)"),
        ("_f32_ordered_add(a, b)", "123"),
        ("twice % 4 == 3", "twice % 4 == 1"),
        ("2143289344", "2143289345"),
        ("63 - hi - lo", "0"),
    ] {
        let edited = LIB.replace(old, new);
        assert_ne!(edited, LIB);
        assert!(!emit(&edited, Object).contains("O_BINARY32_SSE"), "{old}");
    }
    let fake = "fn f32_native_add(a:u32,b:u32)->u32 { 42 }";
    assert!(!emit(fake, Object).contains("O_BINARY32_SSE"));
}

#[test]
fn a_changed_dependency_runs_as_written_inside_a_mixed_fold() {
    let dir = tempdir().unwrap();
    let d = dir.path();
    let source = d.join("loop.oil");
    // A private name shared by the application and the library must resolve
    // to the right file. Only the addition below has an edited dependency.
    fs::write(
        &source,
        r#"
        use float32;
        record State(sum:u32, product:u32);
        private fn _f32_leading_zeros(x:u64)->u32 { 99 }
        private fn step(a:u32,b:u32)->State {
            State(f32_native_add(a,b),f32_native_mul(a,b))
        }
        export native fn settle(a:u64,b:u64)->State {
            fold i in range(360) with state = State(_f32_leading_zeros(a),a & 4294967295) {
                step(state.product, b & 4294967295)
            }
        }
    "#,
    )
    .unwrap();
    let edited = LIB.replace("_f32_ordered_add(a, b)", "123");
    fs::write(d.join("float32.oil"), edited).unwrap();
    let object = d.join("loop.o");
    build(&source, "object", &object);
    build(&source, "header", &d.join("loop.h"));
    #[cfg(all(target_arch = "x86_64", target_os = "linux"))]
    {
        let code = run(Command::new("objdump").arg("-d").arg(&object));
        assert!(code.contains("mulss") && !code.contains("addss"));
        assert_eq!(code.matches("stmxcsr").count(), 1);
    }
    let client = d.join("client.c");
    fs::write(
        &client,
        r#"
        #include "loop.h"
        #include <assert.h>
        int main(void) {
            oilc_result_settle r;
            assert(oil_settle(0x3f800000,0x3f800000,&r,sizeof r));
            assert(r.field_sum==123 && r.field_product==0x3f800000);
            assert(oil_settle(0x3f800000,0x3f000000,&r,sizeof r));
            assert(r.field_sum==0x3f000000 && r.field_product==0);
        }
    "#,
    )
    .unwrap();
    let exe = d.join("client");
    run(Command::new("clang")
        .arg(client)
        .arg(object)
        .arg("-o")
        .arg(&exe));
    run(&mut Command::new(exe));
}

#[test]
fn object_matches_exact_oracle_and_keeps_scalar_wasm() {
    let dir = tempdir().unwrap();
    let d = dir.path();
    let source = d.join("probe.oil");
    fs::write(&source, PAIR).unwrap();
    fs::write(d.join("float32.oil"), LIB).unwrap();
    run(Command::new(CLI).arg("test").arg(&source));
    let wasm = d.join("probe.wasm");
    build(&source, "wasm", &wasm);
    run(Command::new("node")
        .args([
            "-e",
            r#"
        const assert = require("node:assert/strict");
        const image = new WebAssembly.Module(require("node:fs").readFileSync(process.argv[1]));
        const e = new WebAssembly.Instance(image).exports;
        assert.equal(e.pair, undefined);
        assert.equal(e.total(0x3f800000n,0x33800000n),0x3f800000n);
        assert.equal(e.total(0xff800001n,0x7fc12345n),0xffc00001n);
    "#,
        ])
        .arg(&wasm));
    let object = d.join("probe.o");
    build(&source, "object", &object);
    build(&source, "header", &d.join("probe.h"));
    let shared = d.join("probe.so");
    run(Command::new("clang")
        .arg("-shared")
        .arg(&object)
        .arg("-o")
        .arg(&shared));
    let checked = run(Command::new("python3")
        .args(["-IB", "tests/reference_binary32.py"])
        .arg(&shared));
    assert!(checked.contains("native and"), "{checked}");
    #[cfg(all(target_arch = "x86_64", target_os = "linux"))]
    {
        let code = run(Command::new("objdump").arg("-d").arg(&object));
        for mnemonic in ["addss", "subss", "mulss", "divss", "stmxcsr", "ldmxcsr"] {
            assert!(code.contains(mnemonic), "missing {mnemonic}");
        }
        assert!(!code.contains("fmadd") && !code.contains("fmsub"));
        let client = d.join("caller.c");
        fs::write(&client, r#"
            #include "probe.h"
            #include <assert.h>
            #include <xmmintrin.h>
            int main(void) {
                // Default, prior flags, directed rounding, FTZ, DAZ and
                // unmasked exceptions including invalid and divide-by-zero.
                unsigned modes[] = {0x1f80,0x1f92,0x3f80,0x5f80,0x7f80,0x9f80,0x1fc0,0x1f00,0x1d80,0};
                unsigned saved = _mm_getcsr();
                for (unsigned i=0;i<sizeof modes/sizeof *modes;i++) {
                    _mm_setcsr(modes[i]);
                    oilc_result_pair result;
                    assert(oil_pair(1,3,&result,sizeof result));
                    assert(result.field_div==0x3eaaaaab && result.field_mul==0);
                    assert(result.field_sub==0x80000002);
                    assert(oil_pair(0x7f808001,0,&result,sizeof result));
                    assert(result.field_mul==0x7fc08001);
                    assert(oil_pair(0,0,&result,sizeof result));
                    assert(result.field_div==0x7fc00000);
                    oilc_result_chain chain;
                    assert(oil_chain(0,0x7f800000,&chain,sizeof chain));
                    assert(chain.field_product==0x7fc00000 && chain.field_delta==0x7fc00000);
                    assert(oil_observe(0,0x7f800000)==42);
                    assert(oil_total(0x3f800000,0x33800000)==0x3f800000);
                    assert(oil_unchanged(UINT64_MAX)==UINT64_MAX);
                    assert(_mm_getcsr()==modes[i]);
                }
                _mm_setcsr(saved);
            }
        "#).unwrap();
        let exe = d.join("caller");
        run(Command::new("clang")
            .args(["-std=c11", "-O3", "-Wall", "-Wextra", "-Werror"])
            .arg(client)
            .arg(&object)
            .arg("-o")
            .arg(&exe));
        run(&mut Command::new(exe));
    }
}
