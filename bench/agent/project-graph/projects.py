"""Two locked applications and independent expectations for their edits."""

import re
from pathlib import Path

from bench.selfhost import sha

DIAMOND = "bootstrap/tests/module-graph/diamond"
PROTOCOL = "bootstrap/tests/const/protocol"
PARTS = 16
LEAVES = 128
TESTS = ("local", "api")
TIMED = ("base", "private", "signature", "constant", "test", "bad-signature")
EDITS = (*TIMED, "bad-private", "bad-constant", "bad-test", "location", "comment", "manifest")


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"expected exactly one {old!r}")
    return text.replace(old, new)


def source(folder, name):
    return Path(folder, name + ".oil").read_text(encoding="utf-8")


def batches():
    # Each of the 2,048 leaf calls consumes a distinct wire value. The final
    # mask makes the exported result range provable without wraparound claims.
    parts = {}
    total = ""
    for part in range(PARTS):
        name = f"part{part}"
        code = "use checksum;\n"
        for i in range(2 * LEAVES - 1, 0, -1):
            if i >= LEAVES:
                index = part * LEAVES + i - LEAVES
                body = f"checksum({32 * index + index % 7})"
            else:
                body = f"wrap_add({name}_{2*i}(), {name}_{2*i+1}())"
            code += f"fn {name}_{i}() -> u64 {{ {body} }}\n"
        parts[name] = code
        total += f"let n{part+1} = wrap_add(n{part}, {name}_1());\n"
    uses = "".join(f"use {name};\n" for name in parts)
    parts["totals"] = uses + "export fn total() -> u16 {\nlet n0 = 0;\n" + total + f"n{PARTS} & MASK\n}}\n"
    return parts


def expected_total(word):
    return sum(((32 * i + i % 7) ^ (2 * word)) & 65535 for i in range(PARTS * LEAVES)) & 65535


def project(name, edit):
    # List importers before their dependencies inside each package.
    if name == "diamond":
        groups = [["inspect", "sample", "window", "reading", "limits"], ["lower"], ["upper"], ["main"]]
        files = {m: source(DIAMOND, m) for group in groups for m in group}
        files["upper"] = replace(files["upper"], "fn upper", "export fn upper")
        local, api, result = "lower() == 2", "upper()", 42
        edits = {
            "private": ("lower", 'sample("", LOW)', 'sample("x", LIMIT)'),
            "signature": ("upper", "u8[LOW..=HIGH]", "u8"),
            "constant": ("limits", "LOW: u64 = 2", "LOW: u64 = 3"),
            "bad-private": ("lower", 'sample("", LOW)', 'sample("", LOW - 1)'),
            "bad-constant": ("limits", "LOW * 21", "LOW * 200"),
        }
        low = 3 if edit == "constant" else 2
        values = [42 if edit == "private" else low, 21 * low, 20 * low]
    else:
        batch = batches()
        groups = [["checksum", "units"], ["frame"], list(reversed(batch)), ["main"]]
        files = {m: source(PROTOCOL, m) for m in ("units", "checksum", "frame", "main")}
        files.update(batch)
        files["main"] = "use totals;\n" + replace(files["main"], "print(checksum(MASK))",
                                                  "print(checksum(MASK));\n    print(total())")
        local, api, result = "words(Packet.Data(Frame(24))) == 4", "total()", expected_total(4)
        edits = {
            "private": ("frame", "frame.length - HEADER", "(frame.length - HEADER) / 2"),
            "signature": ("totals", "total() -> u16", "total() -> u64"),
            "constant": ("units", "WORD: u64 = 4", "WORD: u64 = 8"),
            "bad-private": ("frame", "frame.length - HEADER", "frame.length - HEADER + 1"),
            "bad-constant": ("units", "WORD: u64 = 4", "WORD: u64 = 0"),
        }
        word = 8 if edit == "constant" else 4
        values = [126 if edit == "private" else 253, 0, 65535 ^ (2 * word), expected_total(word)]

    api_file = groups[2][0]
    files["main"] += (f"\nfn test_local() -> bool {{ {local} }}\n"
                      f"fn test_api() -> bool {{ {api} == {result} }}\n")
    edits.update({
        "bad-signature": (api_file, api, api[:-1] + "flag: bool)"),
        "test": ("main", f"== {result}", f"== {result + 1}"),
        "bad-test": ("main", f"{api} == {result}", api),
        "location": ("main", "fn test_api", "// Move the row.\nfn test_api"),
        "comment": (api_file, "{\n", "{\n    // No change to the result.\n"),
    })
    if edit in edits:
        module, old, new = edits[edit]
        files[module] = replace(files[module], old, new)

    packages = [dict(name=p, dependencies=deps) for p, deps in
                [("shared", []), ("local", ["shared"]), ("api", ["shared"]), ("app", ["local", "api"])]]
    manifest = "root app\n" + ("# edited\n" if edit == "manifest" else "")
    for package, group in reversed(list(zip(packages, groups, strict=True))):
        manifest += f"package {package['name']}\n"
        manifest += "".join(f"  dep {dep}\n" for dep in package["dependencies"])
        manifest += "".join(f"  source {m}.oil\n" for m in group)

    inputs = {"Oil.pack": manifest.encode()}
    modules = []
    owners = {m: pkg["name"] for pkg, group in zip(packages, groups, strict=True) for m in group}

    def visit(module):
        path = module + ".oil"
        if path in inputs:
            return
        imports = re.findall(r"^use (\w+);", files[module], re.M)
        for child in imports:
            visit(child)
        inputs[path] = files[module].encode()
        modules.append(dict(path=path, package=owners[module], sha256=sha(inputs[path]),
                            imports=[p for p in inputs if Path(p).stem in imports]))

    for module in owners:
        visit(module)
    graph = dict(schema="oil.pack.graph.v1", root="app", manifestSha256=sha(inputs["Oil.pack"]),
                 packages=packages, modules=modules)
    return inputs, graph, "".join(f"{v}\n" for v in values)


def suite(inputs, edit, job):
    data = inputs["main.oil"]
    rows = []
    for branch in TESTS if job == "full" else [job]:
        name = "test_" + branch
        offset = data.index(name.encode())
        passed = edit != "constant" and edit != ("private" if branch == "local" else "test")
        row = dict(name=name, file="main.oil", byte=offset, line=1 + data[:offset].count(b"\n"),
                   column=offset - data.rfind(b"\n", 0, offset), ok=passed)
        if not passed:
            row["diagnostic"] = dict(code="E081", message="test returned false")
        rows.append(row)
    passed = sum(row["ok"] for row in rows)
    report = dict(schema="oil.test.v1", ok=passed == len(rows), passed=passed, failed=len(rows)-passed,
                  tests=rows, diagnostics=[])
    if job != "full":
        report["partial"] = True
    return report


def rejection(inputs, name, edit):
    """Each marker starts at the first offending token in the expected file."""
    diamond = name == "diamond"
    file, marker, message = {
        "bad-signature": ("main.oil", b"upper()" if diamond else b"total()", "invalid arguments"),
        "bad-test": ("main.oil", b"test_api", "return type mismatch"),
        "bad-private": (("lower.oil", b"LOW - 1", "argument outside declared range") if diamond else
                        ("frame.oil", b"payload(", "return outside declared range")),
        "bad-constant": (("reading.oil", b"HIGH", "integer bound exceeds type") if diamond else
                         ("main.oil", b"/ WORD", "possible division by zero")),
    }[edit]
    data = inputs[file]
    offset = data.index(marker)
    paths = list(inputs)[1:]
    base = sum(len(inputs[p]) + 1 for p in paths[:paths.index(file)])
    code = "check" if edit in ("bad-signature", "bad-test") else "range"
    return dict(file=file, byte=offset, combinedByte=base + offset, message=message, code=code,
                line=1 + data[:offset].count(b"\n"), column=offset - data.rfind(b"\n", 0, offset))


def entry(branches):
    body = "".join('if test_' + b + '(){write("1")}else{write("0")};' for b in branches)
    return "fn main()->unit needs{stdout}{" + body + "}"


def focused(inputs, name, branch):
    """Assemble the known closure without using the suite helper or its output."""
    if name == "diamond":
        selected = {"limits", "reading", "window", "sample", "inspect",
                    "lower" if branch == "local" else "upper"}
    elif branch == "local":
        selected = {"units", "frame"}
    else:
        selected = {"units", "checksum", "totals", *(f"part{i}" for i in range(PARTS))}

    declarations = []
    for path, data in inputs.items():
        if Path(path).stem in selected:
            declarations.append(re.sub(r"^use \w+;\n", "", data.decode(), flags=re.M))
    main = inputs["main.oil"].decode()
    if name == "protocol" and branch == "local":
        limit = main[main.index("const LIMIT"):main.index("fn main")]
        declarations[-1] = replace(declarations[-1], "fn payload", limit + "fn payload")
        declarations.append(main[main.index("fn words"):main.index("fn test_local")])
    test = f"test_{branch}"
    declarations += [line for line in main.splitlines() if line.startswith("fn " + test + "(")]
    declarations.append(entry([branch]))
    return "\n".join(declarations)
