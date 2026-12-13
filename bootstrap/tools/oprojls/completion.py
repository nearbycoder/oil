"""Completion hints from a verified declaration index and the live prefix.

The unfinished prefix is deliberately advisory. It never supplies locations,
rename sites or a fallback for a semantic navigation request.
"""

import json
from pathlib import PurePosixPath
import re

from project import TOOLS, require


TYPES = "unit bool bytes slice option result u8 u16 u32 u64 i8 i16 i32 i64".split()
WORDS = ("fn private let const needs record enum model use borrow if else match try some none ok err true false "
         "for in while fold with break continue range defer run on_exit and_then recover array_get array_set "
         "array_with").split()
# CompletionItemKind from the Language Server Protocol.
FUNCTION, FIELD, VARIABLE, MODULE, ENUM, KEYWORD, MEMBER, CONSTANT, STRUCT, TYPE_PARAMETER = (
    3, 5, 6, 9, 13, 14, 20, 21, 22, 25)
KINDS = {"function": FUNCTION, "record": STRUCT, "enum": ENUM}
ID = r"[A-Za-z_][A-Za-z_0-9]*"
TOKEN = re.compile(r'\s+|//[^\n\r]*|f"|' + ID + r'|[0-9]+|->|::|\.\.|==|!=|.')
STRING = re.compile(r'\\.|[^"\\{}\n\r]+|.')
PAIRS = {")": "(", "]": "[", "}": "{"}


def prefix(text):
    """Skip escaped strings and comments, entering code in f-string holes."""
    tokens, modes = [], ["code"]
    pos = 0
    while pos < len(text):
        mode = modes[-1]
        if mode in ('"', 'f"'):
            if text.startswith(("{{", "}}"), pos):
                pos += 2
                continue
            match = STRING.match(text, pos)
            if match is None:
                return None  # A malformed, unfinished literal.
            token = match.group()
            pos = match.end()
            if token == '"':
                modes.pop()
            elif token == "{" and mode == 'f"':
                modes.append("hole")
                tokens.append("(")
            continue
        match = TOKEN.match(text, pos)
        token = match.group()
        pos = match.end()
        if token.startswith("//"):
            if pos == len(text):
                return None
        elif token in ('"', 'f"'):
            modes.append(token)
            tokens.append('""')
        elif token == "{" and mode in ("hole", "block"):
            modes.append("block")
            tokens.append(token)
        elif token == "}" and mode in ("hole", "block"):
            tokens.append(")" if modes.pop() == "hole" else "}")
        elif not token.isspace():
            tokens.append(token)
    if modes[-1] in ('"', 'f"'):
        return None
    partial = ""
    if tokens and re.fullmatch(ID, tokens[-1]) and text.endswith(tokens[-1]):
        partial = tokens.pop()
    return tokens, partial


def item(label, kind, detail, **extra):
    return dict(label=label, kind=kind, detail=detail, **extra)


def effects(needs):
    return " needs { " + ", ".join(needs) + " }" if needs else ""


def base_type(name):
    return name.partition("<")[0]


def binding_type(statement, declarations, scopes):
    if len(statement) < 4:
        return ""
    if statement[2] == ":":
        return "".join(statement[3:statement.index("=")]) if "=" in statement else ""
    expr = statement[3:]
    propagate = expr[0] == "try"
    if propagate:
        expr = expr[1:]
    if not expr:
        return ""
    name = expr[0]
    decl = declarations.get(name, {})
    if len(expr) > 1 and expr[1] in ("(", "<"):
        result = name if decl.get("kind") == "record" else decl.get("returns", "")
        if propagate and result.startswith("result<"):
            return result[7:].split(",")[0]
        return result
    return next((scope[name] for scope in reversed(scopes) if name in scope), "")


def bindings(head, declarations):
    """Names newly visible in a function, loop or match arm body."""
    local = {}
    if not head:
        return local
    if head[0] in ("fn", "private") and "fn" in head:
        # Take names from this draft, including any changed parameters.
        for i in range(1, len(head) - 1):
            if head[i] == ":" and re.fullmatch(ID, head[i-1]):
                local[head[i-1]] = head[i+1]
    elif head[0] in ("for", "fold") and "in" in head:
        for name in head[1:head.index("in")]:
            if re.fullmatch(ID, name):
                local[name] = ""
        if "with" in head and head.index("with") + 1 < len(head):
            local[head[head.index("with") + 1]] = ""
    elif len(head) >= 4:
        # ok(x), err(x), some(x) and qualified enum payloads, including
        # guarded arms. Keep siblings separate even when they reuse a name.
        end = head.index("if") if "if" in head else len(head)
        pattern = head[:end]
        if len(pattern) >= 4 and pattern[-3] == "(" and pattern[-1] == ")":
            if pattern[-4] in ("ok", "err", "some"):
                local[pattern[-2]] = ""
            elif len(pattern) >= 6 and pattern[-5] in (".", "::"):
                variants = declarations.get(pattern[-6], {}).get("variants", [])
                local[pattern[-2]] = next((v["type"] for v in variants
                                           if v["name"] == pattern[-4]), "") or ""
    return local


def live_names(tokens, declarations):
    scopes, starts, delimiters = [{}], [0], []
    for i, token in enumerate(tokens):
        if token in ("(", "[", "{"):
            delimiters.append(i)
            if token == "{" and not (i and tokens[i-1] == "needs"):
                head = tokens[starts[-1]:i]
                scopes.append(bindings(head, declarations))
                starts.append(i + 1)
        elif token in PAIRS and delimiters and tokens[delimiters[-1]] == PAIRS[token]:
            opening = delimiters.pop()
            if token == "}" and not (opening and tokens[opening-1] == "needs"):
                scopes.pop()
                starts.pop()
                # A closed match arm is a sibling of the next. An initializer
                # containing a block stays pending until its semicolon.
                if tokens[starts[-1]] not in ("let", "borrow"):
                    starts[-1] = i + 1
        elif token == ";":
            statement = tokens[starts[-1]:i]
            if len(statement) >= 2 and statement[0] in ("let", "borrow"):
                scopes[-1][statement[1]] = binding_type(statement, declarations, scopes)
            starts[-1] = i + 1
    return {k: v for scope in scopes for k, v in scope.items()}, delimiters


def receiver(tokens, local, declarations):
    """Resolve a simple binding, function call, constructor or enum qualifier."""
    i = len(tokens) - 2
    for close, opening in ((")", "("), (">", "<")):
        if i >= 0 and tokens[i] == close:
            depth = 1
            i -= 1
            while i >= 0 and depth:
                depth += (tokens[i] == close) - (tokens[i] == opening)
                i -= 1
    if i < 0:
        return {}
    name = tokens[i]
    row = declarations.get(base_type(local.get(name, name)), {})
    if row.get("kind") == "function" and tokens[-2] == ")":
        row = declarations.get(base_type(row["returns"]), {})
    return row


def type_parameters(tokens):
    """Offer the active declaration's generic parameters in type positions."""
    for i in range(len(tokens) - 2, -1, -1):
        if tokens[i] in ("fn", "enum", "record") and re.fullmatch(ID, tokens[i+1]):
            if tokens[i+2:i+3] == ["<"] and ">" in tokens[i+3:]:
                end = tokens.index(">", i+3)
                return [item(t, TYPE_PARAMETER, "Type parameter of " + tokens[i+1])
                        for t in tokens[i+3:end] if re.fullmatch(ID, t)]
            break
    return []


class Completions:
    def __init__(self):
        data = json.loads((TOOLS.parent / "agent/builtins.json").read_bytes())
        self.capabilities = [item(c, MEMBER, "Oil capability") for c in data["capabilities"]]
        self.types = [item(name, KEYWORD, "Oil type") for name in TYPES]
        self.common = self.types + [item(name, KEYWORD, "Oil") for name in WORDS]
        self.cleanup = []
        for b in data["builtins"]:
            signature = b["name"] + "(" + ", ".join(b["args"]) + ") -> " + b["returns"]
            entry = item(b["name"], FUNCTION, signature + effects(b["needs"]))
            self.common.append(entry)
            if b["returns"] == "unit" and b["name"] not in ("fault", "fault_status", "process_exit"):
                self.cleanup.append(entry)
        self.common.append(item("format", FUNCTION,
                               'format(start: u64, capacity: u64, f"…") -> result<bytes, u64> needs { native, stdout }'))
        self.index = None
        self.rows = []

    def suggest(self, project, path, byte, snapshot):
        context = project.completion_index()
        if snapshot is not None:
            require(project.context is not None and project.context.before["snapshot"] == snapshot,
                    "stale_snapshot")
        if context is not self.index:
            self.index = context
            self.rows = []
            if context:
                all_rows = context.query(dict(mode="all", sampleBytes=0))
                paths = {f["file"]: f["path"] for f in all_rows["files"]}
                self.rows = [(paths[row["file"]], row) for row in all_rows["declarations"]]
        parsed = prefix(project.sources[path][:byte].decode())
        if parsed is None:
            return []
        tokens, partial = parsed
        visible = {row["name"]: row for file, row in self.rows if not row.get("private") or file == path}
        items = self.candidates(tokens, visible, path, project.paths)
        return [row for row in items if row["label"].startswith(partial)]

    def candidates(self, tokens, visible, path, paths):
        previous = tokens[-1] if tokens else ""
        if previous == "use":
            folder = PurePosixPath(path).parent
            return [item(PurePosixPath(p).stem, MODULE, p) for p in paths
                    if p != path and PurePosixPath(p).parent == folder and PurePosixPath(p).stem not in tokens]
        if previous == "on_exit" and len(tokens) > 1 and tokens[-2] in ("{", ";"):
            return self.cleanup + [item(d["name"], FUNCTION, d["signature"] + effects(d["effects"]))
                                   for d in visible.values() if d.get("returns") == "unit" and d["name"] != "main"]
        local, openings = live_names(tokens, visible)
        opening = openings[-1] if openings else -1
        if opening > 0 and tokens[opening-1:opening+1] == ["needs", "{"]:
            used = set(tokens[opening+1:])
            return [row for row in self.capabilities if row["label"] not in used]
        if previous in (".", "::"):
            row = receiver(tokens, local, visible)
            if row.get("kind") == "enum":
                return [item(v["name"], MEMBER, row["name"] + "." + v["name"] +
                             ("(" + v["type"] + ")" if v["type"] else "")) for v in row["variants"]]
            return [item(f["name"], FIELD, f["name"] + ": " + f["type"]) for f in row.get("fields", [])]
        owner = visible.get(tokens[opening-1], {}) if opening > 0 and tokens[opening] == "(" else {}
        constructor = owner.get("kind") == "record" and not (opening >= 2 and tokens[opening-2] == "record")
        types_only = previous == "->" or (previous == ":" and not constructor)
        if previous in ("<", ","):
            for i in range(len(tokens)-1, 0, -1):
                if tokens[i] in ("(", ";", "{", "}", ">"):
                    break
                if tokens[i] == "<":
                    name = tokens[i-1]
                    types_only = name in ("option", "result") or bool(visible.get(name, {}).get("typeParameters"))
                    break
        rows = [item(d["name"], KINDS.get(d["kind"], CONSTANT), d["signature"] + effects(d["effects"]))
                for d in visible.values() if not types_only or d["kind"] in ("record", "enum")]
        if types_only:
            return type_parameters(tokens) + self.types + rows
        labels = []
        if constructor and previous in ("(", ","):
            used = {tokens[i-1] for i in range(opening + 2, len(tokens)) if tokens[i] == ":"}
            labels = [item(f["name"], FIELD, f["name"] + ": " + f["type"],
                           insertText=f["name"] + ": ", sortText="0" + f["name"])
                      for f in owner["fields"] if f["name"] not in used]
        values = [item(name, VARIABLE, name + ": " + t if t else "Oil local", sortText="0" + name)
                  for name, t in local.items()]
        return labels + values + rows + self.common
