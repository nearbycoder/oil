// Small, independent reference evaluator for checked, pure functions.
// Values borrow the source or the command's arguments, never a temporary.
use crate::syntax::*;
use std::collections::BTreeMap;

// Carry a variant's scalar inline, including when cloning a fold's scope.
#[derive(Clone, Copy, PartialEq)]
enum Payload {
    Number(u64),
    Bool(bool),
}

#[derive(Clone, PartialEq)]
enum Value<'a> {
    N(u64),
    B(bool),
    S(&'a [u8]),
    Request(&'a [u8], &'a [u8], &'a [u8]),
    Response(u64, &'static str, &'a [u8]),
    Tagged(bool, u64),
    Variant(usize, usize, Payload),
    Row(Scope<'a>),
    Unit,
}
use Value::*;
type Scope<'a> = BTreeMap<&'a str, Value<'a>>;

pub fn run(module: &Module, name: &str, args: &[String]) -> Result<Vec<u8>> {
    let f = module
        .iter()
        .find(|f| f.name == name)
        .ok_or_else(|| Error::new(0, "E014", format!("unknown function '{name}'")))?;
    if !f.needs.is_empty() {
        return Err(Error::new(f.at, "E030", "eval requires a pure function")
            .hint("Use 'oil run' for host I/O."));
    }
    if args.len() != f.params.len() {
        return Err(Error::new(
            f.at,
            "E022",
            format!("expected {} arguments", f.params.len()),
        ));
    }
    let mut scope = Scope::new();
    for ((key, ty), arg) in f.params.iter().zip(args) {
        let value = match ty {
            Type::Num(lo, hi) | Type::Narrow(_, lo, hi) => {
                arg.parse().ok().filter(|n| (*lo..=*hi).contains(n)).map(N)
            }
            Type::Bool => arg.parse().ok().map(B),
            Type::Bytes => Some(S(arg.as_bytes())),
            Type::Enum(id) => {
                let name = &module.enums[*id].name;
                return Err(Error::new(
                    f.at,
                    "E020",
                    format!("eval cannot accept an argument of enum type '{name}'"),
                )
                .hint("Pass a scalar to an Oil function that constructs the variant."));
            }
            _ => None,
        }
        .ok_or_else(|| {
            Error::new(
                f.at,
                "E020",
                format!("expected '{key}' to be {}", module.type_name(*ty)),
            )
        })?;
        scope.insert(key, value);
    }
    let mut vm = Machine {
        module,
        fuel: 1_000_000,
    };
    let value = match vm.expr(&f.body, &scope, 0) {
        Ok(value) => value,
        Err(Exit::Error(err)) => return Err(err),
        Err(Exit::Jump(_)) => {
            return Err(Error::new(f.at, "E071", "loop control escaped a function"));
        }
    };
    Ok(match value {
        N(n) => n.to_string().into_bytes(),
        B(b) => b.to_string().into_bytes(),
        S(s) => s.to_vec(),
        Request(method, target, body) => serde_json::to_vec(&serde_json::json!({
            "method":String::from_utf8_lossy(method),
            "target":String::from_utf8_lossy(target),
            "body":String::from_utf8_lossy(body)
        }))
        .unwrap(),
        Response(status, content_type, body) => serde_json::to_vec(&serde_json::json!({
            "status":status,"contentType":content_type,"body":String::from_utf8_lossy(body)
        }))
        .unwrap(),
        Tagged(ok, n) => format!("{}({n})", if ok { "ok" } else { "err" }).into_bytes(),
        Variant(id, tag, payload) => {
            let def = &module.enums[id];
            let variant = &def.variants[tag].0;
            let value = match payload {
                Payload::Number(n) => n.to_string(),
                Payload::Bool(b) => b.to_string(),
            };
            format!("{}.{variant}({value})", def.name).into_bytes()
        }
        Row(fields) => serde_json::to_vec(
            &fields
                .into_iter()
                .map(|(name, v)| {
                    (
                        name,
                        match v {
                            N(n) => serde_json::json!(n),
                            B(b) => serde_json::json!(b),
                            _ => unreachable!(),
                        },
                    )
                })
                .collect::<BTreeMap<_, _>>(),
        )
        .unwrap(),
        Unit => b"unit".to_vec(),
    })
}

// Propagate a jump through enclosing expressions just like an error, but
// consume it at the nearest for/while body, never at its source or condition.
enum Exit {
    Error(Error),
    Jump(Jump),
}
type Step<T> = std::result::Result<T, Exit>;

struct Machine<'a> {
    module: &'a Module,
    fuel: usize,
}
impl<'a> Machine<'a> {
    fn breaks(&mut self, body: &'a Expr, vars: &Scope<'a>, depth: usize) -> Step<bool> {
        match self.expr(body, vars, depth) {
            Ok(_) | Err(Exit::Jump(Jump::Continue)) => Ok(false),
            Err(Exit::Jump(Jump::Break)) => Ok(true),
            Err(err) => Err(err),
        }
    }
    fn expr(&mut self, e: &'a Expr, vars: &Scope<'a>, depth: usize) -> Step<Value<'a>> {
        if self.fuel == 0 || depth >= 256 {
            return Err(Exit::Error(Error::new(e.at, "E070", "eval limit reached").hint(
                "Check that loops terminate before using a native build for larger computations.",
            )));
        }
        self.fuel -= 1;
        let d = depth + 1;
        let internal = || {
            Exit::Error(Error::new(
                e.at,
                "E071",
                "checked expression violated an evaluator invariant",
            ))
        };
        Ok(match &e.kind {
            Kind::Bool(b) => B(*b),
            Kind::Num(n) => N(*n),
            Kind::Bytes(s) => S(s.as_bytes()),
            Kind::Ascribe(_, x) => self.expr(x, vars, d)?,
            Kind::Unit => Unit,
            Kind::Jump(jump) => return Err(Exit::Jump(*jump)),
            Kind::Var(name) => vars[name.as_str()].clone(),
            Kind::Construct(id, args, base) => {
                let fields = &self.module.records[*id].fields;
                let mut row = Scope::new();
                for (index, arg) in args {
                    row.insert(&fields[*index].0, self.expr(arg, vars, d)?);
                }
                if let Some(base) = base {
                    let Row(mut inherited) = self.expr(base, vars, d)? else {
                        return Err(internal());
                    };
                    inherited.extend(row);
                    Row(inherited)
                } else {
                    Row(row)
                }
            }
            Kind::Field(obj, key) => {
                let Row(mut fields) = self.expr(obj, vars, d)? else {
                    return Err(internal());
                };
                fields.remove(key.as_str()).ok_or_else(internal)?
            }
            Kind::Not(x) => B(self.expr(x, vars, d)? == B(false)),
            Kind::Variant(id, tag, value) => {
                let payload = match self.expr(value, vars, d)? {
                    N(n) => Payload::Number(n),
                    B(b) => Payload::Bool(b),
                    _ => return Err(internal()),
                };
                Variant(*id, *tag, payload)
            }
            Kind::EnumMatch(test, arms) => {
                let Variant(id, tag, payload) = self.expr(test, vars, d)? else {
                    return Err(internal());
                };
                for arm in arms {
                    if arm.enum_id != id || arm.variant != tag {
                        continue;
                    }
                    let mut scope = vars.clone();
                    let binding = match payload {
                        Payload::Number(n) => N(n),
                        Payload::Bool(b) => B(b),
                    };
                    scope.insert(&arm.binding, binding);
                    if let Some(guard) = &arm.guard
                        && self.expr(guard, &scope, d)? == B(false)
                    {
                        continue;
                    }
                    return self.expr(&arm.body, &scope, d);
                }
                return Err(internal());
            }
            Kind::Match(test, yes, no) => {
                let Tagged(ok, val) = self.expr(test, vars, d)? else {
                    return Err(internal());
                };
                let (name, body) = if ok { yes } else { no };
                let mut scope = vars.clone();
                scope.insert(name, N(val));
                self.expr(body, &scope, d)?
            }
            Kind::If(c, y, n) => {
                let branch = if self.expr(c, vars, d)? == B(true) {
                    y
                } else {
                    n
                };
                self.expr(branch, vars, d)?
            }
            Kind::While(cond, body) => {
                while self.expr(cond, vars, d)? == B(true) {
                    if self.breaks(body, vars, d)? {
                        break;
                    }
                }
                Unit
            }
            Kind::Block(stmts, tail) => {
                let mut local = vars.clone();
                for (key, expr) in stmts {
                    let v = self.expr(expr, &local, d)?;
                    if let Some(name) = key {
                        local.insert(name, v);
                    }
                }
                self.expr(tail, &local, d)?
            }
            Kind::Bin(op, l, r) => {
                let x = self.expr(l, vars, d)?;
                match (op.as_str(), &x) {
                    ("&&", B(false)) | ("||", B(true)) => return Ok(x),
                    _ => {}
                }
                let y = self.expr(r, vars, d)?;
                match (op.as_str(), x, y) {
                    ("==", x, y) => B(x == y),
                    ("!=", x, y) => B(x != y),
                    ("&&" | "||", _, y) => y,
                    (op, N(a), N(b)) => match op {
                        "+" => N(a.checked_add(b).ok_or_else(internal)?),
                        "-" => N(a.checked_sub(b).ok_or_else(internal)?),
                        "*" => N(a.checked_mul(b).ok_or_else(internal)?),
                        "/" => N(a.checked_div(b).ok_or_else(internal)?),
                        "%" => N(a.checked_rem(b).ok_or_else(internal)?),
                        "&" => N(a & b),
                        "|" => N(a | b),
                        "^" => N(a ^ b),
                        "<" => B(a < b),
                        "<=" => B(a <= b),
                        ">" => B(a > b),
                        ">=" => B(a >= b),
                        _ => return Err(internal()),
                    },
                    _ => return Err(internal()),
                }
            }
            Kind::Read { .. } => return Err(internal()),
            Kind::Loop {
                item,
                source,
                acc,
                body,
            } => {
                let source = match source {
                    Source::Range(n) | Source::Bytes(n) => self.expr(n, vars, d)?,
                    _ => return Err(internal()),
                };
                let length = match source {
                    N(n) => n,
                    S(s) => s.len() as u64,
                    _ => return Err(internal()),
                };
                let mut local = vars.clone();
                let mut state = if let Some((_, init)) = acc {
                    self.expr(init, vars, d)?
                } else {
                    Unit
                };
                for i in 0..length {
                    let item_value = if let S(s) = source {
                        s[i as usize] as u64
                    } else {
                        i
                    };
                    local.insert(item, N(item_value));
                    if let Some((name, _)) = acc {
                        local.insert(name, state);
                        state = self.expr(body, &local, d)?;
                    } else if self.breaks(body, &local, d)? {
                        break;
                    }
                }
                state
            }
            Kind::Call(name, args) => {
                let args = args
                    .iter()
                    .map(|arg| self.expr(arg, vars, d))
                    .collect::<Step<Vec<_>>>()?;
                match (name.as_str(), args.as_slice()) {
                    ("http_request", [S(method), S(target), S(body)]) => {
                        Request(method, target, body)
                    }
                    ("http_method", [Request(method, _, _)]) => S(method),
                    ("http_path", [Request(_, target, _)]) => {
                        S(target.split(|b| *b == b'?').next().unwrap())
                    }
                    ("http_query", [Request(_, target, _)]) => {
                        S(target.splitn(2, |b| *b == b'?').nth(1).unwrap_or_default())
                    }
                    ("http_body", [Request(_, _, body)]) => S(body),
                    ("http_json", [N(code), S(body)]) => Response(*code, "application/json", body),
                    ("http_text", [N(code), S(body)]) => {
                        Response(*code, "text/plain; charset=utf-8", body)
                    }
                    ("response_status", [Response(code, _, _)]) => N(*code),
                    ("response_body", [Response(_, _, body)]) => S(body),
                    ("ok", [N(n)]) => Tagged(true, *n),
                    ("err", [N(n)]) => Tagged(false, *n),
                    (
                        op @ ("checked_add" | "checked_sub" | "checked_mul" | "checked_div"),
                        [N(a), N(b)],
                    ) => {
                        let answer = match op {
                            "checked_add" => a.checked_add(*b),
                            "checked_sub" => a.checked_sub(*b),
                            "checked_mul" => a.checked_mul(*b),
                            _ => a.checked_div(*b),
                        };
                        answer.map_or(
                            Tagged(false, if op == "checked_div" { 2 } else { 1 }),
                            |n| Tagged(true, n),
                        )
                    }
                    ("wrap_add", [N(a), N(b)]) => N(a.wrapping_add(*b)),
                    ("wrap_sub", [N(a), N(b)]) => N(a.wrapping_sub(*b)),
                    ("wrap_mul", [N(a), N(b)]) => N(a.wrapping_mul(*b)),
                    ("sat_add", [N(a), N(b)]) => N(a.saturating_add(*b)),
                    ("sat_sub", [N(a), N(b)]) => N(a.saturating_sub(*b)),
                    ("len", [S(s)]) => N(s.len() as u64),
                    ("at", [S(s), N(i)]) => N(*s.get(*i as usize).ok_or_else(internal)? as u64),
                    ("checked_at", [S(s), N(i)]) => usize::try_from(*i)
                        .ok()
                        .and_then(|i| s.get(i))
                        .map_or(Tagged(false, 4), |x| Tagged(true, *x as u64)),
                    ("take", [S(s), N(n)]) => S(&s[..(*n).min(s.len() as u64) as usize]),
                    ("skip", [S(s), N(n)]) => S(&s[(*n).min(s.len() as u64) as usize..]),
                    ("starts_with", [S(s), S(t)]) => B(s.starts_with(t)),
                    ("equal", [S(s), S(t)]) => B(s == t),
                    ("byte_or", [S(s), N(i), N(or)]) => N(usize::try_from(*i)
                        .ok()
                        .and_then(|i| s.get(i))
                        .map_or(*or, |c| *c as u64)),
                    ("ends_with", [S(s), S(sub)]) => B(s.ends_with(sub)),
                    ("contains", [S(s), S(sub)]) => {
                        B(sub.is_empty() || s.windows(sub.len()).any(|x| x == *sub))
                    }
                    ("parse_u64", [S(bytes)]) => {
                        if bytes.is_empty() || !bytes.iter().all(u8::is_ascii_digit) {
                            Tagged(false, 3)
                        } else {
                            std::str::from_utf8(bytes)
                                .ok()
                                .and_then(|s| s.parse().ok())
                                .map_or(Tagged(false, 1), |v| Tagged(true, v))
                        }
                    }
                    ("decimal_or", [S(s), N(or)]) => {
                        let n = s
                            .iter()
                            .all(u8::is_ascii_digit)
                            .then(|| std::str::from_utf8(s).ok()?.parse().ok())
                            .flatten();
                        N(n.unwrap_or(*or))
                    }
                    ("field", [S(s), S(sep), N(i)]) => {
                        if sep.is_empty() {
                            return Ok(S(b""));
                        }
                        let mut tail = *s;
                        for _ in 0..*i {
                            let Some(j) = tail.windows(sep.len()).position(|v| v == *sep) else {
                                return Ok(S(b""));
                            };
                            tail = &tail[j + sep.len()..];
                        }
                        let end = tail
                            .windows(sep.len())
                            .position(|v| v == *sep)
                            .unwrap_or(tail.len());
                        S(&tail[..end])
                    }
                    _ => {
                        let callee = self
                            .module
                            .iter()
                            .find(|f| f.name == *name)
                            .ok_or_else(internal)?;
                        let local = callee
                            .params
                            .iter()
                            .map(|(n, _)| n.as_str())
                            .zip(args)
                            .collect();
                        self.expr(&callee.body, &local, d)?
                    }
                }
            }
        })
    }
}
