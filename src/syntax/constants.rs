use super::{Constant, Error, Parser, Result, Token, Type, prec, word};
use std::collections::BTreeSet;
use std::sync::LazyLock;

// Keep the native namespace reserved even for primitives unavailable in
// the reference evaluator. The catalogue is generated from bootstrap/oil.oil.
static NATIVE_BUILTINS: LazyLock<BTreeSet<String>> = LazyLock::new(|| {
    let catalogue: serde_json::Value =
        serde_json::from_str(include_str!("../../bootstrap/agent/builtins.json")).unwrap();
    catalogue["builtins"]
        .as_array()
        .unwrap()
        .iter()
        .map(|item| item["name"].as_str().unwrap().to_owned())
        .collect()
});

fn binary(op: Token<'_>, x: u64, y: u64) -> Result<u64> {
    let overflow = |msg| Error::new(op.at, "E040", msg);
    let zero = || Error::new(op.at, "E041", "possible division by zero");
    match op.text {
        "+" => x
            .checked_add(y)
            .ok_or_else(|| overflow("possible addition overflow")),
        "-" => x
            .checked_sub(y)
            .ok_or_else(|| overflow("possible underflow")),
        "*" => x
            .checked_mul(y)
            .ok_or_else(|| overflow("possible multiplication overflow")),
        "/" => x.checked_div(y).ok_or_else(zero),
        "%" => x.checked_rem(y).ok_or_else(zero),
        "&" => Ok(x & y),
        "^" => Ok(x ^ y),
        "|" => Ok(x | y),
        _ => unreachable!(),
    }
}

impl<'a> Parser<'a> {
    pub(super) fn constant(&mut self) -> Result<Constant> {
        let at = self.at();
        let name = self.t();
        if !word(name) {
            return Err(self.err("expected an identifier"));
        }
        if matches!(
            name,
            "ok" | "err"
                | "defer"
                | "and_then"
                | "recover"
                | "run"
                | "true"
                | "false"
                | "some"
                | "none"
                | "if"
                | "while"
                | "for"
                | "fold"
                | "match"
                | "let"
                | "try"
                | "break"
                | "continue"
        ) {
            return Err(Error::new(at, "E010", "invalid constant name"));
        }
        if self.constants.contains_key(name)
            || self.nominal(name)
            || crate::check::callable_builtin(name)
            || NATIVE_BUILTINS.contains(name)
        {
            return Err(Error::new(at, "E010", "duplicate constant"));
        }
        if self.constants.len() == 2048 {
            return Err(self.err("too many constants"));
        }
        self.i += 1;
        self.need(":")?;
        if self.t() != "u64" {
            return Err(self.err("expected u64 constant"));
        }
        let ty = self.unsigned(64)?;
        self.need("=")?;
        let value = self.constant_expression(false)?;
        if let Type::Num(lo, hi) = ty
            && !(lo..=hi).contains(&value)
        {
            return Err(Error::new(at, "E020", "constant outside declared range"));
        }
        if !self.eat(";") {
            return Err(self.err("missing constant terminator"));
        }
        // Publish only after checking both bounds and the entire initializer.
        self.constants.insert(name, value);
        Ok(Constant {
            at,
            name: name.to_owned(),
            ty,
            value,
        })
    }

    fn constant_operand(&mut self, bound: bool) -> Result<u64> {
        let text = self.t();
        if text.starts_with(|c: char| c.is_ascii_digit()) {
            return self.num();
        }
        if word(text) && self.ts[self.i + 1].text == "(" {
            return Err(self.err("call in constant expression"));
        }
        if let Some(&value) = self.constants.get(text) {
            self.i += 1;
            return Ok(value);
        }
        if bound {
            return Err(self.err("expected integer bound"));
        }
        if word(text) && !matches!(text, "true" | "false") {
            return Err(Error::new(self.at(), "E014", "unknown constant"));
        }
        Err(self.err("expected constant expression"))
    }

    // Parentheses and pending operators share the native 512-slot limit.
    // Evaluate on reduction, keeping long left-associative chains shallow
    // and checking every intermediate before any later operation.
    pub(super) fn constant_expression(&mut self, bound: bool) -> Result<u64> {
        let mut stack: Vec<(Token<'a>, u64)> = Vec::new();
        let mut value = 0;
        loop {
            if self.t() != "(" {
                value = self.constant_operand(bound)?;
                loop {
                    let priority = prec(self.t());
                    if priority >= prec("|")
                        && stack.last().is_none_or(|(op, _)| priority > prec(op.text))
                    {
                        break;
                    }
                    let Some((op, left)) = stack.pop() else {
                        if priority != 0 {
                            return Err(self.err("expected unsigned constant operator"));
                        }
                        return Ok(value);
                    };
                    if op.text == "(" {
                        self.need(")")?;
                    } else {
                        value = binary(op, left, value)?;
                    }
                }
            }
            if stack.len() == 512 {
                return Err(self.err("constant expression nesting limit"));
            }
            stack.push((self.ts[self.i], value));
            self.i += 1;
        }
    }
}
