#[cfg(target_arch = "wasm32")]
mod browser;
pub mod check;
pub mod emit;
pub mod eval;
pub mod format;
pub mod syntax;
use serde_json::{Value, json};
use syntax::Error;

pub fn describe() -> Value {
    let ops = check::BUILTINS
        .iter()
        .map(|b| {
            let args = b.args.iter().map(ToString::to_string).collect::<Vec<_>>();
            let needs = b.needs();
            json!({"name":b.name, "args":args, "returns":b.result.to_string(), "needs":needs})
        })
        .collect::<Vec<_>>();
    json!({
        "schema":"oil.language.v1", "version":env!("CARGO_PKG_VERSION"),
        "targets": {
            "native": {"entry": "main", "default": true, "gcSections": cfg!(target_os = "linux"),
                       "gcSectionsFlag": cfg!(target_os = "linux").then_some("--gc-sections")},
            "wasm": {"entry": "export fn"},
            "object": {"entries": ["export fn", "export native fn"], "abi": "oil.c.v1", "prefix": "oil_",
                       "scalar": "uint64_t", "returns": "uint64_t", "boolean": [0,1], "pic": true,
                       "separateSections": cfg!(target_os = "linux"),
                       "borrowedBytes": true, "byteArgs": ["const uint8_t *","size_t"], "invalidSpan": 0,
                       "binary32": {"module": "lib/float32.oil", "representation": "u32",
                           "nativeForwarders": ["f32_native_add", "f32_native_sub", "f32_native_mul", "f32_native_div"],
                           "hardware": "clang-linux-x86_64-sse2", "fallback": "integer"},
                       "recordResults": true, "record": {"typePrefix": "oilc_result_", "fieldPrefix": "field_",
                           "fieldType": "uint64_t", "order": "declaration", "size": "exactBytes",
                           "success": 1, "failure": 0}},
            "header": {"entries": ["export fn", "export native fn"], "abi": "oil.c.v1", "languages": ["C","C++"], "recordResults": true}
        },
        "builtins": ops,
        "special":[
            "An export fn takes unrestricted u64 values and returns a number or bool. An export native fn may also borrow bytes for the duration of a C call. With byte inputs a scalar return range must include zero. Both are pure. Only export fn creates a Wasm export.",
            "An export native fn may return a flat record of unsigned integers and booleans. Append a separate writable oilc_result_NAME pointer and its exact size in bytes. The C function returns 1 after writing the result, or 0 without writing on a detected invalid argument.",
            "private fn declares a function visible only in its source file. Only private functions in different files may share a name. main cannot be private.",
            "print(bytes|u64|bool) -> unit needs { stdout }",
            "write(bytes|u64|bool) -> unit needs { stdout }",
            "http_serve(port: u64[0..=65535], handler: named fn(request) -> response) -> result needs { network } plus all handler effects. The handler cannot declare network.",
            "with data = read(path, limit) { result } -> result needs { fs }",
            "while bool { unit } -> unit",
            "break and continue are unit statements in the nearest for or while body. They cannot cross a fold or pending operands.",
            "at(bytes, proven_index) -> u64[0..=255]",
            "option<u64>, option<bool> and option<bytes> hold some(value) or none. Supply an option return, parameter, record field, annotated local or fold state for none. Match some(x) and none once each in either order.",
            "Folding an option<bytes> or a record containing one requires range() or bytes(). Options stay inside Oil functions and cannot be exported or used with try.",
            "eval reads and writes options as none or some(value). Record JSON uses those strings for option fields. For bytes, eval uses a JSON string or a JSON byte array for non-UTF-8 data.",
            "u8, u16 and u32 are checked u64 ranges. Parameters, returns, let bindings and record fields may narrow them further, as in u8[1..=255].",
            "Declare const WORD: u64 = 4; before functions. Initializers and unsigned range bounds accept earlier constants, decimal literals, parentheses and | ^ & + - * / %. Every intermediate must fit u64. A constant read has its exact value.",
            "The module limit is 2048 constants. An expression permits 512 pending operators and open parentheses combined. Check reports give constant values as decimal strings.",
            "Direct comparisons such as if row.count > 0 or if LIMIT > row.count refine that local's field inside the branch.",
            "record Point(x: u64, y: u64); accepts Point(1, 2) or Point(y: 2, x: 1). Point(y: 2, ..p) copies all other fields from a Point. Evaluate each labeled override once in written order, then the final base once.",
            "Records with option fields use up to eight words. Each option counts as two words toward the record, 16 parameter words and 64 live slots. Given record Item(name: option<bytes>, id: u64); use Item(name: none, ..old) to clear the name.",
            "enum Choice { Count(u64), Ready(bool) } declares a nominal type with one u64 or bool per variant",
            "match Choice.Count(42) { Choice.Count(n) if n != 0 { 84 / n } _ { 0 } } evaluates the subject once and tests the selected variant's bool guards in order until one succeeds. Each variant needs an unguarded arm unless a final _ { ... } covers the remaining cases.",
            "An enum wildcard can stand alone. It binds nothing, takes no guard and cannot follow complete coverage. Options and results require both named arms."
        ],
        "sources":{
            "lines()":"bytes / stdin, optional second binding for a one-based line number", "json_lines()":"json / stdin", "walk()":"entry / fs",
            "range(u64)":"u64", "bytes(bytes)":"u64[0..=255]"
        },
        "profile":"reference", "guide":include_str!("../llms-reference.txt")
    })
}
pub fn diagnostic(src: &str, err: &Error) -> Value {
    let prefix = &src[..err.at];
    let line = prefix.bytes().filter(|&b| b == b'\n').count() + 1;
    let column = prefix.rsplit('\n').next().unwrap().chars().count() + 1;
    json!({"code":err.code,"message":err.message,"help":err.help,"byte":err.at,"line":line,"column":column})
}
pub fn report(src: &str, cache: &mut check::Cache, summary: bool) -> Value {
    report_parsed(src, syntax::parse(src), cache, summary)
}
pub fn report_parsed(
    src: &str,
    parsed: syntax::Result<syntax::Module>,
    cache: &mut check::Cache,
    summary: bool,
) -> Value {
    let result = parsed.and_then(|fs| Ok((check::check(&fs, cache)?, fs)));
    match result {
        Ok((checked, fs)) => {
            if summary {
                return json!({"schema":"oil.check.v1","ok":true,"count":fs.len(),
                    "reused":checked.reused,"diagnostics":[]});
            }
            let members = |items: &[(String, syntax::Type)]| {
                items
                    .iter()
                    .map(|(name, t)| json!({"name":name,"type":fs.type_name(*t)}))
                    .collect::<Vec<_>>()
            };
            // Preserve all 64 bits through JSON.parse in the Wasm client.
            let constants = fs
                .constants
                .iter()
                .map(|c| json!({"name":c.name,"byte":c.at,"type":c.ty.to_string(),"value":c.value.to_string()}))
                .collect::<Vec<_>>();
            let records = fs
                .records
                .iter()
                .map(|r| json!({"name":r.name,"fields":members(&r.fields)}))
                .collect::<Vec<_>>();
            let enums = fs
                .enums
                .iter()
                .map(|e| json!({"name":e.name,"variants":members(&e.variants)}))
                .collect::<Vec<_>>();
            let defs = fs
                .iter()
                .map(|f| {
                    let params = f
                        .params
                        .iter()
                        .map(|(n, t)| json!({"name":n,"type":fs.type_name(*t)}))
                        .collect::<Vec<_>>();
                    json!({"name":f.name,"byte":f.at,"private":f.private,"export":f.export,"nativeExport":f.native_export,"external":f.external,"params":params,
                    "returns":fs.type_name(f.ret),"needs":f.needs,"calls":f.calls,
                    "hash":checked.hashes[f.symbol().as_ref()].to_hex().as_str()})
                })
                .collect::<Vec<_>>();
            json!({"schema":"oil.check.v1","ok":true,"reused":checked.reused,"constants":constants,"records":records,
                "enums":enums,"definitions":defs,"diagnostics":[]})
        }
        Err(err) => {
            json!({"schema":"oil.check.v1","ok":false,"diagnostics":[diagnostic(src,&err)]})
        }
    }
}
