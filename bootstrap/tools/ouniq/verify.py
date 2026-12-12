"""Compare byte streams and process status with GNU uniq in the C locale."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

command = sys.argv[1:]
checks = 0
# GNU enables the historical +N form for POSIX.1-2008 and later.
os.environ["_POSIX2_VERSION"] = "200809"


def run(argv, data=b"", **kwargs):
    return subprocess.run(argv, input=data, capture_output=True, timeout=20, **kwargs)


def compare(data, *args):
    global checks
    oracle = run(["uniq", *args], data)
    result = run([*command, *args], data)
    assert result.returncode == oracle.returncode, (
        args, result.returncode, result.stderr, oracle.returncode, oracle.stderr
    )
    if oracle.returncode:
        assert result.stderr, args
    else:
        assert not result.stderr, (args, result.stderr)
    if result.stdout != oracle.stdout:
        pos = next((i for i, (a, b) in enumerate(zip(result.stdout, oracle.stdout)) if a != b),
                   min(len(result.stdout), len(oracle.stdout)))
        raise AssertionError((args, pos, result.stdout[pos:pos + 48], oracle.stdout[pos:pos + 48]))
    checks += 1


sample = b"\nx\nx\ny\n\n\nx\nz\nz\nz"
for args in [(), ("-d",), ("-u",), ("--repeated",), ("--unique",), ("-du",)]:
    compare(sample, *args)
    compare(b"", *args)
compare(b"\n\n\n")
compare(b"last\nlast")
compare(b"one\0two\none\0two\r\n\xff\n\xff")
compare(b"x\n" * 90000 + b"y\n" + b"x\n" * 60000, "-d")
rows = []
for size in [*range(32), 63, 64, 65, 65535, 65536, 65537, 210000]:
    x = b"x" * size
    rows.extend([x, x, b"y" + x[1:], x, x[:size // 2] + b"y" + x[size // 2 + 1:], x])
compare(b"\n".join(rows))
compare(b"\n".join(rows), "-u")
compare(sample, "-", "-")
for args in [("-c",), ("-cd",), ("-cu",), ("-dcu",), ("--count", "--repeated")]:
    compare(sample, *args)
    compare(b"", *args)
compare(b"".join((str(i).encode() + b"\n") * n for i, n in enumerate(
    [1, 2, 9, 10, 99, 100, 999, 1000, 10000, 100000, 1000000])), "-c")
compare(b"\n".join(rows), "-c")
compare((b"first\nsecond\nsecond\n") * 15000, "-c")
# Cross the seven-digit width with a single group of empty records.
compare(b"\n" * 10000000, "-c")
fields = (b"  a x\nb x\nb  x\nc\tx\n\td\tx\nfoo\nbar\n\n\t\n"
          b" a b X\na c X\na c Y\n\x0bfoo z\n\x0bbar z\nx\x00 X\ny\x00 X")
for args in [
    ("-cf1",), ("-ds", "1"), ("-cw2",), ("-w0",), ("-f", "1", "-s1", "-cw1"),
    ("-s1", "-f1", "-c"), ("-uf2",), ("--skip-fields", "1", "--check-chars=2"),
    ("--skip-fields=1", "--skip-chars=1", "--check-chars", "1", "-c"),
    ("-s+1",), ("-cf-0",), ("-w0", "-w1"), ("-s" + "9" * 100,),
    ("-f18446744073709551615",), ("-w18446744073709551616",),
]:
    compare(fields, *args)
compare((b"a value-a\n" + b"b" * 70000 + b" value-b\n") * 3, "-cf1", "-s1", "-w5")
compare(b"x\xc3\xa9\nx\xc3\xa8\nx\xc3\xa8", "-cw2")
# Numeric short options accumulate across clusters until -f resets
# them. Keep differences before, at and after the twelfth field.
many = fields + b"\n" + b"\n".join(
    b"x " * 11 + row for row in (b"a one", b"b one", b"c two", b"d TWO")
)
for args in [
    ("-0",), ("-c1",), ("-1c",), ("-1c2",), ("-1", "-c", "-2"),
    ("-1", "-f0", "-2"), ("-1", "--skip-fields=2", "-0"),
    ("-02i",), ("-1w2",), ("-1q",), ("-" + "9" * 100,),
    ("+0",), ("+01", "-c"), ("+3", "-s1"), ("-s1", "+3"),
    ("+1", "+3", "-c"), ("-1", "+2", "-iw2"), ("+" + "9" * 100,),
]:
    compare(many, *args)
compare(b"1 x ab\0a y AB\0b y cd", "-zc1i", "+2")
for args in [("-cf",), ("-s", ""), ("-w-1",), ("--skip-chars=",),
             ("--check-chars", "1x"), ("--skip-fields=1x",), ("-s1d",)]:
    compare(sample, *args)
binary = b"\x00\x00A\nB\x00a\nb\x00a\nx\x00\x00first Key\x00Second kEy\x00X"
for args in [("-z",), ("-zci",), ("-izd",), ("-izu",), ("-zciw1",),
             ("--zero-terminated", "--ignore-case", "--count")]:
    compare(binary, *args)
    compare(b"", *args)
compare(b"A\x00x\na\x00X\na\x00Y\nA\x00z", "-ic")
compare(binary.replace(b"\n", b"\t"), "-zicf1")
# GNU 9.12 includes LF in its -z field separators. Pin this case for
# hosts with older coreutils versions that only recognize tab and space.
result = run([*command, "-zcf1"], b"\nabc\x00abc\x00a\nb\x00X\nb\x00a\x0bb\x00x\x0by")
assert result.returncode == 0 and result.stdout == b"      2 \nabc\x00      2 a\nb\x00      2 a\x0bb\x00"
compare((b"AB\ncD" * 20000) + b"\x00" + (b"ab\nCd" * 20000), "-zic")
# Toggle the case bit in every byte of every lane, including punctuation
# and high bytes. Use NUL delimiters where the pair contains LF.
for delim, flags in [(10, "-ic"), (0, "-zic")]:
    pairs = []
    for i in range(256):
        if delim not in (i, i ^ 32):
            for offset in range(8):
                pairs.extend(b"a" * offset + bytes([x]) + b"B" * (7 - offset) for x in (i, i ^ 32))
    compare(bytes([delim]).join(pairs), flags)
mixed = b"1 a\n2 A\n3 b\n4 c\n5 C\n6 c\n7 d\n8 d\n9 e"
for option in ("-D", "--all-repeated", "--all-repeated=none",
               "--all-repeated=prepend", "--all-repeated=separate"):
    compare(b"", option)
    compare(sample, option)
    compare(mixed, option, "-if1")
    compare(mixed, "-uif1", option)
    compare(mixed.replace(b"\n", b"\x00"), option, "-izdf1")
    compare(b"x\ny\nz", option)
compare(b"first\n" + b"A" * 80000 + b"\n" + b"a" * 80000 + b"\n", "-Di")
compare((b"Ax\nax\nAY\naY\n" * 20000), "-i", "--all-repeated=separate")
compare(sample, "--all-repeated=prepend", "-D")
compare(sample, "-D", "--all-repeated=prepend")
for args in [("-cD",), ("-Du", "--count"), ("--all-repeated=append",), ("--all-repeated=",)]:
    compare(sample, *args)
for option in ("--group", "--group=separate", "--group=append", "--group=prepend", "--group=both"):
    for data in (b"", b"one", b"\n", b"\n\n", sample):
        compare(data, option)
    compare(mixed, option, "-if1")
    compare(mixed.replace(b"\n", b"\x00"), "-izf1", option)
    compare(binary, "-izw0", option)
compare((b"a\nA\nb\n" * 20000) + b"z", "--group=both", "-i")
compare(b"b" * 65535 + b"\n\nz", "--group=both")
compare(b"\x00" * 129 + b"x" * 63 + b"\x00" + b"y" * 64, "--group=append", "-z")
compare(sample, "--group=prepend", "--group")
compare(sample, "--group", "--group=append")
for option in ("-c", "-u", "-d", "-D", "--all-repeated=separate"):
    compare(sample, option, "--group")
    compare(sample, "--group=both", option)
compare(sample, "--group=none")
compare(sample, "--group=")
compare(b"", "--invalid")
compare(b"", "-q")
compare(b"", "one", "two", "three")
with tempfile.TemporaryDirectory() as folder:
    source = Path(folder) / "-input"
    output = Path(folder) / "out"
    source.write_bytes(sample)
    compare(b"", str(source), "-d")
    compare(b"", str(output))
    compare(b"", folder)
    expected = run(["uniq", "-u"], sample).stdout
    result = run([*command, "-u", "--", "-input", "out"], cwd=folder)
    assert (result.returncode, result.stdout, output.read_bytes()) == (0, b"", expected)
    result = run([*command, "-", str(output)], b"preserve existing file")
    assert result.returncode != 0 and output.read_bytes() == expected
    for name in ("+", "+3.txt", "+ 3", "+3", "-3"):
        (Path(folder) / name).write_bytes(sample)
        args = ["-u", *(["--"] if name in ("+3", "-3") else []), name]
        result = run([*command, *args], cwd=folder)
        assert (result.returncode, result.stdout) == (0, expected), name

# Exercise the inclusive size limit without writing a 15 MiB result.
limit = 15 * 1024 * 1024
assert run([*command, "-d"], b"a" * limit + b"\nb").returncode == 0
for suffix in (b"", b"\n"):
    result = run([*command, "-d"], b"a" * (limit + 1) + suffix)
    assert result.returncode == 1 and b"15 MiB" in result.stderr
if os.path.exists("/dev/full"):
    with open("/dev/full", "wb") as full:
        result = subprocess.run(command, input=sample, stdout=full, stderr=subprocess.PIPE, timeout=10)
    assert result.returncode == 1 and result.stderr
print(Path(command[-1]).name, checks, "GNU uniq comparisons and local boundary checks passed")
