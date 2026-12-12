"""Compare raw output and exit status against the installed GNU tail."""
import fcntl
import os
import random
import select
import subprocess
import sys
import tempfile
from pathlib import Path

COMMAND = sys.argv[1:]
ENV = dict(os.environ, LC_ALL="C")
ENV.pop("POSIXLY_CORRECT", None)
cases = 0


def run(command, args, data, cwd=None):
    return subprocess.run([*command, *args], input=data, capture_output=True,
                          timeout=15, env=ENV, cwd=cwd)


def check(args, data=b"", status=0, cwd=None, *, sequential=False):
    global cases
    reference = run(["tail", "---presume-input-pipe"] if sequential else ["tail"], args, data, cwd)
    actual = run(COMMAND, args, data, cwd)
    if (reference.returncode != status or actual.returncode != status
            or actual.stdout != reference.stdout
            or bool(actual.stderr) != bool(reference.stderr)):
        raise AssertionError(
            f"{args!r} with {len(data)} bytes\n"
            f"tail  {reference.returncode} {len(reference.stdout)} bytes "
            f"{reference.stdout[:80]!r} {reference.stderr!r}\n"
            f"otail {actual.returncode} {len(actual.stdout)} bytes "
            f"{actual.stdout[:80]!r} {actual.stderr!r}")
    cases += 1


def byte_cases():
    binary = bytes(range(256)) * 2049 + b"\xff\0end"
    for length in (0, 1, 65535, 65536, 65537, 131072, len(binary)):
        check(["-c", "65536"], binary[:length])
    for count in (0, 1, 17, 65535, 65537, 131072, 400000, 900000, 10**25):
        check([f"-c{count}"], binary)
    check(["-c", "-13"], binary)
    check(["-c-10"], b"123\x0045\n")
    for args in (["-c"], ["-c", ""], ["-c", "-"], ["-c=4"], ["-c1.5"],
                 ["-c", "12x"], ["-X"]):
        check(args, b"ignored", 1)


def record_cases():
    for sep, flags in ((b"\n", []), (b"\0", ["-z"])):
        for data in (b"", sep, sep * 4, b"single", sep.join([b"", b"\xff", b"", b"end"]),
                     (b"abcdef" + sep) * 20):
            check(flags, data)
            for count in (0, 1, 2, 3, 10, 100):
                check([*flags, "-n", str(count)], data)
        rows = sep.join(str(i).encode() + b"x" * (i % 130) for i in range(40000))
        for final in (b"", sep, sep * 2):
            check([*flags, "-n", "1000"], rows + final)
            check([*flags, "-n-1000"], rows + final)
        check([*flags, "-n65"], sep * 192)
        check([*flags, "-n1"], sep + b"x" * 300000)
    check(["-zn2"], b"1\n2\0xx\0yy")
    check(["-zc3"], b"1\n2\0xx\0yy")
    check(["-c1", "-n2"], b"a\nb\nc\n")
    check(["-n2", "-c1"], b"a\nb\nc\n")
    for args in (["-n"], ["-n", ""], ["-n--1"], ["-n5x"], ["-zn", "foo"]):
        check(args, b"ignored", 1)


def start_cases():
    data = b"\xff\n\nzero\0\0one\0two\nlast"
    for option in ("-n", "-c", "-zn"):
        for count in (0, 1, 2, 3, 4, 5, len(data), len(data) + 1, 10**25):
            check([option, f"+{count}"], data)
            check([f"{option}+{count}"], data + b"\n")
        check([option, "+"], data, 1)
        check([option, "+-2"], data, 1)
    check(["-n+2", "-c3"], data)
    check(["-c+2", "-n-2"], data)
    check(["-n+1000"], b"ab\n" * 17000 + b"x" * 300000)
    check(["-zn+20000"], b"abc\0" * 22000 + b"\xff")
    check(["-c+65538"], bytes(range(256)) * 1024)
    check(["-n+2"], b"x" * (17 * 1024 * 1024) + b"\nafter\n")


def fragmented_suffix_cases():
    # Force the two main suffix workloads through nonuniform short reads.
    # Wait for every chunk to leave the pipe before writing the next.
    global cases
    data = b"".join(f"{i:06d} binary".encode() + b"\xff\0\n" for i in range(20000))
    sizes = (1, 7, 16, 101, 4093, 2048, 4000)
    for args in (["-n", "1000"], ["-c", "65536"], ["-zn1000"]):
        reference = run(["tail"], args, data)
        with subprocess.Popen([*COMMAND, *args], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                fcntl.fcntl(proc.stdin, fcntl.F_SETPIPE_SZ, 1)
                at = 0
                part = 0
                while at < len(data):
                    size = sizes[part % len(sizes)]
                    proc.stdin.write(data[at:at + size])
                    proc.stdin.flush()
                    ready, writable, _ = select.select([proc.stdout], [proc.stdin], [], 5)
                    if ready or not writable:
                        raise AssertionError(f"{args} emitted early or stalled after {at} bytes")
                    at += size
                    part += 1
                out, err = proc.communicate(timeout=5)
                if proc.returncode or reference.returncode or out != reference.stdout or err:
                    raise AssertionError(f"wrong fragmented suffix for {args}")
                cases += 1
            finally:
                if proc.poll() is None:
                    proc.kill()


def live_pipe_cases():
    # Each write must yield a response while stdin is still open. This
    # forces several short reads with a record split across two writes.
    for args, prefix, body in ((["-n+2"], b"abc", b"\n"), (["-zn+2"], b"x\n", b"\0"),
                               (["-c+4"], b"ab", b"c")):
        with subprocess.Popen([*COMMAND, *args], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            try:
                sent = prefix + body
                # A one-page pipe becomes writable again only after the
                # reader consumes the first, incomplete record.
                fcntl.fcntl(proc.stdin, fcntl.F_SETPIPE_SZ, 1)
                proc.stdin.write(prefix)
                proc.stdin.flush()
                if not select.select([], [proc.stdin], [], 5)[1]:
                    raise AssertionError(f"{args} did not read the prefix")
                for chunk in (b"a\xff\0", b"b", b"\nc"):
                    sent += chunk
                    proc.stdin.write(body + chunk)
                    proc.stdin.flush()
                    body = b""
                    if not select.select([proc.stdout], [], [], 5)[0]:
                        raise AssertionError(f"{args} did not stream before EOF")
                    if os.read(proc.stdout.fileno(), 64) != chunk:
                        raise AssertionError(f"wrong streamed result for {args}")
                out, err = proc.communicate(timeout=5)
                if proc.returncode or out or err:
                    raise AssertionError(f"unexpected end of stream for {args}")
                check(args, sent)
            finally:
                if proc.poll() is None:
                    proc.kill()


def file_cases():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        pipe = b"stdin\nbytes\xff\0last"
        (root / "first").write_bytes(bytes(range(256)) * 1111 + b"\nend")
        (root / "second").write_bytes(b"other\nline\0\xff\n")
        (root / "empty").touch()
        names = ["-n", "has spaces", "it's", "a'b $", "ab\tcd\n", "#tag", "café", "a:b"]
        for name in names:
            (root / name).write_bytes(b"named\n")
        for args in (
            ["first"], ["-c65536", "first"], ["-n1000", "first", "second"],
            ["first", "-n2", "second"], ["-z", "first", "-c", "12", "empty"],
            ["-q", "first", "second"], ["-v", "empty"], ["-qv", "first"],
            ["-vq", "first", "first"], ["-vn+2", "first", "second"],
            ["-vn0", "first", "missing"], ["-c0", "missing"], ["-v"], ["-"],
            ["-v", "-"], ["-", "-"], ["first", "-", "second", "-"],
            ["-zn2", "first", "second", "-"], ["-c+3", "second", "-", "second"],
            ["--", *names], ["-v", "--", "-n"], ["--", "-"], ["-v", "--"],
        ):
            check(args, pipe, cwd=root)
        for args in (["missing"], [""], ["."], [".", "second"], ["-v", "missing"],
                     ["missing", "second"], ["second", "missing", "first"],
                     ["missing", "-", "second"], ["-c+1", ".", "empty"],
                     ["-c1", "."], ["-n+2", ".", "second"],
                     ["-n+1", ".", "first"], ["-n+2", "missing", "second"],
                     ["-q", "missing", "second"], ["first", "-n", "bad"]):
            check(args, pipe, 1, cwd=root)

        # Force GNU's sequential path when comparing recovery after a byte
        # read error. Its seek path depends on directory SEEK_END support
        # (e.g. btrfs and tmpfs differ). Exercise the default too, and report
        # the known mismatch instead of counting it as a successful comparison.
        for flag in ("-c1", "-c+2", "-c+1"):
            args = [flag, ".", "second"]
            check(args, pipe, 1, cwd=root, sequential=True)
            native = run(["tail"], args, pipe, root)
            actual = run(COMMAND, args, pipe, root)
            if native.returncode != 1 or not native.stderr:
                raise AssertionError(f"unexpected GNU directory error with {flag}")
            if native.stdout != actual.stdout:
                if flag == "-c+1" or native.stdout != b"==> . <==\n":
                    raise AssertionError(f"unexpected GNU directory output with {flag}")
                print(f"Known difference for {flag} on a directory: GNU stopped after seeking")


def regular_cases():
    global cases
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory, "regular")
        # Delimiters on both sides of a reverse scan boundary. A trailing
        # delimiter belongs to the last record, just like a partial tail.
        for sep, flags in ((b"\n", []), (b"\0", ["-z"])):
            for delta in (-1, 0, 1):
                for final in (b"", sep):
                    path.write_bytes(b"first" + sep + b"middle" + sep +
                                     b"x" * (131072 + delta - len(final)) + final)
                    for count in (1, 2, 3):
                        check([*flags, f"-n{count}", path])

        # A regular-file suffix can be larger than the pipe buffer.
        limit = 16 * 1024 * 1024
        path.write_bytes(b"before\n" + b"a" * limit + b"z")
        for args in (["-n1"], [f"-c{limit + 1}"]):
            check([*args, path])

        with path.open("w+b", buffering=0) as source:
            base = 2**32 + 23
            source.seek(base)
            source.write(b"start\nmiddle\0more\nlast\0end")
            end = source.tell()
            # The backwards search must not include data before the
            # inherited position, even when the suffix is longer.
            for offset in (base, base + 8, end - 2, end, end + 5):
                for args in (["-n2"], ["-zn2"], ["-c99"], ["-c+4"], ["-n1", "-", "-"]):
                    results = []
                    for command in (["tail"], COMMAND):
                        source.seek(offset)
                        proc = subprocess.run([*command, *args], stdin=source, env=ENV,
                                              capture_output=True, timeout=10, check=True)
                        assert not proc.stderr, (args, proc.stderr)
                        results.append((proc.stdout, source.tell()))
                    assert results[0] == results[1], (args, offset, results)
                    cases += 1
            # Read only the final bytes of a sparse file from offset zero.
            for args in (["-c12"], ["-n1"], [f"-c+{base + 1}"]):
                check([*args, path])


def option_cases():
    data = bytes(range(256)) * 25 + b"trailer\0end\n"
    for args in (
        ["--lines", "2"], ["--lines=-3"], ["--bytes=+10"], ["--bytes", "-5"],
        ["--zero-terminated", "--lines=+6"], ["--verbose"], ["--quiet", "-", "-"],
        ["--silent", "--verbose", "-"], ["-v", "--silent", "-", "-"],
        ["--l=1"], ["--by", "10"], ["--zero", "--lin=2"], ["--verb", "--q"],
        ["-5"], ["+5"], ["-1b"], ["-3l"], ["+2c"], ["-3c", "-"], ["-5", "--", "-"],
        ["-n", "  2"], ["-n", "-+2"], ["-n", "0K"], ["-n", "18446744073709551616"],
        ["--bytes=18446744073709551615"], ["--bytes=+18446744073709551615K"],
    ):
        check(args, data)
    for size in ("b", "2b", "K", "2k", "1KB", "1kB", "2KiB", "1kiB", "1MB", "1m",
                 "1mB", "1MiB", "1G", "4TB", "2PiB", "1EB", "0YiB", "3Z", "9R", "1Q"):
        check(["-c", size], data)
        check(["--bytes=+" + size], data, 0 if size[0].isdigit() else 1)
    for count in ("2K", "-1kB", "+2KiB", "1b"):
        check(["--lines", count], b"\n" * 2500 + b"end")
    for args in (
        ["--lines="], ["--bytes"], ["--lines", "2.0"], ["--bytes=xyz"],
        ["--bytes=+K"], ["--lines=2 "], ["-c", "1g"], ["-c--1"], ["-c", "+ 2"],
        ["-n2Ki"], ["-n0x2"], ["-c1B"], ["-n", "9999999999999999999999bad"],
        ["--verbose=0"], ["--silent=x"], ["--z=0"], ["--v"], ["--s"], ["--unknown"],
        ["-5", "-v"], ["-z", "-3"], ["-1k"], ["-vzn"],
    ):
        check(args, data, 1)
    for flag in ("-f", "-F", "--follow", "--follow=name", "--retry"):
        result = run(COMMAND, [flag], data)
        if result.returncode != 1 or result.stdout or not result.stderr:
            raise AssertionError(f"unexpected follow support for {flag}")
    for flag in ("--help", "--version"):
        result = run(COMMAND, [flag], data)
        if result.returncode or b"otail" not in result.stdout or result.stderr:
            raise AssertionError(f"bad {flag} response")


def ring_cases():
    # End on each side of a wrap. Force growth after both odd and even
    # numbers of half-ring fills, with and without a final delimiter.
    half = 128 * 1024
    for sep, flags in ((b"\n", []), (b"\0", ["-z"])):
        dense = (b"d" * 63 + sep) * (half // 64)
        exact = b"x" * (half - 1000) + sep * 1000
        for blocks in (2, 3, 4):
            prefix = dense * blocks
            for extra in (b"", b"a", exact, b"s" * half, b"s" * (5 * half) + sep):
                check([*flags, "-n", "1000"], prefix + extra)
        check([*flags, "-n", "1000"], dense * 135 + b"last")
        check([*flags, "-n", "1000"], dense * 3 + b"s" * (17 * 1024 * 1024) + dense)

    # Deterministic non-periodic data catches displaced or repeated spans.
    rng = random.Random(729)
    data = rng.getrandbits(8 * (9 * half + 7)).to_bytes(9 * half + 7, "little")
    for length in (65535, 65536, 65537, half * 2 - 1, half * 2, half * 2 + 1,
                   half * 5 + 1, len(data)):
        for args in (["-c", "65536"], ["-n", "1000"], ["-zn257"], ["-c65539"]):
            check(args, data[:length])


def write_error_cases():
    global cases
    with open("/dev/full", "wb") as full:
        for args in (["-c65536"], ["-n1000"], ["-c+2"], ["-v"]):
            for command in (["tail"], COMMAND):
                result = subprocess.run([*command, *args], input=b"bad output\n",
                                        stdout=full, stderr=subprocess.PIPE, env=ENV, timeout=5)
                if result.returncode != 1 or not result.stderr:
                    raise AssertionError(f"missed write failure in {command} {args}")
            cases += 1


def capacity_cases():
    limit = 16 * 1024 * 1024
    prefix = b"x" * (limit - 4)
    check(["-n2"], prefix + b"\nabc\ndef\n")
    check(["-zn1"], prefix + b"\0record")
    check(["-n1"], b"ignored\n" + b"d" * limit)
    for args in (["-n1"], [f"-c{limit + 1}"]):
        result = run(COMMAND, args, b"x" * (limit + 1))
        if result.returncode != 1 or result.stdout or b"16 MiB" not in result.stderr:
            raise AssertionError(f"incorrect overflow handling for {args!r}")


if __name__ == "__main__":
    byte_cases()
    record_cases()
    capacity_cases()
    ring_cases()
    start_cases()
    file_cases()
    regular_cases()
    option_cases()
    live_pipe_cases()
    fragmented_suffix_cases()
    write_error_cases()
    print(f"otail passed {cases} GNU tail comparisons on {COMMAND[-1]}")
