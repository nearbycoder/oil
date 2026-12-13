"""Validate the pure Oil output. Run from bootstrap via verify.sh."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

command = sys.argv[1:]


def run(data=b"", *flags, status=0):
    r = subprocess.run([*command, *flags], input=data, capture_output=True, timeout=15)
    assert r.returncode == status and not r.stderr, (r.returncode, r.stdout[:500], r.stderr)
    return r.stdout


def docs(data=b"", *flags, status=0):
    result = json.loads(run(data, *flags, status=status))
    assert result["schema"] in ("oil.doc.v1", "oil.index.v1")
    assert result["ok"] == (status != 2)
    return result


assert docs()["functions"] == []
source = b"""fn show(x:u64)->unit needs{native, stdout}{print(x)}
export fn choose(n: u64, enabled: bool) -> u64 { if enabled { n } else { 0 } }"""
single, = docs(source)["functions"]
assert single["exported"] and single["name"] == "choose" and single["returns"] == "u64"
assert [(p["name"], p["type"]) for p in single["parameters"]] == [("n", "u64"), ("enabled", "bool")]
assert source[single["start"]:single["bodyStart"]].startswith(b"export fn choose")
assert single["end"] == len(source)
assert docs(source, "--all")["functions"][0]["effects"] == ["native", "stdout"]
assert docs(b"", "--bad", status=2)["error"]["code"] == "usage"
assert docs(b"fn wrong", status=2)["error"]["code"] == "expected_parameters"
lib = docs(b"", "lib/ascii.oil", "lib/parse.oil")
assert all(f["exported"] for f in lib["functions"])
assert [f["name"] for f in lib["functions"]][-2:] == ["parse_decimal", "parse_hex"]
assert lib["functions"][-1]["location"]["file"] == 1
assert docs(b"", "--all", "oil.oil")["matched"] > 100
comments = (' \t// A "quote" and a slash \\\r\n'
            '\t/// line two\r\n'
            '//\r\n'
            '  //! Español\t🇪🇸\r\n'
            '  export fn localized()->unit{} // trailing note\r\n'
            'export fn bare()->unit{}\n'
            '// detached\n\nexport fn empty()->bytes{"// skip"}').encode()
a, b, c = docs(comments)["functions"]
assert a["doc"] == 'A "quote" and a slash \\\nline two\n\nEspañol\t🇪🇸'
assert comments[a["docStart"]:a["docEnd"]] == comments[2:comments.index(b"\r\n  export")]
assert b["doc"] is None and c["doc"] is None
assert docs(b"//\nexport fn f()->unit{}")["functions"][0]["doc"] == ""
assert lib["functions"][0]["doc"].startswith("ASCII predicates")
with tempfile.TemporaryDirectory() as d:
    a, b = Path(d)/"a.oil", Path(d)/"b.oil"
    a.write_text("// alone")
    b.write_text("export fn no_leak()->unit{}")
    assert docs(b"", a, b)["functions"][0]["doc"] is None
for bad in [b"\xff", b"\xc0\x80", b"\xf0\x90", b"\xed\xa0\x80", b"\xf4\x90\x80\x80"]:
    mixed = b"// " + bad + "😀".encode() + b"\x07" + bad + b"\nexport fn f()->unit{}"
    text = docs(mixed)["functions"][0]["doc"]
    assert text == "�" * len(bad) + "😀\x07" + "�" * len(bad)
text = ("a" * 65534 + "🚀" + "\t" * 32768)
assert docs(("// " + text + "\nexport fn long()->unit{}").encode())["functions"][0]["doc"] == text
for flags, expected_names in [
    (("--effect", "stdout", "--all"), ["show"]),
    (("--all", "--name", "choose"), ["choose"]),
    (("--prefix", "cho"), ["choose"]),
    (("--name", "show"), []),
    (("--name", "Chosen"), [])
]:
    found = docs(source, *flags)
    assert [f["name"] for f in found["functions"]] == expected_names
    assert found["matched"] == len(expected_names)
assert docs(b"", "--prefix", "ascii_", "--", "lib/ascii.oil")["matched"] == 12
for flags, reason in [
    (("--all", "--all"), "duplicate_option"),
    (("--prefix", "n", "--name", "n"), "duplicate_selector"),
    (("--name",), "expected_identifier"),
    (("--effect", "-"), "expected_identifier")
]:
    assert docs(b"", *flags, status=2)["error"]["code"] == reason
for term, count in [("Enabled", 1), ("native", 1), ("U64", 2), ("choose", 1), ("never", 0)]:
    assert docs(source, "--all", "--search", term)["matched"] == count
assert docs(comments, "--search", "español")["matched"] == 1
assert docs(comments, "--search", "two\n\nES")["matched"] == 1
assert docs(b"", "--prefix", "ascii_", "--search", "both supported", "lib/ascii.oil")["matched"] == 1
# Signature queries match types in order without searching documentation,
# names or effects. The final ellipsis may consume zero types.
typed = (b"// u64\nexport fn a()->unit{} export fn b(x:bytes)->u64{0} "
         b"export fn c(n:u64, text:bytes)->u64{n} export fn d(n:U64)->u64{0} "
         b"fn e(n:u64,a:bytes,b:bool)->bool needs{stdout}{b}")
for pattern, expected in [
    ("->unit", ["a"]), ("bytes->u64", ["b"]), ("u64->u64", []),
    ("* -> *", ["b", "d"]), (" ... -> u64 ", ["b", "c", "d"]),
    ("u64, * ,... -> *", ["c", "e"]),
    ("u64,bytes,...->u64", ["c"]), ("U64 -> u64", ["d"]),
    ("*,bytes, * -> bool", ["e"]), ("...->*", list("abcde")),
]:
    result = docs(typed, "--all", "--signature", pattern)
    assert [f["name"] for f in result["functions"]] == expected
assert docs(typed, "--signature", "...->bool")["matched"] == 0
assert docs(typed, "--all", "--signature", "...->*", "--effect", "stdout", "--search", "bool")["matched"] == 1
assert docs(typed, "--signature", "*->u64", "--missing", "--prefix", "d", "--require-docs", status=1)["matched"] == 1
assert b"## `c`" in run(typed, "--markdown", "--signature", "u64,bytes->*")
assert docs(typed, "--signature", (" " * 249) + " ->unit")["matched"] == 1
sixteen = b"export fn all(" + b",".join(f"p{i}:u64".encode() for i in range(16)) + b")->unit{}"
assert docs(sixteen, "--signature", ",".join(["u64"] * 16) + "->*")["matched"] == 1
ranges = [f"u64[0..={i:02}]" for i in range(16)]
result = "u64[0..=18446744073709551615]"
wide = ("export fn all(" + ",".join(f"p{i}:{t}" for i, t in enumerate(ranges)) + f")->{result}{{0}}").encode()
pattern = (",".join(ranges) + "->" + result).rjust(256)
row, = docs(wide, "--contract", "--signature", pattern)["functions"]
assert row["parameterTypes"] == ranges and row["returns"] == result
assert docs(wide, "--signature", pattern.replace("=00]", "=0]"))["matched"] == 0
for pattern in ["", "u64", "u64, ...,bool->*", ",u64->*", "*,->*", "...*->*", "->...", "bool- >*", "->*x", "1->*",
                "bool[1..=2]->*", "u64[..=3]->*", "u64[0..3]->*", "u64[0..=]->*", "->u64[1..=3",
                "u9[0..=1]->*", "u8[1..2]->*", "U16[1..=2]->*", "->u32[1..=]",
                "*," * 16 + "*->bool", " " * 254 + "->*"]:
    assert docs(typed, "--signature", pattern, status=2)["error"]["code"] == "invalid_signature"
assert docs(typed, "--signature", "->*", "--signature", "->*", status=2)["error"]["code"] == "duplicate_option"
assert docs(typed, "--signature", "->*", "--diff", status=2)["error"]["code"] == "incompatible_options"
overlap = b"// " + b"a" * 100000 + b"b\nexport fn f()->unit{}"
assert docs(overlap, "--search", "A" * 255 + "b")["matched"] == 1
assert docs(overlap, "--search", "A" * 255 + "c")["matched"] == 0
assert docs(overlap, "--search", "", status=2)["error"]["code"] == "expected_search_text"
cov = docs(comments, "--missing", "--require-docs", status=1)
assert cov["coverage"] == {"total": 3, "documented": 1, "missing": 2}
assert [f["name"] for f in cov["functions"]] == ["bare", "empty"]
one = docs(comments, "--name", "localized", "--require-docs", "--missing")
assert one["functions"] == [] and one["coverage"]["documented"] == 1
blank = b"//   \t\n//\nexport fn f()->unit{}"
assert docs(blank, "--require-docs", status=1)["coverage"]["missing"] == 1
assert docs(source, "--name", "absent", "--require-docs")["coverage"]["total"] == 0
# Exact coverage arithmetic, including a non-integral ratio and a
# zero-match file. Reporting only missing functions preserves denominators.
for threshold, passed in [(0, True), (33, True), (34, False), (100, False)]:
    check = docs(comments, "--min-coverage", str(threshold), status=int(not passed))["coverage"]
    assert check == {"total": 3, "documented": 1, "missing": 2,
                     "minimumPercent": threshold, "passed": passed}
assert docs(comments, "--min-coverage", "100", "--name", "unknown")["coverage"]["passed"]
assert docs(comments, "--by-file")["coverage"]["byFile"] == [
    {"file": 0, "total": 3, "documented": 1, "missing": 2}]
with tempfile.TemporaryDirectory() as tmp:
    paths = [Path(tmp) / f"source{i}" for i in range(3)]
    paths[0].write_bytes(b"// Covered\nexport fn good()->unit{} export fn")
    paths[1].write_bytes(b"bad()->unit{}")
    paths[2].write_bytes(b"fn hidden()->unit{}")
    opts = ("--missing", "--min-coverage", "50")
    assert docs(b"", *opts, *paths)["coverage"]["passed"]
    report = docs(b"", "--by-file", *opts, *paths, status=1)
    assert [f["name"] for f in report["functions"]] == ["bad"]
    assert report["coverage"] == {
        "total": 2, "documented": 1, "missing": 1, "minimumPercent": 50, "passed": False,
        "byFile": [{"file": 0, "total": 1, "documented": 1, "missing": 0, "passed": True},
                   {"file": 1, "total": 1, "documented": 0, "missing": 1, "passed": False},
                   {"file": 2, "total": 0, "documented": 0, "missing": 0, "passed": True}]}
    md = run(b"", "--markdown", "--by-file", *opts, *paths, status=1)
    assert b"Minimum coverage 50% per source (failed)." in md
    assert b"| 2 | 0 | 1 | 1 | Fail |" in md and b"| 3 | 0 | 0 | 0 | Pass |" in md
    assert docs(b"", "--by-file", *opts, "--name", "good", *paths)["coverage"]["passed"]
for value in ("", "101", "1000", "-1", "+1", "7.5", "8%"):
    assert docs(b"", "--min-coverage", value, status=2)["error"]["code"] == "invalid_coverage"
for opt in (("--by-file", "--diff"), ("--min-coverage", "0", "--diff"),
            ("--min-coverage", "80", "--require-docs")):
    assert docs(b"", *opt, status=2)["error"]["code"] == "incompatible_options"
assert docs(b"", "--min-coverage", "0", "--min-coverage", "1", status=2)["error"]["code"] == "duplicate_option"
unsafe = b"// <a> [link](url)\n// ## title\n// ```\n" + source
md = run(unsafe, "--all", "--markdown").decode()
assert "```oil\nfn show(x: u64) -> unit needs { native, stdout }\n```" in md
assert "```oil\nexport fn choose(n: u64, enabled: bool) -> u64\n```" in md
assert r"> \<a\> \[link\]\(url\)" in md and "> \\#\\# title\n> \\`\\`\\`" in md
assert "Source 1, line 4, column 4." in md and "_No documentation._" in md
assert run(unsafe, "--markdown", "--all").decode() == md
assert b"## `bare`" in run(comments, "--markdown", "--missing", "--require-docs", status=1)
with tempfile.TemporaryDirectory() as directory:
    filename = Path(directory) / "olé\n# tricky.oil"
    filename.write_bytes(source)
    md = run(b"", "--markdown", filename).decode()
    assert "olé" in md and "\n# tricky" not in md and "\\# tricky" in md
# A contract retains the caller-visible declaration, sorting only sets.
first = (b"// before\nexport fn zz(a:bytes,b:u64)->bool needs{stdout,args}{true}\n"
         b"fn ignored()->unit{} export fn z()->unit{}")
second = b"export fn z()->unit{}\nexport fn zz(x:bytes, y:u64)->bool needs{args,stdout}{false}"
contract = run(first, "--contract")
assert contract == run(second, "--json", "--contract")
assert json.loads(contract) == {
    "schema": "oil.doc.v1", "ok": True, "scope": "exports", "mode": "contract", "matched": 2,
    "functions": [
        {"name": "z", "exported": True, "parameterTypes": [], "returns": "unit", "effects": []},
        {"name": "zz", "exported": True, "parameterTypes": ["bytes", "u64"], "returns": "bool",
         "effects": ["args", "stdout"]}]}
assert run(first, "--contract", "--all") != run(second, "--contract", "--all")
assert run(second.replace(b"x:bytes, y:u64", b"x:u64, y:bytes"), "--contract") != contract
assert run(second.replace(b"stdout", b"stdin"), "--contract") != contract
assert run(second.replace(b"bool", b"unit"), "--contract") != contract
assert docs(first, "--contract", "--all", "--name", "ignored")["functions"][0]["exported"] is False
assert docs(first, "--contract", "--effect", "args", "--signature", "*,u64->*")["matched"] == 1
assert docs(first, "--contract", "--prefix", "absent")["functions"] == []
with tempfile.TemporaryDirectory() as tmp:
    left, right = Path(tmp)/"left", Path(tmp)/"right"
    left.write_bytes(first.splitlines()[1])
    right.write_bytes(first.splitlines()[2])
    assert run(b"", "--contract", right, left) == run(b"", "--contract", left, right) == contract
for args in [("--diff",), ("--search", "zz"), ("--missing",), ("--markdown",), ("--by-file",),
             ("--require-docs",), ("--min-coverage", "80")]:
    assert docs(first, "--contract", *args, status=2)["error"]["code"] == "incompatible_options"
assert docs(b"", "--contract", "--contract", status=2)["error"]["code"] == "duplicate_option"
assert docs(b"fn bad", "--contract", status=2)["error"]["code"] == "expected_parameters"
effects = [f"cap{i}" for i in range(255, -1, -1)]
caps = f"export fn all()->unit needs{{{','.join(effects)}}}{{}}".encode()
assert docs(caps, "--contract")["functions"][0]["effects"] == sorted(effects)
names = ["z", "A", "_", "a", "a0", "aa", "ab", "aaA", "x" * 65536 + "a", "x" * 65536]
ordered = docs(b"".join(f"export fn {n}()->unit{{}}".encode() for n in names), "--contract")
assert [f["name"] for f in ordered["functions"]] == sorted(names)


def diff(old, new, *flags, status=0):
    with tempfile.TemporaryDirectory() as tmp:
        a = Path(tmp) / "old.oil"
        b = Path(tmp) / "new.oil"
        a.write_bytes(old)
        b.write_bytes(new)
        return docs(b"", "--diff", *flags, a, b, status=status)


# Public ranges pull in constants through both initializers and type
# bounds. A read confined to the implementation stays private.
constants = (b"// The word size.\nconst WORD: u64 = 4;\n"
             b"// Header size.\nconst HEADER:u64=2 * WORD;\n"
             b"const LIMIT:u64[HEADER..=64]=16;\nconst BODY:u64=4;\n"
             b"export fn cap()->u64[0..=(LIMIT+1)*2-2]{BODY}")
spaced = constants.replace(b"2 * WORD", b"2 // not docs\n * WORD").replace(
    b"[HEADER..=64]", b" [ HEADER // hidden\n ..= 64 ]")
api = docs(spaced)
word, header, limit = api["constants"]
assert [c["name"] for c in api["constants"]] == ["WORD", "HEADER", "LIMIT"]
assert api["matched"] == 4 and api["coverage"] == {"total": 4, "documented": 2, "missing": 2}
assert header["kind"] == "const" and header["doc"] == "Header size." and header["value"] == "2*WORD"
assert spaced[header["bodyStart"]] == ord("=") and spaced[header["end"] - 1] == ord(";")
assert spaced[slice(*header["spans"]["value"])] == b"2 // not docs\n * WORD"
assert spaced[slice(*limit["spans"]["type"])] == b"u64 [ HEADER // hidden\n ..= 64 ]"
assert docs(spaced, "--search", "2*word")["constants"] == [header]
assert docs(spaced, "--search", "HEADER..=")["constants"] == [limit]
assert docs(spaced, "--search", "hidden")["matched"] == 0
assert docs(spaced, "--prefix", "HEA", "--require-docs")["constants"] == [header]
assert docs(spaced, "--missing", "--require-docs", status=1)["constants"] == [limit]
assert docs(spaced, "--all", "--name", "BODY")["matched"] == 1
assert docs(spaced, "--signature", "->u64[0..=( LIMIT + 1 ) * 2 - 2]")["functions"] == api["functions"]
assert docs(spaced, "--signature", "->u64[0..=LIMIT*2]")["matched"] == 0
assert b"const HEADER: u64 = 2*WORD;" in run(spaced, "--markdown")
contract = run(spaced, "--contract")
assert contract == run(constants, "--contract")
assert json.loads(contract)["constants"] == [
    {"name": "HEADER", "type": "u64", "value": "2*WORD"},
    {"name": "LIMIT", "type": "u64[HEADER..=64]", "value": "16"},
    {"name": "WORD", "type": "u64", "value": "4"},
]
assert "constants" not in docs(spaced, "--contract", "--signature", "->*")
assert not diff(constants, spaced)["changes"]
assert not diff(constants, constants.replace(b"BODY:u64=4", b"BODY:u64=5"))["changes"]
for old, new, reason in [(b"2 * WORD", b"WORD*2", "constant_value"),
                         (b"2 * WORD", b"(2*WORD)", "constant_value"),
                         (b"2 * WORD", b"8", "constant_value"),
                         (b"HEADER..=64", b"HEADER..=65", "constant_type"),
                         (b"LIMIT+1", b"LIMIT+2", "return_type")]:
    change, = diff(constants, constants.replace(old, new), "--all", status=1)["changes"]
    assert change["reasons"] == [reason] and change["breaking"]
changes = diff(constants, constants.replace(b"2 * WORD", b"8"), status=1)["changes"]
assert [c["reasons"] for c in changes] == [["removed"], ["constant_value"]]
impact = diff(constants, constants.replace(b"u64 = 4", b"u64 = 5"), "--impact", status=1)["impact"]
assert [(c["name"], c["distance"], c["site"]["name"]) for c in impact["callers"]] == [
    ("HEADER", 1, "WORD"), ("LIMIT", 2, "HEADER"), ("cap", 3, "LIMIT")]
public = b"const N:u64=2;record R(n:u64[1..=N]);enum E{V(R)}export fn get()->E{E.V(R(1))}"
assert docs(public)["constants"][0]["name"] == "N"
assert docs(b"const N:u64=2;")["constants"] == []
change, = diff(b"const N:u64=2;", b"const M:u64=2;", "--all", "--rename", "N", "M", status=1)["changes"]
assert change["kind"] == "renamed" and change["reasons"] == ["renamed"]
change, = diff(b"", b"const N:u64=2;", "--all", "--no-doc-regressions", status=1)["changes"]
assert change["documentationIssue"] == "undocumented_addition"

# A symbolic endpoint cannot be read as a decimal digit. A long search
# pattern must survive the range scanner's use of its own scratch cells.
symbolic = b"const M:u64=29;fn f(n:u8[0..=M])->u64{n}"
change, = diff(symbolic, symbolic.replace(b"=M]", b"=29]"), "--all", status=1)["changes"]
assert change["reasons"] == ["parameter_type"]
assert docs(b"// " + b"a" * 256 + b"\n" + symbolic, "--all", "--search", "a" * 256)["matched"] == 1
for invalid in ("->u64[0..=(M+1]", "u8[0..=M+]->*", "->u64[X()..=1]", "->u64[0..=A&&B]"):
    assert docs(symbolic, "--signature", invalid, status=2)["error"]["code"] == "invalid_signature"
for invalid in [b"const N:u64=;", b"const N:u64=(1;", b'const N:u64="bad";', b"const N:u64=1"]:
    assert docs(invalid, "--markdown", status=2)["schema"] == "oil.index.v1"

# Generic declarations are private. Their type parameters have independent
# source spans, and calls infer them by position even after a rename.
generic = (b"// Return the left input.\n"
           b"fn first<Left, // another type\n U_2,>(a:Left,b:U_2)->Left{a}")
assert docs(generic)["matched"] == 0
row, = docs(generic, "--all", "--signature", "Left,U_2->Left", "--search", "u_2")["functions"]
assert row["doc"] == "Return the left input."
assert [p["name"] for p in row["typeParameters"]] == ["Left", "U_2"]
for param, (start, end) in zip(row["typeParameters"], row["spans"]["typeParameters"]):
    assert generic[start:end] == param["name"].encode()
    assert start == param["location"]["combinedByte"]
assert [generic[a:b] for a, b in row["spans"]["parameterTypes"]] == [b"Left", b"U_2"]
assert b"fn first<Left, U_2>(a: Left, b: U_2) -> Left\n" in run(generic, "--markdown", "--all")
row, = docs(generic, "--contract", "--all")["functions"]
assert row["typeParameters"] == row["parameterTypes"] == ["Left", "U_2"]
assert row["returns"] == "Left"
assert docs(b"export " + generic.split(b"\n", 1)[1], status=2)["error"]["code"] == "generic_export"
compact = b"fn first<T,U>(a:T,b:U)->T{a}"
assert not diff(compact, compact.replace(b"T,U>", b"T, U,>"), "--all")["changes"]
for new in [compact.replace(b"T", b"Value"), compact.replace(b"<T,U>", b"<U,T>")]:
    change, = diff(compact, new, "--all")["changes"]
    assert change["reasons"] == ["type_parameter_name"] and not change["breaking"]
changed = b"fn first<T>(a:T,b:T)->T{a}"
change, = diff(compact, changed, "--all", status=1)["changes"]
assert change["reasons"] == ["type_parameter_count", "parameter_type"]
caller = b"fn caller()->u64{first(1,2)}"
report = diff(compact + caller, compact.replace(b"->T{a}", b"->U{b}") + caller,
              "--all", "--impact", status=1)
assert report["changes"][0]["reasons"] == ["return_type"]
assert [c["name"] for c in report["impact"]["callers"]] == ["caller"]

# The two payloads are distinct inference sites even when they belong to
# a single argument. A consistent rename preserves the same relationship.
pair = b"fn pass<T,E>(r:result<T,E>)->result<T,E>{r}"
row, = docs(pair, "--all", "--signature", "result<T,E> -> result<T,E>")["functions"]
assert pair[slice(*row["spans"]["parameterTypes"][0])] == b"result<T,E>"
assert b"fn pass<T, E>(r: result<T,E>) -> result<T,E>\n" in run(pair, "--markdown", "--all")
renamed = pair.replace(b"T", b"Value").replace(b"E", b"Problem")
change, = diff(pair, renamed, "--all", "--impact")["changes"]
assert change["reasons"] == ["type_parameter_name"] and not change["breaking"]
swapped = b"fn pass<T,E>(r:result<T,E>)->result<E,T>{match r{ok(x){err(x)}err(e){ok(e)}}}"
change, = diff(pair, swapped, "--all", status=1)["changes"]
assert change["reasons"] == ["return_type"]
unwrap = b"fn unwrap<T,E>(r:result<T,E>,fallback:T)->T{match r{ok(x){x}err(e){fallback}}}"
row, = docs(unwrap, "--all", "--contract")["functions"]
assert row["parameterTypes"] == ["result<T,E>", "T"] and row["returns"] == "T"
change, = diff(unwrap, unwrap.replace(b"fallback:T", b"fallback:E"), "--all", status=1)["changes"]
assert change["reasons"] == ["parameter_type"]

# A generic record's declaration order controls explicit type arguments.
# Keep original spans while normalizing comments in annotation text.
entry = (b"// An entry.\nrecord Entry<Value, // key type\n Key,>(key:Key,value:Value);")
choose = (b"fn choose<A,B>(p:Entry<B, // comment\n A>,fallback:B)->Entry<B,A>{p}")
api = docs(entry + choose, "--all")
record, = api["records"]
assert record["doc"] == "An entry." and entry[record["bodyStart"]] == ord("(")
assert [p["name"] for p in record["typeParameters"]] == ["Value", "Key"]
for param, span in zip(record["typeParameters"], record["spans"]["typeParameters"], strict=True):
    assert entry[slice(*span)] == param["name"].encode()
    assert span[0] == param["location"]["combinedByte"]
assert [entry[slice(*s)] for s in record["spans"]["fieldTypes"]] == [b"Key", b"Value"]
assert docs(entry + choose)["matched"] == 0
pattern = "Entry < B, A >, B -> Entry<B,A>"
row, = docs(entry + choose, "--all", "--signature", pattern, "--search", "ENTRY<b,a>")["functions"]
assert (entry + choose)[slice(*row["spans"]["parameterTypes"][0])] == b"Entry<B, // comment\n A>"
assert row["returns"] == row["parameters"][0]["type"] == "Entry<B,A>"
assert docs(choose, "--all", "--signature", "Entry<B,A>,...->*")["matched"] == 1
for mismatch in ("Entry,...->*", "Entry<A,B>,...->*", "...->Entry<A,B>"):
    assert docs(choose, "--all", "--signature", mismatch)["matched"] == 0
for invalid in ("Entry<>->*", "->Box<T,>", "Box<Box<T>>->*", "->Row<A,B,C,D,E>",
                "->result<T,U,V>", "Box<u64[0..=1]>->*", "->Pair<*,T>"):
    assert docs(choose, "--signature", invalid, status=2)["error"]["code"] == "invalid_signature"
md = run(entry + choose, "--all", "--markdown")
assert b"record Entry<Value, Key>(key: Key, value: Value);" in md
assert b"fn choose<A, B>(p: Entry<B,A>, fallback: B) -> Entry<B,A>" in md
contract = docs(entry + choose, "--all", "--contract")
assert contract["records"] == [{"name": "Entry", "typeParameters": ["Value", "Key"],
                                "fields": [{"name": "key", "type": "Key"}, {"name": "value", "type": "Value"}]}]
assert contract["functions"][0]["parameterTypes"] == ["Entry<B,A>", "B"]
renamed = (b"// An entry.\nrecord Entry<T,K>(key:K,value:T);"
           b"fn choose<X,Y>(p:Entry<Y,X>,fallback:Y)->Entry<Y,X>{p}")
report = diff(entry + choose, renamed, "--all", "--impact")
assert [c["reasons"] for c in report["changes"]] == [["type_parameter_name"]] * 2
assert report["compatible"] and not report["impact"]["callers"]
swapped = b"// An entry.\nrecord Entry<Key,Value>(key:Key,value:Value);"
report = diff(entry + choose, swapped + choose, "--all", "--impact", status=1)
assert report["changes"][0]["reasons"] == ["type_parameter_name", "field_type"]
assert [c["name"] for c in report["impact"]["callers"]] == ["choose"]
single = b"// An entry.\nrecord Entry<T>(key:T,value:T);"
change, = diff(entry, single, "--all", status=1)["changes"]
assert change["reasons"] == ["type_parameter_count", "field_type"]
for old, new, reason in [(b"fallback:B", b"fallback:A", "parameter_type"),
                         (b"->Entry<B,A>", b"->Entry<A,B>", "return_type")]:
    change, = diff(choose, choose.replace(old, new), "--all", status=1)["changes"]
    assert change["reasons"] == [reason]

# The third and fourth record arguments must not alias a later input's
# inference slots. Query all four positions and a second single-argument type.
for pattern, second in [("Quad<u64,bool,X,bytes>", "Y"), ("Quad<u64,bool,bytes,X>", "Box<Y>")]:
    fn = f"fn select<X,Y>(p:{pattern},other:{second})->X{{p.x}}".encode()
    assert docs(fn, "--all", "--signature", f"{pattern},{second}->X")["matched"] == 1
    change, = diff(fn, fn.replace(b"->X", b"->Y"), "--all", status=1)["changes"]
    assert change["reasons"] == ["return_type"]


a = b"export fn a()->unit{}"
b = b"export fn b()->unit{}"
c = b"fn hidden()->unit{}"
assert diff(a, a)["changes"] == []
assert diff(a + b, b + a + c)["changes"] == []
assert diff(a + c, a)["changes"] == []
assert diff(a + c, a, "--all", status=1)["breakingCount"] == 1
assert diff(b"", a)["changes"][0]["kind"] == "added"
assert diff(b"", b"")["changes"] == []
changed = diff(a, b, status=1)
assert changed["beforeCount"] == changed["afterCount"] == changed["breakingCount"] == 1
gone, new = changed["changes"]
assert gone["kind"] == "removed" and gone["before"]["name"] == "a" and gone["after"] is None
assert new["kind"] == "added" and new["after"]["name"] == "b" and new["before"] is None
assert new["after"]["location"]["byte"] == 10
assert new["after"]["location"]["combinedByte"] == len(a) + 11
assert diff(a + a, a, status=2)["error"]["code"] == "duplicate_declaration"
assert diff(a, b"fn broken(", status=2)["error"]["file"].endswith("/new.oil")
assert diff(b"fn broken(", b, status=2)["error"]["file"].endswith("/old.oil")
assert docs(b"", "--diff", status=2)["error"]["code"] == "expected_two_versions"
simple = b"export fn f(a:u64,b:bool)->u64{a}"
assert diff(simple, b"export fn f(a:u64,b:bool)->u64{0}")["changes"] == []
for new, reasons, breaking in [
    (b"export fn f(a:u64)->u64{a}", ["parameter_count"], True),
    (b"export fn f(a:u64,b:bool,c:u64)->u64{a}", ["parameter_count"], True),
    (b"export fn f(a:u64,b:u64)->u64{a}", ["parameter_type"], True),
    (b"export fn f(x:u64,b:bool)->u64{x}", ["parameter_name"], False),
    (b"export fn f(a:u64,b:bool)->bool{b}", ["return_type"], True),
    (b"export fn f(b:bool,a:u64)->bool{b}", ["parameter_type", "parameter_name", "return_type"], True),
]:
    change, = diff(simple, new, status=int(breaking))["changes"]
    assert change["kind"] == "changed" and change["reasons"] == reasons
    assert change["breaking"] is breaking
def fx(*effects):
    needs = " needs {" + ",".join(effects) + "}" if effects else ""
    return ("fn show()->unit" + needs + "{}").encode()


assert diff(fx("args", "stdout"), fx("stdout", "args"), "--all")["changes"] == []
assert diff(fx(), fx("native"))["changes"] == []
for old, new, added, removed in [
    (fx(), fx("args"), ["args"], []),
    (fx("stdout"), fx(), [], ["stdout"]),
    (fx("fs", "stdin", "native"), fx("stderr", "native", "clock"), ["stderr", "clock"], ["fs", "stdin"]),
]:
    change, = diff(old, new, "--all", status=int(bool(added)))["changes"]
    assert change["breaking"] == bool(added)
    assert change["addedEffects"] == added and change["removedEffects"] == removed
    assert change["reasons"] == (["effect_added"] if added else []) + (["effect_removed"] if removed else [])
moved, = diff(a, b, "--rename", "a", "b", status=1)["changes"]
assert moved["kind"] == "renamed" and moved["breaking"]
assert moved["before"]["name"] == "a" and moved["after"]["name"] == "b"
pair = diff(a + b, b"export fn x(a:bool)->unit{} export fn y()->u64{0}",
            "--rename", "a", "y", "--rename", "b", "x", status=1)
assert [c["reasons"] for c in pair["changes"]] == [["return_type", "renamed"], ["parameter_count", "renamed"]]
assert diff(a, b, "--rename", "a", "absent", status=2)["error"]["code"] == "unknown_rename"
assert diff(a, a + b, "--rename", "a", "b", status=2)["error"]["code"] == "conflicting_rename"
assert diff(a, b, "--rename", "a", "b", "--rename", "a", "b", status=2)["error"]["code"] == "conflicting_rename"
assert docs(source, "--rename", "x", "y", status=2)["error"]["code"] == "expected_diff"
with tempfile.TemporaryDirectory() as tmp:
    paths = [Path(tmp) / f"segment-{i}" for i in range(5)]
    for path, content in zip(paths, [a, b, b, a, simple]):
        path.write_bytes(content)
    diff_args = ("--before-files", "2", "--diff")
    doc = docs(b"", *diff_args, *paths)
    assert doc["beforeFiles"] == 2 and doc["beforeCount"] == 2 and doc["afterCount"] == 3
    added, = doc["changes"]
    assert added["after"]["location"]["file"] == 4
    assert added["after"]["location"]["combinedByte"] == 2 * (len(a) + len(b)) + 4 + 10
    doc = docs(b"", *diff_args, *paths[:4])
    assert doc["changes"] == []
    assert docs(b"", *diff_args, *paths[:2], status=2)["error"]["code"] == "expected_two_versions"
for count in ("0", "-1", "16384", "a"):
    assert docs(b"", "--diff", "--before-files", count, status=2)["error"]["code"] == "invalid_file_count"
public = ["lib/ascii.oil", "lib/hex.oil", "lib/parse.oil"]
assert docs(b"", "--diff", "--before-files", "3", *public, *public)["changes"] == []
private = b"fn a()->unit{}"
assert diff(a, private, status=1)["changes"][0]["kind"] == "removed"
assert diff(private, a)["changes"][0]["kind"] == "added"
assert diff(a, private, "--all", status=1)["changes"][0]["reasons"] == ["export_removed"]
assert diff(private, a, "--all")["changes"][0]["reasons"] == ["export_added"]
local = b"private fn a()->unit{}"
for shared, scope in [(a, ()), (a, ("--all",)), (private, ("--all",))]:
    assert diff(shared, local, *scope, status=1)["changes"][0]["kind"] == "removed"
    assert diff(local, shared, *scope)["changes"][0]["kind"] == "added"
assert diff(local, b"fn b()->unit{}", "--all", "--rename", "a", "b", status=2)["error"]["code"] == "unknown_rename"
change, = diff(a, fx("stdout"), "--rename", "a", "show", "--all", status=1)["changes"]
assert change["reasons"] == ["effect_added", "renamed", "export_removed"]
assert diff(b"// alpha\n// beta\n" + a, b"  /// alpha\r\n //! beta\r\n" + a)["changes"] == []
# Analyze the previous release only. Calls through private helpers can
# affect exports. Ignore external names, unrelated cycles, prose and strings.
caller_source = b"""// old heading
export fn unrelated()->unit{print("gone()"); external()}
export fn gone()->unit{}
fn helper()->unit{gone(); gone()}
export fn top()->unit{helper()}
export fn direct()->unit{helper(); gone()}
export fn c1()->unit{c2()}
export fn c2()->unit{c1(); helper()}
export fn separate()->unit{separate()}
model m { update gone; }
"""
caller_next = caller_source.replace(b"old heading", b"updated").replace(
    b"export fn gone()->unit{}", b"export fn replacement()->unit{}").replace(
    b"gone()", b"replacement()").replace(b"update gone;", b"update replacement;")
impact_args = ("--impact", "--rename", "gone", "replacement")
impacted = diff(caller_source, caller_next, *impact_args, status=1)
plain = diff(caller_source, caller_next, "--rename", "gone", "replacement", status=1)
for key in ("beforeCount", "afterCount", "changeCount", "breakingCount", "compatible", "changes"):
    assert impacted[key] == plain[key], key
assert "impact" not in plain and impacted["impact"]["count"] == 4
callers = impacted["impact"]["callers"]
assert [(row["name"], row["site"]["name"], row["distance"]) for row in callers] == [
    ("top", "helper", 2), ("direct", "gone", 1), ("c1", "c2", 3), ("c2", "helper", 2)]
for row in callers:
    assert row["exported"] and row["changeIndex"] == 1
    assert impacted["changes"][row["changeIndex"]]["before"]["name"] == "gone"
    for obj in [row, row["site"]]:
        loc = obj["location"]
        assert caller_source[loc["byte"]:loc["endByte"]].decode() == obj["name"]
all_rows = diff(caller_source, caller_next, *impact_args, "--all", status=1)["impact"]["callers"]
helper, = [row for row in all_rows if not row["exported"]]
assert helper["name"] == "helper" and helper["site"]["location"]["byte"] == caller_source.index(b"gone();")
assert diff(caller_source, caller_source, "--impact")["impact"] == {"count": 0, "callers": []}
assert docs(b"", "--impact", status=2)["error"]["code"] == "expected_diff"
assert docs(b"", "--impact", "--impact", "--diff", status=2)["error"]["code"] == "duplicate_option"
callbacks = (b"export fn cb()->unit{} export fn later()->unit{defer(cb, 7)} "
             b"export fn on_ok()->unit{and_then(ok(0), cb)} "
             b"export fn on_err()->unit{recover(err(1), cb)}")
more_effects = callbacks.replace(b"cb()->unit", b"cb()->unit needs{stdout}")
effects_diff = diff(callbacks, more_effects, "--impact", status=1)
assert [x["name"] for x in effects_diff["impact"]["callers"]] == ["later", "on_ok", "on_err"]
assert diff(more_effects, callbacks, "--impact")["impact"]["count"] == 0
with tempfile.TemporaryDirectory() as tmp:
    paths = [Path(tmp)/str(i) for i in range(3)]
    paths[0].write_bytes(b"export fn old()->unit{}")
    paths[1].write_bytes(b"// wrapper\nexport fn wrap()->unit{old()}")
    paths[2].write_bytes(b"export fn wrap()->unit{}")
    opts = ("--before-files", "2", "--diff", "--impact", "--no-doc-regressions")
    multi = docs(b"", *opts, *paths, status=1)
    assert multi["documentationCheck"]["regressions"] == 1
    row, = multi["impact"]["callers"]
    assert row["site"]["location"]["file"] == 1
    assert row["site"]["location"]["combinedByte"] == len(paths[0].read_bytes()) + 1 + paths[1].read_bytes().index(b"old")
    md = run(b"", "--markdown", *opts, *paths, status=1)
    assert b"`wrap` via `old` at source 2, line 2" in md
    assert b"distance 1" in md and b"change 1" in md
    assert "## Change 1 · `old`".encode() in md

# Independent shortest-path oracle on a deterministic, cyclic graph.
# Use a forward relaxation from each caller, opposite the Oil traversal.
size = 89
edges = {n: [(n * 17 + 3) % size, (n * 11 + 1) % size, (n + 1) % size] for n in range(size)}
roots = [2, 14, 71]
def graph_source(excluded):
    return "".join(f"export fn f{n}()->unit{{" + "".join(f"f{i}();" for i in edges[n]) + "}\n"
                   for n in range(size) if n not in excluded).encode()


graph = diff(graph_source([]), graph_source(roots), "--impact", status=1)
assert graph["impact"]["count"] == len(graph["impact"]["callers"]) == size - len(roots)
by_name = {c["name"]: c for c in graph["impact"]["callers"]}
for row in graph["impact"]["callers"]:
    n = int(row["name"][1:])
    assert int(row["site"]["name"][1:]) in edges[n]
    layer = {n}
    for distance in range(1, size):
        layer = {child for vertex in layer for child in edges[vertex]}
        hits = layer.intersection(roots)
        if hits:
            assert row["distance"] == distance
            assert row["changeIndex"] == roots.index(min(hits))
            break
    else:
        raise AssertionError(row)
    if row["distance"] == 1:
        assert "changeSite" not in row
    else:
        # Follow the selected first hop, including ties in this cyclic graph.
        via = by_name[row["site"]["name"]]
        assert via["distance"] + 1 == row["distance"] and via["changeIndex"] == row["changeIndex"]
        assert row["changeSite"] == via.get("changeSite", via["site"])

# A long chain through internal functions should produce a single caller,
# without recursion or repeated output for each intermediate link.
chain = b"".join(f"fn step{i}()->unit{{step{i-1}()}}".encode() for i in range(1, 12000))
wrapper = b"export fn entry()->unit{step11999()}"
deep = diff(b"export fn step0()->unit{}" + chain + wrapper, wrapper, "--impact", status=1)
row, = deep["impact"]["callers"]
assert row["name"] == "entry" and row["distance"] == 12000
assert row["changeSite"]["name"] == "step0"
assert row["changeSite"]["location"]["byte"] == len(b"export fn step0()->unit{}fn step1()->unit{")

# The regression gate distinguishes compatibility, unchanged coverage debt,
# lost text, and a previously private function becoming part of the API.
gate = "--no-doc-regressions"
covered = b"// A documented API\n" + a
release = diff(covered, b"///  \t\n" + a + b, gate, status=1)
assert release["compatible"] and release["breakingCount"] == 0
assert release["documentationCheck"] == {"passed": False, "regressions": 2}
assert [(c["kind"], c["documentationIssue"]) for c in release["changes"]] == [
    ("changed", "documentation_lost"), ("added", "undocumented_addition")]
assert "documentationCheck" not in diff(covered, a + b)
assert diff(a, a, gate)["documentationCheck"] == {"passed": True, "regressions": 0}
assert diff(a, covered, gate)["documentationCheck"]["passed"]
assert diff(a, a + b"\n// Added\n" + b, gate)["documentationCheck"]["passed"]
assert diff(a, b"fn a()->unit{}", gate, status=1)["documentationCheck"]["passed"]
assert diff(a, b, gate, "--rename", "a", "b", status=1)["documentationCheck"]["passed"]
lost = diff(covered, b, gate, "--rename", "a", "b", status=1)
assert lost["changes"][0]["documentationIssue"] == "documentation_lost"
assert lost["breakingCount"] == 1 and lost["documentationCheck"]["regressions"] == 1
published = diff(private, a, gate, "--all", status=1)
assert published["changes"][0]["documentationIssue"] == "undocumented_export"
assert diff(a, a + c, gate)["documentationCheck"]["passed"]
assert docs(b"", gate, status=2)["error"]["code"] == "expected_diff"
assert docs(b"", "--diff", gate, gate, status=2)["error"]["code"] == "duplicate_option"
with tempfile.TemporaryDirectory() as tmp:
    old, new = Path(tmp)/"old", Path(tmp)/"new"
    old.write_bytes(covered)
    new.write_bytes(a)
    report = run(b"", "--diff", "--markdown", gate, old, new, status=1)
    assert b"1 documentation regression." in report and b"`documentation_lost`" in report
    assert b"0 breaking, 1 advisory." in report
for n in [0, 7, 8, 15, 16, 65536]:
    base = b"// " + b"q" * n
    changed = diff(base + b"A\n" + a, base + b"B\n" + a)
    assert changed["changeCount"] == 1 and changed["breakingCount"] == 0
    assert changed["changes"][0]["reasons"] == ["documentation"]
    assert changed["changes"][0]["after"]["doc"].endswith("B")
assert diff(a, b"//\n" + a)["changes"][0]["reasons"] == ["documentation"]
assert diff(b"// text\n" + a, b, "--rename", "a", "b", status=1)["changes"][0]["reasons"] == ["renamed", "documentation"]
with tempfile.TemporaryDirectory() as tmp:
    old, new = Path(tmp) / "v1", Path(tmp) / "v2"
    old.write_bytes(b"// <old>\n" + a)
    new.write_bytes(b"// ## recent\n" + b)
    args = ("--markdown", "--diff", "--rename", "a", "b", old, new)
    report = run(b"", *args, status=1).decode()
    assert "1 breaking, 0 advisory." in report and "## `a` → `b`" in report
    assert "`renamed`, `documentation`" in report
    assert "### Before\n\n```oil\nexport fn a()" in report
    assert "### After\n\n```oil\nexport fn b()" in report
    assert "\\<old\\>" in report and "\\#\\# recent" in report
    assert run(b"", *args, status=1).decode() == report
    assert b"No API changes detected" in run(b"", "--diff", "--markdown", old, old)
    new.write_bytes(b"")
    gone = run(b"", "--diff", "--markdown", old, new, status=1)
    assert b"### Before" in gone and b"### After" not in gone
# At high token counts, the parser writes matching opener IDs where
# odoc once kept search, rename, selection and diff data. Put a closing
# parenthesis at each affected index and check the full observable result.
def high_token(close):
    assert (close - 15) % 5 == 0
    return (b"export fn f()->unit{if true {}" + b"print(0);" * ((close - 15) // 5)
            + b"print(0)}")


for close in (340000, 360000):
    bundle = high_token(close) + b"\n// aab\nexport fn aa()->unit{}"
    queried = docs(bundle, "--search", "ab")
    assert [f["name"] for f in queried["functions"]] == ["aa"]
    assert queried["coverage"] == {"total": 1, "documented": 1, "missing": 0}
assert diff(high_token(380000), b"export fn f()->unit{}")["changes"] == []
renamed, = diff(high_token(351000), a, "--rename", "f", "a", status=1)["changes"]
assert renamed["reasons"] == ["renamed"]

# A single indentation prefix must be scanned only once even when all
# declarations share a line. Keep the output small via an exact selector.
wide = b" " * 1048576 + b"".join(f"export fn f{i}()->unit{{}}".encode() for i in range(16384))
last, = docs(wide, "--name", "f16383")["functions"]
assert last["doc"] is None and last["location"]["byte"] == wide.index(b"f16383")
largest = docs(wide, "--contract")
assert largest["matched"] == 16384
assert [f["name"] for f in largest["functions"]] == sorted(f"f{i}" for i in range(16384))
err = docs(wide + b"fn extra()->unit{}", status=2)["error"]
assert err["code"] == "declaration_limit" and err["byte"] == len(wide)
tail = b"\nexport fn full()->unit{}"
full = b"// " + b"z" * (2097152 - len(tail) - 3) + tail
assert docs(full, "--search", "no-match")["coverage"]["total"] == 0
assert docs(full + b" ", status=2)["error"]["code"] == "source_limit"
def check_spans(data, fn):
    spans = fn["spans"]
    def value(span):
        return data[span[0]:span[1]].decode()
    if fn["exported"]:
        assert value(spans["export"]) == "export"
    else:
        assert spans["export"] is None
    assert [value(p) for p in spans["parameterTypes"]] == [p["type"] for p in fn["parameters"]]
    assert value(spans["returns"]) == fn["returns"]
    assert [value(p) for p in spans["effects"]] == fn["effects"]


for fn in docs(source, "--all")["functions"]:
    check_spans(source, fn)

# Keep the symbolic length even without its defining module. Raw spans
# retain comments, and an equivalent expression has a distinct spelling.
array = b"fn copy(a:[u64;(N+01)])->[u64;N+1]{a}"
spaced = array.replace(b";(N+01)", b" ; (N // slots\n + 01) ").replace(b";N+1", b"; N + 1 ")
pattern = "[ u64 ; ( N + 01 ) ] -> [u64; N + 1]"
check_spans(array, docs(array, "--all")["functions"][0])
row, = docs(spaced, "--all", "--signature", pattern)["functions"]
assert spaced[slice(*row["spans"]["parameterTypes"][0])] == b"[u64 ; (N // slots\n + 01) ]"
assert spaced[slice(*row["spans"]["returns"])] == b"[u64; N + 1 ]"
assert docs(spaced, "--all", "--search", "[u64;(N+01)]")["functions"] == [row]
assert docs(spaced, "--all", "--signature", "[u64;(N+1)]->*")["matched"] == 0
assert run(array, "--all", "--contract") == run(spaced, "--all", "--contract", "--signature", pattern)
assert not diff(array, spaced, "--all")["changes"]
for old, new, reason in [(b"(N+01)", b"N+1", "parameter_type"), (b"N+1", b"2", "return_type"),
                         (b"[u64;N+1]", b"u64", "return_type")]:
    change, = diff(array, array.replace(old, new), "--all", status=1)["changes"]
    assert change["breaking"] and change["reasons"] == [reason]
for invalid in ("[u8;1]->*", "[u64 2]->*", "[u64;]->*", "[u64;N()]->*", "[u64;*]->*",
                "->[u64;-1]", "->[u64;(1+N]", "->[u64;N", "->[[u64;1];2]", "fn([u64;2])->u64->*"):
    assert docs(array, "--signature", invalid, status=2)["error"]["code"] == "invalid_signature"

updated = b"fn put(r:result<[u64;W],u64>,i:u64)->result<[u64;(W+0)],u64>{let a=try r;array_set(a,i,42)}"
spaced = updated.replace(b"(W+0)],u64", b"(W // slots\n + 0)] , u64 ")
pattern = "result< [u64; W] , u64 >, u64 -> result<[u64; (W + 0)], u64>"
check_spans(updated, docs(updated, "--all")["functions"][0])
row, = docs(spaced, "--all", "--signature", pattern)["functions"]
assert spaced[slice(*row["spans"]["returns"])] == b"result<[u64;(W // slots\n + 0)] , u64 >"
assert run(updated, "--all", "--contract") == run(spaced, "--all", "--contract", "--signature", pattern)
assert not diff(updated, spaced, "--all")["changes"]
assert docs(spaced, "--all", "--search", "result<[u64;(W+0)],u64>")["functions"] == [row]
for old, reason in [(b";W]", "parameter_type"), (b";(W+0)]", "return_type")]:
    change, = diff(updated, updated.replace(old, b";3]"), "--all", status=1)["changes"]
    assert change["breaking"] and change["reasons"] == [reason]
for invalid in ("result<[u8;1],u64>", "result<[u64;1],bool>", "result<u64,[u64;1]>", "option<[u64;1]>"):
    assert docs(updated, "--signature", "->" + invalid, status=2)["error"]["code"] == "invalid_signature"

# A nested option is a concrete success type, including in a selector.
for item in ("u64", "bool", "bytes"):
    ty = f"result<option<{item}>,u64>"
    relay = f"fn relay(r:{ty},i:u64)->{ty}{{let copy:{ty}=r;copy}}".encode()
    expanded = f"result < option < // item\n {item} > , u64 >".encode()
    spaced = relay.replace(ty.encode(), expanded)
    pattern = f"result < option < {item} > , u64 > , u64 -> {ty}"
    row, = docs(spaced, "--all", "--signature", pattern)["functions"]
    assert spaced[slice(*row["spans"]["parameterTypes"][0])] == expanded
    assert spaced[slice(*row["spans"]["returns"])] == expanded
    assert docs(spaced, "--all", "--search", ty.upper())["functions"] == [row]
    assert run(relay, "--all", "--contract") == run(spaced, "--all", "--contract", "--signature", pattern)
    assert not diff(relay, spaced, "--all")["changes"]
    changed = relay.replace(ty.encode(), b"result<u64,u64>", 1)
    change, = diff(relay, changed, "--all", status=1)["changes"]
    assert change["breaking"] and change["reasons"] == ["parameter_type"]
    other = "bool" if item == "bytes" else "bytes"
    changed = relay.replace(b"->" + ty.encode(), f"->result<option<{other}>,u64>".encode())
    change, = diff(relay, changed, "--all", status=1)["changes"]
    assert change["breaking"] and change["reasons"] == ["return_type"]
for invalid in ("result<option,u64>", "result<option<>,u64>", "result<option<u64>,bool>",
                "result<option<T>,u64>", "result<option<slice>,u64>", "result<option<u64>,u64",
                "result<option<option<u64>>,u64>", "result<u64,option<bool>>", "result<option<*>,u64>"):
    assert docs(b"", "--signature", "->" + invalid, status=2)["error"]["code"] == "invalid_signature"

# Both spellings of the numeric pair have the same source interface.
# Keep selectors exact and make sure no other pair loses its payloads.
bare = b"fn relay(r:result)->result{r}fn use_it()->result{relay(ok(1))}"
explicit = bare.replace(b"result", b"result< u64, // error\n u64 >", 2)
assert run(bare, "--all", "--contract") != run(explicit, "--all", "--contract")
for original, other, pattern in [(bare, explicit, "result->result"),
                                 (explicit, bare, "result<u64,u64>->result<u64,u64>")]:
    assert docs(original, "--all", "--signature", pattern)["matched"] == 1
    assert not docs(other, "--all", "--signature", pattern)["matched"]
    report = diff(original, other, "--all", "--impact")
    assert report["compatible"] and not report["changes"] and not report["impact"]["callers"]
for pair in (b"result<option<u64>,u64>", b"result<bool,u64>", b"result<u64,bool>", b"result<[u64;1],u64>"):
    changed = bare.replace(b"result", pair, 2)
    change, = diff(bare, changed, "--all", status=1)["changes"]
    assert change["reasons"] == ["parameter_type", "return_type"]

# Forward declarations override native array operations. Both direct calls
# and named callback arguments reach the changed function, but the calls
# through the same-named parameters of apply do not.
named = b"""fn direct()->u64{array_set(array_get(array_with(1)))}
fn via()->u64{apply(array_get,array_with,array_set)}
fn apply(array_get:fn(u64)->u64,array_with:fn(u64)->u64,array_set:fn(u64)->u64)->u64{
    array_set(array_with(array_get(1)))
}
fn array_get(x:u64)->u64{x}
fn array_with(x:u64)->u64{x}
fn array_set(x:u64)->u64{x}"""
for name in ("array_get", "array_with", "array_set"):
    signature = f"fn {name}(x:u64)->".encode()
    revised = named.replace(signature + b"u64{x}", signature + b"u8{x&255}")
    report = diff(named, revised, "--all", "--impact", status=1)
    change, = report["changes"]
    assert change["before"]["name"] == name and change["reasons"] == ["return_type"]
    assert [(r["name"], r["site"]["name"], r["distance"]) for r in report["impact"]["callers"]] == [
        ("direct", name, 1), ("via", name, 1)]

# An effect added to the dynamic index reaches the reader and its caller.
reader = b"""fn offset()->u64{0}
fn read()->result needs{stdout}{array_get(array_with([0],0,42,),offset(),)}
fn main()->unit needs{stdout}{match read(){ok(n){print(n)}err(i){print(i)}}}"""
traced = reader.replace(b"u64{0}", b"u64 needs{stdout}{print(0);0}")
report = diff(reader, traced, "--all", "--impact", status=1)
change, = report["changes"]
assert change["before"]["name"] == "offset" and change["addedEffects"] == ["stdout"]
assert [(r["name"], r["site"]["name"], r["distance"]) for r in report["impact"]["callers"]] == [
    ("read", "offset", 1), ("main", "read", 2)]

# Commas and arrows inside a callback must not split the receiver's
# signature. Keep original spans for the payload and the entire callback.
receiver = (b"fn select(flag:option<bool>,cb:fn(bytes,u64,slice,bool)->bytes,"
            b"n:option<u64>,done:fn()->unit)->option<bytes>{done();none}")
spaced = receiver.replace(b"option<bool>", b"option < // flag type\n bool >").replace(
    b"fn(bytes,u64,slice,bool)->bytes", b"fn ( bytes, // hidden\n u64, slice, bool ) -> bytes")
pattern = "option <bool>, fn (bytes, u64, slice, bool) -> bytes, option<u64>, fn() -> unit -> option<bytes>"
assert docs(spaced)["matched"] == 0
row, = docs(spaced, "--all", "--signature", pattern)["functions"]
assert [p["type"] for p in row["parameters"]] == [
    "option<bool>", "fn(bytes,u64,slice,bool)->bytes", "option<u64>", "fn()->unit"]
assert row["returns"] == "option<bytes>"
assert spaced[slice(*row["spans"]["parameterTypes"][0])] == b"option < // flag type\n bool >"
assert spaced[slice(*row["spans"]["parameterTypes"][1])] == b"fn ( bytes, // hidden\n u64, slice, bool ) -> bytes"
check_spans(receiver, docs(receiver, "--all")["functions"][0])
for search in ("OPTION<BYTES>", "fn(bytes,u64,slice,bool)->bytes", "FN()->UNIT"):
    assert docs(spaced, "--all", "--search", search)["matched"] == 1
assert docs(spaced, "--all", "--search", "hidden")["matched"] == 0
assert b"cb: fn(bytes,u64,slice,bool)->bytes, n: option<u64>, done: fn()->unit) -> option<bytes>" in run(
    spaced, "--all", "--markdown")
assert docs(spaced, "--all", "--signature", "*,fn(bytes,u64,slice,bool,)->bytes,...->*")["matched"] == 1
for mismatch in ("option<bytes>,...->*", "*,fn()->bytes,...->*", "...->result<bytes,u64>"):
    assert docs(spaced, "--all", "--signature", mismatch)["matched"] == 0
for invalid in ("option<>->*", "->option<bool,u64>", "->option<option<bool>>", "option<*>->*",
                "fn(,)->u64->*", "fn(unit)->unit->*", "fn(fn()->unit)->bool->*", "->fn()->u64",
                "fn(u8)->bool->*", "fn()->option<u64>->*", "fn()->unit needs{stdout}->*",
                "fn(borrow slice)->u64->*", "fn(...) -> unit -> *", "fn(bool) - >bool->*"):
    assert docs(receiver, "--all", "--signature", invalid, status=2)["error"]["code"] == "invalid_signature"
contract = run(receiver, "--all", "--contract")
assert json.loads(contract)["functions"][0]["parameterTypes"] == [p["type"] for p in row["parameters"]]
trailing = receiver.replace(b"bool)->bytes", b"bool,)->bytes")
check_spans(trailing, docs(trailing, "--all")["functions"][0])
for equivalent in (spaced, trailing):
    assert run(equivalent, "--all", "--contract", "--signature", pattern) == contract
    assert not diff(receiver, equivalent, "--all")["changes"]
renamed = receiver.replace(b"cb:", b"format:")
assert run(renamed, "--all", "--contract") == contract
change, = diff(receiver, renamed, "--all")["changes"]
assert change["reasons"] == ["parameter_name"] and not change["breaking"]
for old, new, reason in [
    (b"option<bool>", b"option<u64>", "parameter_type"),
    (b"option<bytes>", b"option<bool>", "return_type"),
    (b"bytes,u64", b"u64,bytes", "parameter_type"),
    (b"fn()->unit", b"fn(u64)->unit", "parameter_type"),
    (b"fn()->unit", b"fn()->bool", "parameter_type"),
]:
    edited = receiver.replace(old, new)
    change, = diff(receiver, edited, "--all", status=1)["changes"]
    assert change["reasons"] == [reason] and change["breaking"]
    assert run(edited, "--all", "--contract") != contract
    check_spans(receiver + b"\n" + edited, change["after"])
args16 = ",".join(["u64"] * 16)
wide_cb = f"fn use_it(f:fn({args16})->slice)->unit{{}}".encode()
assert docs(wide_cb, "--all", "--signature", f"fn({args16})->slice->unit")["matched"] == 1
assert docs(wide_cb, "--all", "--signature", f"fn({args16},bool)->slice->*", status=2)["error"]["code"] == "invalid_signature"
draft = b"record Entry(v:u64); export fn proposed()->option<Entry>{none}"
assert docs(draft, "--signature", "->option<Entry>")["matched"] == 1
assert "records" not in docs(draft, "--contract")

# A proposed public result exposes Event, its six-word Row and the
# bound after the first two-word field. An unrelated layout stays private.
optional = (b"const CAP:u64=7;record Hidden(note:option<bytes>);"
            b"record Row(note:option<bytes>,count:u8[1..=CAP],seen:option<bool>,next:u64);"
            b"enum Event{Arrival(Row)}export fn get()->result<Event,bytes>{}")
expanded = b"option < // internal comment\n bytes >"
spaced = optional.replace(b"Row(note:option<bytes>", b"Row(note : " + expanded)
api = docs(spaced)
row, = api["records"]
assert api["matched"] == 4 and row["name"] == "Row"
assert [c["name"] for c in api["constants"]] == ["CAP"]
assert [e["name"] for e in api["enums"]] == ["Event"]
assert [spaced[slice(*s)] for s in row["spans"]["fieldTypes"]] == [
    expanded, b"u8[1..=CAP]", b"option<bool>", b"u64"]
assert docs(spaced, "--search", "NoTe:OpTiOn<ByTeS>")["records"] == [row]
assert docs(spaced, "--all", "--search", "note:option<bytes>")["matched"] == 2
for query in ("note:option<bool>", "internal comment", "bytes>,count"):
    assert docs(spaced, "--search", query)["matched"] == 0
assert b"record Row(note: option<bytes>, count: u8[1..=CAP], seen: option<bool>, next: u64);" in run(
    spaced, "--markdown")
assert run(spaced, "--contract") == run(optional, "--contract")
assert not diff(optional, spaced)["changes"]
for replacement in (b"bool", b"option<u64>"):
    changed = optional.replace(b"option<bool>", replacement)
    report = diff(optional, changed, "--impact", status=1)
    change, = report["changes"]
    assert change["reasons"] == ["field_type"] and change["breaking"]
    assert [(c["name"], c["site"]["name"], c["distance"]) for c in report["impact"]["callers"]] == [
        ("Event", "Row", 1), ("get", "Event", 2)]
report = diff(optional, optional.replace(b"=7", b"=6"), "--impact", status=1)
assert [(c["name"], c["site"]["name"], c["distance"]) for c in report["impact"]["callers"]] == [
    ("Row", "CAP", 1), ("Event", "Row", 2), ("get", "Event", 3)]

# The option tag count must leave generic parameters and fields intact.
generic_field = b"record Entry<T>(note:option<bytes>,key:T);export fn key(e:Entry<u64>)->u64{}"
entry, = docs(generic_field, "--contract")["records"]
assert entry["typeParameters"] == ["T"]
assert entry["fields"] == [{"name": "note", "type": "option<bytes>"}, {"name": "key", "type": "T"}]
shared = generic_field.replace(b"option<bytes>", b"option<T>")
entry, = docs(shared, "--contract")["records"]
assert [f["type"] for f in entry["fields"]] == ["option<T>", "T"]
change, = diff(generic_field, shared, status=1)["changes"]
assert change["reasons"] == ["field_type"]
for invalid, error in [(b"option<U>", "expected_option_payload"),
                       (b"option<i64>", "unsupported_signed_payload"),
                       (b"option<bool,bytes>", "expected_option_type")]:
    broken = generic_field.replace(b"option<bytes>", invalid)
    assert docs(broken, "--markdown", status=2)["error"]["code"] == error
    assert diff(generic_field, broken, status=2)["error"]["code"] == error

# Keep the declaration generic even when every use supplies a concrete
# argument. Comments belong in spans but disappear from contract bytes.
boxes = Path("tools/oindex/examples/optional-box.oil").read_bytes()
expanded = b"option < // payload\n T >"
spaced = boxes.replace(b"option<T>", expanded)
box, = docs(spaced, "--all", "--search", "item:option<T>")["records"]
assert [spaced[slice(*s)] for s in box["spans"]["typeParameters"]] == [b"T"]
assert [spaced[slice(*s)] for s in box["spans"]["fieldTypes"]] == [expanded]
assert b"record Box<T>(item: option<T>);" in run(spaced, "--all", "--markdown")
assert run(spaced, "--all", "--contract") == run(boxes, "--all", "--contract")
assert docs(boxes, "--all", "--contract")["records"] == [
    {"name": "Box", "typeParameters": ["T"], "fields": [{"name": "item", "type": "option<T>"}]},
    {"name": "Count", "fields": [{"name": "item", "type": "option<u64>"}]}]
pattern = "Box<bool>, Box<bytes>, Box<u64> -> unit"
show, = docs(boxes, "--all", "--contract", "--signature", pattern)["functions"]
assert show["name"] == "show" and show["parameterTypes"] == ["Box<bool>", "Box<bytes>", "Box<u64>"]
change, = diff(spaced, boxes.replace(b"<T>", b"<Value>"), "--all")["changes"]
assert change["reasons"] == ["type_parameter_name"] and not change["breaking"]
report = diff(boxes, boxes.replace(b"option<T>", b"T"), "--all", "--impact", status=1)
change, = report["changes"]
assert change["reasons"] == ["field_type"] and change["breaking"]
assert [c["name"] for c in report["impact"]["callers"]] == ["enable", "show", "main"]
pair = b"record Pair<A,B>(first:A,second:B,item:option<A>);"
change, = diff(pair, pair.replace(b"option<A>", b"option<B>"), "--all", status=1)["changes"]
assert change["reasons"] == ["field_type"]

for invalid, error in [(b"option<bool,bytes>", "expected_option_type"),
                       (b"fn()->unit needs{stdout}", "expected_callback_type"),
                       (b"fn(borrow slice)->bool", "expected_callback_type")]:
    broken = b"fn use_it(f:" + invalid + b")->unit{}"
    assert docs(broken, "--contract", status=2)["error"]["code"] == error
    assert diff(receiver, broken, "--all", status=2)["error"]["code"] == error

# The route stays generic in the record table. Both result arms retain
# their own instance, including a compact local annotation in the body.
route_dir = Path("tools/oindex/examples/routes")
routes = b"\n".join((route_dir / (name + ".oil")).read_bytes() for name in ("library", "main"))
reply = "result<Route<u64>,Missing<bytes>>"
pattern = "result < Route < u64 >, Missing < bytes > > -> unit"
show, = docs(routes, "--all", "--effect", "stdout", "--signature", pattern, "--contract")["functions"]
assert show == {"name": "show", "exported": False, "parameterTypes": [reply],
                "returns": "unit", "effects": ["stdout"]}
assert docs(routes, "--all", "--signature", "u64 -> " + reply)["matched"] == 2
assert docs(routes, "--all", "--signature", pattern.replace("bytes", "bool"))["matched"] == 0
assert docs(routes, "--all", "--search", reply)["matched"] == 3
assert b"record Route<T>(id: u64, stops: [option<T>;STOPS]);" in run(routes, "--all", "--markdown")
array = b"[ option < // stop type\n T > ; STOPS ]"
result = b"result< Route < u64 >, // failure\n Missing < bytes > >"
spaced = routes.replace(b"[option<T>; STOPS]", array).replace(b"result<Route<u64>, Missing<bytes>>", result)
route, = docs(spaced, "--all", "--search", "stops:[option<T>;STOPS]")["records"]
assert spaced[slice(*route["spans"]["fieldTypes"][1])] == array
revise, = docs(spaced, "--all", "--name", "revise")["functions"]
assert spaced[slice(*revise["spans"]["returns"])] == result
assert run(spaced, "--all", "--contract") == run(routes, "--all", "--contract")
assert not diff(spaced, routes, "--all")["changes"]
for old, new, reason, callers in [
    (b"option<T>; STOPS", b"option<T>; 3", "field_type", ["lookup", "revise", "show", "main"]),
    (b"1 + 2", b"1 + 1", "constant_value", ["Route", "lookup", "revise", "show", "main"]),
    (b"show(reply: result<Route<u64>", b"show(reply: result<Route<bool>", "parameter_type", ["main"]),
    (b"-> result<Route<u64>, Missing<bytes>>", b"-> result<Route<u64>, Missing<bool>>", "return_type", ["revise", "main"]),
    (b"needs { stdout }", b"needs { stdout, args }", "effect_added", ["main"]),
]:
    changed = routes.replace(old, new, 1)
    report = diff(routes, changed, "--all", "--impact", status=1)
    change, = report["changes"]
    assert change["breaking"] and change["reasons"] == [reason]
    assert [c["name"] for c in report["impact"]["callers"]] == callers
renamed = routes.replace(b"<T>", b"<Stop>")
changes = diff(routes, renamed, "--all")["changes"]
assert len(changes) == 2 and all(c["reasons"] == ["type_parameter_name"] for c in changes)

# Public reachability follows a named width and its initializer, skipping
# unrelated constants. A contextual type spelling can also name a constant.
public_route = (b"const BASE:u64=2;const STOPS:u64=BASE+1;const T:u64=7;"
                b"record Route<T>(stops:[option<T>;STOPS]);record Missing<T>(key:T);"
                b"export fn f()->result<Route<bool>,Missing<bytes>>{}")
api = docs(public_route, "--contract")
assert [c["name"] for c in api["constants"]] == ["BASE", "STOPS"]
assert [r["name"] for r in api["records"]] == ["Missing", "Route"]
assert api["functions"][0]["returns"] == "result<Route<bool>,Missing<bytes>>"
quad = "result<Q<u64,bool,bytes,u64>,Q<bool,u64,bytes,bool>>"
relay = ("fn relay(x:" + quad + ")->" + quad + "{x}").encode()
assert docs(relay, "--all", "--signature", quad + " -> " + quad)["matched"] == 1
for bad in ("R<>", "R<T>", "R<slice>", "R<u8>", "R<bool,>", "R<*>", "r<bool>",
            "R<Other<bool>>", "R<bool,bool,bool,bool,bool>"):
    for ty in ("result<" + bad + ",u64>", "result<u64," + bad + ">"):
        assert docs(b"", "--signature", "->" + ty, status=2)["error"]["code"] == "invalid_signature"

# Type arguments and borrow markers are part of a signature, even with
# intervening comments. Plain "borrow" is still a legal parameter name.
packet = (b"fn decode(borrow data:slice,n:result<Header,bytes>,borrow:u64,borrow rest:slice)"
          b"->result<bool,Problem>{ok(true)}")
spaced = packet.replace(b"Header,bytes", b" Header, // hidden ```\n bytes ").replace(
    b"<bool,Problem>", b" < bool , Problem >")
decode, = docs(spaced, "--all")["functions"]
assert [(p["name"], p["type"], p.get("borrowed")) for p in decode["parameters"]] == [
    ("data", "slice", True), ("n", "result<Header,bytes>", None), ("borrow", "u64", None),
    ("rest", "slice", True)]
assert decode["returns"] == "result<bool,Problem>"
assert spaced[slice(*decode["spans"]["returns"])] == b"result < bool , Problem >"
assert spaced[slice(*decode["spans"]["parameterTypes"][1])] == b"result< Header, // hidden ```\n bytes >"
assert [None if span is None else spaced[slice(*span)] for span in decode["spans"]["borrows"]] == [
    b"borrow", None, None, b"borrow"]
md = run(spaced, "--all", "--markdown")
assert b"fn decode(borrow data: slice, n: result<Header,bytes>, borrow: u64, borrow rest: slice)" in md
assert b"-> result<bool,Problem>" in md and b"hidden" not in md
for text in ("result<Header,bytes>", "BOOL,PROBLEM"):
    assert docs(spaced, "--all", "--search", text)["matched"] == 1
assert docs(b"fn f(borrow v:slice)->unit{}", "--all", "--search", "BORROW")["matched"] == 1
pattern = "borrow slice, result < Header , bytes >, u64, borrow\tslice -> result<bool, Problem>"
assert docs(spaced, "--all", "--signature", pattern)["functions"] == [decode]
assert docs(spaced, "--all", "--signature", "*,result<Header,bytes>,...->*")["matched"] == 1
for mismatch in ("slice,...->*", "*,result,...->*", "...->result", "...->result<Problem,bool>"):
    assert docs(spaced, "--all", "--signature", mismatch)["matched"] == 0
for invalid in ("borrow bytes->*", "->borrow slice", "->result<,bool>", "->result<bool>",
                "result<u64,>->*", "other<a,b>->*", "->result<bool,result<u64,bytes>>"):
    assert docs(packet, "--all", "--signature", invalid, status=2)["error"]["code"] == "invalid_signature"
contract = run(spaced, "--all", "--contract", "--signature", pattern)
assert contract == run(packet, "--all", "--contract")
row, = json.loads(contract)["functions"]
assert row["parameterTypes"] == ["borrow slice", "result<Header,bytes>", "u64", "borrow slice"]
assert row["returns"] == decode["returns"]
assert diff(packet, spaced, "--all")["changes"] == []
for left, right, reason, breaking in [
    (b"borrow data", b"data", "borrow_removed", True),
    (b"Header,bytes", b"Header,bool", "parameter_type", True),
    (b"bool,Problem", b"bool,bytes", "return_type", True),
    (b"borrow data", b"borrow first", "parameter_name", False)
]:
    edited = packet.replace(left, right)
    change, = diff(packet, edited, "--all", status=int(breaking))["changes"]
    assert change["reasons"] == [reason] and change["breaking"] is breaking
    assert (contract != run(edited, "--all", "--contract")) == breaking
    check_spans(packet + b"\n" + edited, change["after"])
plain = packet.replace(b"borrow data", b"data")
change, = diff(plain, packet, "--all")["changes"]
assert not change["breaking"] and change["reasons"] == ["borrow_added"]

# Test the previous callback signature without requiring a caller in the
# supplied release. An ordinary second slice also permits strict aliasing.
for signature, losses in [
    ("(s:slice)->unit", ["callback_target_lost"]),
    ("(s:slice,n:u64[0..=18446744073709551615])->u8", ["callback_target_lost"]),
    ("(s:slice,n:u64[0..=MAX])->bytes", ["callback_target_lost"]),
    ("(s:slice,t:slice)->bool", ["callback_target_lost", "borrow_alias_restricted"]),
    ("(s:slice,t:slice)->unit needs{stdout}", ["borrow_alias_restricted"]),
    ("(s:slice,borrow t:slice)->bool", []),
    ("(s:slice,n:u8)->u64", []),
    ("(s:slice,n:u64[1..=MAX])->u64", []),
    ("(s:slice,n:u64[0..=42])->u64", []),
    ("(s:slice,f:fn()->unit)->unit", []),
    ("(s:slice)->option<u64>", []),
    ("(s:slice)->unit needs{stdout}", []),
    ("<T>(s:slice,x:T)->T", []),
]:
    old = ("fn probe" + signature + "{}").encode()
    new = old.replace(b"(s:slice", b"(borrow s:slice")
    report = diff(old, new, "--all", status=int(bool(losses)))
    change, = report["changes"]
    assert change["reasons"] == ["borrow_added", *losses]
    assert change["breaking"] == bool(losses) and report["compatible"] == (not losses)

# As with public nominal types, these synthetic exports are for checking
# a proposed interface. The native compiler restricts actual exports.
types = b"record Header(n:u64);enum Problem{Missing(u64)}record Hidden(value:u64);"
for signature in [b"(v:result<Header,Problem>)->bool", b"()->result<Problem,Header>"]:
    api = docs(types + b"export fn f" + signature + b"{}", "--contract")
    assert [t["name"] for t in api["records"]] == ["Header"]
    assert [t["name"] for t in api["enums"]] == ["Problem"]
    old = types + b"export fn f" + signature + b"{}"
    for original, replacement, name in [(b"n:u64", b"n:bool", "Header"), (b"Missing", b"Bad", "Problem")]:
        report = diff(old, old.replace(original, replacement), "--impact", status=1)
        caller, = report["impact"]["callers"]
        assert caller["name"] == "f" and caller["site"]["name"] == name
        assert caller["site"]["location"]["byte"] == old.rindex(name.encode())
# Record declarations remain separate from functions. Constructor calls and
# typed locals in an exported body do not expose the types to callers.
records = Path("tools/odoc/examples/records.oil").read_bytes()
assert "records" not in docs(source)
public = docs(records, "--require-docs")
assert public["records"] == [] and public["matched"] == 1
assert [f["name"] for f in public["functions"]] == ["advance"]
assert "records" not in docs(records, "--contract")
api = docs(records, "--all")
assert api["matched"] == 4 and api["coverage"] == {"total": 4, "documented": 3, "missing": 1}
point, lamp = api["records"]
assert point["kind"] == "record" and point["name"] == "Point" and lamp["name"] == "Lamp"
assert point["doc"] == "A position with a bounded height and a light switch." and lamp["doc"] is None
assert records[point["start"]:point["end"]] == records.splitlines()[1]
assert records[point["bodyStart"]] == ord("(")
assert records[point["docStart"]:point["docEnd"]] == records.splitlines()[0]
assert [(f["name"], f["type"]) for f in point["fields"]] == [
    ("x", "u64"), ("y", "u64[0..=10]"), ("on", "bool")]
for record in api["records"]:
    for item in [record, *record["fields"]]:
        loc = item["location"]
        assert records[loc["byte"]:loc["endByte"]].decode() == item["name"]
    assert [records[slice(*span)].decode() for span in record["spans"]["fieldTypes"]] == [
        field["type"] for field in record["fields"]]
shift, advance = api["functions"]
check_spans(records, shift)
assert shift["parameters"][0]["type"] == shift["returns"] == "Point"
assert docs(records, "--all", "--signature", "Point -> Point")["functions"] == [shift]
assert docs(records, "--all", "--signature", "point -> Point")["matched"] == 0
assert docs(records, "--all", "--signature", "...->*")["records"] == []
assert docs(records, "--all", "--effect", "stdout")["records"] == []
assert docs(records, "--all", "--missing", "--require-docs", status=1)["records"] == [lamp]
for flags in [("--name", "Point"), ("--prefix", "Po"), ("--search", "x"), ("--search", "bounded HEIGHT"),
              ("--search", "U64[0..=10]")]:
    found = docs(records, "--all", *flags)
    assert found["records"] == [point] and found["functions"] == []
md = run(records, "--all", "--markdown")
assert b"fn shift(p: Point) -> Point" in md and b"Source 1, line 2, column 8." in md
assert md.index(b"record Point(") < md.index(b"record Lamp(") < md.index(b"fn shift(")
# An exported parameter or return can expose a record even in a partial
# interface. Check this structurally, outside the reference host ABI.
for signature in (b"(p:Point)->bool{p.on}", b"()->Point{Point(0,0,true)}"):
    exposed = records + b"export fn select" + signature
    visible = docs(exposed, "--name", "Point")
    assert visible["records"] == [point] and visible["matched"] == 1
    assert docs(exposed)["records"] == [point]
    assert docs(exposed, "--contract")["records"] == [
        {"name": "Point", "fields": [{"name": f["name"], "type": f["type"]} for f in point["fields"]]}]
with tempfile.TemporaryDirectory() as tmp:
    types, client = Path(tmp) / "types.oil", Path(tmp) / "client.oil"
    types.write_bytes(b"record Size(width:u64,);")
    client.write_bytes(b"// Read the width.\nexport fn width(s:Size)->u64{s.width}")
    missing = docs(b"", "--by-file", "--min-coverage", "50", "--missing", types, client, status=1)
    assert [f["passed"] for f in missing["coverage"]["byFile"]] == [False, True]
    assert missing["matched"] == 1 and missing["records"][0]["name"] == "Size"
    assert missing["functions"] == []
    assert run(b"", "--contract", types, client) == run(b"", "--contract", client, types)
    # A type in the signature creates a dependency even without a constructor.
    revised = Path(tmp) / "revised.oil"
    revised.write_bytes(b"record Size(width:u64[1..=8]);")
    report = docs(b"", "--diff", "--impact", "--before-files", "2", types, client, revised, client, status=1)
    caller, = report["impact"]["callers"]
    assert caller["name"] == "width" and caller["site"]["name"] == "Size"
    assert caller["site"]["location"]["byte"] == client.read_bytes().index(b"Size")
    assert caller["site"]["location"]["file"] == 1 and caller["distance"] == 1
# A projection on a function result is a direct dependency. The same field
# spelling on an unrelated record should not appear in the impact report.
old = (b"record Point(on:bool);record Lamp(on:bool);fn zero()->Point{Point(false)}"
       b"fn project()->bool{zero().on}fn ignored()->bool{Lamp(false).on}")
new = old.replace(b"on:bool", b"lit:bool", 1).replace(b"zero().on", b"zero().lit")
callers = diff(old, new, "--all", "--impact", status=1)["impact"]["callers"]
assert [(c["name"], c["distance"], c["site"]["name"]) for c in callers] == [
    ("zero", 1, "Point"), ("project", 1, "on")]
annotated = records.replace(b"u64[0..=10]", b"u64 [0 // skipped\n ..= 10 ]")
span = docs(annotated, "--all")["records"][0]["spans"]["fieldTypes"][1]
assert annotated[slice(*span)] == b"u64 [0 // skipped\n ..= 10 ]"
assert run(records, "--all", "--contract") == run(annotated, "--all", "--contract")
assert diff(records, annotated, "--all")["changes"] == []
for old, new, reason in [(b"y: u64", b"height: u64", "field_name"), (b"0..=10", b"0..=9", "field_type"),
                         (b"on: bool);", b"on: bool, z: u64);", "field_count")]:
    edited = records.replace(old, new, 1)
    assert diff(records, edited)["changes"] == []
    change, = diff(records, edited, "--all", status=1)["changes"]
    assert change["breaking"] and change["reasons"] == [reason]
    assert change["before"] == point and change["after"]["location"]["file"] == 1
    assert run(records, "--all", "--contract") != run(edited, "--all", "--contract")
lost = diff(records, records.split(b"\n", 1)[1], "--all", "--no-doc-regressions", status=1)
assert lost["compatible"] and lost["changes"][0]["documentationIssue"] == "documentation_lost"
renamed = diff(records, records.replace(b"Point", b"Dot"), "--all", "--rename", "Point", "Dot", status=1)
assert [c["reasons"] for c in renamed["changes"]] == [["renamed"], ["parameter_type", "return_type"]]
mixed = diff(b"record Old(n:u64);", b"fn new()->u64{0}", "--all", "--rename", "Old", "new", status=2)
assert mixed["error"]["code"] == "conflicting_rename"
for invalid, reason in [(b"record point(x:u64);", "invalid_record_name"),
                        (b"record Point(x:u64,x:bool);", "duplicate_field")]:
    failure = docs(invalid, "--markdown", status=2)
    assert failure["schema"] == "oil.index.v1" and failure["error"]["code"] == reason
# Enum declarations share record visibility and coverage rules. Variants
# have their own coordinates but never increase the declaration count.
enums = Path("tools/odoc/examples/enums.oil").read_bytes()
assert "enums" not in docs(records, "--all")
assert docs(enums)["enums"] == [] and "enums" not in docs(enums, "--contract")
api = docs(enums, "--all", "--require-docs")
pulse, = api["enums"]
assert api["matched"] == 4 and pulse["kind"] == "enum" and "records" not in api
assert pulse["doc"] == "A pulse from a counter or a switch."
assert enums[pulse["start"]:pulse["end"]] == b"enum Pulse {\n    Count(u64),\n    Toggle(bool),\n}"
assert enums[pulse["bodyStart"]] == ord("{")
for item in [pulse, *pulse["variants"]]:
    loc = item["location"]
    assert enums[loc["byte"]:loc["endByte"]].decode() == item["name"]
assert [enums[slice(*span)] for span in pulse["spans"]["variantTypes"]] == [b"u64", b"bool"]
for flags in [("--search", "TOggLe"), ("--prefix", "Pu"), ("--name", "Pulse", "--search", "bool")]:
    hit = docs(enums, "--all", *flags)
    assert hit["enums"] == [pulse] and hit["matched"] == 1
assert docs(enums, "--all", "--effect", "stdout")["enums"] == []
hit = docs(enums, "--all", "--signature", "Pulse -> *")
assert hit["functions"] == api["functions"][:1] and hit["enums"] == []
bare = enums.split(b"\n", 1)[1]
missing = docs(bare, "--all", "--missing", "--require-docs", status=1)
assert missing["matched"] == 1 and missing["enums"][0]["name"] == "Pulse"
lost = diff(enums, bare, "--all", "--no-doc-regressions", status=1)
assert lost["compatible"] and lost["changes"][0]["documentationIssue"] == "documentation_lost"

left = b"enum Z { Out(u64), In(bool) }"
right = b"record Pair(x:u64); enum A { In(bool) } fn f(z:Z)->A{A.In(true)}"
contract = docs(left + right, "--all", "--contract")
assert [e["name"] for e in contract["enums"]] == ["A", "Z"]
assert contract["matched"] == 4 and len(contract["records"]) == len(contract["functions"]) == 1
assert contract == docs(right + left, "--all", "--contract")
assert "records" not in docs(left + right, "--all", "--contract", "--name", "Z")
assert docs(left + b"export fn f()->Z{Z.Out(0)}")["enums"][0]["name"] == "Z"
assert docs(left + b"export fn f(z:Z)->unit{}", "--contract")["enums"] == contract["enums"][1:]

# Nullable variant types and spans use the same positions as source tags.
readings = b"\n".join(Path("tools/oindex/examples/readings", f).read_bytes()
                      for f in ("library.oil", "main.oil"))
reading, = docs(readings, "--all", "--name", "Reading")["enums"]
types = [None, "Data", "Problem", None]
assert [v["type"] for v in reading["variants"]] == types
assert [readings[slice(*s)].decode() if s else None for s in reading["spans"]["variantTypes"]] == types
assert [readings[slice(*s)] for s in reading["spans"]["typeParameters"]] == [b"Data", b"Problem"]
assert docs(readings, "--all", "--contract")["enums"] == [{
    "name": "Reading", "typeParameters": ["Data", "Problem"],
    "variants": [{"name": name, "type": ty} for name, ty in zip(("Missing", "Found", "Fault", "Closed"), types)]
}]
assert b"enum Reading<Data, Problem> { Missing, Found(Data), Fault(Problem), Closed }" in run(
    readings, "--all", "--markdown")
tags = b"enum Flag{Off,On}fn next()->unit{}"
assert docs(tags, "--all", "--search", "On")["enums"][0]["name"] == "Flag"
assert docs(tags, "--all", "--search", "fn")["matched"] == 0
renamed = diff(readings, readings.replace(b"Data", b"Payload"), "--all", "--impact")
assert renamed["changes"][0]["reasons"] == ["type_parameter_name"] and not renamed["impact"]["callers"]
for before, after, reasons in [(b", Closed }", b", Closed(u64) }", ["variant_type"]),
                               (b"Data, Problem", b"Problem, Data", ["type_parameter_name", "variant_type"])]:
    report = diff(readings, readings.replace(before, after), "--all", "--impact", status=1)
    assert report["changes"][0]["reasons"] == reasons
    assert [c["name"] for c in report["impact"]["callers"]] == ["summarize", "main"]
for fn, expected in [(b"finish", ["main"]), (b"passengers", ["summarize", "main"])]:
    before = readings.replace(b"private fn", b"fn")
    after = before.replace(fn + b"(n: u64)", fn + b"(n: bytes)")
    report = diff(before, after, "--all", "--impact", status=1)
    assert [c["name"] for c in report["impact"]["callers"]] == expected
    assert report["impact"]["callers"][0]["site"]["name"] == fn.decode()

# An exported instance brings the concrete record into the surface.
instances = (b"record R(x:u64);enum E<T>{Some(T),None}"
             b"export fn load(x:E<slice>)->result<E<R>,E<slice>>{}")
surface = docs(instances, "--contract")
assert surface["records"][0]["name"] == "R" and surface["enums"][0]["name"] == "E"
selector = "E<slice> -> result<E<R>, E<slice>>"
assert docs(instances, "--signature", selector)["functions"][0]["name"] == "load"
assert docs(instances, "--signature", selector.replace("E<R>", "E<u64>"))["matched"] == 0

# A proposed export exposes the record through its enum payload, but an
# unrelated private enum must not pull in its own record.
events = (b"record Point(x:u64,y:u64);record Hidden(n:u64);enum Private{Other(Hidden)}"
          b"enum Event{Move(Point),Data(bytes),Region(slice),Count(u64),Flag(bool)}"
          b"export fn read()->result<Event,bytes>{err(\"end\")}")
api = docs(events, "--contract")
assert [r["name"] for r in api["records"]] == ["Point"]
event, = api["enums"]
assert [v["type"] for v in event["variants"]] == ["Point", "bytes", "slice", "u64", "bool"]
callers = diff(events, events.replace(b"x:u64", b"x:bool"), "--impact", status=1)["impact"]["callers"]
assert [(c["name"], c["distance"], c["site"]["name"]) for c in callers] == [
    ("Event", 1, "Point"), ("read", 2, "Event")]
trivia = b"enum Z{Out( // ignored\nu64),In(bool),}"
assert diff(left, trivia, "--all")["changes"] == []
assert run(left, "--all", "--contract") == run(trivia, "--all", "--contract")
for variants, reason in [(b"Out(u64)", "variant_count"), (b"Out(bool),In(bool)", "variant_type"),
                         (b"Off(u64),In(bool)", "variant_name"), (b"In(bool),Out(u64)", "variant_order")]:
    edited = b"enum Z{" + variants + b"}"
    breaking = reason != "variant_order"
    assert diff(left, edited)["changes"] == []
    change, = diff(left, edited, "--all", status=int(breaking))["changes"]
    assert change["reasons"] == [reason] and change["breaking"] is breaking
    assert run(left, "--all", "--contract") != run(edited, "--all", "--contract")
renamed = diff(left, left.replace(b"Z", b"Y"), "--all", "--rename", "Z", "Y", status=1)
assert renamed["changes"][0]["reasons"] == ["renamed"]
mixed = diff(left, b"record Y(n:u64);", "--all", "--rename", "Z", "Y", status=2)
assert mixed["error"]["code"] == "conflicting_rename"
# A pattern depends directly on its enum even if the subject is a call.
# The same variant name on a second enum does not introduce a dependency.
old = (b"enum E{Value(u64)}enum F{Value(bool)}fn make()->E{E.Value(0)}"
       b"fn read()->u64{match make(){E.Value(n){n}}}fn flag()->F{F.Value(true)}")
new = old.replace(b"Value(u64)", b"Data(u64)").replace(b"E.Value", b"E.Data")
callers = diff(old, new, "--all", "--impact", status=1)["impact"]["callers"]
assert [(c["name"], c["distance"], c["site"]["name"]) for c in callers] == [
    ("make", 1, "E"), ("read", 1, "E")]
assert callers[1]["site"]["location"]["byte"] == old.rindex(b"E.Value")
for invalid, reason in [(b"enum E{}", "expected_variant"), (b"enum E{A(bool),A(u64)}", "duplicate_variant"),
                        (b"enum E{A(result)}", "expected_variant_type"), (b"enum E{A(u64)", "expected_comma")]:
    # Hidden declarations still fail validation, before any Markdown or
    # contract bytes can be emitted. A failed second version identifies its file.
    failure = docs(source + invalid, "--markdown", status=2)
    assert failure["schema"] == "oil.index.v1" and failure["error"]["code"] == reason
    assert docs(invalid, "--contract", status=2)["error"]["code"] == reason
    assert diff(left, invalid, status=2)["error"]["file"].endswith("/new.oil")
# A range may contain comments, span lines and precede more parameters.
# Render normalized tokens, but preserve the original source in spans.
bounded = (b"export fn pick(n:u64[1..=6],fallback:bool,limit:u64[2..=10])"
           b"->u64[0..=255] needs{native,stdout}{n}")
annotated = bounded.replace(b"u64[1..=6]", b"u64 [1 // hidden ```\n ..= 6 ]").replace(
    b"u64[0..=255]", b"u64 [ 0 ..= 255 ]")
pick, = docs(annotated)["functions"]
assert [(p["name"], p["type"]) for p in pick["parameters"]] == [
    ("n", "u64[1..=6]"), ("fallback", "bool"), ("limit", "u64[2..=10]")]
assert pick["returns"] == "u64[0..=255]" and pick["effects"] == ["native", "stdout"]
assert annotated[slice(*pick["spans"]["parameterTypes"][0])] == b"u64 [1 // hidden ```\n ..= 6 ]"
assert annotated[slice(*pick["spans"]["returns"])] == b"u64 [ 0 ..= 255 ]"
check_spans(bounded, docs(bounded)["functions"][0])
md = run(annotated, "--markdown")
assert (b"export fn pick(n: u64[1..=6], fallback: bool, limit: u64[2..=10]) "
        b"-> u64[0..=255] needs { native, stdout }") in md and b"hidden" not in md
for needle in ("U64[1..=6]", "fallback", "2..=10]", "u64[0..=255]"):
    assert docs(annotated, "--search", needle)["matched"] == 1
assert docs(annotated, "--search", "hidden")["matched"] == 0
pattern = "u64 [ 1 ..= 6 ], bool, u64[2..=10] -> u64[0 ..= 255]"
assert docs(annotated, "--signature", pattern)["functions"] == [pick]
assert docs(annotated, "--signature", "*,bool,...->u64[0..=255]")["matched"] == 1
for mismatch in ("u64,...->*", "u64[1..=5],...->*", "...->u64", "...->u64[1..=255]"):
    assert docs(annotated, "--signature", mismatch)["matched"] == 0
contract = run(annotated, "--contract", "--signature", pattern)
assert contract == run(bounded, "--contract")
row, = json.loads(contract)["functions"]
assert row["parameterTypes"] == ["u64[1..=6]", "bool", "u64[2..=10]"] and row["returns"] == pick["returns"]
assert diff(bounded, annotated)["changes"] == []
for original, replacement, reasons in [
    (b"[1..=6]", b"", ["parameter_type"]),
    (b"[2..=10]", b"[3..=10]", ["parameter_type"]),
    (b"fallback", b"other", ["parameter_name"]),
    (b"[0..=255]", b"[0..=127]", ["return_type"]),
]:
    edited = bounded.replace(original, replacement)
    breaking = reasons != ["parameter_name"]
    change, = diff(bounded, edited, status=int(breaking))["changes"]
    assert change["reasons"] == reasons and change["breaking"] is breaking
    assert (contract != run(edited, "--contract")) == breaking
    check_spans(bounded + b"\n" + edited, change["after"])

# Preserve unsigned spellings for lookup and contracts. Compare the actual
# inclusive interval for compatibility, including the implicit upper bound.
narrow = (b"record Header(kind:u8,count:u16 [1 // field\n ..= 1000 ],size:u32);"
          b"fn choose(n:u8 [ 01 // argument\n ..= 127 ],a:u16,b:u32[2..=9])->u8[1..=127]{n}"
          b"fn caller()->u64{choose(1,2,3)}")
expanded = (b"record Header(kind:u64[0..=255],count:u32[1..=1000],size:u64[0..=4294967295]);"
            b"fn choose(n:u64[1..=127],a:u64[0..=65535],b:u8[2..=9])->u16[1..=127]{n}"
            b"fn caller()->u64{choose(1,2,3)}")
pattern = "u8 [01 ..= 127], u16, u32 [2 ..= 9] -> u8 [1..=127]"
row, = docs(narrow, "--all", "--signature", pattern)["functions"]
assert [p["type"] for p in row["parameters"]] == ["u8[01..=127]", "u16", "u32[2..=9]"]
assert row["returns"] == "u8[1..=127]"
assert narrow[slice(*row["spans"]["parameterTypes"][0])] == b"u8 [ 01 // argument\n ..= 127 ]"
header, = docs(narrow, "--all", "--search", "U16[1..=1000]")["records"]
assert narrow[slice(*header["spans"]["fieldTypes"][1])] == b"u16 [1 // field\n ..= 1000 ]"
md = run(narrow, "--all", "--markdown")
assert b"record Header(kind: u8, count: u16[1..=1000], size: u32);" in md
assert b"fn choose(n: u8[01..=127], a: u16, b: u32[2..=9]) -> u8[1..=127]" in md
for mismatch in ("u8,...->*", "u8[1..=127],...->*", "...->u64[1..=127]"):
    assert docs(narrow, "--all", "--signature", mismatch)["matched"] == 0
assert run(narrow, "--all", "--contract") != run(expanded, "--all", "--contract")
for old, new in [(narrow, expanded), (expanded, narrow)]:
    report = diff(old, new, "--all", "--impact")
    assert report["changes"] == [] and report["impact"]["callers"] == []
for original, replacement, reason in [
    (b"size:u32", b"size:u16", "field_type"),
    (b"1000", b"999", "field_type"),
    (b"a:u16", b"a:u8", "parameter_type"),
    (b"2..=9", b"3..=9", "parameter_type"),
    (b"->u8[1..=127]", b"->u8", "return_type"),
]:
    report = diff(narrow, narrow.replace(original, replacement), "--all", "--impact", status=1)
    change, = report["changes"]
    assert change["breaking"] and change["reasons"] == [reason]
    if reason != "field_type":
        caller, = report["impact"]["callers"]
        assert caller["name"] == "caller" and caller["distance"] == 1

# An unchecked draft with an overflowing bound must never wrap into an
# equivalent declaration. Check the exact unsigned maximum as well.
wide = b"fn value()->u64{0}"
assert diff(wide, b"fn value()->u64[0..=18446744073709551615]{0}", "--all")["compatible"]
for old, new in [
    (b"u8", b"u64[0..=18446744073709551871]"),
    (b"u16[0..=256]", b"u8[0..=256]"),
    (b"u8[4..=1]", b"u16[4..=1]"),
]:
    change, = diff(wide.replace(b"u64", old), wide.replace(b"u64", new), "--all", status=1)["changes"]
    assert change["reasons"] == ["return_type"]

# Signed bounds keep their decimal spelling in documentation and contracts.
# Compare valid intervals by value, including negative zero and both extrema.
signed = (b"record Sample<T>(offset:i64 [- // field\n 02..=-1],stamp:T);"
          b"fn adjust(x:i64[ - // input\n 00..=07],cb:fn()->unit,flag:option<bool>)->i64[-0..=7]{x}")
query = "i64 [ - 00 ..= 07 ], fn() -> unit, option<bool> -> i64[-0..=7]"
assert docs(signed)["matched"] == 0
row, = docs(signed, "--all", "--signature", query)["functions"]
assert row["name"] == "adjust" and row["returns"] == "i64[-0..=7]"
assert signed[slice(*row["spans"]["parameterTypes"][0])] == b"i64[ - // input\n 00..=07]"
record, = docs(signed, "--all", "--search", "I64[-02..=-1]")["records"]
assert signed[slice(*record["spans"]["fieldTypes"][0])] == b"i64 [- // field\n 02..=-1]"
md = run(signed, "--all", "--markdown")
assert b"record Sample<T>(offset: i64[-02..=-1], stamp: T);" in md
assert b"adjust(x: i64[-00..=07], cb: fn()->unit, flag: option<bool>) -> i64[-0..=7]" in md
contract = docs(signed, "--all", "--contract")
assert contract["functions"][0]["parameterTypes"] == ["i64[-00..=07]", "fn()->unit", "option<bool>"]
assert contract["records"][0]["fields"][0]["type"] == "i64[-02..=-1]"
plain = (b"record Sample<T>(offset:i64[-2..=-01],stamp:T);"
         b"fn adjust(x:i64[0..=7],cb:fn()->unit,flag:option<bool>)->i64[0..=7]{x}")
assert docs(plain, "--all", "--signature", query)["matched"] == 0
assert docs(plain, "--all", "--contract") != contract
assert diff(signed, plain, "--all")["changes"] == []
for original, replacement, reason in [
    (b"-2..=-01", b"-3..=-01", "field_type"),
    (b"x:i64[0..=7]", b"x:u64[0..=7]", "parameter_type"),
    (b"->i64[0..=7]", b"->i64[-1..=7]", "return_type"),
]:
    change, = diff(plain, plain.replace(original, replacement), "--all", status=1)["changes"]
    assert change["breaking"] and change["reasons"] == [reason]
full = b"i64[-9223372036854775808..=9223372036854775807]"
identity = b"fn identity(x:i64)->i64{x}"
for original, replacement in [(b"i64", full), (full, b"i64")]:
    assert not diff(identity.replace(b"i64", original), identity.replace(b"i64", replacement), "--all")["changes"]
for original, replacement in [
    (b"i64", b"u64"), (b"i64[0..=255]", b"u8"),
    (full, b"i64[-9223372036854775807..=9223372036854775807]"),
    (full, b"i64[-9223372036854775808..=9223372036854775806]"),
    (b"i64[-1..=1]", b"i64[18446744073709551615..=1]"),
    (b"i64[1..=2]", b"i64[-18446744073709551615..=2]"),
    (b"i64[-9223372036854775809..=0]", b"i64[-09223372036854775809..=0]"),
    (b"i64[0..=9223372036854775808]", b"i64[0..=09223372036854775808]"),
    (b"i64[-1..=-4]", b"i64[-01..=-4]"),
]:
    change, = diff(wide.replace(b"u64", original), wide.replace(b"u64", replacement), "--all", status=1)["changes"]
    assert change["reasons"] == ["return_type"]
for malformed in (b"i64[-..=0]", b"i64[+1..=2]", b"i64[0..=MAX]", b"i64[(1)..=2]", b"i64[0..=2-1]"):
    assert docs(b"fn f(x:" + malformed + b")->unit{}", "--all", status=2)["error"]["code"] == "expected_signed_range"
    assert docs(plain, "--signature", malformed.decode() + "->*", status=2)["error"]["code"] == "invalid_signature"
for blocked in ("option<i64>", "result<i64,bool>", "result<bool,i64>", "Pair<T,i64>", "fn(i64)->bool", "fn()->i64"):
    assert docs(plain, "--signature", blocked + "->*", status=2)["error"]["code"] == "invalid_signature"
    code = "expected_callback_type" if blocked.startswith("fn(") else "unsupported_signed_payload"
    assert docs(f"fn f(x:{blocked})->unit{{}}".encode(), "--contract", status=2)["error"]["code"] == code
for blocked, code in [(b"export fn f()->i64{0}", "unsupported_signed_export"),
                      (b"export fn f(x:i64[-1..=1])->u64{0}", "unsupported_signed_export"),
                      (b"enum Event{At(i64)}", "expected_variant_type"),
                      (b"const C:i64=-1;", "expected_constant_type")]:
    assert diff(plain, blocked, "--all", status=2)["error"]["code"] == code

# Narrow signed types have implicit lower and upper limits. Preserve the
# declaration in contracts, but compare valid ranges in common i64 order.
for bits in (8, 16, 32):
    ty = f"i{bits}".encode()
    limit = 1 << (bits - 1)
    interval = f"[-{limit}..={limit - 1}]".encode()
    source = (b"record Row(note:option<bytes>,delta:i64,flag:option<bool>);" + identity).replace(b"i64", ty)
    explicit = source.replace(ty, b"i64" + interval)
    bounded = source.replace(ty, ty + interval)
    pattern = (ty + interval).decode()
    row, = docs(bounded, "--all", "--signature", f"{pattern}->{pattern}")["functions"]
    assert row["returns"] == row["parameters"][0]["type"] == pattern
    assert docs(source, "--all", "--signature", f"{pattern}->{pattern}")["matched"] == 0
    assert run(source, "--all", "--contract") != run(explicit, "--all", "--contract")
    assert diff(source, explicit, "--all")["changes"] == []
    assert diff(explicit, bounded, "--all")["changes"] == []
    changes = diff(source, source.replace(ty, b"i64"), "--all", status=1)["changes"]
    assert [row["reasons"] for row in changes] == [["field_type"], ["parameter_type", "return_type"]]
    for bounds in (f"[-{limit + 1}..=0]", f"[0..={limit}]", "[-1..=-2]"):
        # The same digits under a wider type cannot legitimize an invalid draft.
        old = wide.replace(b"u64", ty + bounds.encode())
        row, = diff(old, old.replace(ty, b"i64"), "--all", status=1)["changes"]
        assert row["reasons"] == ["return_type"]
    for invalid in ("option<{}>", "result<bool,{}>", "Pair<{},T>", "{}[-1..=MAX]"):
        selector = invalid.format(ty.decode()) + "->*"
        assert docs(source, "--signature", selector, status=2)["error"]["code"] == "invalid_signature"

# A record with a signed field remains a valid enum or result payload.
wrapped = (b"record Reading(value:i64[-500..=500]);enum Event{At(Reading)}"
           b"fn read()->result<Reading,bytes>{err(\"missing\")}")
report = diff(wrapped, wrapped.replace(b"-500", b"-400"), "--all", "--impact", status=1)
assert [c["name"] for c in report["impact"]["callers"]] == ["Event", "read"]

with tempfile.TemporaryDirectory() as tmp:
    paths = [Path(tmp)/name for name in ["first", "second"]]
    paths[0].write_bytes(b"// Split\nexport fn choose(x:")
    paths[1].write_bytes(b"u64, yes: bool) -> u64 { x }")
    fn, = docs(b"", *paths)["functions"]
    check_spans(b"\n".join(p.read_bytes() for p in paths), fn)
first, second = fx("native", "stderr"), fx("native", "stdout")
change, = diff(first, second, "--all", status=1)["changes"]
for part in ["before", "after"]:
    check_spans(first + b"\n" + second, change[part])
info = docs(b"bad source ignored", "--help")
assert info["limits"]["renames"] == 64 and info["sourceErrorSchema"] == "oil.index.v1"
assert docs(b"", "--help", "--all", status=2)["error"]["code"] == "usage"
assert docs(b"", "--json", "--markdown", status=2)["error"]["code"] == "incompatible_options"
assert run(comments) == run(comments, "--json")
assert diff(a, a, "--json")["compatible"]
assert not diff(a, b, "--json", status=1)["compatible"]
print(f"Verified odoc on {command[-1]}")
