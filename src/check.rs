use crate::syntax::*;
use Type::*;
use std::cell::RefCell;
use std::collections::{BTreeMap, BTreeSet};

pub struct Builtin {
    pub name: &'static str,
    pub args: &'static [Type],
    pub result: Type,
}
// Only total operations belong here. Operations with proof or effect obligations
// are checked separately in call().
pub const BUILTINS: &[Builtin] = &{
    const fn op(name: &'static str, args: &'static [Type], result: Type) -> Builtin {
        Builtin { name, args, result }
    }
    [
        op("ok", &[U64], Outcome),
        op("err", &[U64], Outcome),
        op("checked_add", &[U64, U64], Outcome),
        op("checked_sub", &[U64, U64], Outcome),
        op("checked_mul", &[U64, U64], Outcome),
        op("checked_div", &[U64, U64], Outcome),
        op("wrap_add", &[U64, U64], U64),
        op("wrap_sub", &[U64, U64], U64),
        op("wrap_mul", &[U64, U64], U64),
        op("sat_add", &[U64, U64], U64),
        op("sat_sub", &[U64, U64], U64),
        op("len", &[Bytes], U64),
        op("contains", &[Bytes, Bytes], Bool),
        op("ends_with", &[Bytes, Bytes], Bool),
        op("checked_at", &[Bytes, U64], Outcome),
        op("take", &[Bytes, U64], Bytes),
        op("skip", &[Bytes, U64], Bytes),
        op("starts_with", &[Bytes, Bytes], Bool),
        op("equal", &[Bytes, Bytes], Bool),
        op("byte_or", &[Bytes, U64, U64], U64),
        op("field", &[Bytes, Bytes, U64], Bytes),
        op("parse_u64", &[Bytes], Outcome),
        op("decimal_or", &[Bytes, U64], U64),
        op("directory", &[Entry], Bool),
        op("regular", &[Entry], Bool),
        op("path", &[Entry], Bytes),
        op("argc", &[], U64),
        op("arg", &[U64], Bytes),
        op("file_size", &[Entry], U64),
        op("blocks512", &[Entry], U64),
        op("get", &[Json, Bytes], Json),
        op("string_or", &[Json, Bytes], Bytes),
        op("http_request", &[Bytes, Bytes, Bytes], Request),
        op("http_method", &[Request], Bytes),
        op("http_path", &[Request], Bytes),
        op("http_query", &[Request], Bytes),
        op("http_body", &[Request], Bytes),
        op("http_json", &[Num(200, 599), Bytes], Response),
        op("http_text", &[Num(200, 599), Bytes], Response),
        op("response_status", &[Response], Num(200, 599)),
        op("response_body", &[Response], Bytes),
    ]
};
impl Builtin {
    pub fn needs(&self) -> &'static [&'static str] {
        match self.name {
            "blocks512" | "file_size" => &["fs"],
            "argc" | "arg" => &["args"],
            _ => &[],
        }
    }
}
fn builtin(s: &str) -> bool {
    matches!(s, "lines" | "json_lines" | "walk" | "range" | "bytes") || callable_builtin(s)
}
pub(crate) fn callable_builtin(s: &str) -> bool {
    matches!(s, "at" | "print" | "some" | "none" | "write" | "http_serve")
        || BUILTINS.iter().any(|b| s == b.name)
}
pub type Cache = std::collections::HashSet<blake3::Hash>;
pub struct Checked {
    pub hashes: BTreeMap<String, blake3::Hash>,
    pub reused: usize,
}
pub fn check(fs: &Module, cache: &mut Cache) -> Result<Checked> {
    check_module(fs, cache, None)
}
// Code generation needs a concrete type for option constructors and enum match results.
// Collect these only on a fresh check, since offsets change on cache hits.
type EmitTypes = RefCell<BTreeMap<usize, Type>>;
pub(crate) fn check_for_emit(fs: &Module) -> Result<BTreeMap<usize, Type>> {
    let emit_types = EmitTypes::default();
    check_module(fs, &mut Cache::new(), Some(&emit_types))?;
    Ok(emit_types.into_inner())
}

// Dependencies must be known even for a cache hit. A failed request never
// publishes partial results. The session holds at most one module's keys.
fn check_module(fs: &Module, cache: &mut Cache, emit_types: Option<&EmitTypes>) -> Result<Checked> {
    let mut defs = Defs::default();
    for f in fs.iter() {
        if fs.records.iter().any(|r| r.name == f.name)
            || fs.enums.iter().any(|e| e.name == f.name)
            || builtin(&f.name)
            || !defs.insert(f)
        {
            return Err(Error::new(
                f.at,
                "E010",
                format!("'{}' is already defined", f.name),
            ));
        }
        if f.private && f.name == "main" {
            return Err(Error::new(f.at, "E011", "main cannot be private"));
        }
        if f.external
            && (f.name == "main"
                || !f.needs.contains("native")
                || !matches!(f.ret, U64 | Bool | Bytes)
                || f.params.iter().any(|p| !matches!(p.1, U64 | Bool | Bytes)))
        {
            return Err(Error::new(f.at,"E090","extern functions require native and unrestricted u64, bool or bytes types")
                .hint("Declare needs { native } and validate native results in Oil. Implement main in Oil."));
        }
        if f.name == "main"
            && (!f.params.is_empty()
                || !matches!(f.ret.expanded(), Unit | Num(_, 0..=255))
                || f.export)
        {
            return Err(Error::new(
                f.at,
                "E011",
                "main must take no arguments, return unit or a subrange of u64[0..=255], and stay native",
            ));
        }
        if f.export
            && (!f.needs.is_empty()
                || f.params
                    .iter()
                    .any(|p| p.1 != U64 && !(f.native_export && p.1 == Bytes))
                || !(matches!(f.ret.expanded(), Num(..) | Bool)
                    || f.native_export && matches!(f.ret, Record(_)))
                || f.name == "memory")
        {
            return Err(Error::new(
                f.at,
                "E012",
                if f.native_export {
                    "native exports must be pure, take unrestricted u64 or bytes inputs and return a number, bool or flat numeric record"
                } else {
                    "exports must be pure, take unrestricted u64 inputs and return a number or bool"
                },
            )
            .hint(
                "Validate host inputs inside the function. The export name 'memory' is reserved.",
            ));
        }
        if f.native_export {
            if let Record(id) = f.ret {
                if let Some((field, _)) = fs.records[id]
                    .fields
                    .iter()
                    .find(|(_, kind)| !matches!(kind.expanded(), Num(..) | Bool))
                {
                    return Err(Error::new(
                        f.at,
                        "E012",
                        format!("native record result field '{field}' must be unsigned or bool"),
                    )
                    .hint(
                        "Expose a flat record of numbers and booleans. Keep options inside Oil.",
                    ));
                }
            } else if f.params.iter().any(|p| p.1 == Bytes)
                && !matches!(f.ret.expanded(), Num(0, _) | Bool)
            {
                return Err(Error::new(
                    f.at,
                    "E012",
                    "native exports with bytes must allow zero as a result",
                )
                .hint("An invalid byte span returns zero before entering Oil. Use bool or a numeric range starting at zero."));
            }
        }
    }
    let mut checked = Checked {
        hashes: BTreeMap::new(),
        reused: 0,
    };
    let mut visiting = BTreeSet::new();
    for f in fs.iter() {
        visit(f, fs, &defs, &mut visiting, &mut checked, cache, emit_types)?;
    }
    *cache = checked.hashes.values().copied().collect();
    Ok(checked)
}
fn visit<'a>(
    f: &'a Function,
    module: &'a Module,
    defs: &Defs<'a>,
    visiting: &mut BTreeSet<usize>,
    checked: &mut Checked,
    cache: &Cache,
    emit_types: Option<&EmitTypes>,
) -> Result<blake3::Hash> {
    let symbol = f.symbol();
    if let Some(key) = checked.hashes.get(symbol.as_ref()) {
        return Ok(*key);
    }
    if !visiting.insert(f.at) {
        return Err(Error::new(
            f.at,
            "E013",
            format!("recursive call cycle through '{}'", f.name),
        )
        .hint("Use a finite range or a fold."));
    }
    if visiting.len() > 128 {
        return Err(Error::new(f.at, "E013", "dependency depth exceeds 128"));
    }
    let mut h = blake3::Hasher::new_derive_key("Oil v0.1 checked tokens and dependencies");
    h.update(f.digest.as_bytes());
    for name in &f.calls {
        if let Some(dep) = defs.get(f.file, name) {
            h.update(visit(dep, module, defs, visiting, checked, cache, emit_types)?.as_bytes());
        }
    }
    let key = h.finalize();
    if cache.contains(&key) {
        checked.reused += 1
    } else {
        let mut env = Env {
            records: &module.records,
            ..Env::default()
        };
        for (name, ty) in &f.params {
            env.bind(name, ty.expanded(), f.at)?
        }
        if env.has_option_record {
            // Only top-level option and result tags are passed outside
            // the native parameter budget. Embedded tags travel with the row.
            let tags = f
                .params
                .iter()
                .filter(|(_, t)| matches!(t, Optional(_) | Outcome))
                .count();
            if env.slots > 16 + tags {
                return Err(Error::new(f.at, "E022", "too many argument slots"));
            }
        }
        let ctx = Context {
            module,
            defs,
            file: f.file,
            needs: &f.needs,
            target: LoopTarget::Outside,
            emit_types,
        };
        if !f.external {
            let result = ctx.infer_as(&f.body, &env, Some(f.ret))?;
            ctx.expect(result, f.ret, f.at)?;
        }
    }
    visiting.remove(&f.at);
    checked.hashes.insert(symbol.into_owned(), key);
    Ok(key)
}

#[derive(Clone, Default)]
struct Env<'a> {
    vars: BTreeMap<String, Type>,
    records: &'a [crate::syntax::Record],
    // Follow native storage limits while a record with options is live.
    // Older reference-only programs can use larger scalar records.
    slots: usize,
    has_option_record: bool,
    // Facts belong to one immutable local, never to its nominal type.
    fields: BTreeMap<(String, String), Type>,
    bounds: BTreeSet<(String, String)>,
    // Each (a, b) proves a >= b. A true value proves a > b.
    ge: BTreeMap<(String, String), bool>,
    reading: bool,
}
impl Env<'_> {
    fn bind(&mut self, name: &str, ty: Type, at: usize) -> Result<()> {
        if self.vars.insert(name.to_string(), ty).is_some() {
            return Err(Error::new(
                at,
                "E010",
                format!("'{name}' shadows an existing binding"),
            ));
        }
        self.slots += match ty {
            Record(id) => {
                let fields = &self.records[id].fields;
                let tags = fields
                    .iter()
                    .filter(|(_, ty)| matches!(ty, Optional(_)))
                    .count();
                self.has_option_record |= tags != 0;
                fields.len() + tags
            }
            Enum(_) | Outcome | Optional(_) => 2,
            _ => 1,
        };
        if self.has_option_record && self.slots > 64 {
            return Err(Error::new(at, "E022", "too many local slots (limit 64)"));
        }
        Ok(())
    }
    fn field(&self, id: usize, name: &str) -> Option<Type> {
        self.records[id]
            .fields
            .iter()
            .find(|(n, _)| n == name)
            .map(|(_, ty)| ty.expanded())
    }
    // Facts are scoped to a dominated branch. Variables never change, and a
    // fold's accumulator is deliberately widened before checking its body.
    fn assume(&mut self, e: &Expr, truth: bool) {
        if let Kind::Not(x) = &e.kind {
            return self.assume(x, !truth);
        }
        let Kind::Bin(op, l, r) = &e.kind else { return };
        if (truth && op == "&&") || (!truth && op == "||") {
            self.assume(l, truth);
            self.assume(r, truth);
            return;
        }
        let op = if truth {
            op.as_str()
        } else {
            match op.as_str() {
                "<" => ">=",
                "<=" => ">",
                ">" => "<=",
                ">=" => "<",
                "==" => "!=",
                "!=" => "==",
                _ => return,
            }
        };
        // Normalize reversed comparisons. These facts refer only to immutable
        // bindings, and shadowing is rejected for the whole branch.
        let (op, l, r) = if !matches!(l.kind, Kind::Var(_) | Kind::Field(..)) {
            let opposite = match op {
                "<" => ">",
                ">" => "<",
                "<=" => ">=",
                ">=" => "<=",
                s => s,
            };
            (opposite, r, l)
        } else {
            (op, l, r)
        };
        if let Kind::Num(n) = r.kind {
            match &l.kind {
                Kind::Var(name) => {
                    if let Some(ty) = self.vars.get_mut(name) {
                        narrow(ty, op, n);
                    }
                }
                Kind::Field(obj, key) => {
                    if let Kind::Var(name) = &obj.kind
                        && let Some(Record(id)) = self.vars.get(name)
                        && let Some(ty) = self.field(*id, key)
                    {
                        let field = self.fields.entry((name.clone(), key.clone())).or_insert(ty);
                        narrow(field, op, n);
                    }
                }
                _ => {}
            }
            return;
        }
        let (Kind::Var(name), rhs) = (&l.kind, &r.kind) else {
            return;
        };
        if let ("<", Kind::Call(fun, args)) = (op, rhs)
            && fun == "len"
            && let Kind::Var(view) = &args[0].kind
        {
            self.bounds.insert((name.clone(), view.clone()));
        }
        if let Kind::Var(other) = rhs
            && matches!(self.vars.get(name), Some(Num(..)))
        {
            // A weaker comparison in a nested guard must preserve strictness.
            if matches!(op, ">=" | ">" | "==") {
                *self.ge.entry((name.clone(), other.clone())).or_default() |= op == ">";
            }
            if matches!(op, "<=" | "<" | "==") {
                *self.ge.entry((other.clone(), name.clone())).or_default() |= op == "<";
            }
        }
    }

    fn difference(
        &self,
        left: &Expr,
        right: &Expr,
        (left_min, left_max): (u64, u64),
        (right_min, right_max): (u64, u64),
    ) -> Option<Type> {
        // Consult the guard only when the intervals alone cannot prove positivity.
        if left_min <= right_max
            && let (Kind::Var(a), Kind::Var(b)) = (&left.kind, &right.kind)
        {
            if a == b {
                return Some(Num(0, 0));
            }
            let strict = match self.ge.get(&(a.clone(), b.clone())) {
                Some(&strict) => strict,
                None if left_min == right_max => false,
                None => return None,
            };
            // The guard or touching ranges prove a >= b. The reverse forces equality.
            if self.ge.contains_key(&(b.clone(), a.clone())) {
                return Some(Num(0, 0));
            }
            // An impossible strict guard must not create an empty interval.
            let hi = left_max.saturating_sub(right_min);
            return Some(Num(u64::from(strict && hi > 0), hi));
        }
        Some(Num(left_min.checked_sub(right_max)?, left_max - right_min))
    }
}

// An impossible arm retains the incoming interval. An inequality can
// remove an endpoint, but cannot represent a hole inside an interval.
fn narrow(ty: &mut Type, op: &str, n: u64) {
    let Num(lo, hi) = *ty else { return };
    *ty = match op {
        "<" if lo < n => Num(lo, hi.min(n - 1)),
        "<=" if lo <= n => Num(lo, hi.min(n)),
        ">" if n < hi => Num(lo.max(n + 1), hi),
        ">=" if n <= hi => Num(lo.max(n), hi),
        "==" if (lo..=hi).contains(&n) => Num(n, n),
        "!=" if lo == n && lo < hi => Num(lo + 1, hi),
        "!=" if hi == n && lo < hi => Num(lo, hi - 1),
        _ => return,
    }
}

// The nearest loop body or the first barrier on the way to it. Entering
// a nested loop body starts a fresh target even inside a blocked expression.
#[derive(Clone, Copy)]
enum LoopTarget {
    Outside,
    Body,
    Fold,
    Pending,
}
struct Context<'a> {
    module: &'a Module,
    defs: &'a Defs<'a>,
    file: usize,
    needs: &'a BTreeSet<String>,
    target: LoopTarget,
    emit_types: Option<&'a EmitTypes>,
}
fn check_arity(name: &str, at: usize, found: usize, want: usize) -> Result<()> {
    if found == want {
        Ok(())
    } else {
        Err(Error::new(
            at,
            "E022",
            format!("'{name}' takes {want} arguments, found {found}"),
        ))
    }
}
impl Context<'_> {
    fn note_type(&self, at: usize, ty: Type) -> Type {
        if let Some(sites) = self.emit_types {
            sites.borrow_mut().insert(at, ty);
        }
        ty
    }
    fn with_target(&self, target: LoopTarget) -> Self {
        Self { target, ..*self }
    }
    fn argument(&self, index: usize, arg: &Expr, env: &Env) -> Result<Type> {
        self.argument_as(index, arg, env, None)
    }
    fn argument_as(
        &self,
        index: usize,
        arg: &Expr,
        env: &Env,
        expected: Option<Type>,
    ) -> Result<Type> {
        if index == 0 {
            self.infer_as(arg, env, expected)
        } else {
            self.with_target(LoopTarget::Pending)
                .infer_as(arg, env, expected)
        }
    }
    fn join(&self, a: Type, b: Type, at: usize) -> Result<Type> {
        if let (Num(x, y), Num(u, v)) = (a, b) {
            return Ok(Num(x.min(u), y.max(v)));
        }
        if let (Optional(OptionPayload::Number(x, y)), Optional(OptionPayload::Number(u, v))) =
            (a, b)
        {
            return Ok(Optional(OptionPayload::Number(x.min(u), y.max(v))));
        }
        self.expect(b, a, at)?;
        Ok(a)
    }
    fn expect(&self, found: Type, want: Type, at: usize) -> Result<()> {
        if found == want
            || matches!((found, want), (Optional(a), Optional(b)) if a.widened() == b.widened())
            || matches!((found, want.expanded()), (Num(a, b), Num(lo, hi)) if lo <= a && b <= hi)
        {
            return Ok(());
        }
        Err(Error::new(
            at,
            "E020",
            format!(
                "expected {}, found {}",
                self.module.type_name(want),
                self.module.type_name(found)
            ),
        ))
    }
    fn numbers(&self, ty: Type, at: usize) -> Result<(u64, u64)> {
        if let Num(lo, hi) = ty {
            return Ok((lo, hi));
        }
        Err(Error::new(
            at,
            "E020",
            format!("expected u64, found {}", self.module.type_name(ty)),
        ))
    }
    fn require(&self, name: &str, at: usize, env: &Env) -> Result<()> {
        if !self.needs.contains(name) {
            return Err(
                Error::new(at, "E030", format!("undeclared effect '{name}'")).hint(format!(
                    "Add '{name}' to the caller's needs set or move the operation to the host."
                )),
            );
        }
        if name == "stdin" && env.reading {
            return Err(Error::new(
                at,
                "E031",
                "cannot consume stdin while iterating over it",
            ));
        }
        Ok(())
    }
    fn infer(&self, e: &Expr, env: &Env) -> Result<Type> {
        self.infer_as(e, env, None)
    }
    // An expected type supplies the missing payload of bare none. It is
    // never inferred from a sibling branch or inherited by a subexpression
    // that doesn't produce the value of its enclosing expression.
    fn infer_as(&self, e: &Expr, env: &Env, expected: Option<Type>) -> Result<Type> {
        let at = e.at;
        match &e.kind {
            Kind::Num(n) => Ok(Num(*n, *n)),
            Kind::Bool(_) => Ok(Bool),
            Kind::Bytes(_) => Ok(Bytes),
            Kind::Construct(id, args, base) => {
                let record = &self.module.records[*id];
                if base.is_none() {
                    check_arity(&record.name, at, args.len(), record.fields.len())?;
                }
                for (position, (index, arg)) in args.iter().enumerate() {
                    let (field, want) = &record.fields[*index];
                    let found = self.argument_as(position, arg, env, Some(*want))?;
                    self.expect(found, *want, arg.at)
                        .map_err(|e| e.hint(format!("Check field '{}.{field}'.", record.name)))?;
                }
                if let Some(base) = base {
                    let found = self.argument(args.len(), base, env)?;
                    if found != Record(*id) {
                        return Err(Error::new(
                            base.at,
                            "E020",
                            format!(
                                "record update base type mismatch. Expected {}, found {}",
                                record.name,
                                self.module.type_name(found)
                            ),
                        ));
                    }
                }
                Ok(Record(*id))
            }
            Kind::Field(obj, key) => {
                let Record(id) = self.infer(obj, env)? else {
                    return Err(Error::new(at, "E023", "field access requires a record"));
                };
                if !env.fields.is_empty()
                    && let Kind::Var(name) = &obj.kind
                    && let Some(ty) = env.fields.get(&(name.clone(), key.clone()))
                {
                    return Ok(*ty);
                }
                env.field(id, key)
                    .ok_or_else(|| Error::new(at, "E023", format!("unknown field '{key}'")))
            }
            Kind::Unit => Ok(Unit),
            Kind::Jump(_) => {
                let message = match self.target {
                    LoopTarget::Body => return Ok(Unit),
                    LoopTarget::Outside => "loop control outside loop",
                    LoopTarget::Fold => "loop control cannot cross fold",
                    LoopTarget::Pending => "loop control with pending operands",
                };
                Err(Error::new(at, "E025", message))
            }
            Kind::Ascribe(ty, inner) => {
                let actual = self.infer_as(inner, env, Some(*ty))?;
                self.expect(actual, *ty, at)?;
                Ok(actual)
            }
            Kind::Var(n) if n == "none" && !env.vars.contains_key(n) => {
                let Some(Optional(payload)) = expected else {
                    return Err(Error::new(at, "E020", "cannot infer option payload").hint(
                        "Give 'none' an option type, for example 'let x: option<u64> = none;'.",
                    ));
                };
                Ok(self.note_type(at, Optional(payload)))
            }
            Kind::Var(n) => env
                .vars
                .get(n)
                .copied()
                .ok_or_else(|| Error::new(at, "E014", format!("unknown binding '{n}'"))),
            Kind::Not(x) => {
                self.expect(self.infer(x, env)?, Bool, x.at)?;
                Ok(Bool)
            }
            Kind::Block(stmts, last) => {
                let mut local = env.clone();
                for (name, v) in stmts {
                    let ty = self.infer(v, &local)?;
                    if let Some(name) = name {
                        local.bind(name, ty, v.at)?
                    } else {
                        self.expect(ty, Unit, v.at)?
                    }
                }
                self.infer_as(last, &local, expected)
            }
            Kind::Match(test, yes, no) => {
                self.expect(self.infer(test, env)?, Outcome, test.at)?;
                let branch = |(key, body): &(String, Box<Expr>)| -> Result<Type> {
                    let mut local = env.clone();
                    local.bind(key, U64, at)?;
                    self.infer_as(body, &local, expected)
                };
                self.join(branch(yes)?, branch(no)?, no.1.at)
            }
            Kind::Some(value) => {
                let payload = match self.infer(value, env)? {
                    Num(lo, hi) => OptionPayload::Number(lo, hi),
                    Bool => OptionPayload::Bool,
                    Bytes => OptionPayload::Bytes,
                    _ => {
                        return Err(Error::new(value.at, "E020", "invalid option payload type")
                            .hint("Use some with a u64, bool or bytes value."));
                    }
                };
                Ok(self.note_type(at, Optional(payload)))
            }
            Kind::OptionMatch {
                subject,
                binding,
                some,
                none,
            } => {
                let ty = self.infer(subject, env)?;
                let Optional(payload) = ty else {
                    return Err(Error::new(
                        subject.at,
                        "E020",
                        format!("expected an option, found {}", self.module.type_name(ty)),
                    ));
                };
                let present = || {
                    let mut local = env.clone();
                    local.bind(binding, payload.ty(), some.at)?;
                    self.infer_as(some, &local, expected)
                };
                let absent = || self.infer_as(none, env, expected);
                // Report errors and mismatched arms in written order.
                if some.at < none.at {
                    self.join(present()?, absent()?, none.at)
                } else {
                    self.join(absent()?, present()?, some.at)
                }
            }
            Kind::Variant(id, tag, payload) => {
                let want = self.module.enums[*id].variants[*tag].1;
                self.expect(self.infer(payload, env)?, want, payload.at)?;
                Ok(Enum(*id))
            }
            Kind::EnumMatch(test, arms, wildcard) => {
                let ty = self.enum_match(test, arms, wildcard.as_ref(), at, env, expected)?;
                Ok(self.note_type(at, ty))
            }
            Kind::If(cond, yes, no) => {
                self.expect(self.infer(cond, env)?, Bool, cond.at)?;
                let mut left = env.clone();
                left.assume(cond, true);
                let mut right = env.clone();
                right.assume(cond, false);
                let a = self.infer_as(yes, &left, expected)?;
                let b = self.infer_as(no, &right, expected)?;
                self.join(a, b, no.at)
            }
            Kind::While(cond, body) => {
                self.expect(self.infer(cond, env)?, Bool, cond.at)?;
                let mut local = env.clone();
                local.assume(cond, true);
                let ty = self.with_target(LoopTarget::Body).infer(body, &local)?;
                self.expect(ty, Unit, body.at)?;
                Ok(Unit)
            }
            Kind::Bin(op, l, r) => {
                let a = self.infer(l, env)?;
                if matches!(op.as_str(), "&&" | "||") {
                    self.expect(a, Bool, l.at)?;
                    let mut right = env.clone();
                    right.assume(l, op == "&&");
                    self.expect(self.infer(r, &right)?, Bool, r.at)?;
                    return Ok(Bool);
                }
                let b = self.with_target(LoopTarget::Pending).infer(r, env)?;
                if matches!(op.as_str(), "==" | "!=") && a == Bool {
                    self.expect(b, Bool, r.at)?;
                    return Ok(Bool);
                }
                let (x, y) = self.numbers(a, l.at)?;
                let (u, v) = self.numbers(b, r.at)?;
                let singletons = x == y && u == v;
                let exact = |n| Num(n, n);
                let overflow = || {
                    Error::new(at,"E040",format!("cannot prove that {a} {op} {b} fits u64"))
                    .hint("Narrow the inputs with a guard or select an explicit wrap_ or sat_ operation.")
                };
                Ok(match op.as_str() {
                    "+" => Num(
                        x.checked_add(u).ok_or_else(overflow)?,
                        y.checked_add(v).ok_or_else(overflow)?,
                    ),
                    "-" => env.difference(l, r, (x, y), (u, v)).ok_or_else(overflow)?,
                    "*" => Num(
                        x.checked_mul(u).ok_or_else(overflow)?,
                        y.checked_mul(v).ok_or_else(overflow)?,
                    ),
                    "/" | "%" if u == 0 => {
                        return Err(Error::new(at, "E041", "divisor may be zero")
                            .hint("Guard the divisor with 'if d != 0'."));
                    }
                    "/" => Num(x / v, y / u),
                    // The arithmetic bounds above already agree for singletons.
                    // Remainder and bitwise operations otherwise lose precision.
                    "%" if singletons => exact(x % u),
                    "&" if singletons => exact(x & u),
                    "|" if singletons => exact(x | u),
                    "^" if singletons => exact(x ^ u),
                    "%" if y < u => a,
                    "%" => Num(0, y.min(v - 1)),
                    "&" => Num(0, y.min(v)),
                    "|" | "^" => {
                        // Neither operation sets bits above both operands.
                        // OR also retains every set bit in each operand.
                        let high = u64::MAX.checked_shr((y | v).leading_zeros()).unwrap_or(0);
                        Num(if op == "|" { x.max(u) } else { 0 }, high)
                    }
                    _ => Bool,
                })
            }
            Kind::Call(name, args) => self.call(name, args, at, env),
            Kind::Read {
                name,
                path,
                limit,
                body,
            } => {
                self.require("fs", at, env)?;
                self.expect(self.infer(path, env)?, Bytes, path.at)?;
                self.numbers(self.argument(1, limit, env)?, limit.at)?;
                let mut local = env.clone();
                local.bind(name, Bytes, at)?;
                // Only a numeric result may cross the lifetime boundary.
                self.expect(self.infer(body, &local)?, Outcome, body.at)?;
                Ok(Outcome)
            }
            Kind::Loop {
                item,
                source,
                acc,
                body,
            } => {
                let mut local = env.clone();
                // A fold blocks jumps even in its source and initializer.
                // A for source still belongs to the enclosing expression.
                let header = self.with_target(if acc.is_some() {
                    LoopTarget::Fold
                } else {
                    self.target
                });
                let elem = match source {
                    Source::Lines(_) | Source::JsonLines => {
                        self.require("stdin", at, env)?;
                        local.reading = true;
                        if let Source::Lines(number) = source {
                            if let Some(name) = number {
                                local.bind(name, Num(1, u64::MAX), at)?;
                            }
                            Bytes
                        } else {
                            Json
                        }
                    }
                    Source::Walk => {
                        self.require("fs", at, env)?;
                        Entry
                    }
                    Source::Bytes(expr) => {
                        self.expect(header.infer(expr, env)?, Bytes, expr.at)?;
                        Num(0, 255)
                    }
                    Source::Range(expr) => {
                        let (_, n) = self.numbers(header.infer(expr, env)?, expr.at)?;
                        local.slots += 1; // Saved limit, in addition to the index binding.
                        if let Kind::Call(fun, args) = &expr.kind
                            && fun == "len"
                            && let Kind::Var(view) = &args[0].kind
                        {
                            local.bounds.insert((item.clone(), view.clone()));
                        }
                        Num(0, n.saturating_sub(1))
                    }
                };
                local.bind(item, elem, at)?;
                let (ty, target) = if let Some((n, init)) = acc {
                    let initial = if matches!(source, Source::Range(_)) {
                        // Both slots are reserved during initialization, but
                        // neither the index nor its bounds are in scope yet.
                        let mut setup = env.clone();
                        setup.slots = local.slots;
                        header.infer_as(init, &setup, expected)?
                    } else {
                        header.infer_as(init, env, expected)?
                    };
                    // An iterator can reuse or free its buffer before the
                    // next iteration. A record copy also copies any views.
                    if !matches!(source, Source::Range(_) | Source::Bytes(_))
                        && self.contains_byte_option(initial)
                    {
                        return Err(Error::new(init.at, "E021", "option<bytes> cannot outlive a borrowed loop item")
                            .hint("Keep byte views inside the iteration, or fold over range() or bytes()."));
                    }
                    let ty = match initial {
                        ty @ (Bool | Record(_) | Enum(_)) => ty,
                        Num(..) => U64,
                        Optional(p) => Optional(p.widened()),
                        _ => {
                            return Err(Error::new(
                                init.at,
                                "E021",
                                "fold state must be u64, bool, an option, a record or an enum",
                            )
                            .hint("Borrowed values cannot escape a loop iteration."));
                        }
                    };
                    local.bind(n, ty, at)?;
                    (ty, LoopTarget::Fold)
                } else {
                    (Unit, LoopTarget::Body)
                };
                self.expect(
                    self.with_target(target).infer_as(body, &local, Some(ty))?,
                    ty,
                    body.at,
                )?;
                Ok(ty)
            }
        }
    }
    fn contains_byte_option(&self, ty: Type) -> bool {
        let view = Optional(OptionPayload::Bytes);
        match ty {
            Record(id) => self.module.records[id]
                .fields
                .iter()
                .any(|(_, t)| *t == view),
            _ => ty == view,
        }
    }
    fn enum_match(
        &self,
        test: &Expr,
        arms: &[EnumArm],
        wildcard: Option<&WildcardArm>,
        at: usize,
        env: &Env,
        expected: Option<Type>,
    ) -> Result<Type> {
        let subject = self.infer(test, env)?;
        let Enum(id) = subject else {
            if let Some(arm) = wildcard {
                return Err(Error::wildcard_requires_enum(arm.at));
            }
            return Err(Error::new(
                test.at,
                "E020",
                format!("expected an enum, found {}", self.module.type_name(subject)),
            ));
        };
        let def = &self.module.enums[id];
        let mut covered = vec![false; def.variants.len()];
        let mut result = None;
        for arm in arms {
            self.expect(Enum(arm.enum_id), subject, arm.at)?;
            let (name, payload) = &def.variants[arm.variant];
            if covered[arm.variant] {
                return Err(Error::new(
                    arm.at,
                    "E024",
                    format!("duplicate match arm for '{}.{name}'", def.name),
                ));
            }
            let mut local = env.clone();
            local.bind(&arm.binding, *payload, arm.at)?;
            if let Some(guard) = &arm.guard {
                self.expect(self.infer(guard, &local)?, Bool, guard.at)?;
                local.assume(guard, true);
            } else {
                covered[arm.variant] = true;
            }
            let ty = self.infer_as(&arm.body, &local, expected)?;
            result = Some(match result {
                Some(prev) => self.join(prev, ty, arm.body.at)?,
                None => ty,
            });
        }
        if let Some(arm) = wildcard {
            if covered.iter().all(|&done| done) {
                return Err(Error::new(arm.at, "E024", "unreachable wildcard arm"));
            }
            // Neither the payload nor any guard facts apply to the fallback.
            let ty = self.infer_as(&arm.body, env, expected)?;
            return match result {
                Some(prev) => self.join(prev, ty, arm.body.at),
                None => Ok(ty),
            };
        }
        let missing: Vec<_> = def
            .variants
            .iter()
            .zip(covered)
            .filter(|(_, covered)| !covered)
            .map(|((name, _), _)| format!("'{}.{name}'", def.name))
            .collect();
        if !missing.is_empty() {
            return Err(Error::new(
                at,
                "E024",
                format!("non-exhaustive match, missing {}", missing.join(", ")),
            )
            .hint("Give each variant an unguarded arm after its guards or end with '_ { ... }'."));
        }
        result.ok_or_else(|| Error::new(at, "E024", "expected at least one match arm"))
    }
    fn call(&self, name: &str, args: &[Expr], at: usize, env: &Env) -> Result<Type> {
        let arity = |n| check_arity(name, at, args.len(), n);
        if name == "http_serve" {
            arity(2)?;
            self.require("network", at, env)?;
            self.expect(self.infer(&args[0], env)?, Num(0, 65535), args[0].at)?;
            let invalid = || {
                Error::new(
                    args[1].at,
                    "E092",
                    "expected the name of an unshadowed fn(request) -> response handler",
                )
            };
            let Kind::Var(key) = &args[1].kind else {
                return Err(invalid());
            };
            let handler = self.defs.get(self.file, key).ok_or_else(invalid)?;
            if env.vars.contains_key(key)
                || !matches!(handler.params.as_slice(), [(_, Request)])
                || handler.ret != Response
            {
                return Err(invalid());
            }
            if handler.needs.contains("network") {
                return Err(Error::new(
                    args[1].at,
                    "E092",
                    "HTTP handlers cannot declare the network effect",
                )
                .hint("Start listeners outside the request handler."));
            }
            for effect in &handler.needs {
                self.require(effect, at, env)?;
            }
            return Ok(Outcome);
        }
        if matches!(name, "print" | "write") {
            arity(1)?;
            self.require("stdout", at, env)?;
            if !matches!(self.infer(&args[0], env)?, Num(..) | Bytes | Bool) {
                return Err(Error::new(at, "E020", "output requires bytes, bool or u64"));
            }
            return Ok(Unit);
        }
        if name == "at" {
            arity(2)?;
            self.expect(self.infer(&args[0], env)?, Bytes, args[0].at)?;
            let (_, max) = self.numbers(self.argument(1, &args[1], env)?, args[1].at)?;
            let proven = match (&args[0].kind, &args[1].kind) {
                (Kind::Bytes(s), _) => max < s.len() as u64,
                (Kind::Var(view), Kind::Var(i)) => env.bounds.contains(&(i.clone(), view.clone())),
                _ => false,
            };
            if !proven {
                return Err(Error::new(at,"E042","byte index may be out of bounds")
                .hint("Use 'if i < len(data)', 'range(len(data))' or 'byte_or(data, i, fallback)'."));
            }
            return Ok(Num(0, 255));
        }
        if let Some(b) = BUILTINS.iter().find(|b| b.name == name) {
            for capability in b.needs() {
                self.require(capability, at, env)?
            }
            arity(b.args.len())?;
            for (i, (arg, want)) in args.iter().zip(b.args).enumerate() {
                self.expect(self.argument(i, arg, env)?, *want, arg.at)?
            }
            return Ok(b.result);
        }
        let f = self
            .defs
            .get(self.file, name)
            .ok_or_else(|| Error::new(at, "E014", format!("unknown function '{name}'")))?;
        arity(f.params.len())?;
        for eff in &f.needs {
            self.require(eff, at, env)?
        }
        for (i, (arg, (_, want))) in args.iter().zip(&f.params).enumerate() {
            self.expect(self.argument_as(i, arg, env, Some(*want))?, *want, arg.at)?
        }
        Ok(f.ret.expanded())
    }
}
