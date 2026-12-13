"""Check the lint table against the actual compiler using a bundle of call sites."""
import json
from pathlib import Path
import subprocess
import sys

from catalogue import synchronize

RETURNS = {1: "u64", 2: "bool", 3: "bytes", 5: "result", 6: "slice", 8: "i64"}
SAMPLE = {"1": "0", "2": "false", "3": '"text"', "6": "packed_slice(0,0)", "8": "-1"}


def verify(temp, native, emulator, other):
    folder = Path(temp)
    capabilities, entries = synchronize()
    expected = []
    registered = []
    rejected = []
    typed = []
    untyped = []
    for name, args, ret, caps in entries.values():
        effects = [key for bit, key in capabilities.items() if caps & bit]
        params = "" if args == "0" else ",".join(SAMPLE[c] for c in args)
        function = f"fn probe_{name}()->unit"
        call = f"{name}({params})"
        body = "{" + (call if ret == 4 else "let v=" + call + ";") + "}"
        declared = body if ret == 4 else body.replace("let v=", f"let v:{RETURNS[ret]}=")
        clause = " needs{" + ",".join(effects) + "}" if effects else ""
        typed.append(function + clause + declared)
        untyped.append(function + body)
        registered.append(function + clause + "{on_exit " + call + ";}")
        if ret != 4 or name == "process_exit":
            rejected.append(name)
        if ret == 5:
            expected.append(("unused-result", "v", []))
        if effects:
            expected.append(("missing-effect", name, effects))
    path = folder / "typed.oil"
    path.write_text("\n".join(typed + ["fn main()->unit{}"]))
    subprocess.run([folder / "compiler", "check", path], check=True, timeout=15)
    source = "\n".join(untyped).encode()
    commands = [[native]]
    if emulator:
        commands.append([emulator, other])
    for cmd in commands:
        cleanups = "\n".join(registered).encode()
        run = subprocess.run([*cmd, "--only", "invalid-cleanup"], input=cleanups, capture_output=True, timeout=15)
        assert run.returncode == 1 and not run.stderr
        rows = json.loads(run.stdout)["diagnostics"]
        assert [cleanups[x["byte"]:x["endByte"]].decode() for x in rows] == rejected
        run = subprocess.run([*cmd, "--strict"], input=source, capture_output=True, timeout=15)
        assert run.returncode == 1 and not run.stderr
        rows = json.loads(run.stdout)["diagnostics"]
        actual = [(x["code"], source[x["byte"]:x["endByte"]].decode(), x.get("missing", [])) for x in rows]
        # Strict checks treat best-effort stderr separately.
        actual = [("unused-result" if k == "unchecked-diagnostic" else k, v, e) for k, v, e in actual]
        assert len(actual) == len(expected), (len(actual), len(expected))
        for found, wanted in zip(actual, expected):
            assert found == wanted, (found, wanted)
    print(f"Verified {len(typed)} compiler primitive signatures, effects and result dispositions")


if __name__ == "__main__":
    verify(*sys.argv[1:])
