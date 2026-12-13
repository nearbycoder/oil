"""Recover original locations by replaying successful passes on the frozen inputs."""
from bisect import bisect_right
from hashlib import sha256
from pathlib import Path
import re
import runpy


TOOLS = Path(__file__).resolve().parents[1]
PASSES = ["input", "osyntax", "ospace", "oenum", "oscope", "check"]


class Annotations:
    """Mark copied fragments and generated constructs during diagnostic replay.

    Both string-producing passes splice nested output fragments into larger
    expressions. Markers survive those copies (including repeated handlers).
    The syntax scanner forbids NUL in source. Nothing tagged is compiled.
    """
    tag = re.compile(rb"\0([cg]?)([0-9]*)\0")

    def __call__(self, text, start, generated=False):
        if not text:
            return text
        prefix = "\0" + ("g" if generated else "c") + str(start) + "\0"
        if isinstance(text, bytes):
            return prefix.encode() + text + b"\0\0"
        return prefix + text + "\0\0"

    def measure(self, text):
        return len(self.tag.sub(b"", text))

    def fragments(self, output):
        stack = []
        cursor = 0
        for tag in self.tag.finditer(output):
            if tag.start() > cursor:
                yield output[cursor:tag.start()], *stack[-1]
            if tag[1]:
                stack.append((int(tag[2]), tag[1] == b"g"))
            else:
                stack.pop()
            cursor = tag.end()
        if stack or cursor != len(output):
            raise ValueError("incomplete source annotations")


def edited(data, edits):
    cursor = 0
    for start, end, replacement in sorted(edits):
        yield data[cursor:start], cursor, False
        yield replacement, start, True
        cursor = end
    yield data[cursor:], cursor, False


def replay(tool, paths, changed):
    """Use each pass's own parser and emitter, including program-wide analysis."""
    module = runpy.run_path(str(TOOLS / tool / tool))
    if tool == "ospace":
        sources = [module["Source"](path) for path in paths]
        module["layout"](sources)
        for src in sources:
            if src.path.name in changed:
                yield src.path.name, edited(src.data, src.edits)
    elif tool == "oenum":
        for src in module["prepare"](paths):
            if src.path.name in changed:
                edits = ((a, b, value.encode("latin1")) for (a, b), value in src.edits.items())
                yield src.path.name, edited(src.text.encode("latin1"), edits)
    else:
        mark = Annotations()
        for path in paths:
            if path.name not in changed:
                continue
            data = path.read_bytes()
            if tool == "osyntax":
                src = module["Source"](data, mark)
                tokens, end = src.scan()
                output = src.render(tokens, 0, len(tokens), 0, end).encode("latin1")
            else:
                output = module["lower"](data, mark)
            yield path.name, mark.fragments(output)


class Map:
    def __init__(self, before, after, fragments):
        self.offsets, self.origins = [], []
        pos = 0
        for text, at, generated in fragments:
            if not text:
                continue
            if not after.startswith(text, pos) or not 0 <= at <= len(before):
                raise ValueError("diagnostic replay mismatch")
            if not generated and not before.startswith(text, at):
                raise ValueError("changed source fragment")
            self.offsets.append(pos)
            self.origins.append((at, generated))
            pos += len(text)
        if pos != len(after):
            raise ValueError("incomplete diagnostic replay")
        self.offsets.append(pos)
        self.origins.append((len(before), False))

    def lookup(self, pos, size):
        i = bisect_right(self.offsets, pos) - 1
        start, generated = self.origins[i]
        if generated:
            return start, None, True
        if size and pos + size > self.offsets[i + 1]:
            # The first byte still has an origin. Avoid proposing an edit
            # across two or more separately emitted fragments.
            size = None
        return start + pos - self.offsets[i], size, False


def locate(scratch, files, stage, diagnostics):
    """Attach input coordinates without replacing compiler or pass coordinates."""
    paths = {p.name: p for p in files}
    wanted = {d["file"] for d in diagnostics if d.get("file") in paths}
    steps = []
    for index in range(PASSES.index(stage) - 1, 0, -1):
        tool = PASSES[index]
        before = scratch / PASSES[index - 1]
        after = scratch / tool
        changed = {name for name in wanted
                   if (before / name).read_bytes() != (after / name).read_bytes()}
        if changed:
            inputs = [before / name for name in paths]
            maps = {name: Map((before / name).read_bytes(), (after / name).read_bytes(), parts)
                    for name, parts in replay(tool, inputs, changed)}
            steps.append((tool, maps))
    for d in diagnostics:
        name = d.get("file")
        if name not in wanted:
            continue
        data = (scratch / PASSES[PASSES.index(stage) - 1] / name).read_bytes()
        at = d["byte"]
        size = d.get("endByte", at) - at
        if not 0 <= at <= at + size <= len(data):
            continue
        generated = None
        for tool, maps in steps:
            if name in maps:
                at, size, synthetic = maps[name].lookup(at, size)
                if synthetic:
                    generated = tool
        original = (scratch / "input" / name).read_bytes()
        source = dict(file=str(paths[name]), byte=at, line=1 + original.count(b"\n", 0, at),
                      column=at - original.rfind(b"\n", 0, at), sha256=sha256(original).hexdigest())
        if generated:
            source["generatedBy"] = generated
        elif size is not None and "endByte" in d:
            source["endByte"] = at + size
        d["source"] = source


def pass_error(tool, stderr, scratch):
    """Parse only located lowerer failures. Leave other stderr untouched."""
    m = re.search(rb"(?:^|: )([A-Za-z0-9_][A-Za-z0-9_.-]*\.oil):"
                  rb"(?: byte (\d+)|(\d+):(\d+)): (?:oscope: )?([^\n]+)", stderr)
    if not m:
        return None
    name = m[1].decode()
    data = (scratch / PASSES[PASSES.index(tool) - 1] / name).read_bytes()
    if m[2]:
        at = int(m[2])
    else:
        at = 0
        for _ in range(int(m[3]) - 1):
            at = data.index(b"\n", at) + 1
        at += int(m[4]) - 1
    return dict(code=tool, message=m[5].decode("utf8", "replace"), file=name, byte=at,
                line=1 + data.count(b"\n", 0, at), column=at - data.rfind(b"\n", 0, at))


def suggestion(d, scratch):
    """Restrict proposals to direct, contiguous input spans with a known spelling."""
    source = d.get("source")
    if not source or "generatedBy" in source:
        return None
    at = source["byte"]
    original = (scratch / "input" / d["file"]).read_bytes()
    if d["code"] == "osyntax" and d["message"] == "use }} for a literal closing brace":
        if original[at:at + 1] == b"}":
            return dict(byte=at, endByte=at + 1, expected="}", replacement="}}")
    if d["code"] != "call.type" or d.get("actualType") != "bytes" or "endByte" not in source:
        return None
    end = source["endByte"]
    text = original[at:end]
    kind = d["expectedType"]
    if kind == "bool":
        if text not in (b'"true"', b'"false"'):
            return None
    elif kind in ("u8", "u16", "u32", "u64"):
        if not re.fullmatch(rb'"(0|[1-9][0-9]{0,19})"', text) or int(text[1:-1]) >= 1 << int(kind[1:]):
            return None
    else:
        return None
    return dict(byte=at, endByte=end, expected=text.decode(), replacement=text[1:-1].decode())
