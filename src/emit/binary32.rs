//! Recognize checked binary32 arithmetic by its complete resolved definition.
//! Only object exports that reach an exact forwarder need a second entry path.
use crate::syntax::{self, Defs, Expr, Function, Kind, Module, Type};
use std::{collections::BTreeMap, fmt::Write};

const LIBRARY: &str = include_str!("../../lib/float32.oil");
// Rebuilding the CLI after a local edit of the bundled copy must not
// silently approve a new implementation. Review the arithmetic before updating.
const APPROVED: &str = "6f6425b206d06a0ec050900a46dbf7911bcc174385a29367639f8f17b53b0561";

// Compare only the small expression language used by the shipped arithmetic.
// Constants have already become exact literals. New syntax fails closed.
// The regular incremental-check digest includes unrelated records and enums,
// so it cannot identify a library imported into a larger application.
fn same_expr(a: &Expr, b: &Expr) -> bool {
    use Kind::*;
    match (&a.kind, &b.kind) {
        (Num(x), Num(y)) => x == y,
        (Bool(x), Bool(y)) => x == y,
        (Var(x), Var(y)) => x == y,
        (Not(x), Not(y)) => same_expr(x, y),
        (Bin(op, l, r), Bin(other, x, y)) => op == other && same_expr(l, x) && same_expr(r, y),
        (If(c, t, e), If(x, y, z)) => same_expr(c, x) && same_expr(t, y) && same_expr(e, z),
        (Call(f, a), Call(g, b)) => {
            f == g && a.len() == b.len() && a.iter().zip(b).all(|(x, y)| same_expr(x, y))
        }
        (Block(a, ret), Block(b, end)) => {
            a.len() == b.len()
                && a.iter()
                    .zip(b)
                    .all(|((n, x), (m, y))| n == m && same_expr(x, y))
                && same_expr(ret, end)
        }
        _ => false,
    }
}

fn matches(f: &Function, want: &Function, defs: &Defs<'_>, library: &Defs<'_>) -> bool {
    f.params == want.params
        && f.ret == want.ret
        && f.private == want.private
        && !f.export
        && !f.external
        && f.needs.is_empty()
        && same_expr(&f.body, &want.body)
        && want.calls.iter().all(|name| {
            match (defs.get(f.file, name), library.get(want.file, name)) {
                (Some(a), Some(b)) => matches(a, b, defs, library),
                (None, None) => true, // Builtin in both programs.
                _ => false,
            }
        })
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(super) enum Path {
    Integer,
    Caller,
    Arithmetic,
    Operation(&'static str),
}

impl Path {
    pub fn arithmetic(self) -> bool {
        matches!(self, Self::Operation(_) | Self::Arithmetic)
    }
}

#[derive(Default)]
pub(super) struct Plan(BTreeMap<usize, Path>);

impl Plan {
    pub fn new(fs: &Module, defs: &Defs<'_>) -> Self {
        let mut plan = Self::default();
        if !fs.iter().any(|f| f.name.starts_with("f32_native_"))
            || blake3::hash(LIBRARY.as_bytes()).to_hex().as_str() != APPROVED
        {
            return plan;
        }
        let source = syntax::parse(LIBRARY).unwrap();
        let library: Defs<'_> = source.iter().collect();
        for op in ["add", "sub", "mul", "div"] {
            let name = format!("f32_native_{op}");
            if let Some(f) = defs.get(0, &name)
                && matches(f, library.get(0, &name).unwrap(), defs, &library)
            {
                plan.0.insert(f.at, Path::Operation(op));
            }
        }
        if !plan.0.is_empty() {
            for f in fs.iter().filter(|f| f.export) {
                plan.visit(f, defs, fs);
            }
        }
        plan
    }

    // Checking has already ruled out cycles. Memoize negative results as well.
    fn visit(&mut self, f: &Function, defs: &Defs<'_>, fs: &Module) -> bool {
        if let Some(path) = self.0.get(&f.at) {
            return *path != Path::Integer;
        }
        let mut used = false;
        for name in &f.calls {
            if let Some(child) = defs.get(f.file, name) {
                used |= self.visit(child, defs, fs);
            }
        }
        let word = |t: Type| matches!(t.expanded(), Type::Num(_, 0..=4294967295));
        let words = match f.ret {
            Type::Record(i) => fs.records[i].fields.iter().all(|(_, t)| word(*t)),
            t => word(t),
        };
        let path = if !used {
            Path::Integer
        } else if words && self.arithmetic(&f.body, f.file, defs) {
            Path::Arithmetic
        } else {
            Path::Caller
        };
        self.0.insert(f.at, path);
        used
    }

    // Each of the four verified operations propagates NaN. In a straight-line
    // composition, any incorrect NaN payload is therefore either dead or still
    // a NaN in the returned words. Check all those words and replay the pure
    // function on a NaN. Never delay a check past an observer of the bits.
    fn arithmetic(&self, e: &Expr, file: usize, defs: &Defs<'_>) -> bool {
        let ok = |arg: &Expr| self.arithmetic(arg, file, defs);
        match &e.kind {
            Kind::Var(_) | Kind::Num(_) => true,
            Kind::Field(obj, _) => ok(obj),
            Kind::Construct(_, parts, base) => {
                parts.iter().all(|(_, x)| ok(x)) && base.as_deref().is_none_or(ok)
            }
            Kind::Call(name, args) => {
                defs.get(file, name)
                    .is_some_and(|f| self.path(f).arithmetic())
                    && args.iter().all(ok)
            }
            Kind::Block(bindings, end) => bindings.iter().all(|(_, x)| ok(x)) && ok(end),
            _ => false,
        }
    }

    pub fn path(&self, f: &Function) -> Path {
        self.0.get(&f.at).copied().unwrap_or(Path::Integer)
    }

    pub fn active(&self) -> bool {
        self.0
            .values()
            .any(|p| matches!(p, Path::Caller | Path::Arithmetic))
    }

    pub fn emit<'a>(
        &'a self,
        c: &mut super::Emitter<'a>,
        f: &Function,
        params: &str,
        declarations: &mut String,
        bodies: &mut String,
    ) {
        let path = self.path(f);
        let symbol = f.symbol();
        let result = super::ty(f.ret);
        let signature = |prefix| format!("static inline {result} {prefix}_{symbol}({params})");
        // Inline the checked boundary. Calls nested within each group use
        // raw helpers and remain subject to Clang's normal inlining budget.
        let checked = if path.arithmetic() {
            format!("__attribute__((always_inline)) {}", signature("b32"))
        } else {
            signature("b32")
        };
        writeln!(declarations, "#ifdef O_BINARY32_SSE\n{checked};").unwrap();
        bodies.push_str("#ifdef O_BINARY32_SSE\n");
        c.binary = Some((self, path.arithmetic()));
        let expr = match path {
            Path::Operation(op) => format!(
                "o_binary32_output(_mm_{op}_ss(o_binary32_input(v_a), o_binary32_input(v_b)))"
            ),
            _ => c.expr(&f.body),
        };
        c.binary = None;
        if path.arithmetic() {
            let raw = signature("raw");
            let args = f
                .params
                .iter()
                .map(|(name, _)| format!("v_{name}"))
                .collect::<Vec<_>>()
                .join(", ");
            let nan = match f.ret {
                Type::Record(i) => c.records[i]
                    .fields
                    .chunks(2)
                    .map(|pair| {
                        let a = &pair[0].0;
                        let b = &pair[pair.len() - 1].0;
                        format!("o_binary32_nan(value.m_{a}, value.m_{b})")
                    })
                    .collect::<Vec<_>>()
                    .join(" || "),
                _ => "o_binary32_nan(value, value)".into(),
            };
            writeln!(declarations, "{raw};").unwrap();
            writeln!(
                bodies,
                "{raw} {{ return {expr}; }}
{checked} {{
    {result} value = {expr};
    if (__builtin_expect(({nan}) != 0, 0)) return f_{symbol}({args});
    return value;
}}"
            )
            .unwrap();
        } else {
            writeln!(bodies, "{checked} {{ return {expr}; }}").unwrap();
        }
        declarations.push_str("#endif\n");
        bodies.push_str("#endif\n");
    }
}
