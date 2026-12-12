use crate::syntax::{Result, lex};

// Preserve comments, parentheses and the exact spelling of literals.
pub fn module(src: &str) -> Result<String> {
    let tokens = lex(src)?;
    let mut out = String::new();
    let mut indent = 0;
    let mut effects = false;
    let mut prev = "";
    let mut last_token = "";
    for tok in tokens {
        let t = tok.text;
        if t.is_empty() {
            break;
        }
        let comment = t.starts_with("//");
        if t == "{" && last_token == "needs" {
            effects = true
        }
        let closing = t == "}" && !effects;
        if closing {
            indent -= 1
        }
        let newline = closing
            || prev.starts_with("//")
            || prev == ";"
            || (prev == "}" && t == "err")
            || (prev == "{" && !effects)
            || (prev == "}" && indent == 0 && matches!(t, "fn" | "export" | "extern"))
            || (comment && !out.is_empty() && src[..tok.at].ends_with('\n'));
        if newline && !out.is_empty() {
            out.push('\n');
            if indent == 0 && prev == "}" && !closing {
                out.push('\n')
            }
            out.push_str(&"    ".repeat(indent));
        } else if !out.is_empty()
            && !matches!(t, "." | ";" | "," | ":" | ")" | "[" | "]" | "..=")
            && !matches!(prev, "." | "(" | "[" | "!" | "..=")
            && (t != "("
                || matches!(prev, "if" | "while" | "with" | "=" | "," | ":")
                || crate::syntax::prec(prev) > 0)
        {
            out.push(' ');
        }
        out.push_str(t.trim_end());
        if t == "{" && !effects {
            indent += 1
        }
        if t == "}" && effects {
            effects = false
        }
        if !comment {
            last_token = t;
        }
        prev = t;
    }
    out.push('\n');
    Ok(out)
}
