"""Build both Linux targets, test the API and compare with a byte-string model."""

import itertools
import json
import os
import platform
import random
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
BOOT = HERE.parents[1]
TARGETS = {"linux-x64": "QEMU_X86_64", "linux-arm64": "QEMU_AARCH64"}
LIB = ["options.oil", "search.oil", "fold.oil"]
PROGRAMS = {
    "ofmt": [BOOT / "tools/ofmt" / f"{p}.oil" for p in ("io", "lex", "groups", "layout", "main")],
    "contracts": [*LIB, "tests/contracts.oil"],
    "probe": ["search.oil", "fold.oil", "tests/probe.oil"],
    "digits": [*LIB, "../ascii.oil", "examples/digits.oil"],
    "alnum": ["fold.oil", "../ascii.oil", "examples/alnum.oil"],
}
STRICT = "--strict-borrows"
MASK = (1 << 64) - 1


def run(command, data=b"", status=0):
    result = subprocess.run(command, cwd=HERE, input=data, capture_output=True, timeout=20)
    if result.returncode != status:
        raise AssertionError((command, result.returncode, result.stdout[:512], result.stderr[:512]))
    return result


def rejections(compiler, tmp):
    helpers = """
        fn id(n:u64)->u64{n}
        fn test(n:u64)->bool{n==0}
        fn narrow(n:u8)->bool{n==0}
        fn effect(n:u64)->u64 needs{native}{n}
    """
    alias = "cannot pass borrowed source to mutable parameter"
    bad = tmp / "caller.oil"
    image = tmp / "rejected"
    for call, message in [
        ("iter_map_u64(some(0),effect)", "callback must be pure"),
        ("iter_map_u64(none,test)", "callback type mismatch"),
        ("iter_map_u64(some(false),id)", "option argument mismatch"),
        ("iter_validate_u64(none,test,1,false)", "type argument mismatch"),
        ("iter_count(s,narrow)", "callback requires unrestricted parameters"),
        ("iter_fold(s,0,id)", "callback type mismatch"),
        ("iter_find(s,test)", "missing effect"),
        ("iter_map_in_place(view,id)", "borrowed slice requires borrow parameter"),
        ("iter_map_in_place(s,id)", alias),
        ("iter_filter_map_in_place(subslice(s,1,1),test,id)", alias),
        ("iter_classify(s,test,IterCases(s,s,s,s))", alias),
    ]:
        effects = "" if message == "missing effect" else "needs{native}"
        loan = "borrow view=subslice(s,0,1);" if "in_place" in call else ""
        bad.write_text(helpers + f"""
            fn main()->unit {effects} {{
                let s=packed_slice(0,4);
                {loan}
                let r={call};
            }}
        """)
        args = [*LIB, bad]
        if message == alias:
            run([*compiler, "check", *args])  # Strict mode must add this protection.
        checked = run([*compiler, "check", STRICT, "--json", *args], status=2)
        issue, = json.loads(checked.stdout)["diagnostics"]
        assert issue["message"] == message and issue["file"] == str(bad), (call, issue)
        for target in TARGETS:
            failed = run([*compiler, "build", STRICT, *args, "-o", image, "--target", target], status=2)
            assert message.encode() in failed.stderr and not image.exists(), (call, failed.stderr)


def samples():
    for length in range(7):
        for values in itertools.product((0, 1, 254, 255), repeat=length):
            yield bytes(values)
    for byte in range(256):
        yield bytes([byte])
    # Exercise both sides of each doubling boundary, including no match.
    for power in range(3, 14):
        for length in ((1 << power) - 1, 1 << power, (1 << power) + 1):
            yield b"\xff" * length
            yield b"\x01" * (length - 1) + b"\x00"
            yield b"\x00" * (length - 1) + b"\xff"
    rng = random.Random(255)
    for _ in range(128):
        yield bytes(rng.randrange(256) for _ in range(rng.randrange(7, 512)))


def digest(values):
    acc = MASK
    for n in values:
        acc = (acc * 257 + n) & MASK
    return acc


def expected(data):
    selected = [i for i, n in enumerate(data) if n % 2 == 0]
    count = len(selected)
    first = (selected[0], data[selected[0]]) if selected else ("-", "-")
    if not data:
        kind = "empty"
    elif not selected:
        kind = "none"
    else:
        kind = "all" if count == len(data) else "mixed"
    filtered = digest(data[i] | (1 << 63) for i in selected)
    compacted = bytes(data[i] ^ 255 for i in selected) + data[count:]
    fields = (
        *first, int(count > 0), int(count == len(data)), kind, count, digest(data),
        filtered, count, digest(compacted), len(data), digest(n ^ 255 for n in compacted),
    )
    return " ".join(map(str, fields)).encode()


def exercise(programs, cases):
    for path in sorted(HERE.rglob("*.oil")):
        try:
            run([*programs["ofmt"], "--check", "--json"], path.read_bytes())
        except AssertionError as error:
            raise AssertionError(f"ofmt rejected {path}") from error
    # A callback invoked on a forbidden input loops in the contract tests.
    contracts = run(programs["contracts"])
    assert not contracts.stdout and not contracts.stderr
    frames = b"".join(len(data).to_bytes(2, "little") + data for data in cases)
    lines = run(programs["probe"], frames).stdout.splitlines()
    assert len(lines) == len(cases), (len(lines), len(cases))
    for data, actual in zip(cases, lines):
        wanted = expected(data)
        assert actual == wanted, (len(data), data[:32], actual, wanted)

    for label, kind, first, total in [
        ("v0.2-15", "mixed", "first digit 0", 8),
        ("9" * 256, "digits only", "first digit 9", 2304),
        ("oil", "no digits", "no first digit", 0),
        ("", "empty", "no first digit", 0),
    ]:
        good = run([*programs["digits"], label])
        assert good.stdout == f"{kind}\n{first}\ndigit sum {total}\n".encode() and not good.stderr
    for args, diagnostic in [([], b"usage: digits LABEL\n"), (["x" * 257], b"label exceeds 256 bytes\n")]:
        bad = run([*programs["digits"], *args], status=2)
        assert bad.stderr == diagnostic and not bad.stdout
    stream = b"!" * 4096 + bytes(range(256)) * 32 + b"OiL-0.2"
    wanted = bytes(b for b in stream.lower() if bytes([b]).isalnum())
    assert run(programs["alnum"], stream).stdout == wanted


def verify(tmp):
    host = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}[platform.machine()]
    guest, = TARGETS.keys() - {host}
    runners = {host: []}
    emulator = os.environ.get(TARGETS[guest])
    if emulator:
        runners[guest] = [emulator]
    binaries = {target: {} for target in TARGETS}
    for cpu, runner in runners.items():
        compiler = [*runner, BOOT / "seeds" / f"oil-{cpu}"]
        rejections(compiler, tmp)
        for name, sources in PROGRAMS.items():
            run([*compiler, "check", STRICT, *sources])
            for target, programs in binaries.items():
                image = tmp / f"{name}-{target}-from-{cpu}"
                run([*compiler, "build", STRICT, *sources, "-o", image, "--target", target])
                if cpu == host:
                    programs[name] = image
                else:
                    assert image.read_bytes() == programs[name].read_bytes(), (name, target)
    cases = list(samples())
    for cpu, runner in runners.items():
        exercise({name: [*runner, path] for name, path in binaries[cpu].items()}, cases)
        print(f"{cpu} passed formatting, strict contracts, {len(cases):,} binary inputs and examples.")
    if emulator:
        print("Both seeds produced byte-identical images for each target.")
    else:
        print(f"Also built {guest}. Set {TARGETS[guest]} to run it and compare both seeds.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory))
