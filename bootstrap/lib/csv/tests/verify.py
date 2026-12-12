"""Build and execute Oil CSV tests with each available seed."""
import os
import platform
import subprocess
import tempfile
from pathlib import Path

from differential import cases, encoded

ROOT = Path(__file__).resolve().parents[1]
SEEDS = ROOT.parents[1] / "seeds"
LIBRARIES = ("core", "reader", "writer", "rows", "stream", "sink")
HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
RUNNERS = {HOST: []}
for cpu, key in (("arm64", "QEMU_AARCH64"), ("x64", "QEMU_X86_64")):
    if cpu != HOST and os.environ.get(key):
        RUNNERS[cpu] = [os.environ[key]]


def build(folder, source, *libraries):
    name = Path(source).stem
    sources = [ROOT / (lib + ".oil") for lib in libraries] + [ROOT / source]
    images = {}
    commands = {}
    for host, prefix in RUNNERS.items():
        compiler = [*prefix, SEEDS / f"oil-linux-{host}"]
        for target in ("x64", "arm64"):
            out = folder / f"{name}-{host}-{target}"
            subprocess.run([*compiler, "build", *sources, "-o", out, "--target",
                            f"linux-{target}"], check=True, timeout=20)
            image = out.read_bytes()
            assert images.setdefault(target, image) == image, (name, host, target)
            if host == target:
                commands[target] = [*prefix, out]
    return commands


def run(cmd, args=(), data=b"", output=b"", status=0, stderr=b""):
    got = subprocess.run([*cmd, *args], input=data, capture_output=True, timeout=20)
    assert (got.returncode, got.stderr) == (status, stderr), (cmd, args, got.returncode, got.stderr)
    if got.stdout != output:
        at = next((i for i, (a, b) in enumerate(zip(got.stdout, output)) if a != b),
                  min(len(got.stdout), len(output)))
        raise AssertionError((cmd, args, at, got.stdout[at:at+32], output[at:at+32]))


def main():
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        for cmd in build(folder, "tests/layout.oil", "core", "tests/assertions").values():
            run(cmd)
        for cmd in build(folder, "tests/reader.oil", "core", "reader", "tests/assertions").values():
            run(cmd)
        for cmd in build(folder, "tests/bom.oil", "core", "reader", "stream",
                         "tests/assertions").values():
            run(cmd, data=b'\xef\xbb\xbf"x",y\r\n\xef\xbb\xbf')
        for cmd in build(folder, "tests/width.oil", "core", "reader", "stream",
                         "tests/assertions").values():
            run(cmd, data=b'x,y\r\n1,"a\nb"\r\n2,3,4')
        for cmd in build(folder, "tests/errors.oil", "core", "reader", "tests/assertions").values():
            run(cmd)
        for cmd in build(folder, "tests/columns.oil", "core", "reader", "columns",
                         "tests/assertions").values():
            run(cmd)
        for cmd in build(folder, "tests/bind.oil", "core", "reader", "columns", "bind",
                         "builder", "project", "writer", "rows", "tests/assertions").values():
            for header, indices in [
                (["a,b", "x\ny", "a\0b", "", '"', "x" * 4097], [5, 0, 3, 2, 4, 1, 2]),
                ([f"field-{i}" for i in range(4096)], list(reversed(range(4096)))),
            ]:
                data = [str(i) for i in range(len(header))]
                requests = [header[i] for i in indices]
                raw = encoded([header, requests, data], "csv", "lf", "minimal")
                expected = encoded([[data[i] for i in indices]], "csv", "crlf", "minimal")
                run(cmd, data=raw, output=expected)
        for cmd in build(folder, "tests/project.oil", "core", "reader", "project",
                         "tests/assertions").values():
            run(cmd)
        for cmd in build(folder, "tests/writer.oil", "core", "writer", "tests/assertions").values():
            run(cmd)
        for cmd in build(folder, "tests/rows.oil", "core", "reader", "writer", "rows", "tests/assertions").values():
            run(cmd)
        for cmd in build(folder, "tests/dialects.oil", "core", "reader", "writer", "rows",
                         "tests/assertions").values():
            run(cmd)
        for cmd in build(folder, "tests/stream.oil", "core", "reader", "stream", "tests/assertions").values():
            fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
            try:
                subprocess.run([*cmd, "1", "io"], stdin=fd, check=True, timeout=5)
            finally:
                os.close(fd)
            for cap in range(1, 9):
                run(cmd, [str(cap)], b'"a""b\n",\0,\r\n\nx')
                run(cmd, [str(cap), "bad"], b'"xy')
        for cmd in build(folder, "tests/sink.oil", "core", "reader", "writer", "rows",
                         "sink", "tests/assertions").values():
            run(cmd, output=b'",",x\r\n' * 2)
            with open("/dev/full", "wb") as full:
                subprocess.run([*cmd, "bad"], stdout=full, check=True, timeout=10)
        for cmd in build(folder, "tests/builder.oil", "core", "reader", "writer", "rows",
                         "builder", "tests/assertions").values():
            run(cmd, output=b'"a,""\n",\0\xff,"a,""\n",18446744073709551615\n')
        for cmd in build(folder, "tests/paged.oil", *LIBRARIES, "paged", "tests/assertions").values():
            rows = [["x"], [""], [], ["", "", ""], ["abc", "xyz", "0"],
                    ['"', '""', '"\n\r"', '|', 'end"', '\0\xff'],
                    ['"' * 126, 'a' * 256, 'b' * 63 + '"c' * 64], ["tail"]]
            data = encoded(rows, "csv", "crlf", "minimal")
            for page in range(1, 9):
                for quoting, ending in (("all", "lf"), ("minimal", "crlf")):
                    run(cmd, [str(page), quoting, ending], data, encoded(rows, "|", ending, quoting))
            # A single large run bypasses the tiny sink page without disturbing ordering.
            run(cmd, ["3"], data=b'a\n' + b'x' * 1048576, output=b'a\n' + b'x' * 1048576 + b'\n')
            with open("/dev/full", "wb") as full:
                for row in (b"abc\n", b'"a""b"\n'):
                    subprocess.run([*cmd, "1", "bad"], input=row, stdout=full, check=True, timeout=10)
        for cmd in build(folder, "examples/number.oil", *LIBRARIES, "builder", "paged",
                         "examples/io").values():
            run(cmd, data=b'\xef\xbb\xbf"a",b\r\n1,"x\ny"\r\n2,',
                output=b'a,b,row_number\n1,"x\ny",1\n2,,2\n')
            run(cmd, data=b'a,b\n1,2\n3', output=b'a,b,row_number\n1,2,1\n', status=2,
                stderr=b'CSV short record at byte 9\n')
            run(cmd, data=b'\n', status=2, stderr=b'CSV expected header at byte 0\n')
            run(cmd, data=b'a\n' + b'x' * (1048576 + 20), output=b'a,row_number\n', status=2,
                stderr=b'CSV numbered row too large in record 2\n')
        for cmd in build(folder, "tests/sniff.oil", "core", "reader", "stream", "sniff",
                         "tests/assertions").values():
            run(cmd, data=b'a|b,c\n1|2,3')
            fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
            try:
                subprocess.run([*cmd, "io"], stdin=fd, check=True, timeout=5)
            finally:
                os.close(fd)
        for cmd in build(folder, "examples/detect.oil", *LIBRARIES, "paged", "sniff",
                         "examples/io").values():
            for dialect in ("csv", "tsv", "|", ";"):
                rows = [["name", "id"], ["\na,b;c|d\te\0", "1"], [], ['"x"' * 24000, "2"],
                        ["end", "3"]]
                raw = encoded(rows, dialect, "crlf", "minimal")
                run(cmd, data=b'\xef\xbb\xbf' + raw, output=encoded(rows, "csv", "lf", "minimal"))
            run(cmd, data=b'1,2|3\n4,5|6', status=2,
                stderr=b'CSV delimiter detection failed with code 16\n')
            run(cmd, data=b'1,2\n', status=2,
                stderr=b'CSV delimiter detection failed with code 15\n')
        converters = build(folder, "examples/convert.oil", *LIBRARIES, "examples/io")
        for cmd in converters.values():
            run(cmd)
            run(cmd, ["csv", "tsv"], b'name,qty\r\n"green,blue",1\r\n',
                b"name\tqty\ngreen,blue\t1\n")
            run(cmd, ["tsv", ";", "crlf", "all"], b"x\ty\nz\t\n",
                b'"x";"y"\r\n"z";""\r\n')
            run(cmd, ["|", "csv"], b'x|y,"\n', b"", 2, b"CSV quote inside unquoted field at byte 4\n")
            run(cmd, data=b'abc\n"x', output=b"abc\n", status=2,
                stderr=b"CSV unclosed quoted field at byte 6\n")
            run(cmd, ["bad"], status=2, stderr=b"CSV invalid delimiter at argument 1\n")
            run(cmd, ["csv", "csv", "bad"], status=2, stderr=b"CSV invalid option at argument 3\n")
            for length in (15, 16, 17, 31, 32, 33, 63, 64, 65, 256, 65536):
                # Quotes at either edge exercise an empty prefix or tail.
                one = b'"' + b"x" * (length - 1) + b'"""\n'
                two = b'"""' + b"x" * (length - 2) + b'"""\n'
                run(cmd, data=one + two, output=one + two)
            full = b"q" * (1 << 20)
            run(cmd, data=full + b"\n", output=full + b"\n")
            run(cmd, data=b'"' + full + b'abcdefgh"', status=2,
                stderr=b"CSV decoded row limit exceeded at byte 1048577\n")
            run(cmd, data=full + b'xxxxxxxx', status=2,
                stderr=b"CSV decoded row limit exceeded at byte 1048576\n")
            run(cmd, data=b"," * 4095, output=b"," * 4095 + b"\n")
            run(cmd, data=b"," * 4096, status=2,
                stderr=b"CSV field count exceeded at byte 4095\n")
            run(cmd, data=b"abc" * 400 + b'"bad', status=2,
                stderr=b"CSV quote inside unquoted field at byte 1200\n")
            # Stream more than the entire packed workspace through a
            # 64 KiB input page and a 4 MiB output page. Vary every row
            # so duplicates and omissions also change the expected bytes.
            records = [str(i).encode() + b"," + full[:-16] for i in range(33)]
            run(cmd, data=b"\r\n".join(records), output=b"\n".join(records) + b"\n")
        for cmd in build(folder, "examples/select.oil", *LIBRARIES, "columns", "project",
                         "examples/io").values():
            run(cmd, ["city", "id", "city"], b'id,city,extra\n1,"a,b",ok\n2,,n/a',
                b'city,id,city\n"a,b",1,"a,b"\n,2,\n')
            run(cmd, ["a,b"], b'x,"a,b"\r\n1,"x\ny"\r\n2,\n3,\0',
                b'"a,b"\n"x\ny"\n""\n\0\n')
            run(cmd, ["missing"], b"id,name\n", b"", 2, b"CSV missing header name at argument 1\n")
            run(cmd, ["id"], b"id,id\n", b"", 2, b"CSV duplicate header name at argument 1\n")
            run(cmd, ["id"], b"", b"", 2, b"CSV expected header at byte 0\n")
            run(cmd, ["qty"], b"a,qty\n1,9\n2", b"qty\n9\n", 2,
                b"CSV missing selected field in record 3\n")
        rows = 0
        for args, data, expected, n in cases():
            rows += n
            for cmd in converters.values():
                run(cmd, args, data, expected)
        print(f"CSV checks and {rows} row conversions per target passed on", ", ".join(RUNNERS))


if __name__ == "__main__":
    main()
