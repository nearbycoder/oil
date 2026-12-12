use crate::syntax::{Result, lex};

// Preserve comments, parentheses and the exact spelling of literals.
pub fn module(src: &str) -> Result<String> {
    let tokens = lex(src)?;
    let mut out = String::new();
    let mut indent = 0;
    let mut effects = false;
    let mut variants = false;
    let mut after_type_open = false;
    let mut prev = "";
    let mut last_token = "";
    for tok in tokens {
        let t = tok.text;
        if t.is_empty() {
            break;
        }
        let comment = t.starts_with("//");
        if t == "enum" && indent == 0 && matches!(last_token, "" | ";" | "}") {
            variants = true;
        }
        if t == "{" && indent == 0 && last_token == "needs" {
            effects = true
        }
        let closing = t == "}" && !effects;
        if closing {
            indent -= 1
        }
        let newline = closing
            || prev.starts_with("//")
            || prev == ";"
            || (prev == "," && variants && !comment)
            // A name after a block starts another arm or declaration.
            || (prev == "}" && t != "else"
                && t.starts_with(|c: char| c.is_ascii_alphabetic() || c == '_'))
            || (prev == "{" && !effects)
            || (comment && src[..tok.at].trim_end_matches([' ', '\t']).ends_with('\n'));
        if newline && !out.is_empty() {
            out.push('\n');
            if indent == 0 && prev == "}" && !closing {
                out.push('\n')
            }
            out.push_str(&"    ".repeat(indent));
        } else if !out.is_empty()
            && !tok.type_angle
            && (!after_type_open || comment)
            && (t != "." || prev == ",")
            && (prev != "." || comment)
            && !matches!(t, ";" | "," | ":" | ")" | "[" | "]" | "..=")
            && !matches!(prev, "(" | "[" | "!" | "..=")
            && (t != "("
                || matches!(prev, "if" | "while" | "match" | "with" | "=" | "," | ":")
                || crate::syntax::prec(prev) > 0)
        {
            out.push(' ');
        }
        out.push_str(t.trim_end());
        if t == "{" && !effects {
            indent += 1
        }
        if t == "}" {
            effects = false;
            variants = false;
        }
        if !comment {
            last_token = t;
        }
        prev = t;
        after_type_open = tok.type_angle && t == "<";
    }
    out.push('\n');
    Ok(out)
}
