mod constants;

use std::collections::{BTreeMap, BTreeSet};
use std::fmt;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Type {
    Num(u64, u64),
    // Declared width and inclusive endpoints. Only annotations need the
    // spelling. Inferred values use the same intervals as ordinary u64.
    Narrow(u8, u64, u64),
    Bool,
    Bytes,
    Unit,
    Entry,
    Json,
    Request,
    Response,
    Outcome,
    Optional(OptionPayload),
    Record(usize),
    Enum(usize),
}
// Only a constructor can refine the numeric payload. An annotation or
// a function boundary always describes the entire u64 domain.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum OptionPayload {
    Number(u64, u64),
    Bool,
    Bytes,
}
impl OptionPayload {
    pub fn ty(self) -> Type {
        match self {
            Self::Number(lo, hi) => Type::Num(lo, hi),
            Self::Bool => Type::Bool,
            Self::Bytes => Type::Bytes,
        }
    }
    pub fn widened(self) -> Self {
        match self {
            Self::Number(..) => Self::Number(0, u64::MAX),
            other => other,
        }
    }
}
pub const U64: Type = Type::Num(0, u64::MAX);
fn unsigned_max(bits: u8) -> u64 {
    u64::MAX >> (64 - bits)
}
impl Type {
    pub fn expanded(self) -> Self {
        match self {
            Type::Narrow(_, lo, hi) => Type::Num(lo, hi),
            other => other,
        }
    }
}
impl fmt::Display for Type {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            &U64 => "u64",
            Type::Num(a, b) => return write!(f, "u64[{a}..={b}]"),
            Type::Narrow(bits, lo, hi) => {
                write!(f, "u{bits}")?;
                if *lo != 0 || *hi != unsigned_max(*bits) {
                    write!(f, "[{lo}..={hi}]")?;
                }
                return Ok(());
            }
            Type::Bool => "bool",
            Type::Bytes => "bytes",
            Type::Unit => "unit",
            Type::Entry => "entry",
            Type::Json => "json",
            Type::Request => "request",
            Type::Response => "response",
            Type::Outcome => "result",
            Type::Optional(p) => return write!(f, "option<{}>", p.widened().ty()),
            Type::Record(i) => return write!(f, "record#{i}"),
            Type::Enum(i) => return write!(f, "enum#{i}"),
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
    pub(crate) fn wildcard_requires_enum(at: usize) -> Self {
        Self::new(at, "E024", "wildcard arm requires enum")
            .hint("Match both some and none for an option, or ok and err for a result.")
    }
}
pub type Result<T> = std::result::Result<T, Error>;

pub struct Record {
    pub name: String,
    pub fields: Vec<(String, Type)>,
}
pub struct EnumDef {
    pub name: String,
    pub variants: Vec<(String, Type)>,
}
pub struct Constant {
    pub at: usize,
    pub name: String,
    pub ty: Type,
    pub value: u64,
}
pub struct Module {
    pub constants: Vec<Constant>,
    pub records: Vec<Record>,
    pub enums: Vec<EnumDef>,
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
        match t {
            Type::Record(i) => self.records[i].name.clone(),
            Type::Enum(i) => self.enums[i].name.clone(),
            _ => t.to_string(),
        }
    }
}
pub struct Function {
    pub at: usize,
    pub file: usize,
    pub name: String,
    pub private: bool,
    pub export: bool,
    pub native_export: bool,
    pub external: bool,
    pub params: Vec<(String, Type)>,
    pub ret: Type,
    pub needs: BTreeSet<String>,
    pub body: Expr,
    pub calls: BTreeSet<String>,
    pub digest: blake3::Hash,
}
impl Function {
    // Oil identifiers cannot start with a digit. Keep shared symbols stable
    // and use this disjoint namespace only for file-local definitions.
    pub(crate) fn symbol(&self) -> std::borrow::Cow<'_, str> {
        if self.private {
            format!("{}_{}", self.file, self.name).into()
        } else {
            self.name.as_str().into()
        }
    }
}

#[derive(Default)]
pub(crate) struct Defs<'a> {
    shared: BTreeMap<&'a str, &'a Function>,
    private: BTreeMap<&'a str, BTreeMap<usize, &'a Function>>,
}
impl<'a> Defs<'a> {
    pub fn insert(&mut self, f: &'a Function) -> bool {
        if f.private {
            !self.shared.contains_key(f.name.as_str())
                && self
                    .private
                    .entry(&f.name)
                    .or_default()
                    .insert(f.file, f)
                    .is_none()
        } else {
            !self.private.contains_key(f.name.as_str()) && self.shared.insert(&f.name, f).is_none()
        }
    }
    pub fn get(&self, file: usize, name: &str) -> Option<&'a Function> {
        self.shared
            .get(name)
            .or_else(|| self.private.get(name)?.get(&file))
            .copied()
    }
}
impl<'a> FromIterator<&'a Function> for Defs<'a> {
    fn from_iter<I: IntoIterator<Item = &'a Function>>(functions: I) -> Self {
        let mut defs = Self::default();
        for f in functions {
            defs.insert(f);
        }
        defs
    }
}
pub struct Expr {
    pub at: usize,
    pub kind: Kind,
}
pub struct EnumArm {
    pub at: usize,
    pub enum_id: usize,
    pub variant: usize,
    pub binding: String,
    pub guard: Option<Expr>,
    pub body: Expr,
}
pub struct WildcardArm {
    pub at: usize,
    pub body: Box<Expr>,
}
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Jump {
    Break,
    Continue,
}
impl Jump {
    fn named(name: &str) -> Option<Self> {
        match name {
            "break" => Some(Self::Break),
            "continue" => Some(Self::Continue),
            _ => None,
        }
    }
}
pub enum Kind {
    Num(u64),
    Bool(bool),
    Bytes(String),
    Var(String),
    Field(Box<Expr>, String),
    Ascribe(Type, Box<Expr>),
    Call(String, Vec<Expr>),
    // Record id, (declaration index, value) pairs in source order, then optional base.
    Construct(usize, Vec<(usize, Expr)>, Option<Box<Expr>>),
    Bin(String, Box<Expr>, Box<Expr>),
    Not(Box<Expr>),
    Match(Box<Expr>, (String, Box<Expr>), (String, Box<Expr>)),
    Some(Box<Expr>),
    OptionMatch {
        subject: Box<Expr>,
        binding: String,
        some: Box<Expr>,
        none: Box<Expr>,
    },
    // Enum and variant indices are resolved against the module's declarations.
    Variant(usize, usize, Box<Expr>),
    EnumMatch(Box<Expr>, Vec<EnumArm>, Option<WildcardArm>),
    If(Box<Expr>, Box<Expr>, Box<Expr>),
    While(Box<Expr>, Box<Expr>),
    Jump(Jump),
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
    pub(crate) type_angle: bool,
}
pub fn lex(src: &str) -> Result<Vec<Token<'_>>> {
    let mut result = vec![];
    let s = src.as_bytes();
    let mut i = 0;
    let mut previous = ["", ""];
    let mut declaration = false;
    let mut option_arg = false;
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
        // In a type, let x:option<u64>=none has two tokens at the
        // closing angle. Keep both the formatter and token hashes in sync.
        let mut type_angle = false;
        // A record label can instead introduce a comparison such as
        // R(x: option < 1, y: option >= 1).
        if c == b'<'
            && (previous == ["->", "option"] || (declaration && previous == [":", "option"]))
        {
            option_arg = true;
            type_angle = true;
        } else if c == b'>' && option_arg {
            i = at + 1;
            option_arg = false;
            type_angle = true;
        }
        let text = &src[at..i];
        if !text.starts_with("//") {
            match text {
                "fn" | "let" => declaration = true,
                // 'record' alone can also be a label or a local name.
                "(" if previous[0] == "record" && word(previous[1]) => declaration = true,
                "->" | "=" | ";" => declaration = false,
                _ => {}
            }
            previous = [previous[1], text];
        }
        result.push(Token {
            at,
            text,
            type_angle,
        });
    }
    result.push(Token {
        at: src.len(),
        text: "",
        type_angle: false,
    });
    Ok(result)
}

const KEYWORDS: &[&str] = &[
    "try", "match", "fn", "export", "let", "if", "else", "while", "for", "fold", "in", "with",
    "true", "false", "needs", "extern",
];
fn ident(t: &str) -> bool {
    word(t) && !KEYWORDS.contains(&t)
}
fn word(t: &str) -> bool {
    t.starts_with(|c: char| c.is_ascii_alphabetic() || c == '_')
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
    parse_with_files(src, |_| 0)
}

// Resolve file identity from the original spans without rewriting tokens.
pub fn parse_with_files(src: &str, file_at: impl Fn(usize) -> usize) -> Result<Module> {
    let tokens = lex(src)?;
    let ts = tokens
        .into_iter()
        .filter(|t| !t.text.starts_with("//"))
        .collect();
    let mut p = Parser {
        ts,
        i: 0,
        depth: 0,
        bound_jumps: vec![],
        constants: BTreeMap::new(),
        records: vec![],
        enums: vec![],
        schema: blake3::Hasher::new(),
        calls: BTreeSet::new(),
    };
    let mut constants = vec![];
    while matches!(p.t(), "record" | "enum" | "const") {
        let declaration = p.t();
        p.i += 1;
        let start = p.i;
        if declaration == "const" {
            constants.push(p.constant()?);
        } else {
            let at = p.at();
            let name = p.declaration_name()?;
            if !name.as_bytes()[0].is_ascii_uppercase() || p.nominal(&name) {
                return Err(Error::new(
                    at,
                    "E002",
                    format!("expected a unique {declaration} name starting with a capital letter"),
                ));
            }
            if declaration == "enum" {
                p.enum_def(name)?;
            } else {
                p.record(name)?;
            }
        }
        // A constant can affect any body or signature, including via a
        // different constant or a record field. Hash the complete prefix.
        for t in &p.ts[start..p.i] {
            p.schema.update(t.text.as_bytes());
            p.schema.update(&[0]);
        }
    }
    let mut functions = vec![];
    while p.t() != "" {
        if p.t() == "const" {
            return Err(p.err("constants must precede functions"));
        }
        let start = p.at();
        let file = file_at(start);
        let f = p.function(file);
        // An imported header cannot give a body in another file access to
        // its private names. Keep incomplete declarations at their origin.
        let end = match &f {
            Ok(_) => p.ts[p.i - 1].at,
            Err(err) => err.at,
        };
        if file_at(end) != file {
            return Err(Error::new(start, "E002", "incomplete function declaration"));
        }
        functions.push(f?);
    }
    if functions.is_empty() {
        return Err(p.err("expected at least one function"));
    }
    Ok(Module {
        constants,
        functions,
        records: p.records,
        enums: p.enums,
    })
}
struct Parser<'a> {
    constants: BTreeMap<&'a str, u64>,
    records: Vec<Record>,
    enums: Vec<EnumDef>,
    schema: blake3::Hasher,
    ts: Vec<Token<'a>>,
    i: usize,
    depth: usize,
    // Only these two names affect how a standalone statement parses.
    bound_jumps: Vec<Jump>,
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
    fn nominal(&self, name: &str) -> bool {
        self.records.iter().any(|r| r.name == name) || self.enums.iter().any(|e| e.name == name)
    }
    fn declaration_name(&mut self) -> Result<String> {
        if self.constants.contains_key(self.t()) {
            return Err(Error::new(self.at(), "E010", "duplicate constant"));
        }
        self.name()
    }
    fn binding(&mut self) -> Result<String> {
        if self.constants.contains_key(self.t()) {
            return Err(Error::new(self.at(), "E010", "shadowed binding"));
        }
        self.name()
    }
    fn num(&mut self) -> Result<u64> {
        let n = self.t().parse().map_err(|_| self.err("integer overflow"))?;
        self.i += 1;
        Ok(n)
    }
    fn record(&mut self, name: String) -> Result<()> {
        self.need("(")?;
        let mut fields = vec![];
        let mut tags = 0;
        while !self.eat(")") {
            let at = self.at();
            let field = self.name()?;
            if fields.iter().any(|(n, _)| *n == field) {
                return Err(Error::new(at, "E002", format!("duplicate field '{field}'")));
            }
            self.need(":")?;
            let type_at = self.at();
            let ty = self.ty()?;
            match ty.expanded() {
                Type::Bool | Type::Num(..) => {}
                Type::Optional(_) => tags += 1,
                _ => {
                    return Err(Error::new(
                        type_at,
                        "E002",
                        "expected integer, bool or option field",
                    ));
                }
            }
            fields.push((field, ty));
            // Keep wide scalar-only records used by the reference tools.
            // A record with option tags must fit the native eight-word layout.
            if tags != 0 && fields.len() + tags > 8 {
                return Err(Error::new(at, "E002", "too many record words"));
            }
            if !self.eat(",") {
                self.need(")")?;
                break;
            }
        }
        if fields.is_empty() {
            return Err(self.err("empty record"));
        }
        self.need(";")?;
        self.records.push(Record { name, fields });
        Ok(())
    }
    fn enum_def(&mut self, name: String) -> Result<()> {
        self.need("{")?;
        let mut variants = vec![];
        if self.t() == "}" {
            return Err(self.err("an enum needs at least one variant"));
        }
        while !self.eat("}") {
            let at = self.at();
            let variant = self.name()?;
            if !variant.as_bytes()[0].is_ascii_uppercase() {
                return Err(Error::new(
                    at,
                    "E002",
                    "a variant name must start with a capital letter",
                ));
            }
            if variants.iter().any(|(n, _)| *n == variant) {
                return Err(Error::new(
                    at,
                    "E002",
                    format!("duplicate variant '{name}.{variant}'"),
                ));
            }
            self.need("(")?;
            let payload = if self.eat("bool") {
                Type::Bool
            } else if self.eat("u64") && self.t() != "[" {
                U64
            } else {
                return Err(self.err("a variant needs one u64 or bool payload"));
            };
            self.need(")")?;
            variants.push((variant, payload));
            if !self.eat(",") {
                self.need("}")?;
                break;
            }
        }
        self.enums.push(EnumDef { name, variants });
        Ok(())
    }
    fn endpoint(&mut self, limit: u64) -> Result<u64> {
        let at = self.at();
        let value = self.constant_expression(true)?;
        if value > limit {
            return Err(Error::new(at, "E002", "integer bound exceeds type"));
        }
        Ok(value)
    }
    fn unsigned(&mut self, bits: u8) -> Result<Type> {
        self.i += 1;
        let limit = unsigned_max(bits);
        let (lo, hi) = if self.eat("[") {
            let lo = self.endpoint(limit)?;
            self.need("..=")?;
            let at = self.at();
            let hi = self.endpoint(limit)?;
            if lo > hi {
                return Err(Error::new(at, "E002", "empty integer range"));
            }
            self.need("]")?;
            (lo, hi)
        } else {
            (0, limit)
        };
        Ok(if bits == 64 {
            Type::Num(lo, hi)
        } else {
            Type::Narrow(bits, lo, hi)
        })
    }
    fn ty(&mut self) -> Result<Type> {
        let t = match self.t() {
            "u8" => return self.unsigned(8),
            "u16" => return self.unsigned(16),
            "u32" => return self.unsigned(32),
            "u64" => return self.unsigned(64),
            "bool" => Type::Bool,
            "bytes" => Type::Bytes,
            "unit" => Type::Unit,
            "entry" => Type::Entry,
            "json" => Type::Json,
            "request" => Type::Request,
            "response" => Type::Response,
            "result" => Type::Outcome,
            "option" => {
                self.i += 1;
                self.need("<")?;
                let payload = match self.t() {
                    "u64" if self.ts[self.i + 1].text != "[" => OptionPayload::Number(0, u64::MAX),
                    "bool" => OptionPayload::Bool,
                    "bytes" => OptionPayload::Bytes,
                    _ => {
                        return Err(self
                            .err("invalid option payload type")
                            .hint("Use option<u64>, option<bool> or option<bytes>."));
                    }
                };
                self.i += 1;
                self.need(">")?;
                return Ok(Type::Optional(payload));
            }
            name => self
                .records
                .iter()
                .position(|r| r.name == name)
                .map(Type::Record)
                .or_else(|| {
                    self.enums
                        .iter()
                        .position(|e| e.name == name)
                        .map(Type::Enum)
                })
                .ok_or_else(|| self.err(format!("unknown type '{name}'")))?,
        };
        self.i += 1;
        Ok(t)
    }
    fn function(&mut self, file: usize) -> Result<Function> {
        let start = self.i;
        let export = self.eat("export");
        let native_export = export && self.eat("native");
        let private = !export && self.eat("private");
        let external = !export && !private && self.eat("extern");
        self.need("fn")?;
        let at = self.at();
        let name = self.declaration_name()?;
        self.need("(")?;
        let mut params = vec![];
        while !self.eat(")") {
            let n = self.binding()?;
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
            self.block_with(params.iter().map(|(name, _)| name))?
        };
        let mut hash = self.schema.clone();
        for tok in &self.ts[start..self.i] {
            hash.update(tok.text.as_bytes());
            hash.update(&[0]);
        }
        Ok(Function {
            at,
            file,
            private,
            export,
            native_export,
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
        self.block_with([])
    }
    fn block_with<'b>(&mut self, names: impl IntoIterator<Item = &'b String>) -> Result<Expr> {
        let at = self.at();
        self.need("{")?;
        let outer = self.bound_jumps.len();
        self.bound_jumps
            .extend(names.into_iter().filter_map(|n| Jump::named(n)));
        let block = self.block_tail(at)?;
        self.bound_jumps.truncate(outer);
        Ok(block)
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
                let at = self.at();
                let n = self.binding()?;
                if self.eat(":") {
                    annotation = Some((at, self.ty()?));
                }
                self.need("=")?;
                Some(n)
            } else {
                None
            };
            // Desugar a fallible binding to a match over the remainder of
            // this block. Neither the error path nor the operand is duplicated.
            // Use the try token for synthetic nodes. A binding named 'none'
            // must not pick up the operand's type at emission time.
            let pos = self.at();
            if let Some(key) = &name
                && annotation.is_none()
                && self.eat("try")
            {
                let value = self.expr(1)?;
                self.need(";")?;
                self.depth += 1;
                if self.depth > 96 {
                    return Err(self.err("too many nested fallible bindings"));
                }
                self.bound_jumps.extend(Jump::named(key));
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
            let mut e = if name.is_none()
                && let Some(jump) = Jump::named(self.t())
                && !self.bound_jumps.contains(&jump)
                && self.ts[self.i + 1].text != "("
            {
                let at = self.at();
                // Only a standalone word is a jump. Diagnose an unbound
                // name in e.g. "break 1" at the name, before the extra token.
                if !matches!(self.ts[self.i + 1].text, ";" | "}") {
                    return Err(
                        Error::new(at, "E014", format!("unknown binding '{}'", self.t()))
                            .hint("Use 'break' or 'continue' as a statement without a value."),
                    );
                }
                self.i += 1;
                Expr {
                    at,
                    kind: Kind::Jump(jump),
                }
            } else {
                self.expr(1)?
            };
            if let Some((at, ty)) = annotation {
                e = Expr {
                    at,
                    kind: Kind::Ascribe(ty, Box::new(e)),
                };
            }
            if name.is_none() && self.eat("}") {
                break e;
            }
            self.need(";")?;
            self.bound_jumps
                .extend(name.as_deref().and_then(Jump::named));
            stmts.push((name, e));
        };
        Ok(Expr {
            at,
            kind: Kind::Block(stmts, Box::new(tail)),
        })
    }
    fn variant(&mut self) -> Result<(usize, usize)> {
        let at = self.at();
        let name = self.name()?;
        self.need(".")?;
        let enum_id = self
            .enums
            .iter()
            .position(|e| e.name == name)
            .ok_or_else(|| Error::new(at, "E002", format!("unknown enum '{name}'")))?;
        let at = self.at();
        let tag = self.name()?;
        let variant = self.enums[enum_id]
            .variants
            .iter()
            .position(|(n, _)| *n == tag)
            .ok_or_else(|| {
                Error::new(at, "E024", format!("enum '{name}' has no variant '{tag}'"))
            })?;
        Ok((enum_id, variant))
    }
    fn field_label(&self) -> Option<Token<'a>> {
        (ident(self.t()) && self.ts[self.i + 1].text == ":").then_some(self.ts[self.i])
    }
    fn update_start(&self) -> bool {
        self.t() == "." && self.ts[self.i + 1].text == "."
    }
    fn mixed_record_args(&self, id: usize) -> Error {
        Error::new(
            self.at(),
            "E023",
            format!(
                "mixed record arguments in '{}'. You cannot mix positional fields with labels or a base",
                self.records[id].name
            ),
        )
    }
    fn construct(&mut self, id: usize, at: usize) -> Result<Kind> {
        let mut seen = self
            .field_label()
            .map(|_| vec![false; self.records[id].fields.len()]);
        let mut args = vec![];
        while !self.eat(")") {
            if self.update_start() {
                if seen.is_none() && !args.is_empty() {
                    return Err(self.mixed_record_args(id));
                }
                self.i += 2;
                if matches!(self.t(), ")" | "," | "") {
                    return Err(self.err("expected a record update base expression"));
                }
                let base = self.expr(1)?;
                if self.eat(",") && self.t() != ")" {
                    return Err(Error::new(
                        self.at(),
                        "E023",
                        "record update base must be last",
                    ));
                }
                self.need(")")?;
                return Ok(Kind::Construct(id, args, Some(Box::new(base))));
            }
            let index = match (self.field_label(), &mut seen) {
                (None, None) => args.len(),
                (Some(label), Some(seen)) => {
                    self.i += 2;
                    let Record { name, fields } = &self.records[id];
                    let key = label.text;
                    let Some(index) = fields.iter().position(|(n, _)| n == key) else {
                        return Err(Error::new(
                            label.at,
                            "E023",
                            format!("unknown field '{key}' in record '{name}'"),
                        ));
                    };
                    if seen[index] {
                        return Err(Error::new(
                            label.at,
                            "E023",
                            format!("duplicate field '{key}' in record '{name}'"),
                        ));
                    }
                    seen[index] = true;
                    index
                }
                _ => return Err(self.mixed_record_args(id)),
            };
            args.push((index, self.expr(1)?));
            if !self.eat(",") {
                self.need(")")?;
                break;
            }
        }
        if let Some(seen) = seen
            && args.len() != seen.len()
        {
            let Record { name, fields } = &self.records[id];
            let missing = fields
                .iter()
                .zip(seen)
                .filter(|(_, present)| !present)
                .map(|((key, _), _)| format!("'{key}'"))
                .collect::<Vec<_>>();
            return Err(Error::new(
                at,
                "E023",
                format!("record '{name}' missing fields {}", missing.join(", ")),
            ));
        }
        Ok(Kind::Construct(id, args, None))
    }
    fn match_binding(&mut self) -> Result<String> {
        self.need("(")?;
        let binding = self.binding()?;
        self.need(")")?;
        Ok(binding)
    }
    fn reject_wildcard(&self) -> Result<()> {
        if self.t() == "_" {
            return Err(Error::wildcard_requires_enum(self.at()));
        }
        Ok(())
    }
    fn match_expr(&mut self) -> Result<Kind> {
        let at = self.at();
        self.need("match")?;
        let subject = Box::new(self.expr(1)?);
        self.need("{")?;
        if matches!(self.t(), "some" | "none") {
            return self.option_match(at, subject);
        }
        if matches!(self.t(), "ok" | "err") {
            let error_first = self.t() == "err";
            self.need(if error_first { "err" } else { "ok" })?;
            let first = self.match_binding()?;
            let first_arm = self.block_with([&first])?;
            self.reject_wildcard()?;
            self.need(if error_first { "ok" } else { "err" })?;
            let second = self.match_binding()?;
            let second_arm = self.block_with([&second])?;
            self.reject_wildcard()?;
            self.need("}")?;
            let a = (first, Box::new(first_arm));
            let b = (second, Box::new(second_arm));
            let (ok, err) = if error_first { (b, a) } else { (a, b) };
            return Ok(Kind::Match(subject, ok, err));
        }
        if self.t() == "}" {
            return Err(self.err("expected at least one match arm"));
        }
        let mut arms = vec![];
        let mut wildcard = None;
        while !self.eat("}") {
            let at = self.at();
            if wildcard.is_some() {
                let message = if self.t() == "_" {
                    "duplicate wildcard arm"
                } else {
                    "wildcard arm must be last"
                };
                return Err(Error::new(at, "E024", message));
            }
            if self.eat("_") {
                if self.t() == "(" {
                    return Err(self.err("wildcard arm takes no payload"));
                }
                if self.t() == "if" {
                    return Err(self.err("wildcard arm cannot have a guard"));
                }
                wildcard = Some(WildcardArm {
                    at,
                    body: Box::new(self.block()?),
                });
                continue;
            }
            let (enum_id, variant) = self.variant()?;
            let binding = self.match_binding()?;
            // A payload named break or continue is a binding even in a
            // block nested inside the guard. Its scope ends with this arm.
            let outer = self.bound_jumps.len();
            self.bound_jumps.extend(Jump::named(&binding));
            let guard = if self.eat("if") {
                Some(self.expr(1)?)
            } else {
                None
            };
            let body = self.block()?;
            self.bound_jumps.truncate(outer);
            arms.push(EnumArm {
                at,
                enum_id,
                variant,
                binding,
                guard,
                body,
            });
        }
        Ok(Kind::EnumMatch(subject, arms, wildcard))
    }
    fn option_match(&mut self, at: usize, subject: Box<Expr>) -> Result<Kind> {
        let mut some = None;
        let mut none = None;
        while !self.eat("}") {
            self.reject_wildcard()?;
            let pattern = self.t();
            if (pattern == "some" && some.is_some()) || (pattern == "none" && none.is_some()) {
                return Err(Error::new(
                    self.at(),
                    "E024",
                    format!("duplicate match arm for '{pattern}'"),
                ));
            }
            if self.eat("some") {
                let name = self.match_binding()?;
                let body = self.block_with([&name])?;
                some = Some((name, Box::new(body)));
            } else if self.eat("none") {
                if self.t() == "(" {
                    return Err(self.err("none takes no payload"));
                }
                none = Some(Box::new(self.block()?));
            } else {
                return Err(self.err("expected some or none"));
            }
        }
        let missing = |name| {
            Error::new(
                at,
                "E024",
                format!("non-exhaustive match, missing '{name}'"),
            )
        };
        let (binding, some) = some.ok_or_else(|| missing("some"))?;
        Ok(Kind::OptionMatch {
            subject,
            binding,
            some,
            none: none.ok_or_else(|| missing("none"))?,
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
            // A constant has the same exact interval and representation
            // as a literal throughout checking, evaluation and emission.
            s if let Some(&value) = self.constants.get(s)
                && !(s == "with" && word(self.ts[self.i + 1].text)) =>
            {
                self.i += 1;
                if self.t() == "(" {
                    return Err(Error::new(at, "E022", "constant is not callable"));
                }
                Kind::Num(value)
            }
            "with" => {
                self.i += 1;
                let name = self.binding()?;
                self.need("=")?;
                self.need("read")?;
                self.need("(")?;
                let path = Box::new(self.expr(1)?);
                self.need(",")?;
                let limit = Box::new(self.expr(1)?);
                self.need(")")?;
                let body = Box::new(self.block_with([&name])?);
                Kind::Read {
                    name,
                    path,
                    limit,
                    body,
                }
            }
            "match" => self.match_expr()?,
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
                let item = self.binding()?;
                let number = if self.eat(",") {
                    Some(self.binding()?)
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
                    let n = self.binding()?;
                    self.need("=")?;
                    Some((n, Box::new(self.expr(1)?)))
                } else {
                    None
                };
                let number = match &source {
                    Source::Lines(number) => number.as_ref(),
                    _ => None,
                };
                let bindings = std::iter::once(&item)
                    .chain(number)
                    .chain(acc.as_ref().map(|(name, _)| name));
                let body = Box::new(self.block_with(bindings)?);
                Kind::Loop {
                    item,
                    source,
                    acc,
                    body,
                }
            }
            s if s.starts_with('"') => {
                let value = serde_json::from_str(s)
                    .map_err(|_| self.err("invalid string, use JSON escapes"))?;
                self.i += 1;
                Kind::Bytes(value)
            }
            s if s.starts_with(|c: char| c.is_ascii_digit()) => Kind::Num(self.num()?),
            // A field projection has no argument list. Test for '(' so an
            // uppercase local and an enum can still share the same spelling.
            s if ident(s)
                && self.ts[self.i + 1].text == "."
                && self.ts.get(self.i + 3).is_some_and(|t| t.text == "(") =>
            {
                let (enum_id, variant) = self.variant()?;
                self.need("(")?;
                let payload = Box::new(self.expr(1)?);
                self.need(")")?;
                Kind::Variant(enum_id, variant, payload)
            }
            s if ident(s) => {
                let name = self.name()?;
                if !self.eat("(") {
                    Kind::Var(name)
                } else if name == "none" {
                    return Err(Error::new(at, "E022", "none takes no payload")
                        .hint("Write 'none' without parentheses."));
                } else if name == "some" {
                    self.calls.insert(name);
                    let arity = || Error::new(at, "E022", "'some' takes one payload");
                    if self.t() == ")" {
                        return Err(arity());
                    }
                    let payload = self.expr(1)?;
                    if self.t() == "," {
                        return Err(arity());
                    }
                    self.need(")")?;
                    Kind::Some(Box::new(payload))
                } else if let Some(id) = self.records.iter().position(|r| r.name == name) {
                    self.calls.insert(name);
                    self.construct(id, at)?
                } else {
                    self.calls.insert(name.clone());
                    let mut args = vec![];
                    while !self.eat(")") {
                        if self.field_label().is_some() {
                            return Err(self.err("field labels require a record constructor"));
                        }
                        if self.update_start() {
                            return Err(self.err("record updates require a record constructor"));
                        }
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
