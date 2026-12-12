"""Compare raw output and exit status against the installed GNU tail."""
import os
import subprocess
import sys

COMMAND = sys.argv[1:]
ENV = dict(os.environ, LC_ALL="C")
ENV.pop("POSIXLY_CORRECT", None)
cases = 0


def run(command, args, data):
    return subprocess.run([*command, *args], input=data, capture_output=True,
                          timeout=15, env=ENV)


def check(args, data=b"", status=0):
    global cases
    reference = run(["tail"], args, data)
    actual = run(COMMAND, args, data)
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
    print(f"otail passed {cases} GNU tail comparisons on {COMMAND[-1]}")
