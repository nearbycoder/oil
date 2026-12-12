"""Run from bootstrap via verify.sh. Only the test harness uses Python."""
import hashlib
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


pack, native, emulator, other, seed = sys.argv[1:]
commands = [[native]]
if emulator:
    commands.append([emulator, other])
checks = 0


def run(command, status=0, cwd=None):
    result = subprocess.run(command, cwd=cwd, capture_output=True, timeout=30)
    assert result.returncode == status and not result.stderr, (command, result.returncode,
                                                              result.stderr, result.stdout[:1000])
    return result.stdout


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(project, status=0, codes=(), *, here=False):
    global checks
    args = ["check"] if here else ["check", project]
    reports = [run(cmd + args, status, cwd=project if here else None) for cmd in commands]
    checks += 1
    assert all(report == reports[0] for report in reports)
    assert reports[0].count(b"\n") == 1 and reports[0].endswith(b"\n")
    obj = json.loads(reports[0])
    assert obj["schema"] == "oil.vis.v1" and obj["ok"] is (status == 0), obj
    rows = obj["diagnostics"]
    assert [row["code"] for row in rows] == list(codes), rows[:5]
    if status == 2:
        assert len(rows) == 1 and "modules" not in obj, obj
        return obj
    graph = json.loads(run([pack, "graph-locked", project]))
    assert obj["manifestSha256"] == graph["manifestSha256"] == sha(project / "Oil.pack")
    assert len(obj["modules"]) == len(graph["modules"])
    for module, expected in zip(obj["modules"], graph["modules"]):
        for field in ("path", "package", "sha256"):
            assert module[field] == expected[field], module
        assert module["sha256"] == sha(project / module["path"])
    assert obj["truncated"] is (obj["violations"] > 64)
    assert len(rows) == min(64, obj["violations"])
    for row in rows:
        for site in [row, row["target"]]:
            if site is None:
                continue
            source = (project / site["file"]).read_bytes()
            pos = site["byte"]
            assert source[pos:site["endByte"]] == site["name"].encode(), site
            assert source.count(b"\n", 0, pos) + 1 == site["line"], site
            assert pos - source.rfind(b"\n", 0, pos) == site["column"], site
    return obj


def lock(project):
    (project / "Oil.lock").write_bytes(run([pack, "lock", project]))


def make(project, files, manifest=None, *, locked=True):
    project.mkdir(exist_ok=True)
    if manifest is None:
        manifest = "root app\npackage app\n" + "".join(f"source {f}\n" for f in files)
    (project / "Oil.pack").write_text(manifest)
    for name, source in files.items():
        path = project / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(source if isinstance(source, bytes) else source.encode())
    if locked:
        lock(project)


def compiled(project):
    # Negative controls are valid under the compiler's shared namespace.
    bundle = project.parent / "bundle.oil"
    bundle.write_bytes(run([pack, "locked", project]))
    run([seed, "check", bundle])


def stability(root):
    example = Path("tools/ovis/example").resolve()
    clean = check(example)
    assert [m["exports"] for m in clean["modules"]] == [["Fare", "day_fare"], ["receipt"], []]
    assert (clean["declarations"], clean["references"]) == (5, 9)
    p = root / 'relocated "copy"'
    shutil.copytree(example, p)
    assert check(p, here=True) == clean
    assert run([native, "check", p]) == run([native, "check", example])
    before = run([pack, "graph-locked", p])
    main = p / "src/main.oil"
    main.write_bytes(main.read_bytes().replace(b"day_fare(5)", b"day_fare(single_fare())"))
    check(p, 2, ["lock_mismatch"])
    lock(p)
    compiled(p)
    bad = check(p, 1, ["private_reference"])
    assert bad["diagnostics"][0]["target"]["file"] == "vendor/fare.oil"
    assert bad["modules"][:2] == clean["modules"][:2]
    assert bad["modules"][2]["sha256"] != clean["modules"][2]["sha256"]
    assert run([pack, "graph-locked", p]) != before
    api = p / "vendor/fare.oil"
    api.write_bytes(b"// ovis export single_fare\n" + api.read_bytes())
    check(p, 2, ["lock_mismatch"])
    lock(p)
    check(p)
    manifest = p / "Oil.pack"
    text = manifest.read_text()
    manifest.write_text(text + "# review\n")
    check(p, 2, ["lock_mismatch"])
    lock(p)
    current = check(p)
    first, second = text.split("\n\n")
    manifest.write_text("root tickets\n" + second + first.split("\n", 1)[1])
    lock(p)
    reordered = check(p)
    assert current.pop("manifestSha256") != reordered.pop("manifestSha256")
    assert current == reordered
    (p / "Oil.lock").unlink()
    check(p, 2, ["project_error"])
    lock(p)
    with (p / "Oil.lock").open("ab") as stream:
        stream.write(b"\n")
    check(p, 2, ["lock_mismatch"])
    lock(p)
    main.unlink()
    main.symlink_to(example / "src/main.oil")
    check(p, 2, ["project_error"])


def policies(p):
    # A use header orders siblings but cannot expose the private helper.
    hidden = "fn hidden()->u64{42}"
    main = 'use lib; use lib;\r\nfn unused()->u64{let s="é";\thidden()}\r\nfn main()->unit{}'
    make(p, {"app.oil": main, "lib.oil": hidden})
    compiled(p)
    report = check(p, 1, ["private_reference"])
    row, = report["diagnostics"]
    assert (row["caller"], row["file"], row["name"], row["line"]) == ("unused", "app.oil", "hidden", 2)
    assert [m["path"] for m in report["modules"]] == ["lib.oil", "app.oil"]
    assert row["target"]["file"] == "lib.oil"
    # Change input order and remove every use. Even implicit edges count.
    make(p, {"app.oil": main.split("\n", 1)[1], "lib.oil": hidden})
    check(p, 1, ["private_reference"])
    make(p, {"app.oil": main, "lib.oil": "export " + hidden})
    check(p)
    make(p, {"app.oil": main, "lib.oil": "// ovis export hidden\r\n" + hidden})
    check(p)
    make(p, {"lib.oil": "record Key(n:u64); enum Error{Lost(Key)}\n"
                         "// regular comment\n"
                         "export fn convert(x:Key)->result<Key,Error>{ok(x)}"})
    leaks = check(p, 1, ["private_signature"] * 3)
    assert [r["name"] for r in leaks["diagnostics"]] == ["Key", "Key", "Error"]
    make(p, {"lib.oil": "// ovis export Error\n// ovis export Envelope\n"
                         "record Key(n:u64); record Envelope(key:Key); enum Error{Lost(Key)}"})
    assert [r["caller"] for r in check(p, 1, ["private_signature"] * 2)["diagnostics"]] == ["Envelope", "Error"]
    make(p, {"lib.oil": "// ovis export Key\n// ovis export Error\n// ovis export convert\n"
                         "record Key(n:u64); enum Error{Lost(Key)}\n"
                         "fn convert(x:Key)->result<Key,Error>{ok(x)}"})
    check(p)
    make(p, {"lib.oil": "record Key(n:u64); enum Error{Lost(Key)}",
             "app.oil": "// ovis export get\nfn get(x:Key)->Error{Error.Lost(Key(2))}"})
    report = check(p, 1, ["private_signature"] * 2 + ["private_reference"] * 2)
    assert [r["name"] for r in report["diagnostics"]] == ["Key", "Error", "Error", "Key"]
    make(p, {"lib.oil": "// ovis export Point\nrecord Point(x:u64);"
                         "fn base()->Point{Point(0)}" + hidden,
             "app.oil": "fn read()->u64{Point(x:hidden(),..base()).x}"})
    assert [r["name"] for r in check(p, 1, ["private_reference"] * 2)["diagnostics"]] == ["hidden", "base"]
    make(p, {"lib.oil": "fn cb(x:u64,s:bool)->result{ok(x)}",
             "app.oil": "fn call()->result{run(recover(and_then(defer(cb,3),cb),cb),true)}"})
    assert [r["kind"] for r in check(p, 1, ["private_reference"] * 3)["diagnostics"]] == ["defer", "and_then", "recover"]
    make(p, {"app.oil": "fn main()->unit needs{native,stdin}{let r=run(defer(packed_read,0),4);}"})
    compiled(p)
    check(p)
    make(p, {"app.oil": "fn main()->unit{let r=defer(wrap_add,0);}"})
    check(p, 1, ["invalid_callback"])
    make(p, {"lib.oil": hidden, "model.oil": "model Counter{initial 0; step hidden;}"})
    assert check(p, 1, ["private_reference"])["diagnostics"][0]["kind"] == "model"
    # A transitive dependency may not be used directly, even by importing it.
    manifest = ("root a\npackage a\ndep b\nsource app.oil\npackage b\ndep c\nsource mid.oil\n"
                "package c\nsource lib.oil\n")
    make(p, {"lib.oil": "export " + hidden, "mid.oil": "", "app.oil": main}, manifest)
    check(p, 1, ["undeclared_dependency"])
    make(p, {}, manifest.replace("dep b", "dep b\ndep c"))
    check(p)


def scopes(p):
    # Bare reads, labels and projections can share the spelling of a
    # private function. The same holds for a local hiding an enum qualifier.
    lib = "enum Hidden{Tag(u64)} fn value()->u64{7}"
    app = """record Box(value:u64);
fn get(Hidden:Box)->u64{Hidden.value}
fn echo(value:u64)->u64{value}
fn read(input:u64)->u64{
    // value() and Hidden.Tag(4) have no effect here.
    let s="// ovis export value";
    let b=Box(value:input);
    let v=fold value in range(2) with n=get(b){wrap_add(n,value)};
    match ok(v){ok(value){value}err(value){value}}
}
fn identity<T>(arg:T)->T{let value:T=arg;value}
fn main()->unit{}"""
    make(p, {"lib.oil": lib, "app.oil": app})
    compiled(p)
    check(p)
    make(p, {"lib.oil": lib, "app.oil": app.replace("->u64{value}", "->u64{value()}")})
    compiled(p)
    check(p, 1, ["private_reference"])
    make(p, {"lib.oil": lib, "app.oil": "fn use_it()->u64{let value=value();value}"})
    check(p, 1, ["private_reference"])
    make(p, {"lib.oil": lib, "app.oil": "fn m(v:Hidden)->u64{match v{Hidden.Tag(value){value}}}"})
    check(p, 1, ["private_reference"] * 2)
    make(p, {"lib.oil": lib, "app.oil": "fn f<Hidden>(v:Hidden)->Hidden{v}"})
    check(p, 2, ["ambiguous_type_parameter"])


def errors(p):
    hidden = "fn f()->u64{1}"
    for source, code in [
        ("// ovis export unknown\n" + hidden, "unknown_export"),
        ("// ovis export f\n// ovis export f\n" + hidden, "duplicate_export"),
        ("// ovis export f\nexport " + hidden, "duplicate_export"),
        (hidden + " // ovis export f", "misplaced_export"),
        ("// ovis expose f\n" + hidden, "invalid_export"),
        ("// ovis export f g\n" + hidden, "invalid_export"),
        ("// ovis export *\n" + hidden, "invalid_export"),
        ("fn print()->unit{}", "reserved_declaration"),
        ("fn f()->unit{if true{let x=1;};print(x)}", "unresolved_binding"),
        ("fn f()->unit{let x=x;}", "unresolved_binding"),
        ("fn f()->unit{let x=1}", "invalid_scope"),
        ("fn f(x:u64)->u64{let x=1;x}", "shadowed_binding"),
        ("fn f(i:u64)->unit{for i in range(4){}}", "shadowed_binding"),
        ("fn f()->unit{} record X(n:u64);", "misplaced_type"),
        ("fn f()->unit{}use lib;", "misplaced_import"),
        ('fn f()->unit{print("}', "unterminated_string"),
    ]:
        make(p, {"lib.oil": source})
        check(p, 2, [code])
    for a, b, code in [
        (hidden, hidden, "duplicate_declaration"),
        (hidden, "// ovis export f\n", "unknown_export"),
        ("fn f()->unit{", "}", "unclosed_body"),
        ("fn f()->unit{missing()}", "", "unresolved_reference"),
        ("fn f(a:Unknown)->unit{}", "", "unresolved_type"),
        ("fn f()->unit{let x:result<u64,Unknown>=ok(3);}", "", "unresolved_type"),
        ("fn f()->unit{let d=defer(missing,42);}", "", "unresolved_reference"),
    ]:
        make(p, {"a.oil": a, "b.oil": b})
        check(p, 1 if code.startswith("unresolved") else 2, [code])
    make(p, {"a.oil": "record P(x:u64);", "b.oil": "fn f()->u64{P(1).y}"})
    check(p, 1, ["private_reference", "unresolved_member"])
    # Keep even parser failures tied to the original path and local EOF.
    make(p, {"empty.oil": "", "x.oil": "// é\r\nfn f()->unit{", "y.oil": "}"})
    err, = check(p, 2, ["unclosed_body"])["diagnostics"]
    assert (err["file"], err["line"], err["column"]) == ("x.oil", 2, 14), err
    make(p, {}, 'root a\npackage a\nsource bad"\\file.oil\n', locked=False)
    check(p, 2, ["project_error"])


def cycles(p):
    make(p, {"a.oil": "use b;", "b.oil": "use a;"}, locked=False)
    check(p, 2, ["import_cycle"])
    make(p, {}, "root a\npackage a\ndep b\nsource a.oil\npackage b\ndep a\nsource b.oil\n", locked=False)
    check(p, 2, ["dependency_cycle"])
    make(p, {"a.oil": "export fn a()->u64{b()}", "b.oil": "export fn b()->u64{a()}"})
    report = check(p, 1, ["reference_cycle"] * 2)
    assert [(r["caller"], r["name"]) for r in report["diagnostics"]] == [("a", "b"), ("b", "a")]
    make(p, {"a.oil": "fn a()->u64{a()}"})
    check(p, 1, ["reference_cycle"])
    make(p, {"a.oil": "fn a()->unit{let f=defer(b,0);}", "b.oil": "fn b()->unit{a()}"})
    check(p, 1, ["private_reference", "reference_cycle"] * 2)
    count = 16384
    ring = "".join(f"fn f{i}()->unit{{f{(i + 1) % count}()}}" for i in range(count))
    make(p, {"ring.oil": ring})
    report = check(p, 1, ["reference_cycle"] * 64)
    assert report["truncated"] and report["violations"] == count


def generated_graph(p):
    # Independent visibility oracle. Every edge points to a smaller
    # declaration number, irrespective of the shuffled file order.
    rng = random.Random(314159)
    modules = list(range(12))
    public = {n for n in range(60) if rng.randrange(2)}
    calls = {n: rng.sample(range(n), min(3, n)) for n in range(60)}
    files = {}
    expected = []
    for m in modules:
        decls = range(m, 60, 12)
        code = "".join(f"// ovis export f{n}\n" for n in decls if n in public)
        for n in decls:
            code += f"fn f{n}()->unit{{" + "".join(f"f{k}();" for k in calls[n]) + "}\n"
            expected.extend((f"f{n}", f"f{k}") for k in calls[n] if k not in public and k % 12 != m)
        files[f"m{m}.oil"] = code
    for _ in range(3):
        rng.shuffle(modules)
        make(p, {f"m{m}.oil": files[f"m{m}.oil"] for m in modules})
        result = check(p, 1, ["private_reference"] * min(64, len(expected)))
        assert result["references"] == sum(map(len, calls.values()))
        assert result["violations"] == len(expected)
        order = {m: i for i, m in enumerate(modules)}
        ordered = sorted(expected, key=lambda pair: order[int(pair[0][1:]) % 12])
        assert [(r["caller"], r["name"]) for r in result["diagnostics"]] == ordered[:64]


def limits(p):
    # The largest accepted file fills the shared packager/index scratch.
    source = b"// ovis export f\nfn f()->u64{1}".ljust(2097152)
    make(p, {"full.oil": source})
    assert check(p)["modules"][0]["exports"] == ["f"]
    make(p, {"full.oil": source, "empty.oil": ""})
    check(p, 2, ["source_limit"])
    dense = b"fn f()->unit{" + b"f();" * 131070 + b"}"
    make(p, {"dense.oil": dense})
    assert check(p, 1, ["reference_cycle"] * 64)["violations"] == 131070
    make(p, {"dense.oil": b"!" * 524289})
    check(p, 2, ["token_limit"])
    make(p, {"oil.oil": Path("oil.oil").read_bytes()})
    assert check(p)["references"] > 2000
    make(p, {f"empty{i}.oil": "" for i in range(1023)} | {"last.oil": "fn main()->unit{}"})
    assert len(check(p)["modules"]) == 1024


for cmd in commands:
    assert run(cmd + ["--help"]).startswith(b"usage: ovis check")
    for args in [[], ["--unlocked"], ["check", ".", "."]]:
        assert json.loads(run(cmd + args, 2)) == {
            "schema": "oil.vis.v1", "ok": False, "diagnostics": [{"code": "usage"}]}

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    project = root / "project"
    stability(root)
    policies(project)
    scopes(project)
    errors(project)
    cycles(project)
    generated_graph(project)
    limits(project)
print(f"ovis verified {checks} locked-project and failure cases on {len(commands)} target(s)")
