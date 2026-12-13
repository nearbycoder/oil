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
compilers = [[seed]]
if emulator:
    commands.append([emulator, other])
    compilers.append([emulator, Path(seed).with_name("oil-" + Path(other).name)])
checks = 0


def run(command, status=0, cwd=None):
    result = subprocess.run(command, cwd=cwd, capture_output=True, timeout=30)
    assert result.returncode == status and not result.stderr, (command, result.returncode,
                                                              result.stderr, result.stdout[:1000])
    return result.stdout


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check(project, status=0, codes=(), *, here=False, public=None, direct=False):
    global checks
    args = ["check"]
    if direct:
        args.append("--direct-imports")
    if public is not None:
        args.extend(["--public-needs", public])
    if not here:
        args.append(project)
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
    assert obj.get("publicNeeds") == public
    assert obj.get("directImports") is (True if direct else None)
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


def compiled(project, *, separate=False, valid=True, output=None):
    if separate:
        # Never flatten private functions. Give both seeds the same files
        # and order that the locked gate saw, including explicit inputs.
        graph = json.loads(run([pack, "graph-locked", project]))
        sources = [project / module["path"] for module in graph["modules"]]
    else:
        bundle = project.parent / "bundle.oil"
        bundle.write_bytes(run([pack, "locked", project]))
        sources = [bundle]
    for compiler in compilers:
        report = json.loads(run([*compiler, "check", "--json", *sources], 0 if valid else 2))
        assert report["ok"] is valid, report
        if output is not None:
            exe = project.parent / "app"
            run([*compiler, "build", *sources, "-o", exe])
            assert run([*compiler[:-1], exe]) == output
            exe.unlink()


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


def direct_imports(p):
    # Both the compiler and the default visibility check accept a name
    # reached transitively. Inspect even a call in a disabled branch.
    lib = ("// ovis export Zero\n// ovis export signed\nconst Zero:u64=0;"
           "fn signed(n:i64)->i64{n}export fn answer()->u64{42}")
    mid = "use lib;export fn middle()->u64{answer()}"
    app = """use mid;
// use lib;
fn main()->unit needs{stdout}{
    let s="use lib;";
    let y:i64=signed(-3);
    if false {print(answer())}else{print(middle())};
    let z=Zero;
}"""
    make(p, {"src/app.oil": app, "src/mid.oil": mid, "src/lib.oil": lib})
    compiled(p)
    run([seed, "check", p / "src/app.oil"])
    check(p)
    rows = check(p, 1, ["missing_import"] * 3, direct=True, public="pure")["diagnostics"]
    assert [(r["name"], r["kind"]) for r in rows] == [
        ("signed", "call"), ("answer", "call"), ("Zero", "const")]
    assert all(r["file"] == "src/app.oil" and r["target"]["file"] == "src/lib.oil" for r in rows)
    (p / "src/app.oil").write_text("use // dependency\r\n lib ;use lib;\n" + app)
    check(p, 2, ["lock_mismatch"], direct=True)
    lock(p)
    compiled(p)
    allowed = check(p, direct=True, public="pure", here=True)
    for cmd in commands:
        assert json.loads(run(cmd + ["check", "--public-needs", "pure", "--direct-imports", p])) == allowed

    # Mere presence in Oil.pack, or an import in the reverse direction,
    # cannot supply the missing edge. Filename order is irrelevant.
    app = "fn f(on:bool)->u64{if on{answer()}else{0}}fn main()->unit{let v=f(false);}"
    for header in ("", "use app;"):
        for order in (["app.oil", "lib.oil"], ["lib.oil", "app.oil"]):
            files = {"lib.oil": header + "export fn answer()->u64{42}", "app.oil": app}
            make(p, {name: files[name] for name in order})
            compiled(p)
            check(p)
            row, = check(p, 1, ["missing_import"], direct=True)["diagnostics"]
            assert (row["file"], row["target"]["file"], row["caller"]) == ("app.oil", "lib.oil", "f")

    # Type sites, callbacks and projections use the same edge as calls.
    data = ("// ovis export Data\nrecord Data(value:u64);"
            "export fn plus(n:u64)->u64{wrap_add(n,1)}")
    use = ("fn apply(op:fn(u64)->u64,n:u64)->u64{op(n)}"
           "fn read(x:Data)->u64{apply(plus,x.value)}fn main()->unit{let n=read(Data(1));}")
    make(p, {"a/lib.oil": data, "a/app.oil": use})
    compiled(p)
    rows = check(p, 1, ["missing_import"] * 4, direct=True)["diagnostics"]
    assert [r["kind"] for r in rows] == ["type", "callback", "member", "call"]
    make(p, {"a/lib.oil": data, "a/app.oil": "use lib;" + use})
    compiled(p)
    check(p, direct=True)
    # A same-named file in a different directory is not a sibling.
    make(p, {"a/lib.oil": data, "b/lib.oil": "", "b/app.oil": "use lib;" + use})
    compiled(p)
    check(p, direct=True)

    # The direct import requirement is independent of export and dep.
    manifest = ("root a\npackage a\ndep b\nsource app.oil\npackage b\ndep c\nsource mid.oil\n"
                "package c\nsource lib.oil\n")
    make(p, {"app.oil": app, "lib.oil": "fn answer()->u64{42}", "mid.oil": ""}, manifest)
    compiled(p)
    check(p, 1, ["private_reference", "undeclared_dependency", "missing_import"], direct=True)
    make(p, {"app.oil": "use lib;" + app}, manifest)
    check(p, 1, ["private_reference", "undeclared_dependency"], direct=True)


def private_functions(p):
    # Each side passes its own adjust to a shared callback receiver. Each
    # adjust calls its own generic pick. The ordinary fn private is public.
    fixture = Path("tests/private-functions")
    files = {name: (fixture / name).read_text() for name in ("main.oil", "right.oil", "left.oil")}
    files["left.oil"] = "// ovis export private\n// ovis export apply\n// ovis export left\n" + files["left.oil"]
    files["right.oil"] = "// ovis export right\n" + files["right.oil"]
    make(p, files)
    report = check(p, direct=True, public="pure")
    assert [m["exports"] for m in report["modules"]] == [["private", "apply", "left"], ["right"], []]
    assert (report["declarations"], report["references"]) == (10, 10)
    compiled(p, separate=True, output=b"22\n42\n")

    # Reversing graph order must not switch private targets. Only the
    # references to shared functions need the four missing use edges.
    explicit = {name: "".join(line for line in text.splitlines(True) if not line.startswith("use "))
                for name, text in files.items()}
    make(p, explicit)
    assert check(p)["references"] == 10
    compiled(p, separate=True, output=b"22\n42\n")
    rows = check(p, 1, ["missing_import"] * 4, direct=True)["diagnostics"]
    assert [r["name"] for r in rows] == ["private", "left", "right", "apply"]

    # Even importing both files cannot select a private callback. No
    # arbitrary target, synthetic edge or additional cycle enters the graph.
    for sources, direct in ((files, True), (explicit, False)):
        bad = dict(sources)
        bad["main.oil"] += "fn unused()->u64{apply(adjust,1)}"
        make(p, bad)
        compiled(p, separate=True, valid=False)
        report = check(p, 1, ["private_reference"], direct=direct)
        row, = report["diagnostics"]
        assert (row["kind"], row["name"], row["target"]) == ("callback", "adjust", None)
        assert report["references"] == 11

    # A directive cannot expose a local helper, including a later file's
    # copy of a name already seen. Check the lock before the directive.
    make(p, files)
    right = p / "right.oil"
    right.write_text("use left;\r\n// ovis export adjust\r\n" + files["right.oil"])
    check(p, 2, ["lock_mismatch"], direct=True)
    lock(p)
    compiled(p, separate=True)
    err, = check(p, 2, ["private_export"], direct=True)["diagnostics"]
    assert (err["file"], err["line"], err["column"]) == ("right.oil", 2, 16)
    make(p, {**files, "main.oil": "// ovis export adjust\n" + files["main.oil"]})
    check(p, 2, ["unknown_export"])

    # A shared wrapper stays unexported until listed. Its private callee
    # never enters the surface, even when the wrapper is exported.
    lib = ("private fn log()->unit needs{stdout}{print(42)}"
           "fn show()->unit needs{stdout}{log()}")
    app = "use lib; fn main()->unit needs{stdout}{show()}"
    make(p, {"app.oil": app, "lib.oil": lib})
    compiled(p, separate=True)
    row, = check(p, 1, ["private_reference"], direct=True, public="pure")["diagnostics"]
    assert row["name"] == "show"
    make(p, {"app.oil": app, "lib.oil": "// ovis export show\n" + lib})
    assert check(p, direct=True, public="stdout")["modules"][0]["exports"] == ["show"]
    row, = check(p, 1, ["disallowed_capability"], public="pure")["diagnostics"]
    assert row["caller"] == "show"

    # A unique inaccessible declaration provides diagnostic context only.
    # Keep the direct-import and package policies independent of privacy.
    helper = "private // local\nfn hidden()->u64{42}"
    caller = "fn main()->unit{let n=hidden();}"
    manifest = ("root a\npackage a\ndep b\nsource app.oil\npackage b\ndep c\nsource mid.oil\n"
                "package c\nsource lib.oil\n")
    for header in ("", "use lib;"):
        make(p, {"app.oil": header + caller, "lib.oil": helper, "mid.oil": ""}, manifest)
        compiled(p, separate=True, valid=False)
        codes = ["private_reference", "undeclared_dependency"] + ([] if header else ["missing_import"])
        report = check(p, 1, codes, direct=True)
        assert report["references"] == 0
        assert all(r["target"]["file"] == "lib.oil" for r in report["diagnostics"])
    make(p, {"lib.oil": "private fn cb(n:u64,s:bool)->result{ok(n)}",
             "app.oil": "use lib;fn f()->result{run(recover(and_then(defer(cb,3),cb),cb),true)}"
                        "model Demo{step cb;}"})
    rows = check(p, 1, ["private_reference"] * 4, direct=True)["diagnostics"]
    assert [r["kind"] for r in rows] == ["defer", "and_then", "recover", "model"]

    make(p, {"a.oil": "private fn hidden()->u64{hidden()}", "b.oil": helper})
    row, = check(p, 1, ["reference_cycle"], direct=True)["diagnostics"]
    assert row["file"] == row["target"]["file"] == "a.oil"
    for prefix in ("", "export "):
        shared = prefix + "fn hidden()->u64{0}"
        for a, b in ((helper, shared), (shared, helper)):
            make(p, {"a.oil": a, "b.oil": b})
            check(p, 2, ["duplicate_declaration"])
    make(p, {"a.oil": helper, "b.oil": "model hidden{initial 0;}"})
    check(p, 2, ["duplicate_declaration"])
    for source, code in [
        (helper + helper, "duplicate_declaration"),
        ("private fn main()->unit{}", "private_main"),
        ("export " + helper, "expected_declaration"),
        ("private export fn f()->unit{}", "expected_declaration"),
    ]:
        make(p, {"a.oil": source})
        check(p, 2, [code])
    make(p, {"a.oil": "private fn f()->unit{", "b.oil": "}"})
    check(p, 2, ["unclosed_body"])


def models(p):
    # The revision and counts are data. Only the four hook values
    # contribute references, including both uses of the private action.
    move = "private fn move(s:u64,a:u64,i:u64,t:u64)->u64{s}\n"
    hooks = "private fn view(s:u64)->u64{s}\nprivate fn valid(s:u64)->bool{true}\n"
    model = ("model Demo{revision 0002; initial 0; actions 1; actors 1;\n"
             "step move; reference move; observe view; invariant valid;}")
    lib = {"lib.oil": move.replace("{s}", " needs{native}{cell(s)}")}
    entry = "use lib;\n" + move + hooks + model
    make(p, {**lib, "model.oil": entry})
    compiled(p, separate=True)
    assert check(p, direct=True, public="pure")["references"] == 4

    make(p, {**lib, "model.oil": entry.replace("0002", "move")})
    compiled(p, separate=True, valid=False)
    row, = check(p, 2, ["expected_model_integer"])["diagnostics"]
    assert (row["file"], row["byte"]) == ("model.oil", entry.index("0002"))

    make(p, {**lib, "model.oil": entry.replace(move, "")})
    compiled(p, separate=True, valid=False)
    bad = check(p, 1, ["private_reference"] * 2, direct=True)
    assert bad["references"] == 2
    for row in bad["diagnostics"]:
        assert (row["kind"], row["caller"], row["name"]) == ("model", "Demo", "move")
        assert (row["file"], row["target"]["file"]) == ("model.oil", "lib.oil")

    # Builtins can be pure model hooks. An impure hook is invalid even
    # when its declaration is private to the model's own file.
    impure = entry.replace("view(s:u64)->u64{s}", "view(s:u64)->u64 needs{native}{cell(s)}")
    for name in ("count_ones", "cell", "view"):
        src = impure.replace("observe view", "observe " + name)
        make(p, {**lib, "model.oil": src})
        compiled(p, separate=True, valid=name == "count_ones")
        if name == "count_ones":
            assert check(p)["references"] == 3
        else:
            row, = check(p, 1, ["invalid_callback"])["diagnostics"]
            assert (row["kind"], row["caller"], row["name"]) == ("model", "Demo", name)
            assert (row["target"] and row["target"]["file"]) == (None if name == "cell" else "model.oil")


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


def public_needs(p):
    example = Path("tools/ovis/example").resolve()
    ordinary = check(example)
    allowed = check(example, public="stdout", here=True)
    assert allowed.pop("publicNeeds") == "stdout" and allowed == ordinary
    row, = check(example, 1, ["disallowed_capability"], public="pure")["diagnostics"]
    assert (row["kind"], row["caller"], row["name"], row["target"]) == ("capability", "receipt", "stdout", None)
    # A new effect in a public helper is a regression even if the code
    # still compiles, the lock was updated and the helper is never called.
    original = """// ovis export count
fn count()->u64{42}
fn private_log()->unit needs{stdout}{print(0)}
fn main()->unit needs{native}{let v=cell(0);}
"""
    make(p, {"lib.oil": original})
    compiled(p)
    check(p, public="pure")
    changed = original.replace("u64{42}", "u64 needs{native,stdout,fs}{private_log();cell(0)}")
    (p / "lib.oil").write_text(changed)
    check(p, 2, ["lock_mismatch"], public="pure")
    lock(p)
    compiled(p)
    check(p)
    check(p, public="stdout,fs,native")
    rows = check(p, 1, ["disallowed_capability"] * 2, public="stdout")["diagnostics"]
    assert [(r["caller"], r["name"]) for r in rows] == [("count", "native"), ("count", "fs")]
    # Include every known effect, also those that are unused today.
    caps = "clock,env,stdout,local,network,native,args,stderr,fs,stdin"
    make(p, {"app.oil": f"// ovis export f\nfn f()->unit needs{{{caps}}}{{}}fn main()->unit{{}}"})
    compiled(p)
    check(p, public=caps)
    assert [r["name"] for r in check(p, 1, ["disallowed_capability"] * 10,
                                     public="pure")["diagnostics"]] == caps.split(",")
    for item in ["", "native,", "native,stdout,native", "pure,fs", "local, clock", 'bad"', "x" * 257]:
        check(p, 2, ["invalid_public_needs"], public=item)
    # A second gate cannot conceal a privacy violation or an unknown
    # effect. This structural input deliberately fails compiler checking.
    make(p, {"app.oil": "// ovis export f\nrecord Hidden(n:u64);fn f(x:Hidden)->u64 needs{future}{x.n}"})
    check(p, 1, ["private_signature", "disallowed_capability"], public=caps)


def modern_surfaces(p):
    # The two occurrences of Limit must link exactly once each. Linking
    # either bound twice used to leave the incoming reference walk stuck.
    declarations = """// ovis export Box
const Limit:u64=2*4;
record Box<T>(value:T,count:u8[0..=Limit]);
"""
    consumer = """use lib;
// ovis export keep
fn keep<T>(box:Box<T>, n:u16[0..=Limit])->Box<T>{Box(value:box.value,..box)}
fn main()->unit{let box:Box<u64>=Box(3,1);let kept=keep(box,Limit);}
"""
    make(p, {"app.oil": consumer, "lib.oil": declarations})
    compiled(p)
    rows = check(p, 1, ["private_signature", "private_signature", "private_reference"])["diagnostics"]
    assert [(r["caller"], r["name"], r["kind"]) for r in rows] == [
        ("Box", "Limit", "const"), ("keep", "Limit", "const"), ("main", "Limit", "const")]
    make(p, {"app.oil": consumer, "lib.oil": "// ovis export Limit\n" + declarations})
    compiled(p)
    clean = check(p, public="pure")
    assert [m["exports"] for m in clean["modules"]] == [["Limit", "Box"], ["keep"]]
    # Generic record instances in a public signature require the owner
    # type's export even when the function body only forwards the value.
    make(p, {"lib.oil": "record Item<T>(value:T);",
             "app.oil": "use lib;\n// ovis export echo\nfn echo(v:Item<bool>)->Item<bool>{v}fn main()->unit{}"})
    compiled(p)
    rows = check(p, 1, ["private_signature"] * 2)["diagnostics"]
    assert [r["name"] for r in rows] == ["Item", "Item"]
    # Even unsupported instantiations keep structurally identifiable
    # private references. The compiler separately rejects these payloads.
    make(p, {"lib.oil": "// ovis export expose\n// ovis export Box\nrecord Box<T>(v:T);record Key(v:u64);"
                         "fn expose(a:Box<Key>)->option<Key>{none}"})
    assert [r["name"] for r in check(p, 1, ["private_signature"] * 2)["diagnostics"]] == ["Key", "Key"]

    hidden = "fn secret(n:u64)->u64{n}"
    app = """use lib;
// ovis export apply
fn apply(secret:fn(u64)->u64, n:u64)->u64{secret(n)}
fn relay(f:fn(u64)->u64)->u64{apply(f,1)}
fn main()->unit{let result=relay(secret);}
"""
    make(p, {"app.oil": app, "lib.oil": hidden})
    compiled(p)
    row, = check(p, 1, ["private_reference"], public="pure")["diagnostics"]
    assert (row["name"], row["kind"], row["caller"]) == ("secret", "callback", "main")
    make(p, {"app.oil": app, "lib.oil": "// ovis export secret\n" + hidden})
    compiled(p)
    check(p, public="pure")
    # An invalid pure callback is still a named reference. Check the
    # declared effect and visibility independently of the compiler.
    make(p, {"app.oil": app, "lib.oil": "fn secret(n:u64)->u64 needs{native}{cell(n)}"})
    check(p, 1, ["invalid_callback", "private_reference"])
    make(p, {"app.oil": app.replace("relay(secret)", "relay(leading_zeros)"), "lib.oil": ""})
    check(p, 1, ["invalid_callback"])
    make(p, {"app.oil": app, "lib.oil": ""})
    check(p, 1, ["unresolved_reference"])

    # Callback values and constants need direct package dependencies
    # even if all declarations are public and the import is explicit.
    manifest = ("root app\npackage app\ndep middle\nsource app.oil\n"
                "package middle\ndep library\nsource middle.oil\npackage library\nsource lib.oil\n")
    api = "// ovis export Limit\n// ovis export secret\nconst Limit:u64=2;" + hidden
    make(p, {"app.oil": app.replace("relay(secret)", "apply(secret,Limit)"),
             "middle.oil": "", "lib.oil": api}, manifest)
    compiled(p)
    rows = check(p, 1, ["undeclared_dependency"] * 2, public="pure")["diagnostics"]
    assert [r["kind"] for r in rows] == ["callback", "const"]
    make(p, {}, manifest.replace("dep middle", "dep middle\ndep library"))
    check(p, public="pure")

    # Nested option arms cannot steal a guard's block or keep its
    # payload alive after the guarded arm ends.
    guarded = """use lib;
enum Flag{Item(u64),Empty(bool)}
fn read(a:Flag,b:option<u64>)->u64{
    match a{
        Flag.Item(n) if match b{none{valid(n)}some(m){valid(m)}}{n}
        Flag.Empty(bv){0}
        Flag.Item(other){other}
    }
}
fn main()->unit{}
"""
    predicate = "fn valid(x:u64)->bool{x>0}"
    make(p, {"api.oil": guarded, "lib.oil": predicate})
    compiled(p)
    rows = check(p, 1, ["private_reference"] * 2)["diagnostics"]
    assert [r["name"] for r in rows] == ["valid", "valid"]
    make(p, {"api.oil": guarded.replace("Item(other){other}", "Item(other){n}"), "lib.oil": predicate})
    check(p, 2, ["unresolved_binding"])
    make(p, {"main.oil": Path("tests/native-iteration/visits.oil").read_bytes()})
    compiled(p)
    check(p)
    for group in ("callbacks", "generic-records/pass", "match-guards/pass", "option/pass"):
        for fixture in sorted((Path("tests") / group).glob("*.oil")):
            make(p, {"main.oil": fixture.read_bytes()})
            compiled(p)
            check(p, public="pure")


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
        ("fn f(i:u64)->unit{for j,i in [1,2]{}}", "shadowed_binding"),
        ('fn f()->unit{for j,v in bytes("ok"){};print(v)}', "unresolved_binding"),
        ('fn f()->unit{for v in range{}}', "unresolved_binding"),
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

    # Change the manifest IDs while preserving the same import graph.
    # Every module calls all earlier functions but imports only a subset.
    edges = {(m, k) for m in modules for k in range(m) if rng.randrange(3) == 0}
    missing = {(f"f{m}", f"f{k}") for m in modules for k in range(m) if (m, k) not in edges}
    for m in modules:
        imports = "".join(f"use m{k};" for k in range(m) if (m, k) in edges)
        calls = "".join(f"f{k}();" for k in range(m))
        files[f"m{m}.oil"] = imports + f"// ovis export f{m}\nfn f{m}()->unit{{{calls}}}"
    files["m11.oil"] += "fn main()->unit{f11()}"
    for _ in range(3):
        rng.shuffle(modules)
        make(p, {f"m{m}.oil": files[f"m{m}.oil"] for m in modules})
        compiled(p)
        rows = check(p, 1, ["missing_import"] * len(missing), direct=True)["diagnostics"]
        assert {(r["caller"], r["name"]) for r in rows} == missing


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
    # Token storage overwrites the original opack matrix during scanning.
    make(p, {"lib.oil": "// ovis export f\nfn f()->unit{}",
             "dense.oil": b"use lib;fn g()->unit{" + b"f();" * 131060 + b"}"})
    assert check(p, direct=True)["references"] == 131060
    make(p, {"dense.oil": b"!" * 524289})
    check(p, 2, ["token_limit"])
    make(p, {"oil.oil": Path("oil.oil").read_bytes()})
    assert check(p)["references"] > 2000
    # The last two entries use the last pair in the saved import table.
    files = {f"empty{i}.oil": "" for i in range(1022)}
    files.update({"lib.oil": "export fn answer()->u64{42}", "last.oil": "fn main()->unit{let x=answer();}"})
    make(p, files)
    assert len(check(p)["modules"]) == 1024
    check(p, 1, ["missing_import"], direct=True)
    files["last.oil"] = "use lib;" + files["last.oil"]
    make(p, files)
    assert len(check(p, direct=True)["modules"]) == 1024


for cmd in commands:
    assert run(cmd + ["--help"]).startswith(b"usage: ovis check")
    for args in [[], ["--unlocked"], ["check", ".", "."], ["check", "--public-needs"],
                 ["check", "--direct-imports", "--direct-imports"],
                 ["check", "--direct-imports", "--public-needs"]]:
        assert json.loads(run(cmd + args, 2)) == {
            "schema": "oil.vis.v1", "ok": False, "diagnostics": [{"code": "usage"}]}

with TemporaryDirectory() as tmp:
    root = Path(tmp)
    project = root / "project"
    stability(root)
    policies(project)
    direct_imports(project)
    private_functions(project)
    models(project)
    scopes(project)
    public_needs(project)
    modern_surfaces(project)
    errors(project)
    cycles(project)
    generated_graph(project)
    limits(project)
print(f"ovis verified {checks} locked-project and failure cases on {len(commands)} target(s)")
