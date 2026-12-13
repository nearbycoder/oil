"""Compare resolved Oil declarations in two independently checked snapshots."""

from collections import defaultdict, deque
import hashlib
import json
from pathlib import Path
import platform
import re
import subprocess
import tempfile


BOOT = Path(__file__).resolve().parents[2]
SCHEMA = "oil.invalidate.v1"
FLAGS = ["--must-use", "--strict-borrows"]
SOURCE_LIMIT = 2 * 1024 * 1024  # oindex counts one LF between files
OIL_PATH = re.compile(r"(?:[A-Za-z0-9_][A-Za-z0-9_.-]*/)*[A-Za-z0-9_][A-Za-z0-9_.-]*\.oil")
USAGE = """oinvalidate project BEFORE_DIR AFTER_DIR
oinvalidate sources [--package NAME] BEFORE_DIR AFTER_DIR PATH... [-- AFTER_PATH...]"""
INDEX = ["tools/oindex/" + name + ".oil" for name in
         ("scan", "declarations", "links", "query", "buffer", "json")]
INDEX += ["targets/macos/sha256.oil", "tools/osession/snapshot.oil", "tools/oinvalidate/index.oil"]
PACK = ["lib/ascii.oil", "targets/macos/sha256.oil"]
PACK += ["tools/opack/" + name + ".oil" for name in ("manifest", "order", "imports", "main")]


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Error(Exception):
    def __init__(self, code, message, **detail):
        super().__init__(message)
        self.error = dict(code=code, message=message, **detail)


def run(command, cwd, stage, *, diagnostic=False):
    process = subprocess.run(command, cwd=cwd, capture_output=True)
    if process.returncode:
        if diagnostic and process.returncode == 2 and process.stdout:
            result = json.loads(process.stdout)
            if result.get("ok") is False:
                return result
        message = (process.stderr or process.stdout).decode(errors="replace").strip()
        raise Error(stage, message or f"process exited {process.returncode}")
    return json.loads(process.stdout) if diagnostic else process.stdout


def host():
    return {("Linux", "x86_64"): "linux-x64", ("Linux", "aarch64"): "linux-arm64",
            ("Darwin", "arm64"): "macos-arm64"}.get((platform.system(), platform.machine()))


class Tools:
    """Use one copy of the same compiler and helpers throughout a comparison."""

    def __init__(self, work, target, runner=()):
        if target is None:
            raise Error("host", "unsupported host")
        seed = work / "oil"
        compiler = (BOOT / "seeds" / ("oil-" + target)).read_bytes()
        seed.write_bytes(compiler)
        seed.chmod(0o700)
        self.compiler = dict(target=target, sha256=sha(compiler), flags=FLAGS.copy())
        self.oil = [*runner, seed]
        self.pack = [*runner, work / "opack"]
        self.index = [*runner, work / "index"]
        run([*self.oil, "build", *PACK, "-o", self.pack[-1]], BOOT, "bootstrap")
        run([*self.oil, "build", *FLAGS, *INDEX, "-o", self.index[-1]], BOOT, "bootstrap")


def stage(directory, path, data):
    file = directory / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(data)


def lock_line(digest, path):
    return f"{digest}  {path}\n".encode()


def locked(tools, root, directory):
    # Join the two opack views only if they describe exactly the same bytes,
    # ownership and order. Never give the compiler paths in the live tree.
    graph = json.loads(run([*tools.pack, "graph-locked", root], BOOT, "lock"))
    stream = run([*tools.pack, "snapshot-locked", root, "--manifest-digest"], BOOT, "lock")
    header = lock_line(graph["manifestSha256"], "Oil.pack")
    fields = stream[len(header):].split(b"\0")
    modules = graph["modules"]
    if (not stream.startswith(header) or len(fields) != 2 * len(modules) + 2
            or fields[-2:] != [b"", b""]):
        raise Error("inconsistent_snapshot", "manifest or source count changed")
    for module, path, data in zip(modules, fields[::2], fields[1::2]):
        if path != module["path"].encode() or sha(data) != module["sha256"]:
            raise Error("inconsistent_snapshot", "source path, order or digest changed")
        stage(directory, module["path"], data)
    lock = header + b"".join(lock_line(m["sha256"], m["path"]) for m in modules)
    graph["lockSha256"] = sha(lock)
    return graph


def explicit(tools, root, directory, paths, package):
    # Use opack's own import resolver to require an ordered, complete input.
    # The synthetic lock is private to this comparison and pins supplied order.
    if not 1 <= len(paths) <= 1024 or len(set(paths)) != len(paths):
        raise Error("paths", "expected 1 to 1024 unique paths in compiler order")
    manifest = b"root sources\npackage sources\n"
    lines = []
    remaining = SOURCE_LIMIT + 1 - len(paths)
    for path in paths:
        if len(path) > 1024 or not OIL_PATH.fullmatch(path):
            raise Error("path", "expected a relative Oil source path", path=path)
        source = root
        for part in Path(path).parts:
            source = source / part
            if source.is_symlink():
                raise Error("path", "symlink in source path", path=path)
        if not source.is_file():
            raise Error("path", "missing regular source file", path=path)
        with source.open("rb") as stream:
            data = stream.read(remaining + 1)
        remaining -= len(data)
        if remaining < 0:
            raise Error("source_limit", "ordered sources exceed 2 MiB", path=path)
        stage(directory, path, data)
        lines.append(lock_line(sha(data), path))
        manifest += f"source {path}\n".encode()
    stage(directory, "Oil.pack", manifest)
    stage(directory, "Oil.lock", lock_line(sha(manifest), "Oil.pack") + b"".join(lines))
    graph = json.loads(run([*tools.pack, "graph-locked", directory], BOOT, "imports"))
    for module in graph["modules"]:
        module["package"] = package
    return dict(root=package, modules=graph["modules"],
                packages=[dict(name=package, dependencies=[])])


def identity(decl, module):
    name = decl["name"]
    if decl.get("private"):
        name = module["path"] + "::" + name
    if decl["kind"] == "model":
        name = "model " + name
    return module["package"] + "::" + name


def members(items):
    return [{k: v for k, v in item.items() if k != "location"} for item in items]


def part(decl, ref):
    if decl["kind"] == "function":
        return "signature" if ref["location"]["combinedByte"] < decl["bodyStart"] else "body"
    if decl["kind"] == "const":
        return "constant"
    return "model" if decl["kind"] == "model" else "layout"


def describe(index, modules, sources):
    """Resolve snapshot-local numbers before comparing anything by identity."""
    files = index["files"]
    rows = index["declarations"]
    ids = []
    for row in rows:
        decl = row["declaration"]
        module = modules[decl["location"]["file"]]
        ids.append(identity(decl, module))
    if len(set(ids)) != len(ids):
        raise Error("identity", "ambiguous declaration identity")
    result = {}
    for key, row in zip(ids, rows):
        decl = row["declaration"]
        loc = decl["location"]
        file = loc["file"]
        module = modules[file]
        base = files[file]["start"]
        path = module["path"]
        start = decl["start"] - base
        end = decl["end"] - base
        data = sources[file]
        info = dict(sourceId=decl["id"], package=module["package"], path=path, file=file,
                    start=start, end=end, byte=loc["byte"], line=loc["line"], column=loc["column"],
                    sha256=sha(data[start:end]), kind=decl["kind"], name=decl["name"])
        types = [t["name"] for t in decl.get("typeParameters", [])]
        if decl["kind"] == "function":
            info["signature"] = dict(exported=decl["exported"], private=decl.get("private", False),
                                     typeParameters=types, parameters=members(decl["parameters"]),
                                     returns=decl["returns"])
            info["effects"] = sorted(decl["effects"])
            tokens = iter(row["tokens"])
            # NUL cannot occur in a token. Preserve token boundaries and strings.
            info["bodySha256"] = sha(b"\0".join(
                data[p - base:p - base + n] for p, n in zip(tokens, tokens)))
            if decl["name"].startswith("test_") and not decl.get("private"):
                info["testId"] = "::".join((module["package"], path, decl["name"]))
                info["runnable"] = row["runnable"]
        elif decl["kind"] == "const":
            info["constant"] = dict(type=decl["type"], value=decl["value"])
        elif decl["kind"] == "model":
            info["model"] = members(decl["fields"])
        else:
            field = "fields" if decl["kind"] == "record" else "variants"
            info["layout"] = dict(typeParameters=types, **{field: members(decl[field])})
        info["dependencies"] = [
            dict(target=ids[ref["target"]], kind=ref["kind"], part=part(decl, ref),
                 byte=ref["location"]["byte"])
            for ref in decl["calls"] if ref["kind"] != "typeParameter"
        ]
        result[key] = info
    return result


def snapshot(tools, root, directory, paths, package, *, require_main=False):
    directory.mkdir()
    state = (locked(tools, root, directory) if paths is None else
             explicit(tools, root, directory, paths, package))
    state.pop("schema", None)
    modules = state["modules"]
    names = [m["path"] for m in modules]
    sources = [(directory / name).read_bytes() for name in names]
    session = sha(b"".join(name.encode() + b"\0" + data + b"\0" for name, data in zip(names, sources)))
    state["sessionSnapshot"] = session
    state["snapshot"] = sha(json.dumps(state, sort_keys=True, separators=(",", ":")).encode())
    index = run([*tools.index, *names], directory, "index", diagnostic=True)
    if index["ok"] and index["snapshot"] != session:
        raise Error("inconsistent_snapshot", "index read a different snapshot")
    declarations = describe(index, modules, sources) if index["ok"] else {}
    # A pure library has no entry point. Never hide deletion of an existing main.
    entry = any(d["kind"] == "model" or (d["kind"] == "function" and d["name"] == "main")
                for d in declarations.values())
    if index["ok"] and not entry and not require_main:
        stage(directory, ".entry.oil", b"fn main() -> unit {}\n")
        names.append(".entry.oil")
        state["syntheticMain"] = True
    state["check"] = run([*tools.oil, "check", "--json", "--all", *FLAGS, *names],
                         directory, "check", diagnostic=True)
    if not index["ok"]:
        raise Error("index", "cannot resolve declarations", detail=index["error"], check=state["check"])
    state["tests"] = [d["testId"] for d in declarations.values() if "testId" in d]
    return state, declarations


def changes(old, new):
    if old is None:
        return ["added"]
    if new is None:
        return ["removed"]
    if old["kind"] != new["kind"]:
        return ["kind"]
    parts = (("signature", "signature"), ("effects", "effect"), ("layout", "layout"),
             ("constant", "constant"), ("model", "model"), ("bodySha256", "body"))
    reasons = [reason for field, reason in parts if old.get(field) != new.get(field)]
    # A binding can change without a single edited token in the caller.
    if targets(old) != targets(new):
        reasons.append("dependencies")
    return reasons


def targets(decl):
    return {edge["target"] for edge in decl["dependencies"]} if decl else set()


def impact(before, after, old, new):
    # Keep the old graph as well. A removal can leave a formerly resolved
    # reference unbound in the new snapshot. Use one traversal for all roots.
    keys = list(new) + [key for key in old if key not in new]
    direct = {key: changes(old.get(key), new.get(key)) for key in keys}
    dependencies = {key: targets(old.get(key)) | targets(new.get(key)) for key in keys}
    callers = defaultdict(list)
    for key, deps in dependencies.items():
        for dep in deps:
            callers[dep].append(key)
    distance = {key: 0 for key in keys if direct[key]}
    queue = deque(distance)
    while queue:
        target = queue.popleft()
        for caller in callers[target]:
            if caller not in distance:
                distance[caller] = distance[target] + 1
                queue.append(caller)

    affected_ids = set(distance)
    allowed = before["check"]["ok"] and after["check"]["ok"]
    declarations = []
    for key in keys:
        a, b = old.get(key), new.get(key)
        moved = bool(a and b and any(a[k] != b[k] for k in ("path", "start", "end", "byte", "line", "column")))
        reasons = direct[key]
        if a is None or b is None:
            status = reasons[0]
        elif reasons:
            status = "changed"
        elif key in distance:
            status, reasons = "invalidated", ["dependency"]
        elif not allowed:
            status, reasons = "blocked", ["rejected_snapshot"]
        else:
            status = "reusable"
            reasons = ["location" if moved else "trivia" if a["sha256"] != b["sha256"] else "unchanged"]
        declarations.append(dict(id=key, kind=(b or a)["kind"], status=status, reasons=reasons,
                                 causes=sorted(dependencies[key].intersection(affected_ids)),
                                 distance=distance.get(key), locationChanged=moved, before=a, after=b))

    previous = set(before["tests"])
    current = set(after["tests"])
    affected = [d["testId"] for key, d in new.items()
                if "testId" in d and (key in distance or d["testId"] not in previous)]
    unaffected = current.difference(affected)
    tests = dict(added=[t for t in after["tests"] if t not in previous],
                 removed=[t for t in before["tests"] if t not in current],
                 affected=affected, reusable=[t for t in after["tests"] if allowed and t in unaffected],
                 blocked=[t for t in after["tests"] if not allowed and t in unaffected])
    return dict(declarations=declarations, tests=tests, reuseAllowed=allowed,
                invalidated=[k for k in keys if k in distance],
                reusable=[k for k in keys if allowed and k not in distance],
                blocked=[k for k in keys if not allowed and k not in distance])


def compare(before, after, before_paths=None, after_paths=None, *, package="sources",
            _target=None, _runner=()):
    """Return oil.invalidate.v1. Omitted path lists select two locked projects."""
    report = dict(schema=SCHEMA, ok=False, mode="project" if before_paths is None else "sources")
    side = None
    try:
        if not re.fullmatch(r"[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*", package):
            raise Error("package", "invalid package name")
        if before_paths is None and (after_paths is not None or package != "sources"):
            raise Error("usage", USAGE)
        if before_paths is not None:
            before_paths = [str(path) for path in before_paths]
            after_paths = before_paths if after_paths is None else [str(path) for path in after_paths]
        with tempfile.TemporaryDirectory(prefix="oinvalidate-") as tmp:
            work = Path(tmp)
            tools = Tools(work, _target or host(), _runner)
            report["compiler"] = tools.compiler
            side = "before"
            a, old = snapshot(tools, Path(before).absolute(), work / side, before_paths, package)
            report[side] = a
            side = "after"
            b, new = snapshot(tools, Path(after).absolute(), work / side, after_paths, package,
                              require_main=not a.get("syntheticMain"))
            report[side] = b
            report.update(impact(a, b, old, new))
            report["ok"] = b["check"]["ok"]
            if not report["ok"]:
                report["error"] = dict(side=side, code="check", message="compiler rejected candidate")
    except Error as exc:
        report["error"] = dict(side=side, **exc.error)
    except (OSError, ValueError) as exc:
        report["error"] = dict(side=side, code="input", message=str(exc))
    return report


def main(args):
    if args == ["--help"]:
        print(USAGE)
        return 0
    if len(args) == 3 and args[0] == "project":
        report = compare(*args[1:])
    else:
        package = "sources"
        if args[:2] == ["sources", "--package"] and len(args) >= 3:
            package = args[2]
            args = [args[0], *args[3:]]
        if len(args) < 4 or args[0] != "sources" or args[3:].count("--") > 1:
            report = dict(schema=SCHEMA, ok=False, error=dict(code="usage", message=USAGE))
        else:
            paths = args[3:]
            sep = paths.index("--") if "--" in paths else len(paths)
            report = compare(args[1], args[2], paths[:sep],
                             paths[sep+1:] if sep < len(paths) else None, package=package)
    print(json.dumps(report, separators=(",", ":")))
    if report["ok"]:
        return 0
    error = report["error"]
    return 1 if error["code"] == "check" or error.get("check", {}).get("ok") is False else 2
