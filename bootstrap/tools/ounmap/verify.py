"""Exercise real formatter maps, compiler diagnostics, source pins and corruptions."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

BOOT = Path(__file__).resolve().parents[2]
ARRAYS = Path(__file__).with_name("fixtures") / "arrays.oil"
sys.path.insert(0, str(BOOT / "tests" / "compact"))
from fixtures import rejected
from oracle import code, coordinates, report, verify


def sha(data):
    return hashlib.sha256(data).hexdigest()


def run(folder, command, *args, data=b"", status=0):
    result = subprocess.run([*command, *args], cwd=folder, input=data, capture_output=True, timeout=90)
    if result.returncode != status or result.stderr:
        raise ValueError((command, args[:6], result.returncode, result.stdout[:400], result.stderr[:200]))
    return result.stdout


def expected(original, output, queries):
    # Match corresponding lexical tokens independently of the input map.
    before, after = code(original), code(output)
    rows = []
    for byte in queries:
        for i, token in enumerate(after):
            if token.start() <= byte < token.end():
                start = before[i].start()
                pos = byte - token.start() + start
                rows.append(dict(compactByte=byte, mapped=True, ordinal=i, inputStart=start,
                                 inputEnd=before[i].end(), compactStart=token.start(), compactEnd=token.end(),
                                 byte=pos, line=1 + original.count(b"\n", 0, pos),
                                 column=pos - original.rfind(b"\n", 0, pos)))
                break
        else:
            rows.append(dict(compactByte=byte, mapped=False, reason="eof" if byte == len(output) else "gap"))
    return rows


def equal(actual, wanted):
    if json.dumps(actual, sort_keys=True) != json.dumps(wanted, sort_keys=True):
        raise ValueError((str(actual)[:500], str(wanted)[:500]))


class Test:
    def __init__(self, root, target, runner):
        self.root = root
        self.work = root / target
        self.work.mkdir()
        self.runner = runner
        self.seed = [*runner, BOOT / f"seeds/oil-{target}"]
        # Exercise current native array diagnostics even when the seeds lag.
        compiler = self.work / "oil"
        run(self.work, self.seed, "build", BOOT / "oil.oil", "-o", compiler, "--target", target)
        self.compiler = [*runner, compiler]
        self.fmt = [*runner, root / f"ofmt-{target}"]
        self.tool = [*runner, root / f"ounmap-{target}"]
        self.paths = [self.work / name for name in ("original", "compact", "map")]

    def prepare(self, original):
        output = run(self.work, self.fmt, "--compact", data=original)
        raw = run(self.work, self.fmt, "--compact", "--json", data=original)
        verify(original, output, raw)
        for path, content in zip(self.paths, (original, output, raw), strict=True):
            path.write_bytes(content)
        return output

    def check(self, queries, pin=True):
        original, output, raw = (p.read_bytes() for p in self.paths)
        rows = expected(original, output, queries)
        hits = sum(row["mapped"] for row in rows)
        expected_report = dict(schema="oil.unmap.v1", ok=True, inputBytes=len(original),
                               outputBytes=len(output), mapBytes=len(raw), tokens=len(code(output)),
                               inputSha256=sha(original), outputSha256=sha(output), mapped=hits, results=rows)
        args = ["--expect-input", sha(original)] if pin else []
        status = 0 if hits == len(rows) else 1
        actual = report(run(self.work, self.tool, *args, *self.paths, *map(str, queries), status=status))
        equal(actual, expected_report)
        return actual["results"]

    def bad(self, reason, *queries, pin=None):
        flags = [] if pin is None else ["--expect-input", pin]
        actual = report(run(self.work, self.tool, *flags, *self.paths, *queries, status=2))
        equal((actual["schema"], actual["ok"], actual["error"]["code"]), ("oil.unmap.v1", False, reason))
        if "results" in actual:
            raise ValueError("partial output on invalid input")

    def offsets(self):
        if not run(self.work, self.tool, "--help").startswith(b"Usage: ounmap "):
            raise ValueError("missing help")
        for original in [
            b"", b"// comment only\r\n", b"x //why\n + y",
            b'// \xff\r\nfn name(n:bytes)->bytes{"a \\" // \xff \xc3\xa9"}\nfn name2()->bytes{name("name")}',
            b"i64[-9..=-1] x - -2  / // not a comment token\r\n / 2",
            b'f // distinct\n "x";name f""; E::A; E: // split\n: B;',
            ('print(f" 🧭  // { if x {write(f" {n} "); "🧵"} else {"}"} }'
             '  {{ { 1 + // 🪡\r\n 2 } }}  ")').encode(),
            b"0..== =1 0..= =1 1..===2 P(. // update\n .base)",
            b"let a: option<u64> // initializer\n = none; let b: option<u64>=none;",
        ]:
            output = self.prepare(original)
            self.check([*reversed(range(len(output) + 1)), 0, 0])
        self.prepare(b"word // one\r\nword\nword")
        self.check([11, 0, 11, 4, 5], pin=False)
        self.prepare(b"x" * 256)
        self.check(list(reversed(range(256))))
        self.bad("usage", *(["0"] * 257))
        self.bad("usage")
        for bad in ("", "1.0", "-1", "+0", "99999999", " 1", "0x10"):
            self.bad("offset", bad)
        self.bad("out_of_range", "0", "258")
        self.bad("usage", "0", pin="z" * 64)
        self.bad("usage", "0", pin="A" * 64)
        self.bad("input_digest", "0", pin="0" * 64)

    def corruptions(self):
        original = b"same // a\nsame"
        self.prepare(original)
        source, compact, table = self.paths
        raw = table.read_bytes()
        for wrong in [
            b"", raw[:-1], raw + b"\n", raw + b"\0", raw.replace(b'"ok":true', b'"ok":false'),
            raw.replace(b'"ok":true', b'"ok":true,"ok":true'), raw.replace(b"v1", b"v2"),
            raw.replace(b'"ok":true', b'"ok": true'), raw.replace(b"\n", b"\r\n"),
            raw.replace(b'"schema":"oil.compact.v1","ok":true', b'"ok":true,"schema":"oil.compact.v1"'),
            raw.replace(b'"inputBytes":14', b'"inputBytes":15'), raw.replace(b'"outputBytes":10', b'"outputBytes":9'),
            raw.replace(b"[1,10,14,5,9]", b"[01,10,14,5,9]"),
            raw.replace(b"[1,10,14,5,9]", b"[0,10,14,5,9]"),
            raw.replace(b"[1,10,14,5,9]", b"[1,0,4,5,9]"),
            raw.replace(b"[1,10,14,5,9]", b"[1,10,14,4,8]"),
            raw.replace(b"[1,10,14,5,9]", b"[1,10,14,5,9000000000000000000000]"),
            raw.replace(b",[1,10,14,5,9]", b""),
        ]:
            if wrong == raw:
                raise ValueError("corruption fixture changed")
            table.write_bytes(wrong)
            self.bad("map", "0")
        table.write_bytes(raw)
        compact.write_bytes(b"same_same\n")
        self.bad("compact", "0")
        compact.write_bytes(b"same same\n")
        source.write_bytes(b"some // a\nsame")
        self.bad("compact", "0")
        source.write_bytes(b"same // \nsame ")
        self.bad("map", "0")
        # A comment-only edit of equal length leaves every span valid.
        source.write_bytes(b"same // b\nsame")
        self.check([5], pin=False)
        self.bad("input_digest", "5", pin=sha(original))
        # The same spans can even describe different line and column numbers.
        source.write_bytes(b"same      same")
        row, = self.check([5], pin=False)
        equal((row["byte"], row["line"], row["column"]), (10, 1, 11))
        self.bad("input_digest", "5", pin=sha(original))
        # Changing a token in both files also leaves the map intact.
        source.write_bytes(b"some // a\nsame")
        compact.write_bytes(b"some same\n")
        self.check([0], pin=False)
        self.bad("input_digest", "0", pin=sha(original))
        for bad, kind in [(b"x\x00", "nul"), (b'"', "lex"), (b"[}", "groups")]:
            source.write_bytes(bad)
            self.bad(kind, "0")
        self.prepare(original)
        for path in self.paths:
            before = path.read_bytes()
            with path.open("wb") as out:
                out.truncate(88080513 if path == table else 2097153)
            self.bad("size_limit", "0")
            path.write_bytes(before)
        table.unlink()
        self.bad("open", "0")
        table.mkdir()
        self.bad("not_regular", "0")
        table.rmdir()

    def diagnostics(self):
        count = 0
        for name, sources, entry, kind, message in rejected(BOOT):
            flags = ["--strict-borrows"] if name == "strict" else []
            original, compact = self.work / "before" / name, self.work / "after" / name
            for path, data in sources.items():
                for folder, text in ((original, data), (compact, self.prepare(data))):
                    dest = folder / path
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(text)
            issues = []
            for folder in (original, compact):
                raw = run(folder, self.seed, "check", "--json", *flags, entry, status=2)
                issue, = report(raw)["diagnostics"]
                equal((issue["code"], issue["message"]), (kind, message))
                issues.append(issue)
            before, after = issues
            path = after["file"]
            equal(path, before["file"])
            self.prepare(sources[path])
            row, = self.check([after["byte"]])
            prefix = sum(len(sources[p]) + 1 for p in list(sources)[:list(sources).index(path)])
            mapped = dict(after, **{k: row[k] for k in ("byte", "line", "column")},
                          combinedByte=prefix + row["byte"])
            equal(mapped, before)
            count += 1
        print(f"Mapped {count} fresh compiler diagnostics including imports on {self.work.name}")

    def arrays(self):
        source = ARRAYS.read_bytes()
        output = self.prepare(source)
        original, compact, _ = self.paths
        strict = ["--must-use", "--strict-borrows"]
        # Each field occurs in the record, a label and a projection split by a comment.
        fields = [t for t in code(output) if t[0] in (b"slot", b"value")]
        equal(len(fields), 6)
        self.check([i for t in fields for i in range(t.start(), t.end())])
        for path in (original, compact):
            raw = run(self.work, self.compiler, "check", "--json", "--all", *strict, path)
            equal(report(raw)["tokens"], len(code(output)))
            image = path.with_suffix(".elf")
            run(self.work, self.compiler, "build", *strict, path, "-o", image, "--target", self.work.name)
            # Two hits on the original, a miss using the updated copy, then the original again.
            equal(run(self.work, [*self.runner, image]).decode(), "10\n20\n42\n20\n")

        def failure(path, *flags):
            raw = run(self.work, self.compiler, "check", "--json", *flags, *strict, path, status=2)
            issue, = report(raw)["diagnostics"]
            return raw, issue

        # Break only the projection, leaving the declaration and label intact.
        for field in (b"value", b"slot"):
            at = source.rindex(field)
            bad = source[:at] + b"missing" + source[at + len(field):]
            output = self.prepare(bad)
            for path, text in ((original, bad), (compact, output)):
                _, issue = failure(path)
                location = coordinates({str(path): text}, str(path), text.index(b"missing"))
                equal(issue, dict(location, code="check", message="unknown field"))
            row, = self.check([output.index(b"missing")])
            equal(row["byte"], at)

        def restore(text, span):
            location = coordinates({str(compact): text}, str(compact), span["byte"])
            equal({k: span[k] for k in location}, location)
            # The next compact token may follow whitespace in the original.
            first, last = self.check([span["byte"], span["endByte"] - 1])
            return dict(span, file=str(original), byte=first["byte"], combinedByte=first["byte"],
                        line=first["line"], column=first["column"], endByte=last["byte"] + 1)

        for index, (param, actual, wanted, expression) in enumerate([
            ("copy", "[u64; 2]", "[u64;3]", "array_with(a,1,e.value)"),
            ("item", "result", "result<u64,bool>", "array_get(a,e.slot)"),
        ]):
            old = f"{param}: {actual}".encode()
            output = self.prepare(source.replace(old, f"{param}: {wanted}".encode()))
            _, before = failure(original, "--detail")
            raw, after = failure(compact, "--detail")
            equal([after[k] for k in ("code", "callee", "argumentIndex", "parameter", "actualType", "expectedType")],
                  ["call.type", "emit", index, param, actual.replace(" ", ""), wanted])
            equal(output[after["byte"]:after["endByte"]].decode(), expression)
            decl = after["declaration"]
            equal(output[decl["byte"]:decl["endByte"]].decode(), param)
            equal(dict(restore(output, after), declaration=restore(output, decl)), before)
            # Detailed reports carry spans that --all must never silently drop.
            saved = self.work / "detail.json"
            saved.write_bytes(raw)
            rejected = run(self.work, self.tool, "--all", saved, *self.paths, status=2)
            equal(report(rejected), dict(schema="oil.unmap.v1", ok=False, error=dict(code="report")))
        print(f"Verified array field offsets, execution and --detail spans on {self.work.name}")

    def batches(self):
        original, compact, table = self.paths
        saved = self.work / "issues.json"

        def check_batch(data, count, name="compact", status=0, compiler=self.seed):
            output = self.prepare(data)
            if name != compact.name:
                (self.work / name).write_bytes(output)
            raw = run(self.work, compiler, "check", "--json", "--all", name, status=2)
            saved.write_bytes(raw)
            issues = report(raw)["diagnostics"]
            equal(len(issues), count)
            pin = ["--expect-input", sha(data)]
            actual = run(self.work, self.tool, *pin, "--all", saved, original, name, table, status=status)
            offsets = [str(issue["byte"]) for issue in issues]
            direct = run(self.work, self.tool, *pin, original, name, table, *offsets, status=status)
            if actual != direct:
                raise ValueError("batch and numeric reports differ")
            rows = report(actual)["results"]
            equal(rows, expected(data, output, list(map(int, offsets))))
            if status == 0:
                before = run(self.work, compiler, "check", "--json", "--all", original, status=2)
                translated = [dict(issue, file=str(original), byte=row["byte"], line=row["line"],
                                   column=row["column"], combinedByte=row["byte"])
                              for issue, row in zip(issues, rows, strict=True)]
                equal(translated, report(before)["diagnostics"])
            return rows

        def refused(reason, *extra):
            raw = run(self.work, self.tool, *extra, "--all", saved, original, compact.name, table, status=2)
            equal(report(raw), dict(schema="oil.unmap.v1", ok=False, error=dict(code=reason)))

        data = ('fn main()->unit needs{stdout}{ print(f" // 🧭  {{ {'
                'if true { "🧵" } else { "}" }}  { // 🪡\r\n absent } }}") }').encode()
        row, = check_batch(data, 1, compiler=self.compiler)
        equal(row["byte"], data.index(b"absent"))
        # Dependency order visits second before earlier. Include a quoted,
        # non-ASCII path and a control byte escaped by the native compiler.
        rows = check_batch(b"// header\r\nfn first()->u64 { second() }\nfn earlier()->u64 { missing }\n"
                           b"fn second()->u64 { missing }\nfn main()->unit{}\n", 2, 'part "\\λ\t.oil')
        equal([row["line"] for row in rows], [4, 3])
        refused("report")  # Same compact content, wrong filename.
        # The failed forward call suppresses its caller. Recover twice before
        # the terminal error for a nonconstant update index.
        data = b"""fn main() -> unit { let n = later([10, 20], 1); }
fn earlier(a: [u64; 2], i: u64) -> [u64; 2] {
    array_with(a, 1, i + 1)
}
fn later(a: [u64; 2], i: u64) -> result {
    array_get(array_with(a, 1, 42), i / 0)
}
fn last(a: [u64; 2], i: u64) -> result {
    array_get(array_with(a, i, 42), i)
}
"""
        rows = check_batch(data, 3, compiler=self.compiler)
        issues = report(saved.read_bytes())["diagnostics"]
        equal([(i["code"], i["message"], r["byte"]) for i, r in zip(issues, rows, strict=True)],
              [("range", "possible division by zero", data.index(b"/")),
               ("range", "possible addition overflow", data.index(b"+")),
               ("name", "unknown constant", data.index(b"i, 42"))])
        rows = check_batch(b"fn helper()->unit{}\n", 1, status=1)
        equal(rows[0]["reason"], "eof")
        check_batch(b"".join(f"fn f{i}()->u64{{absent}}\n".encode() for i in range(33))
                    + b"fn main()->unit{}", 32)
        full = report(saved.read_bytes())
        full["diagnostics"].append(full["diagnostics"][0])
        saved.write_text(json.dumps(full, separators=(",", ":")) + "\n")
        refused("report")

        data = b"// sample\nfn a()->unit{bad}\nfn b()->u64{0-1}\nfn main()->unit{print(1)}\n"
        check_batch(data, 3)
        raw = saved.read_bytes()
        good = self.work / "good.oil"
        good.write_bytes(b"fn main()->unit{}\n")
        other = self.work / "other.oil"
        other.write_bytes(b"fn wrong()->u64{unknown}\n")
        mixed = run(self.work, self.seed, "check", "--json", "--all", compact.name, other, status=2)
        equal(report(mixed)["diagnostics"][-1]["file"], str(other))
        for wrong in [
            b"", raw[:-1], raw + b"\n", raw[:-3] + b",]}\n", raw.replace(b"v1", b"v2"),
            raw.replace(b'"ok":false', b'"ok":false,"ok":false'),
            raw.replace(b'"effect"', b'"invalid"'), raw.replace(b"missing effect", b""),
            raw.replace(b"missing effect", b"bad\\z"), raw.replace(b"missing effect", b"bad\n"),
            raw.replace(b'"byte":13', b'"byte":013'), raw.replace(b'"byte":13', b'"byte":12345678'),
            raw.replace(b'"byte":13', b'"byte":13,"byte":13'),
            raw.replace(b'"column":14', b'"column":13'), raw.replace(b'"line":1', b'"line":2'),
            raw.replace(b'"combinedByte":13', b'"combinedByte":14'),
            b'{"schema":"oil.check.v1","ok":false,"diagnostics":[]}\n',
            run(self.work, self.seed, "check", "--json", "--all", good), mixed,
        ]:
            if wrong == raw:
                raise ValueError("report corruption fixture changed")
            saved.write_bytes(wrong)
            refused("report")
        saved.write_bytes(raw + b"\0")
        refused("nul")
        saved.write_bytes(raw.replace(b'"byte":13', b'"byte":9999999'))
        refused("out_of_range")
        with saved.open("wb") as out:
            out.truncate(1048577)
        refused("size_limit")
        saved.write_bytes(raw)
        original.write_bytes(data.replace(b"sample", b"edited"))
        refused("input_digest", "--expect-input", sha(data))
        original.write_bytes(data)
        compact.write_bytes(compact.read_bytes().replace(b"bad", b"new"))
        refused("compact")
        self.prepare(data)
        table.write_bytes(table.read_bytes()[:-1])
        refused("map")
        print(f"Verified --all compiler reports, source pins and malformed batches on {self.work.name}")

    def large(self):
        output = self.prepare((BOOT / "oil.oil").read_bytes())
        self.check([len(output) - 2, 65536, 1, 0])
        original = b"x" * 2097151
        self.prepare(original)
        self.check([0, len(original) - 1, len(original), len(original) + 1])
        # One more logical row than will fit in a 32 MiB arena as JSON.
        # Keep this large stream on disk, bypassing the Python JSON reader.
        source, compact, table = self.paths
        n = 1048576
        source.write_bytes(b"+" * n)
        compact.write_bytes(run(self.work, self.fmt, "--compact", data=source.read_bytes()))
        with table.open("wb") as out:
            subprocess.run([*self.fmt, "--compact", "--json"], input=source.read_bytes(),
                           stdout=out, check=True, timeout=90)
        if table.stat().st_size <= 32 * 1024 * 1024:
            raise ValueError("expected a map larger than the native arena")
        info = report(run(self.work, self.tool, *self.paths, str(n - 1), "0"))
        equal((info["mapBytes"], info["tokens"], info["results"][0]["byte"]),
              (table.stat().st_size, n, n - 1))
        with table.open("r+b") as out:
            out.seek(-2, 2)
            out.write(b"!")
        self.bad("map", "0")


if __name__ == "__main__":
    tmp, host, other, emulator = sys.argv[1:]
    for target, prefix in [(host, []), *([(other, [emulator])] if emulator else [])]:
        tool = Test(Path(tmp).resolve(), target, prefix)
        tool.offsets()
        tool.corruptions()
        tool.diagnostics()
        tool.arrays()
        tool.batches()
        tool.large()
        print(f"Verified spans, gaps, source pins, corruptions and streamed maps on {target}")
