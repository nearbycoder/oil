"""Compare the standalone executable with GNU cut on byte streams."""
import os
import random
import subprocess
import sys

COMMAND = sys.argv[1:]
ENV = {**os.environ, "LC_ALL": "C"}
checks = 0


def compare(args, data=b"1234567890\n"):
    global checks
    ref, got = (subprocess.run(cmd + args, input=data, capture_output=True,
                               env=ENV, timeout=10)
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
    for args in [[], ["-b"], ["-b1", "-b2"]]:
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


def size_limit():
    record = b"x" * (16 * 1024 * 1024)
    compare(["-b16777216"], record + b"\ny\n")
    failure = subprocess.run(COMMAND + ["-b1"], input=record + b"x\n",
                             capture_output=True, env=ENV, timeout=10)
    assert failure.returncode == 1 and not failure.stdout
    assert b"16 MiB" in failure.stderr


byte_cases()
lists()
fields()
separators()
mask_boundaries()
size_limit()
print(f"ocut: {checks} GNU cut comparisons passed ({COMMAND[-1]})")
