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


if __name__ == "__main__":
    byte_cases()
    print(f"otail passed {cases} GNU tail comparisons on {COMMAND[-1]}")
