use std::collections::BTreeSet;
use std::fmt;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Type {
    Num(u64, u64),
    Bool,
    Bytes,
    Unit,
    Entry,
    Json,
    Request,
    Response,
    Outcome,
    Record(usize),
}
pub const U64: Type = Type::Num(0, u64::MAX);
impl fmt::Display for Type {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            &U64 => "u64",
            Type::Num(a, b) => return write!(f, "u64[{a}..={b}]"),
            Type::Bool => "bool",
            Type::Bytes => "bytes",
            Type::Unit => "unit",
            Type::Entry => "entry",
            Type::Json => "json",
            Type::Request => "request",
            Type::Response => "response",
            Type::Outcome => "result",
            Type::Record(i) => return write!(f, "record#{i}"),
        })
    }
}

#[derive(Debug)]
pub struct Error {
    pub at: usize,
    pub code: &'static str,
    pub message: String,
    pub help: Option<String>,
}
impl Error {
    pub fn new(at: usize, code: &'static str, message: impl Into<String>) -> Self {
        Self {
            at,
            code,
            message: message.into(),
            help: None,
        }
    }
    pub fn hint(mut self, help: impl Into<String>) -> Self {
        self.help = Some(help.into());
        self
    }
}
pub type Result<T> = std::result::Result<T, Error>;

pub struct Record {
    pub name: String,
    pub fields: Vec<(String, Type)>,
}
pub struct Module {
    pub records: Vec<Record>,
    pub functions: Vec<Function>,
}
impl std::ops::Deref for Module {
    type Target = [Function];
    fn deref(&self) -> &Self::Target {
        &self.functions
    }
}
impl Module {
    pub fn type_name(&self, t: Type) -> String {
        if let Type::Record(i) = t {
            self.records[i].name.clone()
        } else {
            t.to_string()
        }
    }
}
pub struct Function {
    pub at: usize,
    pub name: String,
    pub export: bool,
    pub external: bool,
    pub params: Vec<(String, Type)>,
    pub ret: Type,
    pub needs: BTreeSet<String>,
    pub body: Expr,
    pub calls: BTreeSet<String>,
    pub digest: blake3::Hash,
}
pub struct Expr {
    pub at: usize,
    pub kind: Kind,
}
pub enum Kind {
    Num(u64),
    Bool(bool),
    Bytes(String),
    Var(String),
    Field(Box<Expr>, String),
    Ascribe(Type, Box<Expr>),
    Call(String, Vec<Expr>),
    Bin(String, Box<Expr>, Box<Expr>),
    Not(Box<Expr>),
    Match(Box<Expr>, (String, Box<Expr>), (String, Box<Expr>)),
    If(Box<Expr>, Box<Expr>, Box<Expr>),
    While(Box<Expr>, Box<Expr>),
    Block(Vec<(Option<String>, Expr)>, Box<Expr>),
    Unit,
    Read {
        name: String,
        path: Box<Expr>,
        limit: Box<Expr>,
        body: Box<Expr>,
    },
    Loop {
        item: String,
        source: Source,
        acc: Option<(String, Box<Expr>)>,
        body: Box<Expr>,
    },
}
pub enum Source {
    Lines(Option<String>),
    JsonLines,
    Walk,
    Range(Box<Expr>),
    Bytes(Box<Expr>),
}

#[derive(Clone, Copy)]
pub struct Token<'s> {
    pub at: usize,
    pub text: &'s str,
}
pub fn lex(src: &str) -> Result<Vec<Token<'_>>> {
    let mut result = vec![];
    let s = src.as_bytes();
    let mut i = 0;
    while i < s.len() {
        let at = i;
        let c = s[i];
        i += 1;
        match c {
            b'/' if s.get(i) == Some(&b'/') => {
                i += src[i..].find('\n').unwrap_or(s.len() - i);
            }
            b'"' => loop {
                match s.get(i) {
                    Some(b'"') => {
                        i += 1;
                        break;
                    }
                    None | Some(b'\n') => {
                        return Err(Error::new(at, "E001", "unterminated string"));
                    }
                    Some(b'\\') => i += 2,
                    _ => i += 1,
                }
            },
            b'0'..=b'9' => {
                while s.get(i).is_some_and(u8::is_ascii_digit) {
                    i += 1;
                }
            }
            b'a'..=b'z' | b'A'..=b'Z' | b'_' => {
                while s
                    .get(i)
                    .is_some_and(|b| b.is_ascii_alphanumeric() || *b == b'_')
                {
                    i += 1;
                }
            }
            b if b.is_ascii_whitespace() => continue,
            _ if src[at..].starts_with("..=") => i += 2,
            _ if matches!(
                s.get(at..at + 2),
                Some(b"->" | b"==" | b"!=" | b"<=" | b">=" | b"&&" | b"||")
            ) =>
            {
                i += 1
            }
            _ if b"()[]{},.;:=+-*/%<>!^&|".contains(&c) => {}
            _ => {
                return Err(Error::new(
                    at,
                    "E001",
                    format!(
                        "unexpected character '{}'",
                        src[at..].chars().next().unwrap()
                    ),
                ));
            }
        }
        result.push(Token {
            at,
            text: &src[at..i],
        });
    }
    result.push(Token {
        at: src.len(),
        text: "",
    });
    Ok(result)
}

const KEYWORDS: &[&str] = &[
    "try", "match", "fn", "export", "let", "if", "else", "while", "for", "fold", "in", "with",
    "true", "false", "needs", "extern",
];
fn ident(t: &str) -> bool {
    t.starts_with(|c: char| c.is_ascii_alphabetic() || c == '_') && !KEYWORDS.contains(&t)
}
pub fn prec(op: &str) -> u8 {
    match op {
        "||" => 1,
        "&&" => 2,
        "==" | "!=" => 3,
        "<" | "<=" | ">" | ">=" => 4,
        "|" => 5,
        "^" => 6,
        "&" => 7,
        "+" | "-" => 8,
        "*" | "/" | "%" => 9,
        _ => 0,
    }
}
pub fn parse(src: &str) -> Result<Module> {
    let tokens = lex(src)?;
    let ts = tokens
        .into_iter()
        .filter(|t| !t.text.starts_with("//"))
        .collect();
    let mut p = Parser {
        ts,
        i: 0,
        depth: 0,
        records: vec![],
        schema: blake3::Hasher::new(),
        calls: BTreeSet::new(),
    };
    while p.eat("record") {
        let start = p.i;
        let name = p.name()?;
        if !name.as_bytes()[0].is_ascii_uppercase() || p.records.iter().any(|r| r.name == name) {
            return Err(p.err("expected a unique record name starting with a capital letter"));
        }
        p.need("(")?;
        let mut fields = vec![];
        while !p.eat(")") {
            let field = p.name()?;
            p.need(":")?;
            let ty = p.ty()?;
            if fields.iter().any(|(n, _)| *n == field) || !matches!(ty, Type::Bool | Type::Num(..))
            {
                return Err(p.err("record fields need distinct names and scalar types"));
            }
            fields.push((field, ty));
            if !p.eat(",") {
                p.need(")")?;
                break;
            }
        }
        if fields.is_empty() {
            return Err(p.err("empty record"));
        }
        p.need(";")?;
        for t in &p.ts[start..p.i] {
            p.schema.update(t.text.as_bytes());
            p.schema.update(&[0]);
        }
        p.records.push(Record { name, fields });
    }
    let mut functions = vec![];
    while p.t() != "" {
        functions.push(p.function()?);
    }
    if functions.is_empty() {
        return Err(p.err("expected at least one function"));
    }
    Ok(Module {
        functions,
        records: p.records,
    })
}
struct Parser<'a> {
    records: Vec<Record>,
    schema: blake3::Hasher,
    ts: Vec<Token<'a>>,
    i: usize,
    depth: usize,
    calls: BTreeSet<String>,
}
impl<'a> Parser<'a> {
    fn t(&self) -> &'a str {
        self.ts[self.i].text
    }
    fn at(&self) -> usize {
        self.ts[self.i].at
    }
    fn err(&self, msg: impl Into<String>) -> Error {
        Error::new(self.at(), "E002", msg)
    }
    fn eat(&mut self, t: &str) -> bool {
        if self.t() == t {
            self.i += 1;
            true
        } else {
            false
        }
    }
    fn need(&mut self, t: &str) -> Result<()> {
        if !self.eat(t) {
            let got = if self.t().is_empty() {
                "end of input"
            } else {
                self.t()
            };
            return Err(self.err(format!("expected '{t}', found '{got}'")));
        }
        Ok(())
    }
    fn name(&mut self) -> Result<String> {
        let s = self.t();
        if !ident(s) {
            return Err(self.err("expected an identifier"));
        }
        self.i += 1;
        Ok(s.to_string())
    }
    fn num(&mut self) -> Result<u64> {
        let n = self
            .t()
            .parse()
            .map_err(|_| self.err("expected an unsigned 64-bit integer"))?;
        self.i += 1;
        Ok(n)
    }
    fn ty(&mut self) -> Result<Type> {
        if self.eat("u64") {
            if !self.eat("[") {
                return Ok(U64);
            }
            let lo = self.num()?;
            self.need("..=")?;
            let hi = self.num()?;
            if lo > hi {
                return Err(self.err("empty integer range"));
            }
            self.need("]")?;
            return Ok(Type::Num(lo, hi));
        }
        let t = match self.t() {
            "bool" => Type::Bool,
            "bytes" => Type::Bytes,
            "unit" => Type::Unit,
            "entry" => Type::Entry,
            "json" => Type::Json,
            "request" => Type::Request,
            "response" => Type::Response,
            "result" => Type::Outcome,
            name => Type::Record(
                self.records
                    .iter()
                    .position(|r| r.name == name)
                    .ok_or_else(|| self.err(format!("unknown type '{name}'")))?,
            ),
        };
        self.i += 1;
        Ok(t)
    }
    fn function(&mut self) -> Result<Function> {
        let start = self.i;
        let export = self.eat("export");
        let external = !export && self.eat("extern");
        self.need("fn")?;
        let at = self.at();
        let name = self.name()?;
        self.need("(")?;
        let mut params = vec![];
        while !self.eat(")") {
            let n = self.name()?;
            self.need(":")?;
            params.push((n, self.ty()?));
            if !self.eat(",") {
                self.need(")")?;
                break;
            }
        }
        self.need("->")?;
        let ret = self.ty()?;
        let mut needs = BTreeSet::new();
        if self.eat("needs") {
            self.need("{")?;
            while !self.eat("}") {
                if !matches!(
                    self.t(),
                    "stdin" | "stdout" | "fs" | "args" | "native" | "network"
                ) {
                    return Err(self.err("expected args, stdin, stdout, fs, native or network"));
                }
                if !needs.insert(self.name()?) {
                    return Err(self.err("duplicate effect"));
                }
                if !self.eat(",") {
                    self.need("}")?;
                    break;
                }
            }
        }
        let body = if external {
            self.need(";")?;
            Expr {
                at,
                kind: Kind::Unit,
            }
        } else {
            self.block()?
        };
        let mut hash = self.schema.clone();
        for tok in &self.ts[start..self.i] {
            hash.update(tok.text.as_bytes());
            hash.update(&[0]);
        }
        Ok(Function {
            at,
            export,
            external,
            name,
            params,
            ret,
            needs,
            body,
            calls: std::mem::take(&mut self.calls),
            digest: hash.finalize(),
        })
    }
    fn block(&mut self) -> Result<Expr> {
        let at = self.at();
        self.need("{")?;
        self.block_tail(at)
    }
    fn block_tail(&mut self, at: usize) -> Result<Expr> {
        let mut stmts = vec![];
        let tail = loop {
            if self.eat("}") {
                break Expr {
                    at,
                    kind: Kind::Unit,
                };
            }
            let mut annotation = None;
            let name = if self.eat("let") {
                let n = self.name()?;
                if self.eat(":") {
                    annotation = Some(self.ty()?);
                }
                self.need("=")?;
                Some(n)
            } else {
                None
            };
            // Desugar a fallible binding to a match over the remainder of
            // this block. Neither the error path nor the operand is duplicated.
            if let Some(key) = &name
                && annotation.is_none()
                && self.eat("try")
            {
                let pos = self.at();
                let value = self.expr(1)?;
                self.need(";")?;
                self.depth += 1;
                if self.depth > 96 {
                    return Err(self.err("too many nested fallible bindings"));
                }
                let rest = self.block_tail(self.at())?;
                self.depth -= 1;
                let arg = Expr {
                    at: pos,
                    kind: Kind::Var(key.clone()),
                };
                let error = Expr {
                    at: pos,
                    kind: Kind::Call("err".into(), vec![arg]),
                };
                break Expr {
                    at: pos,
                    kind: Kind::Match(
                        Box::new(value),
                        (key.clone(), Box::new(rest)),
                        (key.clone(), Box::new(error)),
                    ),
                };
            }
            let mut e = self.expr(1)?;
            if let Some(ty) = annotation {
                e = Expr {
                    at: e.at,
                    kind: Kind::Ascribe(ty, Box::new(e)),
                };
            }
            if name.is_none() && self.eat("}") {
                break e;
            }
            self.need(";")?;
            stmts.push((name, e));
        };
        Ok(Expr {
            at,
            kind: Kind::Block(stmts, Box::new(tail)),
        })
    }
    fn expr(&mut self, min: u8) -> Result<Expr> {
        self.depth += 1;
        if self.depth > 96 {
            return Err(self.err("expression nesting limit exceeded"));
        }
        let at = self.at();
        let kind = match self.t() {
            "true" | "false" => {
                let b = self.t() == "true";
                self.i += 1;
                Kind::Bool(b)
            }
            "!" => {
                self.i += 1;
                Kind::Not(Box::new(self.expr(10)?))
            }
            "(" => {
                self.i += 1;
                let e = self.expr(1)?;
                self.need(")")?;
                e.kind
            }
            "with" => {
                self.i += 1;
                let name = self.name()?;
                self.need("=")?;
                self.need("read")?;
                self.need("(")?;
                let path = Box::new(self.expr(1)?);
                self.need(",")?;
                let limit = Box::new(self.expr(1)?);
                self.need(")")?;
                Kind::Read {
                    name,
                    path,
                    limit,
                    body: Box::new(self.block()?),
                }
            }
            "match" => {
                self.i += 1;
                let subject = Box::new(self.expr(1)?);
                self.need("{")?;
                let mut arm = |tag: &str| -> Result<_> {
                    self.need(tag)?;
                    self.need("(")?;
                    let binding = self.name()?;
                    self.need(")")?;
                    Ok((binding, Box::new(self.block()?)))
                };
                let ok = arm("ok")?;
                let err = arm("err")?;
                self.need("}")?;
                Kind::Match(subject, ok, err)
            }
            "if" => {
                self.i += 1;
                let test = self.expr(1)?;
                let yes = self.block()?;
                let no = if self.eat("else") {
                    self.block()?
                } else {
                    Expr {
                        at,
                        kind: Kind::Unit,
                    }
                };
                Kind::If(Box::new(test), Box::new(yes), Box::new(no))
            }
            "while" => {
                self.i += 1;
                Kind::While(Box::new(self.expr(1)?), Box::new(self.block()?))
            }
            "for" | "fold" => {
                let fold = self.t() == "fold";
                self.i += 1;
                let item = self.name()?;
                let number = if self.eat(",") {
                    Some(self.name()?)
                } else {
                    None
                };
                self.need("in")?;
                if number.is_some() && self.t() != "lines" {
                    return Err(self.err("a second loop binding requires lines()"));
                }
                let source = match self.t() {
                    "lines" | "json_lines" | "walk" | "range" | "bytes" => {
                        let op = self.t();
                        self.i += 1;
                        self.need("(")?;
                        let src = match op {
                            "lines" => Source::Lines(number),
                            "json_lines" => Source::JsonLines,
                            "walk" => Source::Walk,
                            "range" => Source::Range(Box::new(self.expr(1)?)),
                            _ => Source::Bytes(Box::new(self.expr(1)?)),
                        };
                        self.need(")")?;
                        src
                    }
                    _ => {
                        return Err(self.err(
                            "expected lines(), json_lines(), walk(), range(n) or bytes(view)",
                        ));
                    }
                };
                let acc = if fold {
                    self.need("with")?;
                    let n = self.name()?;
                    self.need("=")?;
                    Some((n, Box::new(self.expr(1)?)))
                } else {
                    None
                };
                Kind::Loop {
                    item,
                    source,
                    acc,
                    body: Box::new(self.block()?),
                }
            }
            s if s.starts_with('"') => {
                let value = serde_json::from_str(s)
                    .map_err(|_| self.err("invalid string, use JSON escapes"))?;
                self.i += 1;
                Kind::Bytes(value)
            }
            s if s.starts_with(|c: char| c.is_ascii_digit()) => Kind::Num(self.num()?),
            s if ident(s) => {
                let name = self.name()?;
                if !self.eat("(") {
                    Kind::Var(name)
                } else {
                    self.calls.insert(name.clone());
                    let mut args = vec![];
                    while !self.eat(")") {
                        args.push(self.expr(1)?);
                        if !self.eat(",") {
                            self.need(")")?;
                            break;
                        }
                    }
                    // A named HTTP callback is a real dependency for cycle
                    // detection and invalidation of the caller's cached check.
                    if name == "http_serve"
                        && let [
                            _,
                            Expr {
                                kind: Kind::Var(handler),
                                ..
                            },
                        ] = args.as_slice()
                    {
                        self.calls.insert(handler.clone());
                    }
                    Kind::Call(name, args)
                }
            }
            _ => return Err(self.err("expected an expression")),
        };
        let mut left = Expr { at, kind };
        if self.eat(".") {
            left = Expr {
                at,
                kind: Kind::Field(Box::new(left), self.name()?),
            };
        }
        let mut length = 0;
        while prec(self.t()) >= min {
            length += 1;
            if length > 96 {
                return Err(self.err("split this expression with 'let'"));
            }
            let op = self.t();
            let at = self.at();
            self.i += 1;
            let rhs = self.expr(prec(op) + 1)?;
            left = Expr {
                at,
                kind: Kind::Bin(op.to_owned(), Box::new(left), Box::new(rhs)),
            };
        }
        self.depth -= 1;
        Ok(left)
    }
}
