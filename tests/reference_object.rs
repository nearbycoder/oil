// Exercise the user-facing ABI from independently compiled callers. Checking
// generated source alone misses symbol visibility, linkage and bool widening.
use oil_lang::{check::Cache, report};
use serde_json::Value;
use std::{fs, path::Path, process::Command};
use tempfile::tempdir;

const OIL: &str = env!("CARGO_BIN_EXE_oil");

fn run(cmd: &mut Command) -> Vec<u8> {
    let output = cmd.output().unwrap();
    assert!(output.status.success(), "{cmd:?}: {output:?}");
    output.stdout
}

fn build(src: &Path, target: &str, dest: &Path) -> Command {
    let mut cmd = Command::new(OIL);
    cmd.arg("build")
        .arg(src)
        .args(["--target", target, "-o"])
        .arg(dest);
    cmd
}

fn reject(cmd: &mut Command, expected: &str) {
    let out = cmd.output().unwrap();
    let err = String::from_utf8_lossy(&out.stderr);
    assert_eq!(out.status.code(), Some(1), "{cmd:?}: {err}");
    assert!(err.contains(expected), "{cmd:?}: {err}");
}

#[test]
fn caller_owns_main_and_only_declared_exports_cross_the_boundary() {
    let d = tempdir().unwrap();
    let src = d.path().join("project.oil");
    let header = d.path().join("plan.h");
    let object = d.path().join("plan.o");
    fs::write(
        d.path().join("helpers.oil"),
        r#"
        private fn adjust(i:u64)->u64 { wrap_add(i, 1) }
        export fn forward(frame:u64)->u64 { adjust(frame) }
        export fn option_num()->u8[1..=9] { 7 }
        "#,
    )
    .unwrap();
    fs::write(
        &src,
        r#"
        use helpers;
        record Flags(active: option<bool>);
        extern fn get_value()->u64 needs { native };
        fn main()->unit needs { native,stdout } { print(get_value()) }
        private fn adjust(i:u64)->u64 { wrap_sub(i, 1) }
        fn previous(i:u64)->u64 { adjust(i) }
        export fn is_cut(class:u64, next:u64)->bool {
            let flags = Flags(some(class == previous(next)));
            match flags.active { some(b) { b } none { false } }
        }
        export fn start()->u64 { previous(0) }
        export fn title(index:u64)->u64 { byte_or("Edit",index,0) }
        "#,
    )
    .unwrap();
    run(&mut build(&src, "header", &header));
    run(&mut build(&src, "object", &object));
    let interface = fs::read_to_string(&header).unwrap();
    assert!(interface.contains("uint64_t oil_option_num(void);"));
    assert!(!interface.contains("previous") && !interface.contains("get_value"));
    let caller = d.path().join("caller.cpp");
    fs::write(
        &caller,
        r#"
        #include "plan.h"
        #include "plan.h"
        #include <cassert>
        // Host names overlapping private helpers or runtime names are fine.
        extern "C" uint64_t oil_previous(uint64_t n) { return n; }
        int main() {
            uint64_t (*check)(uint64_t, uint64_t) = oil_is_cut;
            assert(oil_option_num() == 7);
            assert(oil_start() == UINT64_MAX);
            assert(oil_forward(UINT64_MAX) == 0);
            assert(oil_forward(41) == 42);
            assert(check(42, 43) == 1);
            assert(check(41, 43) == 0);
            assert(check(UINT64_MAX, 0) == 1);
            assert(oil_title(0) == 'E' && oil_title(UINT64_MAX) == 0);
        }
        "#,
    )
    .unwrap();
    let exe = d.path().join("demo");
    run(Command::new("clang++")
        .args(["-std=c++17", "-Wall", "-Wextra", "-Werror"])
        .arg(&caller)
        .arg(&object)
        .arg("-o")
        .arg(&exe));
    assert!(run(&mut Command::new(exe)).is_empty());

    #[cfg(target_os = "linux")]
    {
        let symbols = run(Command::new("nm")
            .args(["-g", "--defined-only"])
            .arg(&object));
        let mut names = std::str::from_utf8(&symbols)
            .unwrap()
            .lines()
            .map(|s| s.split_whitespace().last().unwrap())
            .collect::<Vec<_>>();
        names.sort_unstable();
        assert_eq!(
            names,
            [
                "oil_forward",
                "oil_is_cut",
                "oil_option_num",
                "oil_start",
                "oil_title"
            ]
        );
    }
}

#[test]
fn native_is_contextual_and_changes_the_cached_public_contract() {
    // Existing programs can use native as an identifier. The qualifier
    // belongs only between export and fn.
    let source = "
        fn native(n:u64)->u64{n}
        export fn identity(n:u64)->u64{native(n)}
        fn used()->u64{identity(42)}
    ";
    let mut cache = Cache::new();
    let ordinary = report(source, &mut cache, false);
    assert_eq!(ordinary["ok"], true, "{ordinary}");
    assert_eq!(ordinary["definitions"][1]["nativeExport"], false);
    let changed = source.replace("export fn", "export native fn");
    let native = report(&changed, &mut cache, false);
    assert_eq!(native["ok"], true, "{native}");
    assert_eq!(native["definitions"][1]["nativeExport"], true);
    assert_eq!(native["reused"], 1);
    assert_eq!(report(&changed, &mut cache, true)["reused"], 3);
    for index in [1, 2] {
        assert_ne!(
            ordinary["definitions"][index]["hash"],
            native["definitions"][index]["hash"]
        );
    }
}

#[test]
fn native_bytes_borrow_exact_spans_and_stay_behind_wasm_exports() {
    let d = tempdir().unwrap();
    let src = d.path().join("names.oil");
    let header = d.path().join("names.h");
    let object = d.path().join("names.o");
    let wasm = d.path().join("names.wasm");
    let module = r#"
        export native fn camera(text:bytes)->u8 {
            if equal(text,"chase") { 1 } else { 0 }
        }
        export native fn present(text:bytes)->bool { true }
        export native fn tail(text:bytes,text_len:u64,other:bytes)->bool {
            len(text)==text_len && equal(other,field(text,"\u0000",1))
        }
        export native fn empty(text:bytes)->bool { equal(skip(text,1),"") }
        export native fn only_c()->u8[2..=2] { 2 }
        export native fn sample_at(i:u64,text:bytes,default_value:u64)->u64 {
            byte_or(text,i,default_value)
        }
        export fn sample()->u64 { camera("chase") }
        fn main()->unit needs{stdout} { print(sample()) }
    "#;
    fs::write(&src, module).unwrap();
    let formatted = run(Command::new(OIL).arg("fmt").arg(&src));
    assert!(
        String::from_utf8_lossy(&formatted).contains("export native fn camera(text: bytes) -> u8")
    );
    fs::write(&src, &formatted).unwrap();
    assert_eq!(run(Command::new(OIL).arg("fmt").arg(&src)), formatted);
    let check: Value =
        serde_json::from_slice(&run(Command::new(OIL).arg("check").arg(&src).arg("--json")))
            .unwrap();
    let defs = check["definitions"].as_array().unwrap();
    assert!(
        defs[..6]
            .iter()
            .all(|f| f["nativeExport"] == true && f["export"] == true)
    );
    assert_eq!(defs[6]["nativeExport"], false);
    assert_eq!(defs[6]["export"], true);
    assert_eq!(run(Command::new(OIL).arg("run").arg(&src)), b"1\n");
    assert_eq!(
        run(Command::new(OIL)
            .arg("eval")
            .arg(&src)
            .args(["camera", "chase"])),
        b"1\n"
    );
    run(&mut build(&src, "header", &header));
    run(&mut build(&src, "object", &object));
    let caller = d.path().join("caller.c");
    fs::write(
        &caller,
        r#"
        #include "names.h"
        #include <assert.h>
        int main(void) {
            uint64_t (*lookup)(const uint8_t *, size_t) = oil_camera;
            const uint8_t cut[] = {'c','h','a','s','e',0,0xff,0xc0};
            assert(lookup(cut, 5) == 1);
            assert(lookup(cut, sizeof cut) == 0);
            assert(lookup(cut, 4) == 0);
            assert(oil_tail(cut, 8, 8, cut + 6, 2) == 1);
            assert(oil_tail(cut, 8, 8, cut + 6, 1) == 0);
            assert(oil_tail(cut, 8, 7, cut + 6, 2) == 0);
            assert(oil_empty(NULL, 0) == 1);
            assert(oil_tail(NULL, 0, 0, NULL, 0) == 1);
            assert(oil_tail(NULL, 0, 0, NULL, 1) == 0);
            // The body of present always returns true. Rejections here must
            // come from the ABI guard, even if the body never reads a byte.
            assert(oil_present(cut, sizeof cut) == 1);
            assert(oil_present(NULL, 1) == 0);
            assert(oil_present(cut, SIZE_MAX) == 0);
            assert(oil_present(cut, (size_t)PTRDIFF_MAX + 1) == 0);
            assert(oil_present((const uint8_t *)UINTPTR_MAX, 1) == 0);
            assert(oil_only_c() == 2);
            uint8_t bytes[256];
            for (size_t i = 0; i < sizeof bytes; i++) bytes[i] = (uint8_t)i;
            for (size_t i = 0; i < sizeof bytes; i++)
                assert(oil_sample_at(i, bytes, sizeof bytes, 999) == i);
            assert(oil_sample_at(256, bytes, sizeof bytes, 999) == 999);
            assert(oil_sample_at(UINT64_MAX, bytes, sizeof bytes, UINT64_MAX) == UINT64_MAX);
            assert(oil_sample_at(0, NULL, 0, 999) == 999);
        }
    "#,
    )
    .unwrap();
    let exe = d.path().join("caller");
    run(Command::new("clang")
        .args(["-std=c11", "-Wall", "-Wextra", "-Werror"])
        .arg(&caller)
        .arg(&object)
        .arg("-o")
        .arg(&exe));
    run(&mut Command::new(exe));
    run(&mut build(&src, "wasm", &wasm));
    run(Command::new("node")
        .args([
            "-e",
            r#"
        const assert = require("node:assert/strict");
        const mod = new WebAssembly.Module(require("node:fs").readFileSync(process.argv[1]));
        const exported = WebAssembly.Module.exports(mod).filter(e => e.kind === "function");
        assert.deepEqual(exported.map(e => e.name), ["sample"]);
        assert.equal(new WebAssembly.Instance(mod).exports.sample(), 1n);
    "#,
        ])
        .arg(&wasm));
    fs::write(&src, "export native fn length(text:bytes)->u64{len(text)}").unwrap();
    run(&mut build(&src, "object", &d.path().join("only.o")));
    reject(
        &mut build(&src, "wasm", &d.path().join("only.wasm")),
        "E050",
    );
    fs::write(&src, "export fn length(text:bytes)->u64{len(text)}").unwrap();
    reject(&mut build(&src, "wasm", &wasm), "E012");
}

#[test]
fn invalid_exports_leave_source_and_prior_output_intact() {
    let d = tempdir().unwrap();
    let src = d.path().join("main.oil");
    let helper = d.path().join("helper.oil");
    let output = d.path().join("previous output");
    let dep = "export fn valid(x:u64)->u64{x}";
    fs::write(&output, b"keep this file").unwrap();
    fs::write(&helper, dep).unwrap();
    for target in ["header", "object"] {
        for (source, code) in [
            ("fn main()->unit{}", "E050"),
            ("export fn limited(x:u8)->u64{x}", "E012"),
            ("export fn span(x:bytes)->u64{len(x)}", "E012"),
            ("export native fn read(x:u8)->u64{x}", "E012"),
            ("export native fn f(x:bytes)->u8[1..=3]{1}", "E012"),
            ("export native fn f(x:bytes)->bytes{x}", "E012"),
            (
                "export native fn f(x:bytes)->bool needs{stdout}{print(x);true}",
                "E012",
            ),
            ("export native fn f(x:bytes)->u64{at(x,0)}", "E042"),
            ("export fn invalid(x:bool)->bool{x}", "E012"),
            ("export fn show()->u64 needs{stdout}{print(42);1}", "E012"),
            ("export fn invalid()->bytes{\"text\"}", "E012"),
            ("export fn unchecked(x:u64)->u64{x+1}", "E040"),
            (
                "export fn ok_export()->u64{0} fn bad(n:u64)->u64{42/n}",
                "E041",
            ),
        ] {
            fs::write(&src, source).unwrap();
            reject(&mut build(&src, target, &output), code);
            assert_eq!(fs::read(&output).unwrap(), b"keep this file");
        }
        let source = "use helper; fn main()->unit{}";
        fs::write(&src, source).unwrap();
        reject(&mut build(&src, target, &src), "would overwrite");
        reject(&mut build(&src, target, &helper), "would overwrite");
        reject(
            build(&src, target, &output).args(["--host", "missing.h"]),
            "E091",
        );
        reject(build(&src, target, &output).args(["--lib", "m"]), "E091");
        reject(
            build(&src, target, &output).args(["--target", "native"]),
            "E000",
        );
        assert_eq!(fs::read_to_string(&src).unwrap(), source);
        assert_eq!(fs::read_to_string(&helper).unwrap(), dep);
        assert_eq!(fs::read(&output).unwrap(), b"keep this file");
    }
}

#[test]
fn profile_commands_link_the_documented_example() {
    let desc: Value = serde_json::from_slice(&run(Command::new(OIL).arg("describe"))).unwrap();
    let profile: Value =
        serde_json::from_str(include_str!("../bootstrap/agent/profile/language.json")).unwrap();
    let exports = &profile["drivers"]["rust"]["nativeExports"];
    assert_eq!(desc["profile"], "reference");
    assert_eq!(exports["abi"], "oil.c.v1");
    assert_eq!(exports["prefix"], "oil_");
    assert_eq!(exports["borrowedBytes"], true);
    for k in ["abi", "prefix", "borrowedBytes"] {
        assert_eq!(desc["targets"]["object"][k], exports[k]);
    }
    assert_eq!(desc["targets"]["object"]["pic"], true);
    assert_eq!(desc["targets"]["header"]["abi"], exports["abi"]);
    let d = tempdir().unwrap();
    let object = d.path().join("cut.o");
    let header = d.path().join("cut.h");
    for (key, path) in [("objectArgs", &object), ("headerArgs", &header)] {
        let mut cmd = Command::new(OIL);
        for arg in exports[key].as_array().unwrap() {
            cmd.arg(match arg.as_str().unwrap() {
                "{source}" => Path::new("examples/cut.oil"),
                "{output}" => path,
                other => Path::new(other),
            });
        }
        run(&mut cmd);
    }
    let exe = d.path().join("demo");
    run(Command::new("clang")
        .args(["-std=c11", "-Wall", "-Wextra", "-Werror", "-I"])
        .arg(d.path())
        .arg("examples/cut.c")
        .arg(&object)
        .arg("-o")
        .arg(&exe));
    assert_eq!(run(&mut Command::new(exe)), b"132\n");

    #[cfg(target_os = "linux")]
    {
        let library = d.path().join("libcut.so");
        run(Command::new("clang")
            .args(["-shared", "-Wl,-z,defs", "-o"])
            .arg(&library)
            .arg(&object));
        assert_eq!(
            run(Command::new("python3")
                .args(["-B", "examples/cut.py"])
                .arg(&library)),
            b"132\n"
        );
    }
}
