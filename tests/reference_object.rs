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
fn section_collection_is_an_option_only_on_linux_native_builds() {
    let d = tempdir().unwrap();
    let src = d.path().join("program.oil");
    let out = d.path().join("old");
    fs::write(&src, "export fn value()->u64{42} fn main()->unit{}").unwrap();
    fs::write(&out, b"prior output").unwrap();
    for target in ["header", "object", "wasm", "native"] {
        if target == "native" && cfg!(target_os = "linux") {
            continue;
        }
        reject(
            build(&src, target, &out).arg("--gc-sections"),
            "requires a Linux native executable",
        );
    }
    reject(
        build(&src, "native", &out).args(["--gc-sections", "--gc-sections"]),
        "duplicate --gc-sections",
    );
    reject(
        Command::new(OIL).arg("run").arg(&src).arg("--gc-sections"),
        "E000",
    );
    assert_eq!(fs::read(&out).unwrap(), b"prior output");

    let desc: Value = serde_json::from_slice(&run(Command::new(OIL).arg("describe"))).unwrap();
    let profile: Value =
        serde_json::from_str(include_str!("../bootstrap/agent/profile/language.json")).unwrap();
    let linux = &profile["drivers"]["rust"]["linuxBuild"];
    let native = &desc["targets"]["native"];
    let object = &desc["targets"]["object"];
    assert_eq!(native["gcSections"], cfg!(target_os = "linux"));
    assert_eq!(object["separateSections"], cfg!(target_os = "linux"));
    if cfg!(target_os = "linux") {
        assert_eq!(linux["objectSeparateSections"], object["separateSections"]);
        assert_eq!(linux["nativeGcSectionsFlag"], native["gcSectionsFlag"]);
        assert_eq!(native["gcSectionsFlag"], "--gc-sections");
    } else {
        assert!(native["gcSectionsFlag"].is_null());
    }
}

#[cfg(target_os = "linux")]
#[test]
fn linux_object_consumers_choose_which_exports_to_keep() {
    let d = tempdir().unwrap();
    let src = d.path().join("module.oil");
    let obj = d.path().join("module.o");
    fs::write(
        &src,
        "export fn needed()->u64{42} export native fn other()->u64{13}",
    )
    .unwrap();
    run(&mut build(&src, "object", &obj));
    let sections = run(Command::new("objdump").arg("-h").arg(&obj));
    let sections = std::str::from_utf8(&sections).unwrap();
    assert!(sections.contains(".text.oil_needed") && sections.contains(".text.oil_other"));
    let lib = d.path().join("module.so");
    run(Command::new("clang")
        .args(["-shared", "-Wl,-z,defs"])
        .arg(&obj)
        .arg("-o")
        .arg(&lib));
    let symbols = run(Command::new("nm").args(["-D", "--defined-only"]).arg(lib));
    let symbols = std::str::from_utf8(&symbols).unwrap();
    assert!(symbols.contains("oil_needed") && symbols.contains("oil_other"));
    let main = d.path().join("main.c");
    fs::write(&main, "#include <stdint.h>\nuint64_t oil_needed(void);\nint main(void){return oil_needed()!=42;}\n").unwrap();
    let exe = d.path().join("client");
    run(Command::new("clang")
        .arg("-Wl,--gc-sections")
        .arg(main)
        .arg(obj)
        .arg("-o")
        .arg(&exe));
    run(&mut Command::new(&exe));
    let symbols = run(Command::new("nm").arg("--defined-only").arg(exe));
    let symbols = std::str::from_utf8(&symbols).unwrap();
    assert!(symbols.contains("oil_needed") && !symbols.contains("oil_other"));
}

#[cfg(target_os = "linux")]
#[test]
fn opt_in_link_keeps_host_constructors_and_default_link_stays_unchanged() {
    let d = tempdir().unwrap();
    let src = d.path().join("app.oil");
    let header = d.path().join("helpers.h");
    fs::write(&src, "extern fn value()->u64 needs{native}; fn main()->unit needs{native,stdout}{print(value())}").unwrap();
    fs::write(
        &header,
        r#"
        volatile o_num installed;
        volatile o_num extra_data = 17;
        o_num extra_function(void) { return extra_data; }
        __attribute__((constructor)) static void on_load(void) { installed = 42; }
        static o_num o_value(void) { return installed; }
    "#,
    )
    .unwrap();
    for (name, flags) in [
        ("default", vec![]),
        ("implicit", vec!["--gc-sections"]),
        ("explicit", vec!["--target", "native", "--gc-sections"]),
    ] {
        let exe = d.path().join(name);
        run(Command::new(OIL)
            .arg("build")
            .arg(&src)
            .args(flags)
            .arg("--host")
            .arg(&header)
            .args(["--lib", "m", "-o"])
            .arg(&exe));
        assert_eq!(run(&mut Command::new(&exe)), b"42\n");
        let symbols = run(Command::new("nm").arg("--defined-only").arg(exe));
        let symbols = std::str::from_utf8(&symbols).unwrap();
        assert_eq!(symbols.contains("extra_function"), name == "default");
        assert_eq!(symbols.contains("extra_data"), name == "default");
        assert!(symbols.contains("installed"));
    }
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
fn native_records_are_named_per_export_and_preserve_the_caller_buffer_on_error() {
    let d = tempdir().unwrap();
    let src = d.path().join("record.oil");
    let object = d.path().join("record.o");
    let wasm = d.path().join("record.wasm");
    fs::write(
        d.path().join("values.oil"),
        r#"
        record Fields(class:u64, slots:bool, template:u16[1..=25], signals:u8);
        export native fn batch(result:bytes,result_size:u64,value:bytes)->Fields {
            Fields(result_size,equal(result,value),25,255)
        }
        export native fn defaults()->Fields { Fields(0,false,1,0) }
        "#,
    )
    .unwrap();
    fs::write(
        &src,
        r#"
        use values;
        export fn result_batch()->u64 { batch("x", 99, "x").class }
        fn main()->unit needs{stdout}{ print(defaults().template) }
        "#,
    )
    .unwrap();
    run(&mut build(&src, "header", &d.path().join("record.h")));
    run(&mut build(&src, "object", &object));
    assert_eq!(run(Command::new(OIL).arg("run").arg(&src)), b"1\n");

    // Another module may use the same Oil type name with a different layout.
    let more = d.path().join("more.oil");
    fs::write(
        &more,
        "record Fields(n:u8[1..=2]); export native fn fixed()->Fields{Fields(2)}",
    )
    .unwrap();
    run(&mut build(&more, "header", &d.path().join("more.h")));
    run(&mut build(&more, "object", &d.path().join("more.o")));
    reject(&mut build(&more, "wasm", &wasm), "E050");
    let caller = d.path().join("record.cpp");
    fs::write(
        &caller,
        r#"
        #include "record.h"
        #include "record.h"
        #include "more.h"
        #include <cassert>
        #include <cstring>
        #include <type_traits>
        int main() {
            using Result = oilc_result_batch;
            static_assert(std::is_standard_layout_v<Result>);
            static_assert(sizeof(Result) == sizeof(uint64_t)*4);
            static_assert(offsetof(Result,field_class)==0);
            static_assert(offsetof(Result,field_slots)==8);
            static_assert(offsetof(Result,field_template)==16);
            static_assert(offsetof(Result,field_signals)==24);
            uint64_t (*call)(const uint8_t*,size_t,uint64_t,const uint8_t*,size_t,
                             Result*,size_t) = oil_batch;
            oilc_result_defaults defaults;
            oilc_result_fixed fixed;
            assert(oil_defaults(&defaults,sizeof defaults)==1);
            assert(!defaults.field_slots && defaults.field_template==1);
            assert(oil_fixed(&fixed,sizeof fixed)==1 && fixed.field_n==2);
            assert(oil_result_batch()==99);
            struct Box { uint64_t before; Result output; uint64_t after; };
            Box box{42,{},42};
            Result *r = &box.output;
            const uint8_t bytes[] = {0,0xff,'x'};
            const size_t n = sizeof *r;
            assert(call(bytes,3,UINT64_MAX,bytes,3,r,n)==1);
            assert(r->field_class==UINT64_MAX && r->field_slots==1);
            assert(r->field_template==25 && r->field_signals==255);
            assert(call(nullptr,0,0,bytes,1,r,n)==1 && r->field_slots==0);
            assert(call(nullptr,0,0,nullptr,0,r,n)==1 && r->field_slots==1);
            // Touching endpoints are legal. A single shared byte is not.
            const auto *data = reinterpret_cast<const uint8_t*>(&box);
            assert(call(data,8,42,data+n+8,8,r,n)==1 && r->field_slots==1);
            const Box original = box;
            assert(call(data,9,7,bytes,3,r,n)==0);
            assert(call(bytes,3,7,data+n+7,2,r,n)==0);
            assert(call(nullptr,1,7,bytes,3,r,n)==0);
            assert(call(bytes,1,7,nullptr,1,r,n)==0);
            assert(call(bytes,SIZE_MAX,7,bytes,3,r,n)==0);
            assert(call(bytes,3,7,bytes,3,nullptr,n)==0);
            assert(call(bytes,3,7,bytes,3,r,0)==0);
            assert(call(bytes,3,7,bytes,3,r,n-1)==0);
            assert(call(bytes,3,7,bytes,3,r,n+1)==0);
            assert(call(bytes,3,7,bytes,3,r,SIZE_MAX)==0);
            auto *misaligned = reinterpret_cast<Result*>(reinterpret_cast<uint8_t*>(r)+1);
            assert(call(bytes,3,7,bytes,3,misaligned,n)==0);
            auto *wrap = reinterpret_cast<Result*>(UINTPTR_MAX - (alignof(Result)-1));
            assert(call(bytes,3,7,bytes,3,wrap,n)==0);
            assert(std::memcmp(&box, &original, sizeof box)==0);
        }
        "#,
    )
    .unwrap();
    let exe = d.path().join("caller");
    run(Command::new("clang++")
        .args(["-std=c++17", "-Wall", "-Wextra", "-Werror"])
        .arg(&caller)
        .arg(&object)
        .arg(d.path().join("more.o"))
        .arg("-o")
        .arg(&exe));
    run(&mut Command::new(exe));

    run(&mut build(&src, "wasm", &wasm));
    run(Command::new("node").args(["-e",r#"
        const assert=require("node:assert/strict");
        const mod=new WebAssembly.Module(require("node:fs").readFileSync(process.argv[1]));
        const exports_=new WebAssembly.Instance(mod).exports;
        assert.deepEqual(Object.keys(exports_).filter(k=>typeof exports_[k]==="function"),["result_batch"]);
        assert.equal(exports_.result_batch(),99n);
    "#]).arg(&wasm));
}

#[test]
fn flat_record_outputs_are_not_limited_to_eight_fields() {
    let d = tempdir().unwrap();
    let src = d.path().join("wide.oil");
    let object = d.path().join("wide.o");
    let row = (0..24)
        .map(|i| format!("c{i}:u64"))
        .collect::<Vec<_>>()
        .join(",");
    let values = (0..24)
        .map(|i| format!("wrap_add(start,{i})"))
        .collect::<Vec<_>>()
        .join(",");
    fs::write(
        &src,
        format!("record Wide({row}); export native fn wide(start:u64)->Wide{{Wide({values})}}"),
    )
    .unwrap();
    run(&mut build(&src, "header", &d.path().join("wide.h")));
    run(&mut build(&src, "object", &object));
    let caller = d.path().join("wide.c");
    fs::write(
        &caller,
        r#"
        #include "wide.h"
        #include <assert.h>
        int main(void){
            oilc_result_wide row;
            assert(sizeof row == 24*sizeof(uint64_t));
            assert(oil_wide(UINT64_MAX,&row,sizeof row)==1);
            assert(row.field_c0==UINT64_MAX && row.field_c1==0 && row.field_c23==22);
        }
    "#,
    )
    .unwrap();
    let exe = d.path().join("wide");
    run(Command::new("clang")
        .args(["-std=c11", "-Wall", "-Wextra", "-Werror"])
        .arg(&caller)
        .arg(&object)
        .arg("-o")
        .arg(&exe));
    run(&mut Command::new(exe));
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
            ("record R(x:u64); export fn ordinary()->R{R(1)}", "E012"),
            ("record R(x:u64); export native fn input(r:R)->R{r}", "E012"),
            (
                "record R(x:u64); export native fn limited(x:u8)->R{R(x)}",
                "E012",
            ),
            (
                "record R(x:u64); export native fn noisy()->R needs{stdout}{print(1);R(1)}",
                "E012",
            ),
            (
                "record R(x:option<u64>); export native fn maybe()->R{R(none)}",
                "E012",
            ),
            (
                "record R(x:option<bytes>); export native fn borrow(b:bytes)->R{R(some(b))}",
                "E012",
            ),
            (
                "record R(x:option<bool>); export native fn flag()->R{R(some(true))}",
                "E012",
            ),
            (
                "record R(x:bytes); export native fn borrow(b:bytes)->R{R(b)}",
                "E002",
            ),
            (
                "record R(x:u64); record T(x:R); export native fn nested()->T{T(R(1))}",
                "E002",
            ),
            (
                "record R(x:u8); export native fn too_big()->R{R(256)}",
                "E020",
            ),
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
fn profile_commands_link_the_documented_examples() {
    let desc: Value = serde_json::from_slice(&run(Command::new(OIL).arg("describe"))).unwrap();
    let profile: Value =
        serde_json::from_str(include_str!("../bootstrap/agent/profile/language.json")).unwrap();
    let exports = &profile["drivers"]["rust"]["nativeExports"];
    assert_eq!(desc["profile"], "reference");
    assert_eq!(exports["abi"], "oil.c.v1");
    assert_eq!(exports["prefix"], "oil_");
    assert_eq!(exports["borrowedBytes"], true);
    assert_eq!(exports["recordResults"], true);
    assert_eq!(exports["binary32"]["module"], "lib/float32.oil");
    for k in [
        "abi",
        "prefix",
        "borrowedBytes",
        "recordResults",
        "binary32",
    ] {
        assert_eq!(desc["targets"]["object"][k], exports[k]);
    }
    assert_eq!(desc["targets"]["object"]["pic"], true);
    assert_eq!(desc["targets"]["header"]["abi"], exports["abi"]);
    assert_eq!(desc["targets"]["header"]["recordResults"], true);
    assert_eq!(
        desc["targets"]["object"]["record"]["typePrefix"],
        "oilc_result_"
    );
    assert_eq!(desc["targets"]["object"]["record"]["fieldPrefix"], "field_");
    check_example(exports, "examples/cut.oil", "cut", b"132\n");
    check_example(
        exports,
        "examples/surface.oil",
        "surface",
        b"24 80 143 260 1\n",
    );
    check_example(exports, "lib/camera.oil", "float32", b"0.15625\n");
}

fn check_example(exports: &Value, source: &str, caller: &str, expected: &[u8]) {
    let d = tempdir().unwrap();
    let src = Path::new("examples").join(caller);
    let oil = Path::new(source);
    let example = oil.file_stem().unwrap().to_str().unwrap();
    let object = d.path().join(format!("{example}.o"));
    let header = d.path().join(format!("{example}.h"));
    run(Command::new(OIL).arg("test").arg(oil));
    for (key, path) in [("objectArgs", &object), ("headerArgs", &header)] {
        let mut cmd = Command::new(OIL);
        for arg in exports[key].as_array().unwrap() {
            cmd.arg(match arg.as_str().unwrap() {
                "{source}" => oil,
                "{output}" => path,
                other => Path::new(other),
            });
        }
        run(&mut cmd);
    }
    for (compiler, standard, suffix) in
        [("clang", "-std=c11", "c"), ("clang++", "-std=c++17", "cpp")]
    {
        let caller = d.path().join(format!("{example}.{suffix}"));
        fs::copy(src.with_extension("c"), &caller).unwrap();
        let exe = d.path().join("demo");
        run(Command::new(compiler)
            .args([standard, "-Wall", "-Wextra", "-Werror"])
            .arg(&caller)
            .arg(&object)
            .arg("-o")
            .arg(&exe));
        assert_eq!(run(&mut Command::new(exe)), expected);
    }

    #[cfg(target_os = "linux")]
    {
        let library = d.path().join(format!("lib{example}.so"));
        run(Command::new("clang")
            .args(["-shared", "-Wl,-z,defs", "-o"])
            .arg(&library)
            .arg(&object));
        assert_eq!(
            run(Command::new("python3")
                .arg("-B")
                .arg(src.with_extension("py"))
                .arg(&library)),
            expected
        );
    }
}
