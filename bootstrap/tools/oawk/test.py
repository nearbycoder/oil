"""Freestanding oawk behavior checked against the installed GNU awk."""
import os
import random
import select
import subprocess
import sys
from pathlib import Path


def run(command, data):
    return subprocess.run(command, input=data, capture_output=True, timeout=25,
                          env={**os.environ, "LC_ALL": "C"})


def reference(args, data, expression):
    expected = run(["gawk", *expression], data)
    actual = run([*sys.argv[1:], *args], data)
    assert expected.returncode == 0 and not expected.stderr, (expression, expected.stderr)
    assert actual.returncode == 0 and not actual.stderr, (args, actual.stderr)
    assert actual.stdout == expected.stdout, (
        args, expression, data[:100], actual.stdout[:200], expected.stdout[:200]
    )


def reject(args, text, data=b"", prefix=b""):
    result = run([*sys.argv[1:], *args], data)
    assert result.returncode == 2 and result.stdout == prefix, (args, result.returncode)
    assert text in result.stderr, (args, result.stderr)


def projection_cases():
    samples = [
        ([], b""),
        ([], b"\n\n"),
        ([], b"\t  a   b c\t\t\n \t \n \t d \n\te\t\t\tfff"),
        ([], b"a\r\nb\vc\fd\r \t z\x00y"),
        (["-F,"], b"a,,b\n,\n\nend,"),
        (["-F", "|"], b"|one|two|\n||\nlast|"),
        (["-F\\t"], b"a\t\tb\t\n\t\tend"),
        (["-v", "FS=:"], b"left:right\nbackwards::"),
        (["-vFS= ", "-v", "OFS=|"], b"hello   world\na b c d"),
        (["-vRS=|", "-vORS=;"], b"a b||c\n d|e f"),
        (["-F", "", "-vOFS=", "-vORS="], b"\x00y\xf0\x9f\x90\x88\nfoo"),
        (["-F\\0", "-vORS=\\0"], b"a\x00b\n\x00\x00end"),
        (["-vRS=\\0", "-F,"], b"a,1\x00b,\x00c\x00"),
        (["-F.", "--"], b"abc.123.4\nno dot"),
    ]
    for opts, data in samples:
        yield [*opts, "print"], data, [*opts, "{print}"]
        yield [*opts, "print", "NR", "NF", "$NF", "2", "$1", "0", "2"], data, [
            *opts, "{print NR, NF, $NF, $2, $1, $0, $2}"
        ]
    for n in [1, 4095, 4096, 4097, 8191, 8192, 8193, 1048576]:
        data = b"Z" * n + b"\ntrailer"
        yield ["print", "1"], data, ["{print $1}"]
    rng = random.Random(42)
    for delim in [b" ", b"\t", b",", b"|", b"*", b":", b"-", b"."]:
        for _ in range(3):
            options = ["-F", delim.decode(), "-v", "OFS=:"]
            data = b"\n".join(
                bytes(rng.choices(b"ABCDE\t  \0\r" + 5 * delim, k=rng.randrange(96)))
                for _ in range(64)
            )
            fields = [str(rng.randrange(20)) for _ in range(12)]
            script = "{ print " + ",".join("$" + f for f in fields) + " }"
            yield [*options, "print", *fields], data, [*options, script]


def streaming():
    # Finish fields at 4095, 4096 and 4097. Keep stdin open while waiting
    # for output to ensure a short read neither terminates nor blocks.
    with subprocess.Popen([*sys.argv[1:], "-F,", "print", "NR", "2"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as child:
        try:
            for i in range(1, 4):
                child.stdin.write(b"x" * (4093 + i) + b",")
                child.stdin.flush()
                child.stdin.write(b"ab")
                child.stdin.flush()
                child.stdin.write(b"c\n")
                child.stdin.flush()
                expected = f"{i} abc\n".encode()
                got = b""
                while len(got) < len(expected):
                    assert select.select([child.stdout], [], [], 5)[0], "no record before EOF"
                    chunk = os.read(child.stdout.fileno(), 128)
                    assert chunk, "premature EOF"
                    got += chunk
                assert got == expected, got
            out, err = child.communicate(b"end,ok", timeout=5)
            assert (out, err, child.returncode) == (b"4 ok\n", b"", 0)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()


def main():
    streaming()
    count = 0
    for args, data, expression in projection_cases():
        reference(args, data, expression)
        count += 1
    help_text = run([*sys.argv[1:], "--help"], b"")
    assert help_text.returncode == 0 and b"oawk" in help_text.stdout
    reject([], b"expected print")
    reject(["-F"], b"missing option value")
    reject(["-Z", "print"], b"unknown option")
    reject(["-F", "..", "print"], b"single-byte")
    reject(["-v", "RS=", "print"], b"empty RS")
    reject(["-v", "foo=1", "print"], b"assignment")
    reject(["print", "-1"], b"invalid field number")
    reject(["print", "1048578"], b"field number too large")
    reject(["print", *["3"] * 65], b"over 64 selectors")
    reject(["print"], b"exceeds 1 MiB at record 2", b"ok\n" + b"x" * 1048577, b"ok\n")
    print(f"Freestanding oawk on {Path(sys.argv[-1]).name} passed {count} GNU awk comparisons and invalid input checks")


if __name__ == "__main__":
    main()
