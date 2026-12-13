"""Exercise both Linux decoders, including on a different compiler build."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path[:0] = [str(BOOT / "tests"), str(BOOT)]
from agent.verify import probe
from generics.verify import hosts
from targets.check_elf import check_elf


SOURCE = BOOT / "oil.oil"
ORACLE = json.loads((BOOT / "agent/builtins.json").read_bytes())
LIMITS = dict(sourceBytes=4194304, tokenSlots=1048576, functions=16384, imageBytes=16777216,
              importFiles=2048, importPathBytes=4095, mapInputs=2048, constants=2048,
              argumentWords=16, localSlots=64, signatureRanges=8192, records=256,
              recordFields=8, enumVariants=8, typeParameters=4, constantDepth=512)
FLAGS = ["--strict-borrows", "--must-use"]


def seed(target):
    return BOOT / "seeds" / f"oil-{target}"


def run(command, status=0, **kwargs):
    p = subprocess.run(command, capture_output=True, timeout=30, **kwargs)
    assert p.returncode == status and not p.stderr, (command, p.returncode, p.stderr, p.stdout[:600])
    return p.stdout


def request(tool, *args, error=None):
    # Run against non-executable copies, from a directory with no sources or oracle.
    env = {k: os.environ[k] for k in ("LD_LIBRARY_PATH",) if k in os.environ}
    raw = run([*tool, *args], 2 if error else 0, cwd=tool[-1].parent, env=env)
    result = json.loads(raw)
    assert raw == (json.dumps(result, separators=(",", ":")) + "\n").encode(), raw
    if error:
        assert result == dict(schema="oil.describe.v1", ok=False, error=dict(code=error)), result
    return result


def queries(tool, image, target):
    rows = ORACLE["builtins"]
    caps = ORACLE["capabilities"]
    info = dict(schema="oil.describe.v1", ok=True, target=target, targets=ORACLE["targets"],
                capabilities=caps, registered=sum("aliasOf" not in r for r in rows),
                signatures=len(rows), limits=LIMITS)

    def check(*args, matches):
        expected = dict(info, builtins=matches, count=len(matches))
        data = request(tool, image, *args)
        # Include key order in the stable wire format.
        assert json.dumps(data) == json.dumps(expected), (args, data)
        return data

    assert request(tool, image, "info") == info
    actual = check(matches=rows)
    check("list", matches=rows)
    for key in sorted({r["name"] for r in rows}):
        check("lookup", key, matches=[r for r in rows if r["name"] == key])
    for name in sorted({r["returns"] for r in rows}):
        check("returns", name, matches=[r for r in rows if r["returns"] == name])
    for types in sorted({tuple(r["args"]) for r in rows} | {("result",), ("bytes", "slice")}):
        check("accepts", *types, matches=[r for r in rows if tuple(r["args"]) == types])
    filters = {tuple(r["needs"]) for r in rows} | {(c,) for c in caps}
    filters.update([(), tuple(caps), ("fs", "fs"), ("stdin", "native"), ("clock", "fs")])
    for effects in sorted(filters):
        check("allows", *effects, matches=[r for r in rows if set(r["needs"]) <= set(effects)])
        if effects:
            check("requires", *effects, matches=[r for r in rows if set(r["needs"]) >= set(effects)])
    for key in ("", "PRINT", "print2", "ok", "err", "range", "defer", "arg" * 100, b'\xff"\n'):
        request(tool, image, "lookup", key, error="unknown_name")
    for mode in ("requires", "allows", "accepts", "returns"):
        for key in ("", "unknown", b"\xff"):
            request(tool, image, mode, key,
                    error="unknown_effect" if mode in ("allows", "requires") else "unknown_type")
    for args in (("bad",), ("requires",), ("list", "fs"), ("lookup",), ("info", "x"),
                 ("returns", "u64", "bool"), ("accepts", "u64", "bool", "slice", "u64")):
        request(tool, image, *args, error="usage")
    return actual


def contracts(compiler, data, path):
    # Ask the actual compiler to type check each extracted signature. No
    # generated program is ever executed. Check one missing effect per body.
    def check(snippets, errors):
        path.write_text("\n".join([*snippets, "fn main()->unit{}"]))
        report = json.loads(run([*compiler, "check", "--json", "--all", *FLAGS, path],
                                2 if errors else 0))
        assert [d["code"] for d in report["diagnostics"]] == errors, report
        return report

    rows = data["builtins"]
    report = check([probe(i, r) for i, r in enumerate(rows)], [])
    assert report["tokenSlots"] - report["tokens"] - 1 == data["registered"]
    # Signed values use the existing unsigned output registrations.
    check(["fn signed(x:i64)->unit needs{stdout}{write(x);print(x)}"], [])
    missing = [(r, c) for r in rows for c in r["needs"]]
    for i in range(0, len(missing), 32):
        batch = [probe(j, r, c) for j, (r, c) in enumerate(missing[i:i + 32])]
        check(batch, ["effect"] * len(batch))
    check(["fn bad()->unit needs{native,stdin}{let unread=packed_read(0,1);}"],
          ["discarded-result"])
    limit = data["limits"]["sourceBytes"]
    path.write_bytes(b"fn main()->unit{}".ljust(limit))
    args = [*compiler, "check", "--json", path]
    assert json.loads(run(args))["sourceBytes"] == limit
    with path.open("ab") as f:
        f.write(b" ")
    issue, = json.loads(run(args, 2))["diagnostics"]
    assert issue["byte"] == limit and issue["message"] == "invalid or oversized source", issue
    print(f"{compiler[-1].name} checked {len(rows)} signatures, {len(missing)} missing effects, "
          f"--must-use and {limit}-byte source limit")


def changed_compiler(tmp, compiler, target):
    # Move the code and grow the table itself. Also change
    # a capability spelling, an inline effect and two independent limits.
    text = SOURCE.read_text()
    for before, after in [
        ("let limit = 4194304;", "let limit = 32768;"),
        ("if next > 1048576", "if next > 980000"),
        ('if eat("env") {', 'if eat("context") {'),
        ('inline_builtin("wrap_add", 11, 1, 0);',
         'inline_builtin("wrap_add", 11, 1, 2);\n'
         '    builtin("probe_contract", 32, 5, 257, "31c0", "000080d2");'),
    ]:
        assert text.count(before) == 1
        text = text.replace(before, after)
    changed = tmp / "changed.oil"
    changed.write_text(text)
    image = tmp / f"changed-{target}"
    run([compiler, "build", changed, "-o", image, "--target", target])
    return image


def legacy_dispatch(tmp, compiler, target, *, signed=False):
    # Exercise both previous scalar writers without requiring Git history.
    text = SOURCE.read_text()
    for name in ("cell_i64", "put_cell_i64"):
        line, = [s for s in text.splitlines(True) if f'inline_builtin("{name}",' in s]
        text = text.replace(line, "")
    array = '    if is_fixed_array(t) { write("[u64;"); write(sub(t, 20)); write("]") }\n'
    assert text.count(array) == 1
    text = text.replace(array, '')
    select = 'output_descriptor(sig == 3, is_at(t, "print"))'
    assert text.count(select) == 1
    text = text.replace(select,
        'if is_at(t, "print") { by_label(if sig == 1 { "print1" } else { "print3" }) } '
        'else { by_label(if sig == 1 { "write1" } else { "write3" }) }')
    for before, after in [] if signed else [
        ('    if t == 8 { write("i64") };\n', ''),
        ('        if f(3) == 8 {\n            if !registering_cleanup() { signed_output() };\n            save(3, 1)\n        };\n', ''),
        ('reject_body("expected bytes or u64 or i64", at)', 'reject_body("expected bytes or u64", at)'),
        ('must(sig == 1 || sig == 3, "expected bytes or u64 or i64")',
         'must(sig == 1 || sig == 3, "expected bytes or u64")'),
    ]:
        assert text.count(before) == 1
        text = text.replace(before, after)
    source = tmp / "legacy.oil"
    source.write_text(text)
    image = tmp / f"legacy-{target}-{signed}"
    run([compiler, "build", source, "-o", image, "--target", target])
    return image


def changes(tool, image, target):
    actual = request(tool, image)
    assert actual["target"] == target
    assert actual["limits"] == dict(LIMITS, sourceBytes=32768, tokenSlots=980000)
    assert actual["registered"] == sum("aliasOf" not in r for r in ORACLE["builtins"]) + 1
    row = dict(name="probe_contract", args=["bytes", "bool"], returns="result", needs=["native", "context"])
    assert request(tool, image, "lookup", row["name"])["builtins"] == [row]
    assert request(tool, image, "lookup", "wrap_add")["builtins"][0]["needs"] == ["stdin"]
    assert row in request(tool, image, "requires", "context")["builtins"]
    request(tool, image, "allows", "env", error="unknown_effect")
    return actual


def malformed(tool, image):
    bad = image.with_name("damaged")
    original = image.read_bytes()

    def reject(data, error="unsupported_compiler"):
        bad.write_bytes(data)
        request(tool, bad, "lookup", "len", error=error)

    for data in (b"", b"\x7fELF", original[:-1], original + b"\0", b"!" + original[1:],
                 original[:18] + b"\0\0" + original[20:]):
        reject(data, "invalid_image")
    for before, after in [
        (b"local_connect", b'local_"onnect'),    # bad name
        (b"wrap_sub\0", b"wrap_add\0"),          # duplicate registration
        (b"stdin\0", b"stdi!\0"),                # malformed capability
        (b"expected bytes or u64", b"expected bytes or u32"),
        (b"too many map inputs", b"too many bad inputs"),
    ]:
        assert len(before) == len(after) and before in original
        reject(original.replace(before, after, 1))
    signed = b"expected bytes or u64 or i64"
    if signed in original:
        # A matching prefix is insufficient. Check the signed suffix and
        # the corresponding guarded scalar write independently.
        reject(original.replace(signed, b"expected bytes or u64 or i32", 1))
        pos = original.rindex(b"i64\0", 0, original.index(b"borrow slice\0"))
        reject(original[:pos] + b"i32" + original[pos + 3:])
    # Damage the jump over a name inside a group and the address load
    # after another one. A partial inventory must never be published.
    for pos in (original.index(b"packed_read\0") - 1,
                (original.index(b"packed_get\0") + len("packed_get") + 4) & ~3):
        reject(original[:pos] + bytes([original[pos] ^ 128]) + original[pos + 1:])
    arm = original[18] == 183
    if original.count(signed) == 2:
        # Corrupt the actual shared selector. The old table still has
        # valid labels, so a reader must follow the call to catch this.
        site = original.index(signed)
        label = original.rindex(b"print3\0", 0, site)
        reject(original[:label] + b"print1" + original[label + 6:])
        retest = original.index(b"print\0", site)
        call = retest + (32 if arm else 24)
        assert (original[call + 3] >> 2 == 37 if arm else original[call] == 232)
        reject(original[:call] + bytes(4) + original[call + 4:])
    if b"[u64;\0" in original:
        reject(original.replace(b"[u64;\0", b"[u32;\0", 1))
        # Changing the guard or the width bias must not silently fall
        # back to the earlier scalar-only printer.
        label = original.index(b"[u64;\0")
        for start, stop, x64, arm64 in [
            (0, label, "488b45104883f8150f93c0", "a00b40f91f5400f1e0379f9a"),
            (label, label + 96, "488b45104883e81450", "a00b40f9005000d1e00f1ff8"),
        ]:
            sequence = bytes.fromhex(arm64 if arm else x64)
            pos = original.index(sequence, start, stop) + (5 if arm else 7)
            reject(original[:pos] + bytes([original[pos] ^ 4]) + original[pos + 1:])
    # Retain well-formed instructions but supply a bad parameter digit,
    # unknown result code and unassigned capability bit in turn.
    load = (original.index(b"packed_get\0") + len("packed_get") + 4) & ~3
    for i, value in enumerate((7, 9, 1024)):
        pos = load + (12 + 8 * i if arm else 7 + 6 * i)
        operand = 0xd2800000 | (value << 5) if arm else value
        reject(original[:pos] + operand.to_bytes(4, "little") + original[pos + 4:])


def verify(tmp):
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == ORACLE["sourceSha256"]
    runners, targets = hosts()
    native = next(host for host, runner in runners.items() if not runner)
    output = tmp / "standalone"
    output.mkdir()
    copies, changed, legacy, signed, binaries = {}, {}, {}, {}, {}
    for target in targets:
        copies[target] = output / f"copy {len(copies)}"
        copies[target].write_bytes(seed(target).read_bytes())
        copies[target].chmod(0o400)
        changed[target] = changed_compiler(tmp, seed(native), target)
        legacy[target] = legacy_dispatch(tmp, seed(native), target)
        signed[target] = legacy_dispatch(tmp, seed(native), target, signed=True)
        binaries[target] = output / f"odescribe-{target}"
        run([HERE / "build.sh", binaries[target], target],
            env=dict(os.environ, OIL_SEED=str(seed(native))))
        check_elf(binaries[target].read_bytes(), target)
        maps = []
        for host, runner in runners.items():
            compiler = [*runner, seed(host)]
            other = tmp / f"{host}-{target}"
            side = other.with_suffix(".map")
            run([*compiler, "build", "--map", side, *FLAGS, HERE / "main.oil", "-o", other,
                 "--target", target])
            assert other.read_bytes() == binaries[target].read_bytes()
            maps.append(side.read_bytes())
        assert len(set(maps)) == 1

    for host, runner in runners.items():
        tool = [*runner, binaries[host]]
        compiler = [*runner, seed(host)]
        report = json.loads(run([*compiler, "check", "--json", *FLAGS, HERE / "main.oil"]))
        assert report["imageBytes"] == binaries[host].stat().st_size
        request(tool, error="usage")
        request(tool, output / "missing", error="io")
        request(tool, binaries[host], error="unsupported_compiler")
        large = output / "oversize"
        with large.open("wb") as f:
            f.truncate(16777217)
        request(tool, large, error="image_too_large")
        for target in targets:
            data = queries(tool, copies[target], target)
            rows = [r for r in data["builtins"] if r["name"] not in ("cell_i64", "put_cell_i64")]
            old = dict(data, builtins=rows, count=len(rows), signatures=len(rows), registered=data["registered"] - 2)
            assert request(tool, legacy[target]) == old
            assert request(tool, signed[target]) == old
            request(tool, legacy[target], "returns", "i64", error="unknown_type")
            assert request(tool, signed[target], "returns", "i64")["count"] == 0
            modified = changes(tool, changed[target], target)
            malformed(tool, copies[target])
            malformed(tool, legacy[target])
            if host == target:
                contracts(compiler, data, tmp / "probe.oil")
                contracts([*runner, changed[target]], modified, tmp / "probe.oil")
            print(f"{host} reader verified {target} queries, three type printers, changed build and malformed images")
    if len(runners) != len(targets):
        print("Both decoders ran. Set QEMU_AARCH64 or QEMU_X86_64 for second-host execution.")


if __name__ == "__main__":
    if not sys.platform.startswith("linux"):
        raise SystemExit("Need Linux x64 or ARM64")
    with tempfile.TemporaryDirectory() as directory:
        verify(Path(directory))
