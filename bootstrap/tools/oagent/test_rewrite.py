"""Check the private rename helper's binary stream and read-only contract."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile


def snapshot(files):
    return b"".join(name.encode() + b"\0" + data + b"\0" for name, data in files.items()) + b"\0"


def check(files, *args, expected=None, error=None):
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        for name, data in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        tool = [*sys.argv[2:], Path(sys.argv[1]).resolve()]
        result = subprocess.run([*tool, *map(str, args), *files], cwd=root,
                                input=b"", capture_output=True, timeout=20)
        assert result.returncode == (2 if error else 0) and not result.stderr, result
        if error:
            doc = json.loads(result.stdout)
            assert doc["schema"] == "oil.index.v1" and doc["ok"] is False, doc
            assert doc["error"]["code"] == error, doc
        else:
            assert result.stdout == snapshot(expected), (args, result.stdout[:500])
        assert {str(p.relative_to(root)): p.read_bytes()
                for p in root.rglob("*") if p.is_file()} == files


def main():
    # Select by name and again from the middle of a call across the package boundary.
    project = Path(__file__).resolve().parents[2] / "examples/project"
    paths = ("vendor/stock/order.oil", "src/receipt.oil", "src/main.oil")
    stock = {name: (project / name).read_bytes() for name in paths}
    sold = {name: data.replace(b"order(", b"sell(") for name, data in stock.items()}
    check(stock, "--rename", "order", "sell", expected=sold)
    check(stock, "--rename-position", 2, 4, 26, "sell", expected=sold)
    filled = {name: data.replace(b"Filled(", b"Provided(") for name, data in stock.items()}
    check(stock, "--rename-position", 1, 6, 15, "Provided", expected=filled)
    check(stock, "--rename", "order", "receipt", error="rename_conflict")
    check(stock, "--rename", "order", "main", error="reserved_name")
    check(stock, "--rename", "main", "entry", error="reserved_name")
    check(stock, "--rename", "test_remaining", "test_left", error="test_identity")

    # Byte columns include UTF-8, and the serializer must preserve CRLF, the
    # missing final LF, comments, empty modules and the other record's field.
    types = b"record Point(x:u64,y:u64); record Other(x:u64);\r\n"
    line = '    print("é p.x"); print(wrap_add(p.x,q.x)) // p.x'.encode()
    constructor = b"fn move(x:u64)->Point{Point(y:Other(x:x).x,x:x)}"
    body = (b"use types;\r\nfn show(p:Point,q:Other)->unit needs{stdout}{\r\n"
            + line + b"\r\n}\r\n" + constructor)
    fields = {"types.oil": types, "empty.oil": b"", "show.oil": body, "last.oil": b"// p.x"}
    col = line.index(b"p.x,q") + 3
    renamed = dict(fields)
    renamed["types.oil"] = types.replace(b"Point(x:", b"Point(width:")
    renamed["show.oil"] = body.replace(b"p.x,q.x", b"p.width,q.x").replace(b".x,x:x", b".x,width:x")
    check(fields, "--rename-position", 2, 3, col, "width", expected=renamed)
    # The label and the parameter supplying its value are separate symbols.
    label = constructor.rindex(b"x:x") + 1
    check(fields, "--rename-position", 2, 5, label, "width", expected=renamed)
    parameter = dict(fields)
    parameter["show.oil"] = body.replace(constructor, b"fn move(n:u64)->Point{Point(y:Other(x:n).x,x:n)}")
    check(fields, "--rename-position", 2, 5, label + 2, "n", expected=parameter)
    check(fields, "--rename-position", 2, 3, col, "y", error="rename_conflict")
    check(fields, "--rename-position", 2, 3, line.index(b"p.x") + 3, "w", error="rename_not_found")
    check(fields, "--rename-position", 4, 1, 1, "w", error="invalid_position")

    # Discovery depends on the function name, even for an invalid signature.
    suite = {"suite.oil": b"fn test_ok()->bool{let x=1;x==1}\nfn probe()->bool{test_ok()}\n"
                          b"fn test_bad(n:u64)->u64{n}"}
    check(suite, "--rename-position", 0, 2, 18, "hidden", error="test_identity")
    check(suite, "--rename", "test_bad", "helper", error="test_identity")
    check(suite, "--rename", "probe", "test_extra", error="test_identity")
    check(suite, "--rename", "probe", "test_", error="test_identity")
    check(suite, "--rename-position", 0, 1, 24, "test_x",
          expected={"suite.oil": suite["suite.oil"].replace(b"x", b"test_x")})

    # A private helper can use the test prefix without gaining a test
    # identity. Rename only one of the two identical definitions and calls.
    helper = b"private fn test_ok()->bool{true}\nfn probe()->bool{test_ok()}"
    pair = {"a.oil": helper, "b.oil": helper.replace(b"probe", b"other")}
    check(pair, "--rename", "test_ok", "ready", error="ambiguous_name")
    changed = {**pair, "a.oil": helper.replace(b"test_ok", b"ready")}
    check(pair, "--rename-position", 0, 2, 18, "ready", expected=changed)
    check(changed, "--rename", "ready", "test_ok", expected=pair)

    # In an incomplete bundle a bare callback in the wrong file cannot
    # select the only private definition or join that definition's edits.
    caller = b"fn test_other()->bool{invoke(test_ok)}"
    foreign = {"a.oil": helper + b"\nfn invoke(f:fn()->bool)->bool{f()}", "b.oil": caller}
    check(foreign, "--rename-position", 1, 1, caller.index(b"test_ok") + 1, "ready", error="rename_not_found")
    check(foreign, "--rename", "test_ok", "ready",
          expected={**foreign, "a.oil": foreign["a.oil"].replace(b"test_ok", b"ready")})

    # A model and its hook may share a name. Even the untagged replay
    # format depends on the model name. Only the function can change.
    hooks = (b"fn Demo(s:u64,a:u64,i:u64,t:u64)->u64{s}\n"
             b"fn valid(s:u64)->bool{true}\n")
    model = (b"model Demo {initial 0; actions 1; actors 1; "
             b"step Demo; reference Demo; invariant valid;}")
    same = {"hooks.oil": hooks, "model.oil": model}
    check(same, "--rename", "Demo", "Next", error="ambiguous_name")
    check(same, "--rename-position", 1, 1, 7, "Next", error="model_identity")
    advanced = {"hooks.oil": hooks.replace(b"fn Demo", b"fn advance"),
                "model.oil": model.replace(b"Demo;", b"advance;")}
    check(same, "--rename-position", 0, 1, 4, "advance", expected=advanced)
    check(advanced, "--rename", "Demo", "Next", error="model_identity")

    # No partial snapshot when a later module fails or expansion exceeds the
    # indexer's input limit. A candidate exactly at that limit is still usable.
    check({"a.oil": b"fn a()->unit{}", "b.oil": b"// bad\0"}, "--rename", "a", "b", error="nul")
    large = b"fn a()->unit{}//".ljust(2097151, b" ")
    check({"a.oil": large}, "--rename", "a", "abc", error="source_limit")
    check({"a.oil": large}, "--rename", "a", "ab", expected={"a.oil": large.replace(b"a", b"ab")})
    check({}, "--rename", "a", "b", error="usage")
    check(stock, "--help", error="usage")
    print("Verified semantic rename snapshots, conflict checks and test identities")


if __name__ == "__main__":
    main()
