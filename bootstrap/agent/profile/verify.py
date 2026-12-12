"""Check profile replies against the inventories and exercise the advertised drivers."""

import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import probes


def verify(binary, language, emulator=None):
    data = json.loads((HERE.parent / "builtins.json").read_bytes())
    rows = data["builtins"]
    caps = data["capabilities"]
    command = [emulator, binary] if emulator else [binary]

    def reply(args, expected, status):
        output = (json.dumps(expected, separators=(",", ":")) + "\n").encode()
        # A dynamically linked emulator may require LD_LIBRARY_PATH.
        run = subprocess.run([*command, *args], cwd=binary.parent,
                             env=None if emulator else {}, capture_output=True, timeout=5)
        if run.returncode != status or run.stderr or run.stdout != output:
            raise AssertionError((args, run.returncode, run.stderr, run.stdout, output))

    def query(*args, matches=(), error=None):
        expected = {"schema": "oil.profile.v1", "ok": error is None}
        if error:
            expected["error"] = {"code": error}
        else:
            expected.update(targets=data["targets"], capabilities=caps,
                            builtins=matches, count=len(matches))
        reply(args, expected, 2 if error else 0)

    reply(["language"], language, 0)
    query("list", matches=rows)
    names = sorted({row["name"] for row in rows})
    for name in names:
        hits = [row for row in rows if row["name"] == name]
        query("lookup", name, matches=hits)
        if name in ("print", "write"):
            if [row["aliasOf"] for row in hits] != [name + "1", name + "3"]:
                raise AssertionError(hits)

    types = sorted({row["returns"] for row in rows})
    for ret in types:
        query("returns", ret, matches=[row for row in rows if row["returns"] == ret])
    for ret in ("", "u", "U64", "result<u64,u64>", "result<option<bool>,u64>",
                "[option<bool>;1]", "result<[option<bool>;1],u64>", "unknown"):
        query("returns", ret, error="unknown_type")

    filters = {tuple(row["needs"]) for row in rows} | {(cap,) for cap in caps}
    filters.update([(), tuple(caps), ("fs", "fs"), ("stdin", "native"), ("fs", "clock")])
    for effects in sorted(filters):
        selected = set(effects)
        query("allows", *effects, matches=[r for r in rows if set(r["needs"]) <= selected])
        if effects:
            query("requires", *effects, matches=[r for r in rows if set(r["needs"]) >= selected])

    for name in ("", "ok", "err", "range", "defer", "print2", "PRINT", "packed_", '"\\\n', b"\xff",
                 "const", "array_get", "array_with", "array_set", "protocol", "option", "some", "none"):
        query("lookup", name, error="unknown_name")
    for mode in ("requires", "allows"):
        query(mode, "fs", "unknown", error="unknown_effect")
        query(mode, "", error="unknown_effect")
    for args in [(), ("lookup",), ("lookup", "len", "arg"), ("returns",), ("returns", "u64", "bool"),
                 ("list", "fs"), ("requires",), ("bad",), ("language", "fs")]:
        query(*args, error="usage")
    print(f"{binary.name} checked {len(rows)} signatures, {len(names)} names, "
          f"{len(types)} return types, {len(filters)} effect sets and errors")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=Path, help="Linux seed for the current CPU")
    parser.add_argument("--guest-seed", type=Path, help="Linux seed for the other CPU when testing with QEMU")
    parser.add_argument("--rust", type=Path, help="Require Rust CLI probes with this binary")
    args = parser.parse_args()
    if platform.machine() == "x86_64":
        target, emulator = "linux-arm64", os.environ.get("QEMU_AARCH64")
    else:
        target, emulator = "linux-x64", os.environ.get("QEMU_X86_64")
    if args.guest_seed and not emulator:
        parser.error("--guest-seed requires QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    seed = args.seed.resolve()
    subprocess.run([sys.executable, HERE / "generate.py", "--check"], check=True)
    language = json.loads((HERE / "language.json").read_bytes())
    with tempfile.TemporaryDirectory() as folder:
        binary = Path(folder).resolve() / "profile-host"
        build = [seed, "build", "--must-use", "--strict-borrows", HERE / "profile.oil", "-o"]
        subprocess.run([*build, binary], check=True, timeout=15)
        verify(binary, language)
        if emulator:
            cross = binary.with_name(f"profile-{target}")
            subprocess.run([*build, cross, "--target", target], check=True, timeout=15)
            verify(cross, language, emulator)
        probes.verify(language, binary.parent, seed, target, emulator, args.rust, args.guest_seed)
