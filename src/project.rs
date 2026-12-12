// Disk access stays in the CLI. The checker, agent service and browser only
// see a source string. Each piece maps back to its original file and offset.
use oil_lang::syntax;
use std::{
    collections::BTreeSet,
    fs, io,
    path::{Path, PathBuf},
};

struct File {
    path: PathBuf,
    text: String,
    start: usize,
    split: usize,
}
pub struct Project {
    pub source: String,
    files: Vec<File>,
    spans: Vec<(usize, usize, usize)>, // combined start, file index, local start
    problem: Option<(usize, syntax::Error)>, // file index, local error
}

// Check each module's tokens before declarations and bodies are reordered.
// Strings and comments are single tokens, so their contents cannot close a pair.
fn delimiters(tokens: &[syntax::Token<'_>]) -> syntax::Result<()> {
    let mut stack = Vec::new();
    for &t in tokens {
        match t.text {
            "{" | "(" | "[" => stack.push(t),
            "}" | ")" | "]" => {
                let Some(open) = stack.pop() else {
                    return Err(syntax::Error::new(
                        t.at,
                        "E002",
                        "unexpected closing delimiter",
                    ));
                };
                if !matches!((open.text, t.text), ("{", "}") | ("(", ")") | ("[", "]")) {
                    return Err(syntax::Error::new(t.at, "E002", "mismatched delimiter"));
                }
            }
            _ => {}
        }
    }
    if let Some(open) = stack.pop() {
        return Err(syntax::Error::new(
            open.at,
            "E002",
            format!("unclosed {}", open.text),
        ));
    }
    Ok(())
}

impl Project {
    pub fn load(path: &str, text: String) -> io::Result<Self> {
        let mut project = Self {
            source: String::new(),
            files: vec![],
            spans: vec![],
            problem: None,
        };
        if path == "-" || !text.contains("use") {
            project.files.push(File {
                path: path.into(),
                text: String::new(),
                start: 0,
                split: 0,
            });
            project.source = text;
            return Ok(project);
        }
        project.visit(path.into(), text, &mut BTreeSet::new())?;
        // Declarations from all files precede function bodies. Keep a newline
        // at boundaries so neither comments nor identifiers can join files.
        for declarations in [true, false] {
            for (i, file) in project.files.iter().enumerate() {
                let (start, end) = if declarations {
                    (file.start, file.split)
                } else {
                    (file.split, file.text.len())
                };
                if end > start {
                    if !project.source.is_empty() {
                        project.source.push('\n')
                    }
                    project.spans.push((project.source.len(), i, start));
                    project.source.push_str(&file.text[start..end]);
                }
            }
        }
        Ok(project)
    }
    fn visit(
        &mut self,
        path: PathBuf,
        text: String,
        active: &mut BTreeSet<PathBuf>,
    ) -> io::Result<()> {
        if active.len() >= 64 || !active.insert(path.clone()) {
            return Err(io::Error::other(format!(
                "cyclic or deep import at {}",
                path.display()
            )));
        }
        let mut start = 0;
        let mut split = text.len();
        let mut unterminated = None;
        let tokens = syntax::lex(&text);
        if let Ok(tokens) = &tokens {
            let mut it = tokens
                .iter()
                .filter(|t| !t.text.starts_with("//"))
                .peekable();
            while it.peek().is_some_and(|t| t.text == "use") {
                it.next();
                let name = it.next().map_or("", |t| t.text);
                let end = it.next().filter(|t| t.text == ";");
                if name.is_empty()
                    || !name.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_')
                    || end.is_none()
                {
                    return Err(io::Error::other(format!(
                        "{}: expected use name;",
                        path.display()
                    )));
                }
                start = end.unwrap().at + 1;
                let dep = path.with_file_name(format!("{name}.oil"));
                if self.files.iter().any(|f| f.path == dep) {
                    continue;
                }
                if dep.is_symlink() {
                    return Err(io::Error::other(format!(
                        "symlink import {}",
                        dep.display()
                    )));
                }
                let src = fs::read_to_string(&dep)
                    .map_err(|e| io::Error::new(e.kind(), format!("{}: {e}", dep.display())))?;
                self.visit(dep, src, active)?;
            }
            // Walk whole declarations. Contextual names (even `fn`) may
            // occur in a constant. A caller cannot supply the end of an
            // imported initializer when the prefixes are joined.
            while let Some(t) = it.next() {
                let end = match t.text {
                    "const" | "record" => ";",
                    "enum" => "}",
                    _ => {
                        split = t.at;
                        break;
                    }
                };
                if !it.any(|token| token.text == end) {
                    let message = if t.text == "const" {
                        "missing constant terminator"
                    } else {
                        "missing record terminator"
                    };
                    unterminated = Some(syntax::Error::new(t.at, "E002", message));
                    break;
                }
            }
        }
        if self.problem.is_none()
            && (active.len() > 1 || start != 0)
            && let Some(error) = tokens.and_then(|ts| delimiters(&ts)).err().or(unterminated)
        {
            self.problem = Some((self.files.len(), error));
        }
        active.remove(&path);
        self.files.push(File {
            path,
            text,
            start,
            split,
        });
        Ok(())
    }
    pub fn parse(&self) -> syntax::Result<syntax::Module> {
        if let Some((file, error)) = &self.problem {
            // Return a combined byte so all CLI diagnostics use locate() as usual.
            let &(start, _, local) = self
                .spans
                .iter()
                .rev()
                .find(|&&(_, i, offset)| i == *file && offset <= error.at)
                .unwrap();
            return Err(syntax::Error::new(
                start + (error.at - local),
                error.code,
                &error.message,
            ));
        }
        syntax::parse_with_files(&self.source, |at| self.span(at).map_or(0, |s| s.1))
    }
    pub fn entry_file(&self) -> usize {
        self.files.len() - 1
    }
    pub fn entry(&self) -> &str {
        if self.spans.is_empty() {
            &self.source
        } else {
            &self.files.last().unwrap().text
        }
    }
    fn span(&self, at: usize) -> Option<&(usize, usize, usize)> {
        let end = self.spans.partition_point(|s| s.0 <= at);
        self.spans[..end].last()
    }
    pub fn locate(&self, at: usize) -> (&Path, &str, usize) {
        let Some(&(start, index, offset)) = self.span(at) else {
            return (&self.files[0].path, &self.source, at);
        };
        let f = &self.files[index];
        (&f.path, &f.text, offset + at - start)
    }
    pub fn contains(&self, dest: &Path) -> bool {
        let Ok(dest) = dest.canonicalize() else {
            return false;
        };
        self.files
            .iter()
            .any(|f| f.path != Path::new("-") && f.path.canonicalize().is_ok_and(|p| p == dest))
    }
}
