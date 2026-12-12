"""Compare the standalone executable with GNU cut on byte streams."""
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

COMMAND = sys.argv[1:]
ENV = {**os.environ, "LC_ALL": "C"}
ENV.pop("POSIXLY_CORRECT", None)
checks = 0


def compare(args, data=b"1234567890\n", *, cwd=None, env=ENV):
    global checks
    ref, got = (subprocess.run(cmd + args, input=data, capture_output=True,
                               env=env, cwd=cwd, timeout=10)
                for cmd in (["cut"], COMMAND))
    if (got.returncode, got.stdout) != (ref.returncode, ref.stdout):
        raise AssertionError((args, data[:80], ref.returncode, ref.stdout[:80],
                              got.returncode, got.stdout[:80], got.stderr[:160]))
    if bool(got.stderr) != bool(ref.stderr):
        raise AssertionError((args, got.stderr[:160], ref.stderr[:160]))
    checks += 1


def byte_cases():
    data = b"\n\na\nab\nabc\nabcd\n\n12345\r\n" + bytes(range(256)) * 4
    for arg in ["1", "2-3", "10-", "-4", "0002-003", "18446744073709551614"]:
        compare(["-b", arg], data)
    for size in [0, 1, 63, 64, 65, 65535, 131072, 131073, 500000]:
        compare(["-b1-8"], b"p" * size)
    compare(["-b4095-"], b"a" * 300000 + b"\nabc\n" + b"b" * 70000)
    for args in [[], ["-b"], ["-b1", "-b2"], ["--unknown"], ["-c1", "-f1"],
                 ["--bytes="], ["-c1", "-s"], ["--output-delimiter"]]:
        compare(args)
    for value in ["", "-", "0", "0-5", "3-2", "1--", "x", "18446744073709551615",
                  "18446744073709551616", "999999999999999999999999"]:
        compare(["-b", value])


def lists():
    for value in ["1,1", "1-2,3-4,3", "9,3,1,7,5", "5-,1-3,2-6", "-2,3,1-",
                  "8-10,2-4,5-7,7,5", "2 5", "2\t9", "18446744073709551614-"]:
        for flag in [[], ["--complement"]]:
            compare(["--bytes=" + value, *flag, "--", "-"], b"\nabc\n0123456789abcdef")
    compare(["--complement", "--bytes", "1-,1,2-,9,3,5-"])
    compare(["-b", ",".join(str(i) for i in range(2001, 0, -2))], b"01" * 1200)
    compare(["-b", "1," * 30000 + "2"], b"abcd")
    for value in [",2", "3,", "3,,4", "2  4", "2, 4", "2-4-8", "2\n5", "2,-"]:
        compare(["-b", value])


def fields():
    table = b"nomatch\n\na,b,c,d\n,:,,x,\n,,\na,\n,b\n,\na,b,c,d,e,f"
    for value in ["1", "2", "3", "-3", "6-", "2-4", "3,1-2,5-", "1-"]:
        compare(["-d,", "-f" + value], table)
        compare(["-sf" + value, "--delimiter", ","], table)
        if value != "1-":
            compare(["--complement", "--fields=" + value, "--delimiter=,"], table)
    # GNU cut 9.12 gives input-dependent output when the complement
    # is empty. Use the documented row rules as the oracle here.
    for flags, expected in [([], b"plain\n\n\n"), (["-s"], b"\n\n")]:
        got = subprocess.check_output(COMMAND + ["--complement", "-f1-", "-d,", *flags],
                                      input=b"plain\na,b\n,", env=ENV, timeout=10)
        assert got == expected
    compare(["-f", "2-"], b"a\tb\tc\nempty\n\t\n")
    compare(["--only-delimited", "-sd=", "-f2"], b"key=val\nno\nx=y=z")
    compare(["-d,", "-d:", "-f2"], b"x,y:b\n")
    compare(["-d,", "-f2"], b"x" * 131071 + b"," + b"y" * 150000 + b",z")
    compare(["-d,", "-f65537"], b"," * 65536 + b"found")
    for args in [["-d,"], ["-d,,", "-f1"], ["-sb1"], ["-b1", "-d,", "-f1"],
                 ["--fields="], ["--fields", "4,0"], ["-f1", "-d"], ["-b1", "-d,"]]:
        compare(args)


def whitespace():
    trimmed = "--whitespace-delimited=trimmed"
    data = b" \ta\t b  c \nplain\n \t \n\n x  \ny \tz"
    utf = {**ENV, "LC_ALL": "C.UTF-8"}
    blanks = "a\u1680b\u2002c\u2007d\u205fe\u3000f\n".encode()
    # Keep these checks useful with older coreutils lacking -w and -F.
    for args, source, env, expected in [
        (["-wf1,3"], data, ENV, b"\tb\nplain\n\n\n\t\ny\n"),
        (["-sF1-"], data, ENV, b" a b c \n \n x \ny z\n"),
        ([trimmed, "-f2"], data, ENV, b"b\nplain\n\n\nx\nz\n"),
        ([trimmed, "-sF1-", "-O|"], data, ENV, b"a|b|c\ny|z\n"),
        (["-F1-"], blanks, utf, "a b c\u2007d e f\n".encode()),
    ]:
        got = subprocess.check_output(COMMAND + args, input=source, env=env, timeout=10)
        assert got == expected, (args, got, expected)
    if subprocess.run(["cut", trimmed, "-F1"], input=b"", capture_output=True,
                      env=ENV, timeout=10).returncode != 0:
        return
    rows = data + b"\n\v\f\r \xff\t\x00x\n   "
    for flags in [["-w"], ["--whitespace-delimited"], [trimmed]]:
        for value in ["1", "2", "1,3", "2-"]:
            compare([*flags, "-f" + value], rows)
            compare([*flags, "-sf" + value, "--complement", "-O::"], rows)
        compare([*flags, "-zF1-", "-O", ""], rows.replace(b"\n", b"\0"))
    for args in [["-F1-", "-d,"], ["-d,", "-F1-"], ["-O/", "-F1-"],
                 ["-F", "1-", "-O/"], ["-w", trimmed, "-f1-"], [trimmed, "-wf1-"],
                 ["-wb1"], ["-wc1"], ["-wf1", "-d,"], ["-F1", "-f1"], ["-F"],
                 ["--whitespace-delimited=unknown", "-f1"]]:
        compare(args, b" ,a,  ,,b\n  x  y\t \n")
    compare(["-wf2"], b"a" * 131071 + b" \t" * 70000 + b"pick me")
    compare([trimmed, "-sF1-"], b" " * 200000 + b"first\tlast" + b"\t" * 130000)
    if subprocess.check_output(["cut", "-F2"], input=blanks, env=utf) == b"b\n":
        compare(["-w", "-f1-"], blanks + b"\xe2\x80 x\xff \xe3\x80\n", env=utf)
        compare([trimmed, "-sF2-"], b"x" * 131071 + "\u3000".encode() + blanks, env=utf)


def separators():
    records = b"\x00plain\na\x00a,,c,d,\x00,\x00a,b,\xff\x00last"
    for flag in [[], ["--complement"]]:
        for sep in ["", " | ", "\t", "\N{SNOWMAN}"]:
            compare(["-zf1,2-4", "-d,", "--output-delimiter", sep, *flag], records)
            compare(["--zero-terminated", "-b1,2-3,3-4,6,8-", *flag,
                     "--output-delimiter=" + sep], records)
    compare(["-szd,", "-f2"], records)
    compare(["--delimiter=", "-f2-", "--output-delimiter=--"], b"abc\x00\x00def\nno\n")
    compare(["-d", "", "-f1-"], bytes(range(256)) * 20)
    compare(["-zd\n", "-f2"], records)
    compare(["-b1-2,3,4,5-8,8-10", "--output-delimiter=:"])
    compare(["-b1,2,3", "--output-delimiter="])
    compare(["-d,", "-f1,2,4,5-", "--output-delimiter=::"], b",,,,a,b,c,\n")
    compare(["-s", "-f1-", "--output-delimiter=" + "x" * 1024], b"\t" * 8200)
    compare(["-f1-", "--output-delimiter", "x" * 90000], b"one\ttwo")
    for opts in [["-O|"], ["-O", "|"]]:
        got = subprocess.check_output(COMMAND + [*opts, "-f1-", "-d,"],
                                      input=b",,c,\nx\n", env=ENV, timeout=10)
        assert got == b"||c|\nx\n"


def mask_boundaries():
    rng = random.Random(991407)
    rows = []
    for size in [*range(130), 255, 4095, 4096, 65534, 131071, 131072]:
        rows.extend([b"," * size, b"x" * size, b"a," + b"x" * size + b",c,d"])
        rows.append(bytes(rng.choices(b"abc,\t\r\xff", k=size)))
    rows.extend([b"unclosed", b",a,", b"\xff,\t,\r"])
    for sep, flag in [(b"\n", []), (b"\x00", ["-z"])]:
        block = sep.join(rows)
        for n in [1, 2, 3, 9, 16, 63, 64, 65]:
            compare(["-d,", "-f" + str(n), *flag], block)
            compare(["-d,", "-sf" + str(n), *flag], block)
        for arg in ["1-8", "2-10", "9-15", "50-65", "62-", "1-", "18446744073709551614"]:
            compare(["-b" + arg, *flag], block)
        compare(["-d,", "-f1,3-", "--complement", *flag], block)


def characters():
    data = "aΩé🙂漢z\nnaïve café\n\nΚαλημέρα\nthe quick brown fox".encode()
    malformed = b"\xffab\xe1\x80\n\x80\xc3\xa9\xe2\x82\xac\n\xf0\x90\x80"
    for args in [["-c2"], ["--characters", "3,8-"], ["-nc1-"], ["-nb1-2"]]:
        compare(args, data + malformed)
    utf = {**ENV, "LC_ALL": "C.UTF-8"}
    # Older GNU versions always treat -c as bytes. Test the UTF-8
    # contract directly even on those hosts.
    for args, source, expected in [
        (["-c2"], "a🙂b".encode(), "🙂\n".encode()),
        (["-c2-3"], malformed, b"ab\n\xc3\xa9\xe2\x82\xac\n\x90\x80\n"),
        (["--characters=1,3", "-O|"], "αβγ".encode(), "α|γ\n".encode()),
        (["-nb1-3"], "a🙂b".encode(), b"a\n"),
        (["--no-partial", "-b3-5"], "a🙂b".encode(), "🙂\n".encode()),
        (["-nb2,5"], "a🙂b".encode(), "🙂\n".encode()),
        (["-zc2"], "αβ\x00ab".encode(), "β\x00b\x00".encode()),
    ]:
        got = subprocess.check_output(COMMAND + args, input=source, env=utf, timeout=10)
        assert got == expected, (args, got, expected)
    for labels, expected in [
        ({"LC_ALL": "C", "LC_CTYPE": "C.UTF-8"}, b"\xce\n"),
        ({"LC_ALL": "", "LC_CTYPE": "C.utf8", "LANG": "C"}, "Ω\n".encode()),
        ({"LC_ALL": "", "LC_CTYPE": "", "LANG": "en_US.UTF-8"}, "Ω\n".encode()),
    ]:
        got = subprocess.check_output(COMMAND + ["-c1"], input="Ω".encode(),
                                      env={**ENV, **labels}, timeout=10)
        assert got == expected, (labels, got, expected)
    if subprocess.check_output(["cut", "-c1"], input="Ω".encode(), env=utf) == "Ω\n".encode():
        for value in ["1", "2", "3-5", "10-", "1,3-5,9", "4,1,3", "-2,4-"]:
            compare(["-c" + value], data + b"\n" + malformed, env=utf)
            compare(["-c" + value, "--output-delimiter=|", "--complement"], data, env=utf)
        for value in ["2", "3", "4-6", "7-8", "-8", "9-", "1-"]:
            compare(["-nb" + value], data, env=utf)
        compare(["-zc1-3"], data + b"\x00" + malformed, env=utf)
        compare(["--characters=131072"], b"a" * 131071 + "🙂".encode(), env=utf)


def inputs():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        (root / "a").write_bytes(b"first,1\nnext,2")
        (root / "b").write_bytes(b"final,3\n")
        (root / "-d,").write_bytes(b"dash file\n")
        (root / "zero").write_bytes(b"1,2,3\0a,b,c")
        (root / "empty").touch()
        for args in [["a", "-f2", "b", "-d,"], ["-f2", "-d,", "a", "-", "b", "-"],
                     ["-b1-4", "-", "a", "a", "b"], ["-b1-8", "b", "a", "-"],
                     ["-b2", "--", "-d,", "empty"], ["-b1", "empty", "empty"],
                     ["-b1", "missing", "a", "-", "b"], ["-b1", "a", ".", "b"],
                     ["-zf2", "-d,", "zero", "-", "zero"]]:
            compare(args, b"stdin,ok", cwd=folder)
    with open("/dev/full", "wb") as full:
        failed = subprocess.run(COMMAND + ["-b1"], input=b"hello", stdout=full,
                                stderr=subprocess.PIPE, env=ENV, timeout=10)
        assert failed.returncode == 1 and b"write error" in failed.stderr


def size_limit():
    record = b"x" * (16 * 1024 * 1024)
    compare(["-b16777216"], record + b"\ny\n")
    compare(["-b16777216"], record)
    compare(["-d,", "-f2"], b"first," + record[:9 * 1024 * 1024] + b",third")
    failure = subprocess.run(COMMAND + ["-b1"], input=record + b"x\n",
                             capture_output=True, env=ENV, timeout=10)
    assert failure.returncode == 1 and not failure.stdout
    assert b"16 MiB" in failure.stderr
    for args in [["-d\n", "-f1"], ["-z", "-d", "", "-f1"]]:
        invalid = subprocess.run(COMMAND + args, input=b"test", env=ENV,
                                 capture_output=True, timeout=10)
        assert invalid.returncode == 1 and not invalid.stdout and invalid.stderr
    for arg in ["--help", "--version"]:
        info = subprocess.check_output(COMMAND + [arg], env=ENV, timeout=10)
        assert b"ocut" in info


byte_cases()
lists()
fields()
whitespace()
separators()
mask_boundaries()
characters()
inputs()
size_limit()
print(f"ocut: {checks} GNU cut comparisons passed ({COMMAND[-1]})")
