#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=x64; other=arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=arm64; other=x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 1 ;;
esac

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
for arch in "$host" "$other"; do
    "./seeds/oil-linux-$host" build "${OIL_SOURCE:-oil.oil}" -o "$tmp/oil-$arch" --target "linux-$arch"
done

verify_imports() {
    local arch=$1
    shift
    python3 - "$tmp" "$arch" "$@" <<'PY'
import json
import subprocess
import sys
from pathlib import Path

tmp = Path(sys.argv[1])
arch = sys.argv[2]
runner = sys.argv[3:]
compiler = [*runner, tmp / f"oil-{arch}"]
folder = tmp / f'{arch} "λ"'
folder.mkdir()


def source(name, body):
    path = folder / (name + ".oil")
    path.write_text(body)
    return path


def run(*args, status=0, stdin=b""):
    proc = subprocess.run([*compiler, *args], input=stdin, capture_output=True, timeout=30)
    assert proc.returncode == status, proc
    return proc


def check(*paths, status=0):
    proc = run("check", "--json", *paths, status=status)
    assert not proc.stderr, proc
    report = json.loads(proc.stdout)
    assert report["ok"] == (status == 0), report
    return report if status == 0 else report["diagnostics"][0]


def reject(path, message=None):
    diagnostic = check(path, status=2)
    if message:
        assert diagnostic["message"] == message, diagnostic
    output = folder / "invalid"
    proc = run("build", path, "-o", output, status=2)
    assert proc.stderr and not proc.stdout and not output.exists(), proc
    return diagnostic


# A consumed token at the end of an import must still be attributed to it.
caller = source("caller", "use helper; fn main()->unit{}")
for text, message, mark in [
    ("fn answer()->u64{true}", "return type mismatch", "answer"),
    ("fn answer()->u64{23+}", "expected expression", "}"),
    ('fn answer()->bytes{"open', "unterminated string", '"'),
]:
    helper = source("helper", text)
    diagnostic = reject(caller, message)
    assert diagnostic["file"] == str(helper) and diagnostic["byte"] == text.index(mark), diagnostic


# A closing token in another file must never complete the import.
for opener, closer in [("{", "}"), ("(", ")"), ("[", "]")]:
    body = {"{": 'fn price()->u64{let s="}"; 7 // }',
            "(": 'fn price()->u64{(7', "[": "fn price(x:u64[0..=9"}[opener]
    helper = source("helper", "// λ\n" + body)
    for prefix in ["", closer]:
        caller = source("caller", "use helper;\n" + prefix + "fn main()->unit{}")
        diagnostic = reject(caller, "unclosed " + opener)
        assert diagnostic["file"] == str(helper), diagnostic
        assert diagnostic["byte"] == helper.read_bytes().rindex(opener.encode()), diagnostic
        assert diagnostic["line"] == 2 and diagnostic["column"] == body.rindex(opener) + 1
        for paths in [(helper, caller), (caller, helper)]:
            explicit = check(*paths, status=2)
            assert explicit["file"] == str(helper) and explicit["message"] == "unclosed " + opener, explicit
            assert explicit["byte"] == diagnostic["byte"], explicit

caller = source("caller", "use helper;fn main()->unit{}")
for body, message in [("fn price()->u64{(7}", "mismatched delimiter"),
                      ("fn price()->u64{7}}", "unexpected closing delimiter")]:
    helper = source("helper", body)
    diagnostic = reject(caller, message)
    assert diagnostic["file"] == str(helper) and diagnostic["byte"] == len(body) - 1


# Balanced punctuation is insufficient. A dependency cannot obtain the
# rest of a declaration from a sibling, even across a closed effects list.
for header, continuation in [
    ("fn", "main()->unit{}"),
    ("fn main()->unit", "{}"),
    ("export fn value()->u64", "{42}fn main()->unit{}"),
    ("fn id<T>(x:T)->T", "{x}fn main()->unit{}"),
    ("fn main()->unit needs{stdout}", "{print(1)}"),
    ("fn main()->unit needs{}", "{}"),
]:
    prefix = "// λ\nconst N:u64=4;fn first()->unit{}\n  "
    helper = source("helper", prefix + header + " // pending")
    tail = source("tail", continuation)
    # Explicit source fragments remain composable without a dependency edge.
    check(helper, tail)
    for rest in (continuation, "use tail;", "fn other()->unit{}"):
        caller = source("caller", "use helper;" + rest)
        for paths in [(caller,), (helper, caller), (caller, helper)]:
            issue = check(*paths, status=2)
            assert issue["message"] == "incomplete function declaration", issue
            assert (issue["file"], issue["byte"], issue["line"], issue["column"]) == (
                str(helper), len(prefix.encode()), 3, 3), issue
            assert issue["combinedByte"] == issue["byte"] + (
                0 if paths[0] == helper else caller.stat().st_size + 1), issue
        reject(caller, "incomplete function declaration")

# Reusing a type parameter in another generic declaration is legal. A
# global constant or nominal name conflicts in either declaration order.
box = source("box", "record Box<A, B, C, D,>(a:A,b:B,c:C,d:D);")
entry = source("entry", "fn main()->unit{}")
for name in "ABCD":
    for decl in ("const %s:u64=1;", "record %s(x:bool);", "enum %s{X(u64)}"):
        other = source("other", decl % name)
        for first, second in [(box, other), (other, box)]:
            caller = source("caller", f"use {first.stem};use {second.stem};fn main()->unit{{}}")
            for paths in [(caller,), (first, second, entry)]:
                issue = check(*paths, status=2)
                assert issue["message"] == "invalid type parameter", issue
                assert issue["file"] == str(box), issue
                assert issue["byte"] == box.read_bytes().index(name.encode(), 11), issue
            reject(caller, "invalid type parameter")
other = source("other", "record Second<A, B>(a:A,b:B);")
check(box, other, entry)
check(other, box, entry)

# The same leaf is reachable three times. Comments can separate tokens.
leaf = source("leaf_2", "fn value()->u64{21}// no final newline")
left = source("left", "use leaf_2; fn a()->u64{value()}")
right = source("right", "use leaf_2; fn b()->u64{value()}")
blank = source("empty", "")
main = source("main", """// use missing;
use // why
  left; use right; use leaf_2; use empty;
fn main()->unit needs{stdout}{print(wrap_add(a(),b()))}
""")
report = check(main)
assert report["count"] == 4, report
assert report["tokens"] == 74, report  # Includes the six use directives.
assert report["sourceBytes"] == sum(p.stat().st_size for p in (main, left, right, leaf, blank)) + 4
assert check(main, leaf) == check(leaf, main) == report
assert json.loads(run("check", main, "--json").stdout) == report
app = folder / "app"
run("build", main, "-o", app)
assert report["imageBytes"] == app.stat().st_size
assert subprocess.check_output([*runner, app], timeout=10) == b"42\n"
run("build", main, "-o", tmp / f"cross-{arch}", "--target", "linux-x64")

# Identically named files in separate sibling directories are independent.
second = folder / "second"
second.mkdir()
(second / "leaf_2.oil").write_text("fn other()->u64{2}")
(second / "wrapper.oil").write_text("use leaf_2;")
assert check(main, second / "wrapper.oil")["count"] == 5

# Keep the model last even when its callbacks arrive through an import.
source("steps", Path("models/bug.oil").read_text())
model = source("simulation", "use steps;\n" + Path("models/counter.oil").read_text())
run("model", model, "-o", folder / "model")
run("model", "models/bug.oil", "models/counter.oil", "-o", folder / "ordered")
assert (folder / "model").read_bytes() == (folder / "ordered").read_bytes()

issue = reject(source("self", "use self;"), "cyclic import")
assert issue["byte"] == 4, issue
leaf.write_text("// comment\nuse main;")
issue = reject(main, "cyclic import")
assert issue["file"] == str(leaf) and issue["line"] == 2 and issue["column"] == 5, issue
leaf.write_text('fn value()->u64{\n  unknown\n}')
issue = reject(main, "unknown binding")
assert issue["file"] == str(leaf) and issue["line"] == 2 and issue["column"] == 3, issue
assert issue["byte"] == leaf.read_bytes().index(b"unknown")
assert issue["combinedByte"] == main.stat().st_size + left.stat().st_size + 2 + issue["byte"]
leaf.write_text("use absent;")
issue = reject(main, "cannot open import")
assert issue["file"] == str(folder / "absent.oil") and issue["errno"] == 2, issue
assert issue["code"] == "io" and issue["byte"] == 0, issue
(folder / "absent.oil").symlink_to(right)
reject(main, "symlink import")
(folder / "absent.oil").unlink()
(folder / "absent.oil").mkdir()
reject(main, "expected regular import file")
for bad in ["use 9;", "use ;", 'use "left";', "use ../left;", "use a.b;", "use left"]:
    reject(source("bad", bad), "expected use name;")
reject(source("long", "use " + "a" * 4096 + ";"), "import path too long")
assert check(source("cut", "use"), source("tail", "left;"), status=2)["message"] == "expected use name;"
reject(source("late", "fn main()->unit{} use left;"))
# An implicit separator cannot move a diagnostic beyond the previous EOF.
full = source("full", "use empty; fn main()->unit{}".ljust(4194304))
issue = reject(full, "combined source too large")
assert issue["file"] == str(full) and issue["byte"] == issue["combinedByte"] == 4194304, issue
proc = run(status=2, stdin=b"use left; fn main()->unit{}")
assert not proc.stdout and b"imports require file input" in proc.stderr, proc
print(f"Verified sibling imports on linux-{arch}")
PY
}

verify_imports "$host"
if [[ -n $emulator ]]; then
    verify_imports "$other" "$emulator"
    cmp "$tmp/cross-$host" "$tmp/cross-$other"
fi
