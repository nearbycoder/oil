"""Exercise the framed protocol against independent, fresh seed checks."""
import json
import random
import select
import struct
import subprocess
import sys
import tempfile
from pathlib import Path


TINY = b"fn main()->unit{}"
GENERIC = b"record A<T>(x:T);fn main()->unit{let a:A<bool>=A(true);}"
GUARDED = (b"enum A{B(bool),N(u64)}fn main()->unit{let a:A=A.B(true);let x=match a{"
           b"A.B(b) if b {1} A.N(n) {n} A.B(b) {0}};}")
UNCOVERED = b"enum A{B(bool)}fn main()->unit{let x=match A.B(true){A.B(b) if b {1}};}"
FORWARD = b"fn main()->unit{foo()}fn foo()->unit{}"
UNKNOWN = b"fn main()->unit{foo()}"
USER_RESET = b"fn restart_check()->unit{}fn main()->unit{restart_check()}"
UNKNOWN_RESET = b"fn main()->unit{restart_check()}"
TWO_ERRORS = b"fn f()->unit{let x=bad;}fn main()->unit{let y=wrong;}"
VALID = [
    TINY,
    b"// no trailing LF\nfn main()->unit{}//",
    b"fn main()->unit needs{stdout}{print(7)}",
    b"fn main()->unit needs{native}{process_exit(2)}",
    b"fn main()->unit{let x=pixel_capacity();}",
    b"fn f(x:u8)->u16{x}fn main()->unit{let a=f(255);}",
    b"fn f(x:u64)->u64{x}fn main()->unit{let a=f(70000);}",
    GENERIC,
    GUARDED,
    b"enum A{B(bool)}fn main()->unit{let a:A=A.B(true);}",
    b"record A(n:u8);fn main()->unit{let a=A(1);}",
    b"enum A{B(bool)}fn main()->unit{let a=A.B(false);}",
    b"fn act(x:u64,b:bool)->result{ok(x)}fn main()->unit{let a=defer(act,1);}",
    FORWARD,
    USER_RESET,
    b'fn main()->unit{let a="' + b"a" * 64000 + b'";}',
    TINY.ljust(65536),
    (b"fn main()->unit{let x=f0();}" + b"".join(
        f"fn f{i}()->u64{{wrap_add(f{i+1}(),1)}}".encode() for i in range(256)
    ) + b"fn f256()->u64{1}"),
]
INVALID = [
    b"",
    UNKNOWN,
    UNKNOWN_RESET,
    UNCOVERED,
    TWO_ERRORS,
    b"fn main()->unit{let a=A(1);}",
    b"fn f(x:u8)->u16{x}fn main()->unit{let a=f(256);}",
    b"fn main()->unit{let x=1/0;}",
    b"fn main()->unit{print(3)}",
    b"fn main()->unit{let x=missing;}",
    b"fn main()->unit{let x=18446744073709551616;}",
    b"fn main()->unit{foo()}fn foo()->unit{main()}",
    TINY * 2,
    b'fn main()->unit{let x="unterminated',
    b"\n" * 65530 + b"fn abc",
    b"\0" + b"x" * 65535,
    b'"' + b"x" * 65535,
]


def frame(data):
    return struct.pack("<I", len(data)) + data


def execute(argv, data=b"", status=0):
    proc = subprocess.run(argv, input=data, capture_output=True, timeout=30)
    assert proc.returncode == status, (argv, proc.returncode, proc.stderr, proc.stdout[:300])
    return proc


def verify(folder, app, seed):
    label = folder / 'unit "λ".oil'
    oracle = {}
    for source in VALID + INVALID:
        label.write_bytes(source)
        expected = source in VALID
        proc = execute([*seed, "check", "--json", label], status=0 if expected else 2)
        assert not proc.stderr and json.loads(proc.stdout)["ok"] == expected, proc
        oracle[source] = proc.stdout
    label.unlink()

    # Exercise both successful resets and full restarts, including repeated
    # names with different parameter constraints, layouts and dependencies.
    rng = random.Random(5298)
    requests = []
    for _ in range(5):
        requests += rng.sample(VALID, len(VALID))
        requests += rng.sample(VALID + INVALID, len(oracle))
    # Exercise specific transitions even if the fixture lists change.
    # Reuse a generic record slot for an enum and recover from a pending
    # guard. A name declared in one frame must be unknown in the next.
    requests += [GENERIC, GUARDED, UNCOVERED, GUARDED, TWO_ERRORS, TINY] * 10
    requests += [FORWARD, UNKNOWN, USER_RESET, UNKNOWN_RESET, TINY] * 100
    proc = execute([*app, label], b"".join(map(frame, requests)))
    assert not proc.stderr
    for i, (source, line) in enumerate(zip(requests, proc.stdout.splitlines(True), strict=True)):
        assert line == oracle[source], (i, source[:40], line, oracle[source])

    # A real sibling must never be loaded, even when the label is a path.
    (folder / "helper.oil").write_bytes(b"fn helper()->unit{}")
    blocked = [b"use helper;fn main()->unit{helper()}", b"model X{}"]
    proc = execute([*app, label], b"".join(map(frame, blocked + [TINY])))
    first, second, last = proc.stdout.splitlines(True)
    assert not proc.stderr and last == oracle[TINY]
    for line, feature in [(first, "imports"), (second, "models")]:
        issue = json.loads(line)["diagnostics"][0]
        assert issue["message"] == "ocheck does not support " + feature and issue["byte"] == 0

    # Wait for each response without closing stdin. Split headers and
    # bodies across writes to exercise a long-lived, interactive client.
    with subprocess.Popen(app, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as child:
        try:
            for source in [TINY, b"", FORWARD, UNKNOWN, TINY]:
                for byte in frame(source):
                    child.stdin.write(bytes([byte]))
                    child.stdin.flush()
                assert select.select([child.stdout], [], [], 10)[0]
                line = child.stdout.readline()
                assert line == oracle[source].replace(
                    json.dumps(str(label), ensure_ascii=False).encode(), b'"<stdin>"'
                ), line
            child.stdin.close()
            assert child.wait(timeout=10) == 0 and not child.stdout.read() and not child.stderr.read()
        finally:
            if child.poll() is None:
                child.kill()

    assert not execute(app).stdout
    for suffix, error in [
        (b"\0", b"truncated request header 0"),
        (b"\0" * 3, b"truncated request header 0"),
        (frame(TINY)[:-1], f"truncated request body {len(TINY)-1}".encode()),
        (struct.pack("<I", 65537), b"request exceeds 65536 bytes 65537"),
        (b"\xff" * 4, b"request exceeds 65536 bytes 4294967295"),
    ]:
        proc = execute(app, frame(TINY) + suffix, status=2)
        assert proc.stdout == oracle[TINY] and proc.stderr == error + b"\n", proc
    assert execute([*app, "build", "x"], status=2).stderr.startswith(b"usage:")
    print(f"{Path(app[-1]).name} passed {len(requests)} consecutive seed comparisons and protocol checks")


if __name__ == "__main__":
    image, compiler, *runner = sys.argv[1:]
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp), [*runner, image], [*runner, compiler])
