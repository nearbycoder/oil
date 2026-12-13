"""Perturb source trivia, then compare compiled images and runtime behavior."""
import json
import random
import subprocess
import sys
from pathlib import Path

from oil_tokens import code, lex, tokens

STRICT = ("--must-use", "--strict-borrows")


def perturb(source, rng):
    pieces = []
    for token in lex(source):
        qualifier = token[0] == b":" and token.start() > 0 and source[token.start() - 1] == 58
        if not qualifier and token.lastgroup not in ("literal", "field", "final"):
            pieces.append(rng.choice([b"\t", b"\r\n", b" ", b"\n\n", b" // test ) \" }\n"]))
        pieces.append(token[0])
        if token.lastgroup == "comment":
            pieces.append(b"\n")
    return b"".join(pieces)


def generated():
    # Every declaration runs. Keep a separate mathematical oracle for the
    # result so two incorrectly compiled images cannot silently agree.
    functions, calls, results = [], [], []
    for i in range(128):
        functions.append(f"""fn calc_{i}(n:u64)->u64{{
            let v=fold k in range({i}) with s=n{{wrap_add(s,k)}};
            wrap_add(0,if (v&1)==0{{v/2}}else{{wrap_mul(v,3)}})
        }}""")
        calls.append(f"print(calc_{i}({i}));")
        value = i + i * (i - 1) // 2
        results.append(str(value // 2 if value % 2 == 0 else value * 3))
    main = "fn main()->unit needs{stdout}{" + "".join(calls) + "}"
    return ("\n".join(functions) + main).encode(), ("\n".join(results) + "\n").encode()


def siblings():
    main = b"""use math;
    fn receipt(enabled:bool)->result{
        let subtotal:u64[0..=127]=half(80);
        let plan=defer(add_tax,subtotal);
        let value=try run(plan,2,enabled);
        ok(value)
    }
    fn main()->unit needs{stdout}{
        match receipt(true){ok(n){print(n)}err(e){print(e)}};
        match receipt(false){ok(n){print(n)}err(e){print(e)}}
    }"""
    math = b"""fn half(n:u64[0..=254])->u64[0..=127]{n/2}
    fn add_tax(n:u64,tax:u64,allowed:bool)->result{
        if allowed{ok((n&255)+(tax&255))}else{err(7)}
    }"""
    return main, math


def run(command, args, status):
    result = subprocess.run([*command, *args], capture_output=True, timeout=15)
    assert (result.returncode, result.stderr) == (status, b""), result
    return result.stdout


def checked_format(command, data, name):
    result = subprocess.check_output(command, input=data, timeout=15)
    assert tokens(data) == tokens(result), (name, "token drift")
    assert subprocess.check_output(command, input=result, timeout=15) == result, (name, "unstable layout")
    return result


def diagnostics(work, compiler, formatter):
    work = work / "diagnostics"
    work.mkdir(exist_ok=True)
    entry, owner = work / "main.oil", work / "owner.oil"

    def check(files, flag):
        for path, data in files.items():
            path.write_bytes(data)
        rows = json.loads(run(compiler, ["check", "--json", flag, *STRICT, entry], 2))["diagnostics"]
        if flag == "--detail":
            issue, = rows
            rows = [issue, issue["declaration"]]
        for row in rows:
            path, offset = Path(row["file"]), row["byte"]
            prefix = files[path][:offset]
            base = 0 if path == entry else len(files[entry]) + 1
            assert row["combinedByte"] == base + offset, row
            assert row["line"] == prefix.count(b"\n") + 1, row
            assert row["column"] == offset - prefix.rfind(b"\n"), row
        return rows

    def compare(source, flag):
        pretty = {p: checked_format([*formatter, "--width", "40", "--crlf"], data, p)
                  for p, data in source.items()}
        command = [*formatter, "--compact"]
        compact = {p: subprocess.check_output(command, input=data, timeout=15)
                   for p, data in source.items()}
        restored = {p: checked_format(formatter, data, p) for p, data in compact.items()}
        projected = check(compact, flag)
        original = check(source, flag)
        for files, rows in ((source, original), (pretty, check(pretty, flag)),
                            (restored, check(restored, flag))):
            maps = {}
            for path, data in files.items():
                assert subprocess.check_output(command, input=data, timeout=15) == compact[path], path
                report = subprocess.check_output([*command, "--json"], input=data, timeout=15)
                maps[path] = json.loads(report)["tokens"]
            assert len(rows) == len(projected)
            for row, small in zip(rows, projected):
                for key in ("file", "code", "message", "callee", "parameter", "argumentIndex",
                            "expectedType", "actualType"):
                    assert row.get(key) == small.get(key), (row, small)
                spans = maps[Path(row["file"])]
                starts = {start: original for _, original, _, start, _ in spans}
                assert starts[small["byte"]] == row["byte"], row
                if flag == "--detail":
                    ends = {end: original for _, _, original, _, end in spans}
                    assert ends[small["endByte"]] == row["endByte"], row
        return original

    # In one run the generic body fails and the importing file cannot see
    # private(). In the other, a local call has a multi-token bad argument.
    for flag, call, body in [("--all", b"private(1,2)", b"missing"),
                             ("--detail", b"owner()", b"first")]:
        source = {
            entry: b"use owner;// import\r\nfn main()->unit{let private=" + call + b";}",
            owner: b"fn owner()->u64{private(1,2 // \xce\xbb\r\n== 3)}private// local\r\n"
                   b"fn private < T, > (first:T,second:T)->T{" + body + b"}",
        }
        rows = compare(source, flag)
        if flag == "--all":
            assert [(row["code"], row["file"]) for row in rows] == [
                ("name", str(owner)), ("name", str(entry))], rows
        else:
            issue = rows[0]
            assert (issue["code"], issue["callee"], issue["parameter"]) == (
                "call.type", "private", "second"), issue

    # Mark the exact token the compiler should blame, on either side of
    # comments in array lengths and nested projections.
    for fragment, code, message in [
        (b'fn f()->unit needs{stdout}{print(f"{{ { // note\r\n@true} // }}")}', "check",
         "expected bytes or u64 or i64"),
        (b'fn f()->unit needs{stdout}{print(f"{{{1@/ // shifted\n0}}}")}', "range", "possible division by zero"),
        (b"enum R<T>{V(T),M}fn f()->R<u64>{R<u64>: // split\n@:M}",
         "check", "expected ::"),
        (b"fn f(x:[u64; // length\r\n@MISSING])->unit{}", "name", "unknown constant"),
        (b"fn f()->[u64;2@/ // divisor\n0]{[1]}", "range", "possible division by zero"),
        (b"fn f()->[u64;@(WIDTH+7)]{[1]}", "range", "array length must be 1..8"),
        (b"fn f(i:u64)->u64{[[1][ // index\n@i],2][0]}", "name", "unknown constant"),
        (b"fn f()->u64{[[1,2][@(WIDTH-1)+1],3][0]}", "range", "array index out of bounds"),
        (b"fn f()->u64{[1][0 // subtract\n@-1]}", "range", "possible underflow"),
        (b"fn f()->u64{[1][(18446744073709551615@+1)%2]}", "range", "possible addition overflow"),
        (b"fn f(r:result<// payload\r\n@[u64;8],u64>)->unit{}", "check", "invalid result payload type"),
        (b"fn f(a:[u64;8])->unit{let r=array_set(@a,8,1);}", "check",
         "array_set result supports at most 7 elements"),
        (b"fn f()->unit{let r:result<[u64;WIDTH],u64>=array_set([0],0,1)@;}",
         "check", "binding type mismatch"),
        (b"fn f()->unit{let r=array_set([1], // index\n@false,42);}", "check", "array index must be u64"),
        (b"fn f()->unit{let r=array_set([1],0, // value\r\n@false);}", "check", "array replacement type mismatch"),
        (b"fn f()->result<u64,bool>{let a=@try array_set([1],0,2);ok(a[0])}", "check", "try error type mismatch"),
    ]:
        prefix, suffix = (b"const WIDTH:u64=2;// \xce\xbb\r\n" + fragment).split(b"@")
        issue, = compare({entry: prefix + suffix + b"fn main()->unit{}"}, "--all")
        assert (issue["code"], issue["message"], issue["byte"]) == (code, message, len(prefix)), issue

    head = b"fn f(a:[u64;2],b:[u64;1])->unit{}fn main()->unit{f([1,2],"
    bad = b"[[2,3] // first\r\n[0],wrap_add([4][0],5),]"
    issue, decl = compare({entry: head + bad + b")}"}, "--detail")
    assert (issue["code"], issue["argumentIndex"], issue["expectedType"], issue["actualType"],
            issue["byte"], issue["endByte"]) == ("call.type", 1, "[u64;1]", "[u64;2]",
                                                 len(head), len(head + bad)), issue
    assert head[decl["byte"]:decl["endByte"]] == b"b", decl

    # The nested call follows a four-byte scalar and spans multiple lines.
    # The parameter uses the imported file's map.
    head = 'use owner;\r\nfn main()->unit{inspect("🌱",'.encode()
    bad = b"array_set([1,2,3], // index\r\n0,wrap_add([40,1][0],2),)"
    helper = (b"fn inspect(label:bytes,receipt:result<[u64;2],u64>)->unit{"
              b"match receipt{ok(a){}err(i){}}}")
    issue, decl = compare({entry: head + bad + b")}", owner: helper}, "--detail")
    assert (issue["code"], issue["callee"], issue["argumentIndex"], issue["parameter"],
            issue["expectedType"], issue["actualType"]) == (
        "call.type", "inspect", 1, "receipt", "result<[u64;2],u64>", "result<[u64;3],u64>"), issue
    assert (issue["file"], issue["byte"], issue["endByte"]) == (str(entry), len(head), len(head + bad)), issue
    start = helper.index(b"receipt")
    assert (decl["file"], decl["byte"], decl["endByte"]) == (str(owner), start, start + len(b"receipt")), decl


def verify(temp, host, other, emulator):
    work = Path(temp)
    compiler = work / f"before-{host}"
    diagnostics(work, [compiler], [work / host])
    if emulator:
        cross = [emulator, work / f"before-{other}"]
        diagnostics(work, cross, [emulator, work / other])
    print("Mapped compact private function and array diagnostics to original and formatted source spans")
    rng = random.Random(1963)
    program, expected = generated()
    cases = [(name, "build", (Path(name + ".oil").read_bytes(),), (), 0)
             for name in ("effects", "while", "divisors", "result-fold")]
    cases.append(("generated", "build", (program,), (), 0))
    unsigned = Path("tools/ofmt/tests/unsigned.oil")
    cases.append(("unsigned", "build", (unsigned.read_bytes(),), (), 0))
    examples = {"unsigned": b"127\n2\n65535\n"}
    lookups = ("lookup", "contexts", "order")
    for name in lookups:
        path = Path("tests/result-options", name + ".oil")
        examples[name] = path.with_suffix(".out").read_bytes()
        cases.append((name, "build", (path.read_bytes(),), (), 0))
    suites = ("typed", "updates", "generic-records", "match-guards", "wildcards", "option", "record-options")
    for suite in suites:
        paths = sorted(Path("tests", suite, "pass").glob("*.oil"))
        assert paths, suite
        for path in paths:
            name = f"{suite}-{path.stem}"
            examples[name] = path.with_suffix(".out").read_bytes()
            cases.append((name, "build", (path.read_bytes(),), (), 0))
    signed = Path("tests/signed-native/temperature.oil")
    cases.append(("signed", "build", (signed.read_bytes(),), (), 0))
    examples["signed"] = b"-15\n5\n20\n-500\n500\n-9223372036854775807\n9223372036854775806\n"
    samples = Path("tests/signed-narrow/samples.oil")
    cases.append(("signed-widths", "build", (samples.read_bytes(),), (), 0))
    examples["signed-widths"] = b"-32768\n32767\n-1\n-2147483647\n2147483647\n7\n"
    packet = Path("tests/portable/packet.oil")
    cases.append(("packet", "build", (packet.read_bytes(),), (), 0))
    for variant, status in [("bug", 1), ("fixed", 0)]:
        files = tuple(Path("models", name + ".oil").read_bytes() for name in (variant, "counter"))
        cases.append((variant, "model", files, ("--seed", "42"), status))
    cases.append(("imports", "build", siblings(), (), 0))
    modules = {"imports": ("main.oil", "math.oil"),
               "private": ("main.oil", "left.oil", "right.oil"),
               "constants": ("main.oil", "frame.oil", "checksum.oil", "units.oil")}
    private = Path("tests/private-functions")
    files = tuple((private / file).read_bytes() for file in modules["private"])
    cases.append(("private", "build", files, (), 0))
    examples["private"] = b"22\n42\n"
    protocol = Path("tests/const/protocol")
    files = tuple((protocol / file).read_bytes() for file in modules["constants"])
    cases.append(("constants", "build", files, (), 0))
    examples["constants"] = b"253\n0\n65527\n"
    for name, path, output in [
        ("window", "tests/native-arrays/window.oil", b"10\n20\n30\n20\n18446744073709551615\n0\n2\n0\n7\n42\n"),
        ("arrays", "tools/ofmt/tests/arrays.oil", b"42\n32\n32\n"),
        ("array-set", "tools/ofmt/tests/array-set.oil", "🌱 42\nmiss 18446744073709551615\nend 2\n20\n".encode()),
        ("update", "tests/array-set/update.oil",
         b"ABCIV! ok 10 42 30\nABCIV err 18446744073709551615\nABCIABCIV! ok 10 20 18446744073709551615\n"
         b" ok 10 20 30\n ok 10 20 30\n err 18446744073709551615\n"),
    ]:
        cases.append((name, "build", (Path(path).read_bytes(),), (), 0))
        examples[name] = output
    checked = {"native", "messages", "tickets", "lifetimes", "values", "enum-imports"}
    for name, folder in (("native", "tools/ofmt/tests"), ("messages", "tests/native-interpolation"),
                         ("tickets", "tests/native-interpolation"), ("values", "tests/native-cleanup"),
                         ("lifetimes", "tests/native-cleanup")):
        source = Path(folder, name + ".oil")
        cases.append((name, "build", (source.read_bytes(),), (), 0))
        if name not in ("native", "messages"):
            examples[name] = source.with_suffix(".out").read_bytes()
    examples["native"] = "123🧭 {yes} 2if3  // 7 \n4[4] } \ncleanup 1\n".encode()
    examples["messages"] = ('{West} yes }\n-9223372036854775808 18446744073709551615\n'
                            '\\ " \r\n\t {} é\n78order 78\n12[2]41 3 4\n0 = 41\n1 = 42\nf"{plain}"\n').encode()
    enums = Path("tests/native-enums/pass/imports")
    modules["enum-imports"] = ("main.oil", "readings.oil", "types.oil")
    files = tuple((enums / file).read_bytes() for file in modules["enum-imports"])
    cases.append(("enum-imports", "build", files, (), 0))
    examples["enum-imports"] = (enums / "main.out").read_bytes()
    narrow = [work / host, "--width", "40", "--crlf"]
    for name, verb, files, args, status in cases:
        tags = ("original", "canonical", "perturbed", "formatted", "narrow-crlf", "compact")
        versions = {tag: [] for tag in tags}
        for index, source in enumerate(files):
            canonical = checked_format([work / host], source, name)
            shuffled = perturb(source, rng)
            formatted = checked_format([work / host], shuffled, name)
            windows = checked_format(narrow, shuffled, name)
            command = [work / host, "--compact"]
            compact = subprocess.check_output(command, input=shuffled, timeout=15)
            assert compact == subprocess.check_output(command, input=source, timeout=15), name
            if name in ("arrays", "array-set", "native"):
                assert checked_format([work / host], compact, name) == source
            for tag, payload in zip(versions, (source, canonical, shuffled, formatted, windows, compact)):
                if name in modules:
                    # Each main resolves its own dependencies. The protocol
                    # example reaches the constants in units via two imports.
                    directory = work / f"{name}-{tag}"
                    directory.mkdir(exist_ok=True)
                    path = directory / modules[name][index]
                else:
                    path = work / f"{name}-{index}-{tag}.oil"
                path.write_bytes(payload)
                if name not in modules or index == 0:
                    versions[tag].append(path)
        outputs = []
        flags = STRICT if name in ("array-set", "update", *lookups) else ()
        if name in checked:
            flags = ("--checked",)
            expected_count = sum(len(code(data)) for data in files)
            for paths in versions.values():
                result = json.loads(run([compiler], ["check", "--json", "--all", *flags, *paths], 0))
                assert result["tokens"] == expected_count, (name, result)
        for arch in (host, other):
            images = []
            for tag, paths in versions.items():
                exe = work / f"{name}-{tag}-{arch}"
                subprocess.run([compiler, verb, *flags, *paths, "-o", exe, "--target", f"linux-{arch}"],
                               check=True, timeout=15)
                images.append(exe.read_bytes())
                if flags and emulator:
                    second = work / f"cross-{name}-{tag}-{arch}"
                    run(cross, [verb, *flags, *paths, "-o", second, "--target", f"linux-{arch}"], 0)
                    assert second.read_bytes() == images[-1], (name, tag, arch)
            assert all(image == images[0] for image in images), (name, arch)
            if arch != host and not emulator:
                continue
            # The last image came from the compact input.
            output = run([exe] if arch == host else [emulator, exe], args, status)
            if name == "generated":
                assert output == expected
            if name in examples:
                assert output == examples[name], name
            if name == "packet":
                assert output == b"255 42\ntruncated at 1\nbad kind 42\n", output
            if name == "imports":
                assert output == b"42\n7\n", output
            if verb == "model":
                report = json.loads(output)
                assert report["ok"] == (status == 0)
                if status:
                    replay = ("--replay", report["replay"])
                    trace = run([exe] if arch == host else [emulator, exe], replay, 1)
                    assert json.loads(trace)["trace"] == report["trace"]
            outputs.append(output)
        assert outputs[0] == outputs[-1], name
    print("Verified interpolation, on_exit, generic enums, imports, private helpers, constants, native arrays, array_set, unsigned bounds, borrowed slices, "
          "typed results, optional successes, options, option fields, generic records, updates, try, effects, folds, loops, match guards, "
          "signed arithmetic, wildcards and replay after formatting and compaction")


if __name__ == "__main__":
    verify(*sys.argv[1:])
