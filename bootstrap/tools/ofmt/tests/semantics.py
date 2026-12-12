"""Perturb source trivia, then compare compiled images and runtime behavior."""
import json
import random
import subprocess
import sys
from pathlib import Path

from corpus import tokens


def perturb(source, rng):
    pieces = []
    for token in tokens(source):
        pieces.append(rng.choice([b"\t", b"\r\n", b" ", b"\n\n", b" // test ) \" }\n"]))
        pieces.append(token)
        if token.startswith(b"//"):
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


def private_diagnostics(work, compiler, formatter):
    work = work / "private-diagnostics"
    work.mkdir(exist_ok=True)
    entry, owner = work / "main.oil", work / "owner.oil"

    def check(files, flag):
        for path, data in files.items():
            path.write_bytes(data)
        rows = json.loads(run(compiler, ["check", "--json", flag, entry], 2))["diagnostics"]
        if flag == "--all":
            assert [(row["code"], row["file"]) for row in rows] == [
                ("name", str(owner)), ("name", str(entry))], rows
        else:
            issue, = rows
            assert (issue["code"], issue["callee"], issue["parameter"]) == (
                "call.type", "private", "second"), issue
            rows = [issue, issue["declaration"]]
        for row in rows:
            path, offset = Path(row["file"]), row["byte"]
            prefix = files[path][:offset]
            base = 0 if path == entry else len(files[entry]) + 1
            assert row["combinedByte"] == base + offset, row
            assert row["line"] == prefix.count(b"\n") + 1, row
            assert row["column"] == offset - prefix.rfind(b"\n"), row
        return rows

    # In one run the generic body fails and the importing file cannot see
    # private(). In the other, a local call has a multi-token bad argument.
    for flag, call, body in [("--all", b"private(1,2)", b"missing"),
                             ("--detail", b"owner()", b"first")]:
        source = {
            entry: b"use owner;// import\r\nfn main()->unit{let private=" + call + b";}",
            owner: b"fn owner()->u64{private(1,2 // \xce\xbb\r\n== 3)}private// local\r\n"
                   b"fn private < T, > (first:T,second:T)->T{" + body + b"}",
        }
        pretty = {p: checked_format([*formatter, "--width", "40", "--crlf"], data, p)
                  for p, data in source.items()}
        command = [*formatter, "--compact"]
        compact = {p: subprocess.check_output(command, input=data, timeout=15)
                   for p, data in source.items()}
        restored = {p: checked_format(formatter, data, p) for p, data in compact.items()}
        projected = check(compact, flag)
        for files in (source, pretty, restored):
            maps = {}
            for path, data in files.items():
                assert subprocess.check_output(command, input=data, timeout=15) == compact[path], path
                report = subprocess.check_output([*command, "--json"], input=data, timeout=15)
                maps[path] = json.loads(report)["tokens"]
            for row, small in zip(check(files, flag), projected):
                assert row["file"] == small["file"]
                spans = maps[Path(row["file"])]
                starts = {start: original for _, original, _, start, _ in spans}
                assert starts[small["byte"]] == row["byte"], row
                if flag == "--detail":
                    ends = {end: original for _, _, original, _, end in spans}
                    assert ends[small["endByte"]] == row["endByte"], row


def verify(temp, host, other, emulator):
    work = Path(temp)
    compiler = work / "compiler"
    private_diagnostics(work, [compiler], [work / host])
    if emulator:
        private_diagnostics(work, [emulator, f"seeds/oil-linux-{other}"], [emulator, work / other])
    print("Mapped compact private function diagnostics to original and formatted source spans")
    rng = random.Random(1963)
    program, expected = generated()
    cases = [(name, "build", (Path(name + ".oil").read_bytes(),), (), 0)
             for name in ("effects", "while", "divisors", "result-fold")]
    cases.append(("generated", "build", (program,), (), 0))
    unsigned = Path("tools/ofmt/tests/unsigned.oil")
    cases.append(("unsigned", "build", (unsigned.read_bytes(),), (), 0))
    examples = {"unsigned": b"127\n2\n65535\n"}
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
        for arch in (host, other):
            images = []
            for tag, paths in versions.items():
                exe = work / f"{name}-{tag}-{arch}"
                subprocess.run([compiler, verb, *paths, "-o", exe, "--target", f"linux-{arch}"],
                               check=True, timeout=15)
                images.append(exe.read_bytes())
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
    print("Verified imports, private helpers, constants, unsigned bounds, borrowed slices, typed results, options, "
          "option fields, generic records, updates, try, effects, folds, loops, match guards, "
          "signed arithmetic, wildcards and replay after formatting and compaction")


if __name__ == "__main__":
    verify(*sys.argv[1:])
