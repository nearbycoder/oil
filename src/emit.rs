mod binary32;
use crate::syntax::*;
use std::{collections::BTreeMap, fmt::Write};

fn ty(t: Type) -> String {
    match t {
        Type::Record(id) => return format!("row_{id}"),
        Type::Enum(id) => return format!("sum_{id}"),
        Type::Num(..) | Type::Narrow(..) => "o_num",
        Type::Bool => "o_bool",
        Type::Bytes => "o_bytes",
        Type::Unit => "o_unit",
        Type::Entry => "o_entry",
        Type::Outcome => "o_result",
        // Reserve oil_* for exported symbols and o_* for native helpers.
        Type::Optional(OptionPayload::Number(..)) => "row_option_num",
        Type::Optional(OptionPayload::Bool) => "row_option_bool",
        Type::Optional(OptionPayload::Bytes) => "row_option_bytes",
        Type::Json => "o_json",
        Type::Request => "o_http_request_t",
        Type::Response => "o_http_response_t",
    }
    .into()
}
pub struct Output {
    pub source: String,
    pub json: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Target {
    Native,
    Wasm,
    Object,
    Header,
}

// Share one declaration between the object and the header. A separate C type
// per symbol avoids collisions between modules that both declare e.g. Point.
// Keep this prefix disjoint from every oil_NAME function, including names
// beginning with "result_". Field names may be keywords in either C or C++.
fn result_type(out: &mut String, name: &str, record: &Record) -> String {
    let tag = format!("oilc_result_{name}");
    writeln!(out, "typedef struct {tag} {{").unwrap();
    for (field, _) in &record.fields {
        writeln!(out, "    uint64_t field_{field};").unwrap();
    }
    writeln!(out, "}} {tag};").unwrap();
    tag
}

// Keep the private o_num, o_bool and o_bytes representations behind wrappers.
// In particular, unsigned long long need not be the platform's uint64_t.
fn c_exports(fs: &Module, header: bool, binary: &binary32::Plan) -> String {
    let mut out = String::new();
    if header {
        out.push_str("/* Oil C ABI v1. Byte spans must be readable throughout the call. */\n#pragma once\n#include <stdint.h>\n#include <stddef.h>\n#ifdef __cplusplus\nextern \"C\" {\n#endif\n");
    }
    for f in fs.iter().filter(|f| f.export) {
        let mut params = Vec::new();
        let mut args = Vec::new();
        let mut guards = String::new();
        let record = if let Type::Record(id) = f.ret {
            let row = &fs.records[id];
            if header {
                out.push_str("/* Pass separate writable storage and its exact sizeof. Returns 1 on success, 0 without writing on invalid spans or storage parameters. */\n");
            }
            let tag = result_type(&mut out, &f.name, row);
            writeln!(guards, "if (!result || result_size != sizeof(*result) || (uintptr_t)result % _Alignof({tag}) || (uintptr_t)result > UINTPTR_MAX - sizeof(*result)) return 0;").unwrap();
            Some((tag, row))
        } else {
            None
        };
        for (name, t) in &f.params {
            if *t == Type::Bytes {
                // Use disjoint prefixes so a subsequent parameter named
                // "text_len" cannot collide with the length of "text".
                params.push(format!("const uint8_t *arg_{name}"));
                params.push(format!("size_t len_{name}"));
                // The caller owns the storage. Reject impossible spans before
                // entering Oil and give empty spans a valid base for slicing.
                writeln!(guards, "if (len_{name} && (!arg_{name} || len_{name} > PTRDIFF_MAX || (uintptr_t)arg_{name} > UINTPTR_MAX - len_{name})) return 0;").unwrap();
                if record.is_some() {
                    // Both ends are representable after the preceding guards.
                    writeln!(guards, "if (len_{name} && (uintptr_t)arg_{name} < (uintptr_t)result + sizeof(*result) && (uintptr_t)result < (uintptr_t)arg_{name} + len_{name}) return 0;").unwrap();
                }
                args.push(format!("len_{name} ? (o_bytes){{ (const unsigned char *)arg_{name}, len_{name} }} : O_BYTES(\"\")"));
            } else {
                params.push(format!("uint64_t arg_{name}"));
                args.push(format!("arg_{name}"));
            }
        }
        if let Some((tag, _)) = &record {
            params.push(format!("{tag} *result"));
            params.push("size_t result_size".into());
        } else if params.is_empty() {
            params.push("void".to_string());
        }
        write!(out, "uint64_t oil_{}({})", f.name, params.join(", ")).unwrap();
        if header {
            out.push_str(";\n");
        } else {
            let args = args.join(", ");
            let symbol = f.symbol();
            let mut call = format!("f_{symbol}({args})");
            if binary.path(f) != binary32::Path::Integer {
                // One environment check around the entire computation, including
                // folds and private callees. Restore flags before publishing output.
                call = format!(
                    "({{ {} answer;
#ifdef O_BINARY32_SSE
    unsigned saved = _mm_getcsr();
    if (o_binary32_default(saved)) {{
        answer = b32_{symbol}({args});
        _mm_setcsr(saved);
    }} else
#endif
    {{ answer = {call}; }}
    answer; }})",
                    ty(f.ret)
                );
            }
            write!(out, " {{\n{guards}").unwrap();
            if let Some((_, row)) = record {
                // Evaluate once, then widen each output. The private record
                // may contain one-byte booleans and target-specific padding.
                writeln!(out, "{} value = {call};", ty(f.ret)).unwrap();
                for (field, _) in &row.fields {
                    writeln!(out, "result->field_{field} = value.m_{field};").unwrap();
                }
                out.push_str("return 1;\n}\n");
            } else {
                writeln!(out, "return {call};\n}}").unwrap();
            }
        }
    }
    if header {
        out.push_str("#ifdef __cplusplus\n}\n#endif\n");
    }
    out
}

pub fn generate(fs: &Module, wasm: bool) -> Result<Output> {
    generate_with_host(fs, wasm, None)
}
pub fn generate_with_host(fs: &Module, wasm: bool, host: Option<&str>) -> Result<Output> {
    generate_target(fs, if wasm { Target::Wasm } else { Target::Native }, host)
}

pub fn generate_target(fs: &Module, target: Target, host: Option<&str>) -> Result<Output> {
    let emit_types = crate::check::check_for_emit(fs)?;
    let executable = target == Target::Native;
    if !executable && host.is_some() {
        return Err(Error::new(
            0,
            "E091",
            "host headers require a native executable",
        ));
    }
    if executable && host.is_none() && fs.iter().any(|f| f.external) {
        return Err(Error::new(
            0,
            "E091",
            "native declarations require an explicit host header",
        ));
    }
    if !executable {
        if !fs
            .iter()
            .any(|f| f.export && (target != Target::Wasm || !f.native_export))
        {
            return Err(Error::new(
                0,
                "E050",
                if target == Target::Wasm {
                    "Wasm needs at least one 'export fn'"
                } else {
                    "C output needs at least one 'export fn' or 'export native fn'"
                },
            ));
        }
    } else if !fs.iter().any(|f| f.name == "main") {
        return Err(Error::new(
            0,
            "E050",
            "native executables need a main function",
        ));
    }
    if target == Target::Header {
        return Ok(Output {
            source: c_exports(fs, true, &binary32::Plan::default()),
            json: false,
        });
    }
    let functions = fs.iter().filter(|f| !f.external).collect();
    let binary = if target == Target::Object {
        binary32::Plan::new(fs, &functions)
    } else {
        binary32::Plan::default()
    };
    let binary_active = binary.active();
    let mut c = Emitter {
        emit_types,
        records: &fs.records,
        enums: &fs.enums,
        functions,
        binary: None,
        file: 0,
        json: false,
        serial: 0,
        loop_id: 0,
    };
    let mut prototypes = String::new();
    for payload in [
        OptionPayload::Number(0, u64::MAX),
        OptionPayload::Bool,
        OptionPayload::Bytes,
    ] {
        writeln!(
            prototypes,
            "typedef struct {{ {} value; o_bool absent; }} {};",
            ty(payload.ty()),
            ty(Type::Optional(payload))
        )
        .unwrap();
    }
    for id in 0..fs.enums.len() {
        writeln!(
            prototypes,
            "typedef struct {{ o_num tag, value; }} sum_{id};"
        )
        .unwrap();
    }
    for (id, r) in fs.records.iter().enumerate() {
        writeln!(prototypes, "typedef struct {{").unwrap();
        for (field, t) in &r.fields {
            writeln!(prototypes, "{} m_{field};", ty(*t)).unwrap()
        }
        writeln!(prototypes, "}} row_{id};").unwrap();
    }
    let mut bodies = String::new();
    for f in fs.iter() {
        if !executable
            && (!f.needs.is_empty()
                || f.params
                    .iter()
                    .any(|x| matches!(x.1, Type::Json | Type::Entry))
                || matches!(f.ret, Type::Entry | Type::Json))
        {
            // No such function can be reached from a pure scalar export.
            continue;
        }
        let mut params = f
            .params
            .iter()
            .map(|(name, t)| format!("{} v_{name}", ty(*t)))
            .collect::<Vec<_>>()
            .join(", ");
        if params.is_empty() {
            params.push_str("void")
        }
        if f.external {
            let args = f.params.iter().map(|(_, t)| ty(*t)).collect::<Vec<_>>();
            let types = if args.is_empty() {
                "void".to_owned()
            } else {
                args.join(", ")
            };
            writeln!(prototypes, "_Static_assert(__builtin_types_compatible_p(__typeof__(&o_{}), {} (*)({types})), \"Oil host signature mismatch for {}\");",f.name,ty(f.ret),f.name).unwrap();
            continue;
        }
        let path = binary.path(f);
        let attr = if target == Target::Wasm && f.export && !f.native_export {
            format!("__attribute__((export_name(\"{}\")))", f.name)
        } else if binary_active && path.arithmetic() {
            // Keep the integer recovery path out of an inlined arithmetic loop.
            "static O_BINARY32_RECOVERY".into()
        } else {
            "static".into()
        };
        let signature = format!("{attr} {} f_{}({params})", ty(f.ret), f.symbol());
        writeln!(prototypes, "{signature};").unwrap();
        c.file = f.file;
        writeln!(bodies, "{signature} {{ return {}; }}", c.expr(&f.body)).unwrap();
        if binary_active && path != binary32::Path::Integer {
            binary.emit(&mut c, f, &params, &mut prototypes, &mut bodies);
        }
    }
    let mut source = String::new();
    if executable {
        source.push_str("#define _GNU_SOURCE\n#include <dirent.h>\n#include <errno.h>\n#include <fcntl.h>\n#include <stdint.h>\n#include <stdio.h>\n#include <stdlib.h>\n#include <string.h>\n#include <sys/stat.h>\n#include <unistd.h>\n");
    } else if target == Target::Object {
        source.push_str("#include <stdint.h>\n#include <string.h>\n");
    }
    source.push_str(include_str!("../runtime/core.h"));
    source.push_str(include_str!("../runtime/http_types.h"));
    if binary_active {
        source.push_str(include_str!("../runtime/binary32.h"));
    }
    if executable {
        if c.json {
            source.push_str("#define O_JSON\n")
        }
        source.push_str(include_str!("../runtime/host.h"));
        // Jumps out of a read scope must free its owner. A walk can finish
        // with directories still open, before o_walk_next pops them.
        source.push_str(
            r#"
static void oil_release_read(unsigned char **owner) { free(*owner); }
static void oil_finish_walk(o_walk *it) {
    while (it->top) {
        o_dir *dir = it->top;
        it->top = dir->parent;
        if (closedir(dir->dir)) o_fail("could not close directory");
        free(dir);
    }
    o_walk_end(it);
}
// Both stdin iterators read ahead. After a break the next reader owns
// the unread bytes, even if it switches between lines and json_lines.
static o_lines oil_unread;
static o_lines oil_input(void) {
    if (!oil_unread.buf) return o_lines_start();
    o_lines it = oil_unread;
    oil_unread = (o_lines){0};
    return it;
}
static void oil_save_input(o_lines *it) {
    if (it->pos < it->end) {
        oil_unread = *it;
        *it = (o_lines){0};
    }
}
"#,
        );
        if fs.iter().any(|f| f.calls.contains("http_serve")) {
            source.push_str(include_str!("../runtime/http.h"));
        }
        if let Some(code) = host {
            writeln!(source, "\n{code}\n").unwrap();
        }
    }
    source.push_str(&prototypes);
    source.push_str(&bodies);
    if target == Target::Object {
        source.push_str(&c_exports(fs, false, &binary));
    }
    if executable {
        source.push_str("int main(int argc, char **argv) { o_arg_count = argc > 0 ? argc - 1 : 0; o_args = argv; static char buf[65536]; setvbuf(stdout,buf,_IOFBF,sizeof buf); int status = (int)f_main(); o_lines_end(&oil_unread); if (fflush(stdout) || ferror(stdout)) o_fail(\"stdout write failed\"); return status; }\n")
    }
    Ok(Output {
        source,
        json: c.json,
    })
}

struct Emitter<'a> {
    emit_types: BTreeMap<usize, Type>,
    records: &'a [Record],
    enums: &'a [EnumDef],
    functions: Defs<'a>,
    binary: Option<(&'a binary32::Plan, bool)>,
    file: usize,
    json: bool,
    serial: usize,
    loop_id: usize,
}

// Fuse a loop-invariant byte pattern with its input iterator only when skipping a
// nonmatch cannot discard work, effects or an accumulator update.
fn filter<'a>(item: &str, acc: Option<&str>, body: &'a Expr) -> Option<(&'a Expr, &'a Expr)> {
    let Kind::Block(stmts, tail) = &body.kind else {
        return None;
    };
    let Kind::If(test, yes, no) = &tail.kind else {
        return None;
    };
    let Kind::Call(name, args) = &test.kind else {
        return None;
    };
    if !stmts.is_empty()
        || name != "contains"
        || !matches!(&args[0].kind,Kind::Var(s) if s==item)
        || !match &args[1].kind {
            Kind::Bytes(_) => true,
            Kind::Var(s) => s != item && Some(s.as_str()) != acc,
            _ => false,
        }
    {
        return None;
    }
    match (acc, &no.kind) {
        (None, Kind::Unit) => (),
        (Some(state), Kind::Block(before, last))
            if before.is_empty() && matches!(&last.kind,Kind::Var(s) if s==state) => {}
        _ => return None,
    }
    Some((&args[1], yes))
}

impl Emitter<'_> {
    // Only the body establishes a target. In particular, the condition of
    // an inner while is emitted inside a C loop but can jump to an outer one.
    fn loop_body(&mut self, id: usize, body: &Expr) -> String {
        let outer = std::mem::replace(&mut self.loop_id, id);
        let body = self.expr(body);
        self.loop_id = outer;
        body
    }
    // Statement expressions sequence operands even where C leaves their order
    // unspecified. Every Oil identifier lives in its own prefixed namespace.
    fn expr(&mut self, e: &Expr) -> String {
        self.serial += 1;
        let id = self.serial;
        match &e.kind {
            Kind::Ascribe(_, x) => self.expr(x),
            Kind::Unit => "0".into(),
            Kind::Jump(Jump::Break) => format!("({{ goto done{}; 0; }})", self.loop_id),
            Kind::Jump(Jump::Continue) => format!("({{ goto next{}; 0; }})", self.loop_id),
            Kind::Num(n) => format!("{n}ULL"),
            Kind::Bool(b) => format!("((o_bool){})", *b as u8),
            Kind::Bytes(s) => {
                let mut text = String::from("O_BYTES(\"");
                for b in s.bytes() {
                    write!(text, "\\x{b:02x}").unwrap()
                }
                text.push_str("\")");
                text
            }
            Kind::Construct(record, args, base) => {
                // Save each complete field (including an option's tag and
                // payload) before evaluating the base, even for a full update.
                let fields = &self.records[*record].fields;
                let mut out = String::from("({ ");
                for (index, arg) in args {
                    let field_type = ty(fields[*index].1);
                    write!(out, "{field_type} a{id}_{index} = {}; ", self.expr(arg)).unwrap();
                }
                write!(out, "row_{record} r{id}").unwrap();
                if let Some(base) = base {
                    write!(out, " = {}", self.expr(base)).unwrap();
                }
                out.push_str("; ");
                for (index, _) in args {
                    let field = &fields[*index].0;
                    write!(out, "r{id}.m_{field} = a{id}_{index}; ").unwrap();
                }
                write!(out, "r{id}; }})").unwrap();
                out
            }
            Kind::Field(obj, key) => format!("({}).m_{key}", self.expr(obj)),
            Kind::Var(n) => {
                if n == "none"
                    && let Some(&t) = self.emit_types.get(&e.at)
                {
                    format!("(({}){{.absent = 1}})", ty(t))
                } else {
                    format!("v_{n}")
                }
            }
            Kind::Not(x) => format!("(!{})", self.expr(x)),
            Kind::Bin(op, l, r) => {
                let l = self.expr(l);
                let r = self.expr(r);
                if matches!(op.as_str(), "&&" | "||") {
                    format!("({l} {op} {r})")
                } else {
                    format!("({{ __auto_type lhs{id} = {l}; lhs{id} {op} {r}; }})")
                }
            }
            Kind::Variant(enum_id, tag, payload) => {
                format!("((sum_{enum_id}){{{tag}, {}}})", self.expr(payload))
            }
            Kind::EnumMatch(test, arms, wildcard) => {
                // Dispatch once. A missing case or a chain of failed guards
                // leaves the switch and reaches a single copy of the wildcard.
                let result = ty(self.emit_types[&e.at]);
                let mut out = format!(
                    "({{ __auto_type r{id} = {}; {result} m{id}; switch (r{id}.tag) {{ ",
                    self.expr(test)
                );
                let mut groups = BTreeMap::new();
                for arm in arms {
                    groups.entry(arm.variant).or_insert_with(Vec::new).push(arm);
                }
                for (tag, group) in groups {
                    write!(out, "case {tag}: ").unwrap();
                    for arm in group {
                        let payload = ty(self.enums[arm.enum_id].variants[tag].1);
                        write!(out, "{{ {payload} v_{} = r{id}.value; ", arm.binding).unwrap();
                        if let Some(guard) = &arm.guard {
                            write!(out, "if ({}) ", self.expr(guard)).unwrap();
                        }
                        write!(
                            out,
                            "{{ m{id} = {}; goto matched{id}; }} }} ",
                            self.expr(&arm.body)
                        )
                        .unwrap();
                    }
                    out.push_str("break; ");
                }
                out.push_str("} ");
                if let Some(arm) = wildcard {
                    write!(out, "m{id} = {}; ", self.expr(&arm.body)).unwrap();
                }
                write!(out, "matched{id}:; m{id}; }})").unwrap();
                out
            }
            Kind::Match(test, (ok, yes), (err, no)) => {
                format!(
                    "({{ o_result r{id} = {}; r{id}.ok ? ({{ o_num v_{ok}=r{id}.value; {}; }}) : ({{ o_num v_{err}=r{id}.value; {}; }}); }})",
                    self.expr(test),
                    self.expr(yes),
                    self.expr(no)
                )
            }
            Kind::Some(value) => {
                let t = ty(self.emit_types[&e.at]);
                format!("(({t}){{.value = {}}})", self.expr(value))
            }
            Kind::OptionMatch {
                subject,
                binding,
                some,
                none,
            } => {
                format!(
                    "({{ __auto_type r{id} = {}; r{id}.absent ? {} : ({{ __auto_type v_{binding} = r{id}.value; {}; }}); }})",
                    self.expr(subject),
                    self.expr(none),
                    self.expr(some)
                )
            }
            Kind::If(cond, yes, no) => format!(
                "({} ? {} : {})",
                self.expr(cond),
                self.expr(yes),
                self.expr(no)
            ),
            // C may assume an effect-free loop with a nonconstant controlling
            // expression terminates. Keep the Oil condition inside the loop.
            Kind::While(cond, body) => format!(
                "({{ for (;;) {{ if (!({})) break; {}; next{id}:; }} done{id}:; 0; }})",
                self.expr(cond),
                self.loop_body(id, body)
            ),
            Kind::Block(stmts, tail) => {
                let mut out = String::from("({\n");
                for (name, value) in stmts {
                    if let Some(name) = name {
                        write!(out, "__auto_type v_{name} = ").unwrap()
                    }
                    writeln!(out, "{};", self.expr(value)).unwrap();
                }
                writeln!(out, "{}; }})", self.expr(tail)).unwrap();
                out
            }
            Kind::Call(name, args) => {
                if name == "http_serve" {
                    let Kind::Var(handler) = &args[1].kind else {
                        unreachable!()
                    };
                    let handler = self.functions.get(self.file, handler).unwrap();
                    let snapshot = u8::from(!handler.needs.is_empty());
                    return format!(
                        "o_http_serve({}, (o_http_handler){{f_{}, {snapshot}}})",
                        self.expr(&args[0]),
                        handler.symbol()
                    );
                }
                if name == "get" || name == "string_or" {
                    self.json = true
                }
                let target = if let Some(f) = self.functions.get(self.file, name) {
                    let prefix = match self.binary {
                        Some((_, true)) => "raw",
                        Some((p, false)) if p.path(f) != binary32::Path::Integer => "b32",
                        _ => "f",
                    };
                    format!("{prefix}_{}", f.symbol())
                } else {
                    format!("o_{name}")
                };
                let mut s = String::from("({ ");
                let mut list = vec![];
                for (i, arg) in args.iter().enumerate() {
                    let temp = format!("a{id}_{i}");
                    write!(s, "__auto_type {temp} = {}; ", self.expr(arg)).unwrap();
                    list.push(temp)
                }
                write!(s, "{target}({}); }})", list.join(", ")).unwrap();
                s
            }
            Kind::Read {
                name,
                path,
                limit,
                body,
            } => {
                format!(
                    "({{ o_bytes path{id} = {}; o_num limit{id} = {};
                    unsigned char *owner{id} __attribute__((cleanup(oil_release_read))) = NULL;
                    o_result status{id} = o_read_file(path{id},limit{id},&owner{id});
                    if (status{id}.ok) {{
                        o_bytes v_{name} = {{owner{id}, status{id}.value}};
                        status{id} = {};
                    }}
                    status{id}; }})",
                    self.expr(path),
                    self.expr(limit),
                    self.expr(body)
                )
            }
            Kind::Loop {
                item,
                source,
                acc,
                body,
            } => {
                let mut s = String::from("({\n");
                let mut inner = body.as_ref();
                let (start, step, end) = match source {
                    Source::Range(n) | Source::Bytes(n) => {
                        let bytes = matches!(source, Source::Bytes(_));
                        let limit = if bytes {
                            format!("seq{id}.n")
                        } else {
                            format!("seq{id}")
                        };
                        let value = if bytes {
                            format!("seq{id}.p[i{id}]")
                        } else {
                            format!("i{id}")
                        };
                        (
                            format!("__auto_type seq{id} = {};", self.expr(n)),
                            format!(
                                "for (o_num i{id}=0; i{id} < {limit}; ++i{id}) {{ o_num v_{item} = {value};"
                            ),
                            String::new(),
                        )
                    }
                    _ => {
                        let (reader, t, start, end) = match source {
                            Source::Lines(_) => (
                                "lines",
                                "bytes",
                                "oil_input()",
                                format!("oil_save_input(&it{id}); o_lines_end(&it{id});"),
                            ),
                            Source::JsonLines => {
                                self.json = true;
                                (
                                    "json_lines",
                                    "json",
                                    "{.lines = oil_input()}",
                                    format!(
                                        "oil_save_input(&it{id}.lines); o_json_lines_end(&it{id});"
                                    ),
                                )
                            }
                            _ => (
                                "walk",
                                "entry",
                                "o_walk_start()",
                                format!("oil_finish_walk(&it{id});"),
                            ),
                        };
                        let (init, counter) = match source {
                            Source::Lines(Some(name)) => {
                                (format!("o_num v_{name} = 0;"), format!("&v_{name}"))
                            }
                            _ => (String::new(), "NULL".to_owned()),
                        };
                        let step = if matches!(source, Source::Lines(_))
                            && let Some((needle, yes)) =
                                filter(item, acc.as_ref().map(|p| p.0.as_str()), body)
                        {
                            inner = yes;
                            format!(
                                "o_bytes pattern{id} = {}; o_bool fast{id} = o_can_filter(pattern{id}); while (o_lines_filter(&it{id}, &v_{item}, pattern{id}, fast{id}, {counter})) {{",
                                self.expr(needle)
                            )
                        } else if matches!(source, Source::Lines(_)) {
                            format!("while (o_line_step(&it{id}, &v_{item}, {counter})) {{")
                        } else {
                            format!("while (o_{reader}_next(&it{id}, &v_{item})) {{")
                        };
                        let open = format!("{init} o_{reader} it{id} = {start}; o_{t} v_{item};");
                        if matches!(source, Source::Walk) {
                            (open, step, end)
                        } else {
                            // A fold initializer can itself read stdin. Pick up
                            // any buffered remainder only when iteration begins.
                            (String::new(), format!("{open} {step}"), end)
                        }
                    }
                };
                writeln!(s, "{start}").unwrap();
                let (assign, result) = if let Some((name, init)) = acc {
                    writeln!(s, "__auto_type v_{name} = {};", self.expr(init)).unwrap();
                    (format!("v_{name} = "), format!("v_{name}"))
                } else {
                    (String::new(), "0".into())
                };
                write!(
                    s,
                    "{step}\n{assign}{};\nnext{id}:;\n}}\ndone{id}:;\n{end}\n{result}; }})",
                    self.loop_body(id, inner)
                )
                .unwrap();
                s
            }
        }
    }
}
