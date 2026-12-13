"""Audit the Linux bootstrap verification plan without running any of it."""

import argparse
import ast
from collections import defaultdict
from pathlib import Path
import posixpath
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from shell import commands, resolve, script
from workflows import steps


ENTRY = "scripts/verify.sh"
SELF = "bootstrap/tests/coverage-audit/"
# Exact paths only. A new suite beside a manual one still needs review.
MANUAL = {
    "bootstrap/examples/live-stack/verify.py": "GNU GDB and kernel permission to trace a child",
    "bootstrap/models/verify_counter.py": "optional independent JSON, replay and shrinking oracle",
    "bootstrap/targets/macos/tests/projects/verify.py": "standalone Linux --stage, then Apple silicon --native",
}
NATIVE = {
    "bootstrap/targets/macos/verify-ssh.sh": "trusted remote Apple silicon host",
    "bootstrap/targets/macos/verify-macos.sh": "native Apple silicon samples or bundle",
    "bootstrap/targets/macos/verify-selfhost.sh": "Apple silicon self-build",
    "bootstrap/targets/macos/tests/game/run.sh": "Apple silicon game",
    "bootstrap/targets/macos/tests/io/run.sh": "Apple silicon filesystem",
    "bootstrap/targets/macos/tests/io/verify.py": "Apple silicon filesystem",
    "bootstrap/targets/macos-x64/verify-macos.sh": "Intel Mac or Rosetta",
    "bootstrap/targets/windows/verify-ssh.py": "trusted remote Windows x64 host",
}
# These *must* still have a route through the driver under the named guard.
CONDITIONAL = {
    "bootstrap/tools/oprojls/verify_debug.py": "command -v gdb >/dev/null",
    "bootstrap/examples/relay/deploy/check.py": "[[ -n ${CADDY:-} ]]",
    "bootstrap/examples/relay/desktop/verify.py": "[[ -n ${CRUDE_ROOT:-} ]]",
    "bootstrap/examples/relay/web/check.mjs": "[[ -n ${PLAYWRIGHT_MODULE:-} ]]",
    "bootstrap/tests/portable-03/verify.py": "[[ ${OIL_VERIFY_HISTORY:-0} == 1 ]]",
    "bootstrap/tests/install-03/verify.py": "[[ ${OIL_VERIFY_RELEASE:-0} == 1 ]]",
    "bootstrap/tests/crude-03/verify.py": "[[ ${OIL_VERIFY_RELEASE:-0} == 1 ]]",
    "bootstrap/examples/transit/migration/verify.py": "[[ ${OIL_VERIFY_RELEASE:-0} == 1 ]]",
    "bootstrap/examples/transit/persistence/verify.py": "[[ ${OIL_VERIFY_RELEASE:-0} == 1 ]]",
    "bootstrap/examples/transit/sync/verify.py": "[[ ${OIL_VERIFY_RELEASE:-0} == 1 ]]",
    "bootstrap/examples/transit/sync/verify.sh": "[[ ${OIL_VERIFY_RELEASE:-0} == 1 ]]",
    "bootstrap/tests/install-deps/verify.py": "[[ ${OIL_VERIFY_HISTORY:-0} == 1 ]]",
    "bootstrap/examples/transit/editor/verify.sh": "[[ -n ${CRUDE_ROOT:-} ]]",
    "bootstrap/examples/transit/editor/verify.py": "[[ -n ${CRUDE_ROOT:-} ]]",
    "bootstrap/tests/gallery/verify.sh": "[[ -n ${CRUDE_ROOT:-} ]]",
    "bootstrap/tests/gallery/verify.mjs": "[[ -n ${CRUDE_ROOT:-} ]]",
    "bootstrap/targets/wasm/verify-crude.sh": "[[ -n ${CRUDE_ROOT:-} ]]",
    "bootstrap/targets/wasm/verify-gallery.mjs": "[[ ${CRUDE_GALLERY:-0} == 1 ]]",
    "bootstrap/tools/ogrep/regex/verify.py": "[[ -n $emulator ]]",
    "bootstrap/targets/macos/tests/faults/run.py": "[[ $host == arm64 || -n $emulator ]]",
    "bootstrap/tests/darwin-spans/verify.py": "[[ $host == arm64 || -n $emulator ]]",
    "bootstrap/targets/macos/tests/tools/verify.py": "[[ -n $destination ]]",  # --bundle staging
    "bootstrap/lib/image/tests/interop.py": "[[ -n ${PNG_MAGICK:-} ]]",
}
FLAGS = {
    "bootstrap/tests/ownership-model/verify.py": "--exact",
    "bootstrap/tests/ownership-model/verify.sh": "--exact",
    "bootstrap/examples/streams/run.sh": "--check",
    "bootstrap/agent/generate.py": "--check",
    "bootstrap/agent/profile/generate.py": "--check",
    "bootstrap/agent/verify.py": "bootstrap/seeds/oil-linux-$host",
    "bootstrap/agent/profile/verify.py": "bootstrap/seeds/oil-linux-$host",
    "bootstrap/tests/typed/run.sh": "bootstrap/seeds/oil-linux-$host",
    "bootstrap/tests/obligations/verify.sh": "--exact",
    "bootstrap/tests/obligations/verify.py": "--exact",
    "bootstrap/tests/ownership-probes/verify.sh": "--exact",
    "bootstrap/tests/ownership-probes/verify.py": "--exact",
    "bootstrap/tests/helper-chains/verify.sh": "--exact",
    "bootstrap/tests/helper-chains/verify.py": "--exact",
    "bootstrap/tests/capture-edge/verify.sh": "--exact",
    "bootstrap/tests/capture-edge/verify.py": "--exact",
    "bootstrap/tests/loan-intervals/verify.sh": "--exact",
    "bootstrap/tests/loan-intervals/verify.py": "--exact",
    "bootstrap/targets/macos/tests/tools/verify.py": "--stage",
}
OPT_IN = {
    "bootstrap/examples/http-client/verify.sh": "--loopback",
    "bootstrap/lib/bitset/verify.sh": "--stress",
    "bootstrap/lib/codec/verify.sh": "--stress",
    "bootstrap/lib/inflate/verify.sh": "--stress",
    "bootstrap/tests/compact/verify.py": "--corpus",
    "bootstrap/tests/result-paths/verify.sh": "--exact",
    "bootstrap/tools/ogrep/regex/verify.py": "--oracle",
}
EXTRA = {
    "bootstrap/reference/rebuild.sh",
    "bootstrap/tests/local/listener.py",
    "bootstrap/tests/local/multiplex.py",
    "bootstrap/examples/compact-issue/localize.py",
    "bootstrap/examples/pcm/signals.py",
    "bootstrap/tools/oeffects/generate.py",
    "bootstrap/tools/odoc/corpus.py",
    "bootstrap/tools/oindex/corpus.py",
    "bootstrap/tools/oindex/rename.py",
    "bootstrap/tools/olint/tests/catalogue.py",
}
# Imported helper modules with no independent CLI requirement. Require a call
# to a particular entry point in the running driver, not a bare import.
HELPERS = {
    "bootstrap/tools/ochange/verify.py": {"verify_refactor": "verify"},
    "bootstrap/tests/resource-exits/verify.py": {"oracle": "replay"},
    "bootstrap/examples/transit/core/verify.py": {},
    "bootstrap/tools/oaddr/verify.py": {
        "verify_wide": "verify_layouts", "verify_breaks": "verify_breaks", "verify_stack": "verify_frames",
        "verify_iteration": "verify_iteration",
    },
    "bootstrap/targets/macos/verify_shared.py": {
        "verify": "verify_sha", "verify_private": "verify",
    },
    "bootstrap/tests/layout/verify.py": {"check": "check"},
}


def test_program(file, path):
    """Catch stand-alone oracles with descriptive names in tests directories."""
    if (file.suffix != ".py" or "/tests/" not in path or file.stem in ("benchmark", "timing", "speed")
            or path == "bootstrap/lib/fixed/tests/headings.py"):
        return False
    for node in ast.parse(file.read_text(), filename=path).body:
        if isinstance(node, ast.If) and ast.unparse(node.test) == "__name__ == '__main__'":
            return True
        if isinstance(node, ast.Assign) and any(
                isinstance(n, ast.Attribute) and n.attr == "argv" and isinstance(n.value, ast.Name)
                and n.value.id == "sys" for n in ast.walk(node.value)):
            return True
    return False


def inventory(root):
    if (root / "scripts/pages.sh").is_file():
        yield "scripts/pages.sh"
    for file in sorted((root / "bootstrap").rglob("*")):
        path = file.relative_to(root).as_posix()
        if path.startswith(SELF) or file.suffix not in (".py", ".mjs", ".sh") or not file.is_file():
            continue
        if (re.fullmatch(r"(verify|test|check)([-_].+)?", file.stem)
                or (file.name == "run.py" and path != "bootstrap/examples/agent-cycle/run.py")
                or file.name == "run.sh" or file.parent == root / "bootstrap/tests"
                or path in EXTRA or path in FLAGS or path in CONDITIONAL
                or re.fullmatch(r"bootstrap/targets/wasm/prepare-.+\.py", path)
                or test_program(file, path)):
            yield path


def wasm_calls(text):
    """The Wasm driver uses one named import and one top-level call per suite."""
    pattern = re.compile(r'''
        //[^\n]* | /\*.*?\*/ | `(?:\\.|[^`\\])*`
        | "(?:\\.|[^"\\])*" | '(?:\\.|[^'\\])*' | [{}]
        | ^import\s+\{\s*(\w+)\s*}\s+from\s+["'](\./verify-[\w-]+\.mjs)["']
        | ^(\w+)\(
    ''', re.S | re.M | re.X)
    imports = {}
    depth = 0
    for token in pattern.finditer(text):
        if token[0] == "{":
            depth += 1
        elif token[0] == "}":
            depth -= 1
        elif not depth and token[1]:
            imports[token[1]] = token[2]
        elif not depth and token[3] in imports:
            yield imports[token[3]], ()


def python_calls(path, text):
    """Match specific helper calls and checked subprocesses in Oil's drivers."""
    tree = ast.parse(text, filename=path)
    functions = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
    names = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom):
            for name in node.names:
                names[name.asname or name.name] = (node.module, name.name)
        elif isinstance(node, ast.Import):
            for name in node.names:
                names[name.asname or name.name] = (name.name, None)
    pending = list(tree.body)
    while pending:
        node = pending.pop()
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.If) and isinstance(node.test, ast.Constant):
            pending.extend(node.body if node.test.value else node.orelse)
            continue
        pending.extend(ast.iter_child_nodes(node))
        if not isinstance(node, ast.Call):
            continue
        call = ast.unparse(node.func)
        if call in functions:
            pending.extend(functions.pop(call).body)
        if call == "unittest.main":
            for cls in tree.body:
                if isinstance(cls, ast.ClassDef):
                    for method in cls.body:
                        if isinstance(method, ast.FunctionDef) and method.name.startswith("test_"):
                            pending.extend(method.body)
        base, _, attr = call.partition(".")
        if base in names:
            module, member = names[base]
            if HELPERS.get(path, {}).get(module) == (member or attr):
                yield module + ".py", ()
        if (path == "bootstrap/examples/transit/core/verify.py" and call == "command"
                and len(node.args) >= 2 and ast.unparse(node.args[0]) == "'node'"
                and ast.unparse(node.args[1]) == "HERE / 'check-wasm.mjs'"):
            yield "check-wasm.mjs", ()
        if (call != "subprocess.run" or not node.args or not isinstance(node.args[0], ast.List)
                or not any(k.arg == "check" and isinstance(k.value, ast.Constant)
                           and k.value.value is True for k in node.keywords)):
            continue
        args = node.args[0].elts
        if not args or ast.unparse(args[0]) != "sys.executable":
            continue
        args = args[1:]
        while args and ast.unparse(args[0]) in ("'-B'", "'-IB'"):
            args = args[1:]
        if args and re.fullmatch(r"HERE / '[\w-]+\.py'", ast.unparse(args[0])):
            yield args[0].right.value, tuple(a.value for a in args[1:] if isinstance(a, ast.Constant))


def key(path):
    return path + (" " + FLAGS[path] if path in FLAGS else "")


class Plan:
    def __init__(self, root, files):
        self.root = root
        self.files = files
        self.routes = defaultdict(dict)
        self.errors = set()
        self.scanned = set()

    def record(self, path, args, guards, origin, stack=(), cwd=""):
        if path not in self.files and path != ENTRY:
            if (path.startswith("bootstrap/") and not path.startswith(SELF)
                    and re.search(r"/(verify|test|check|run)([-_][\w-]+)?\.(py|sh|mjs)$", path)
                    and "$" not in path and not (self.root / path).is_file()):
                self.errors.add(f"{origin} calls absent {path}")
            return
        if path in stack:
            self.errors.add(f"{origin} cycles back to {path}")
            return
        if (path.startswith("bootstrap/targets/wasm/verify-") and path.endswith(".mjs")
                and origin != "bootstrap/targets/wasm/verify.mjs"
                and re.search(r"^export function \w+Tests\(", (self.root / path).read_text(), re.M)):
            return  # Running an export-only module with node does not call its tests.
        if any(a in args for a in ("-h", "--help", "--list", "--reference-only", "--no-wide", "--no-narrow")):
            return
        if path in FLAGS and FLAGS[path] not in args:
            return
        if path.startswith("bootstrap/tests/ownership-model/verify.") and "--checked" not in args:
            return
        if path in ("bootstrap/tools/oeffects/generate.py", "bootstrap/tools/olint/tests/catalogue.py") and "--write" in args:
            return
        self.routes[path].setdefault(guards, origin)
        if path in NATIVE or (path, guards, args, cwd) in self.scanned:
            return
        self.scanned.add((path, guards, args, cwd))
        if path.endswith(".sh"):
            self.read_shell(path, (self.root / path).read_text(), guards, stack + (path,), args, cwd)
        elif path == "bootstrap/targets/wasm/verify.mjs":
            for name, argv in wasm_calls((self.root / path).read_text()):
                self.record(resolve(posixpath.dirname(path), name), argv, guards, path, stack + (path,))
        elif path in HELPERS or path in (
            "bootstrap/agent/profile/verify.py", "bootstrap/tests/local/listener.py",
            "bootstrap/tests/pe-json/verify.py", "bootstrap/lib/web/tests/verify.py",
        ):
            for name, argv in python_calls(path, (self.root / path).read_text()):
                self.record(resolve(posixpath.dirname(path), name), argv, guards, path, stack + (path,))

    def read_shell(self, source, text, guards=(), stack=(), args=(), cwd=""):
        builds = {}
        for cmd in commands(source, text, cwd, guards):
            origin = f"{source}:{cmd.line}"
            invocation = script(cmd)
            if invocation:
                path, words, direct = invocation
                if (direct and (path in self.files or path == ENTRY)
                        and not (self.root / path).stat().st_mode & 0o111):
                    self.errors.add(f"{origin} cannot execute {path} without an executable bit")
                    continue
                if "$@" in words:
                    words = tuple(a for w in words for a in (args if w == "$@" else (w,)))
                self.record(path, words, cmd.guards, origin, stack, cmd.cwd)
            if cmd.guards:
                continue
            words = cmd.words
            if (source == "bootstrap/verify.sh" and cmd.cwd == "bootstrap"
                    and words == ("sha256sum", "-c", "SHA256SUMS")):
                self.routes["bootstrap/SHA256SUMS check"][()] = origin
            # A build must precede a comparison of its actual output for that target.
            if (source, cmd.cwd) not in ((ENTRY, "."), (ENTRY, ""), ("bootstrap/verify.sh", "bootstrap")):
                continue
            if source == ENTRY:
                prefix, seed = ("out/reference", "build", "bootstrap/oil.oil"), "bootstrap/seeds/oil-"
            else:
                prefix, seed = ("env", "-i", "@/bootstrap/seeds/oil-$host", "build", "oil.oil"), "seeds/oil-"
            if words[:len(prefix)] == prefix and words[-4::2] == ("-o", "--target"):
                builds[words[-3]] = words[-1]
            if len(words) == 3 and words[0] == "cmp" and words[1] in builds:
                target = builds[words[1]]
                if words[2] == seed + target:
                    self.routes[f"{source} reproduce {target}"][()] = origin

    def report(self, label, verbose):
        required = set(self.files)
        for source in (ENTRY, "bootstrap/verify.sh"):
            if source == ENTRY and "bootstrap/reference/rebuild.sh" not in required:
                continue
            if source != ENTRY and source not in required:
                continue
            required.update(f"{source} reproduce linux-{cpu}" for cpu in ("x64", "arm64"))
        if (self.root / "bootstrap/SHA256SUMS").is_file():
            required.add("bootstrap/SHA256SUMS check")
        counts = defaultdict(int)
        for path in sorted(required):
            routes = self.routes[path]
            if path in NATIVE:
                status, why = "external", NATIVE[path]
            elif path in CONDITIONAL and (CONDITIONAL[path],) in routes:
                guard = CONDITIONAL[path]
                status, why = "conditional", f"{guard} via {routes[(guard,)]}"
            elif () in routes and path not in CONDITIONAL:
                status, why = "default", routes[()]
            elif path in MANUAL:
                status, why = "manual", MANUAL[path]
            else:
                why = "missing"
                if routes:
                    why = "only via " + ", ".join(" and ".join(g) or "unguarded" for g in routes)
                if path in CONDITIONAL:
                    why += f", expected {CONDITIONAL[path]}"
                self.errors.add(f"{key(path)} ({why})")
                continue
            counts[status] += 1
            if verbose or status != "default":
                print(f"{label} {status}  {key(path)}  {why}")
        for error in sorted(self.errors):
            print(f"{label} GAP  {error}")
        if verbose:
            for path, flag in sorted(OPT_IN.items()):
                if path in required and not any(p == path and flag in a for p, _, a, _ in self.scanned):
                    print(f"{label} opt-in flag absent  {path} {flag}")
        print(label, *(f"{counts[k]} {k}," for k in ("default", "conditional", "manual", "external")),
              len(self.errors), "gaps")
        return bool(self.errors)


def audit(root, verbose=False, require_ci=False):
    if not (root / ENTRY).is_file() or not (root / "bootstrap").is_dir():
        raise ValueError("expected scripts/verify.sh and bootstrap/ beneath the checkout root")
    files = set(inventory(root))
    local = Plan(root, files)
    local.record(ENTRY, (), (), "local")
    failed = local.report("local", verbose)
    workflows = sorted(p for p in (root / ".github/workflows").glob("*") if p.suffix in (".yml", ".yaml"))
    if not workflows:
        print("CI  no GitHub Actions workflows found" + (" (required)" if require_ci else ""))
        return failed or require_ci
    ci = Plan(root, files)
    for workflow in workflows:
        for cwd, body in steps(workflow.read_text()):
            ci.read_shell(workflow.relative_to(root).as_posix(), body, cwd=cwd)
    if not ci.routes:
        print("CI GAP  no automatic Linux bootstrap invocation found")
        return True
    return ci.report("CI", verbose) or failed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=HERE.parents[2], help="checkout or fixture root")
    parser.add_argument("--verbose", action="store_true", help="also show the default invocation sites")
    parser.add_argument("--require-ci", action="store_true", help="fail even when no workflows exist")
    options = parser.parse_args()
    try:
        sys.exit(int(audit(options.root, options.verbose, options.require_ci)))
    except (ValueError, OSError, SyntaxError) as exc:
        sys.exit(f"Cannot audit verification plan: {exc}")
