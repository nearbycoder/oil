"""Exercise real formatter maps, compiler diagnostics, source pins and corruptions."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

BOOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BOOT / "tests" / "compact"))
from fixtures import rejected
from oracle import code, report, verify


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
        self.seed = [*runner, BOOT / f"seeds/oil-{target}"]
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
        tool.large()
        print(f"Verified spans, gaps, source pins, corruptions and streamed maps on {target}")
