"""Check the lint table against the actual compiler using a bundle of call sites."""
import json
from pathlib import Path
import re
import subprocess
import sys

EFFECTS = ["native", "stdin", "stdout", "args", "fs", "local", "clock", "stderr", "env", "network"]
SAMPLE = {"1": "0", "2": "false", "3": '"text"'}


def verify(temp, native, emulator, other):
    folder = Path(temp)
    entries = re.findall(r'\bbuiltin\("(\w+)", (\d+), (\d+), (\d+),|'
                         r'\binline_builtin\("(\w+)", (\d+), (\d+), (\d+)\)',
                         Path("oil.oil").read_text())
    table = Path("tools/olint/builtins.oil").read_text()
    known = set(re.findall(r'is_name\(i, "(\w+)"\)', table))
    expected = []
    typed = []
    untyped = []
    unknown = set()
    tested = set()
    for fields in entries:
        name, args, ret, caps = fields[:4] if fields[0] else fields[4:]
        if name not in known:
            # New primitives are unknown to this linter until reviewed.
            unknown.add(name)
            continue
        tested.add(name)
        effects = [key for index, key in enumerate(EFFECTS) if int(caps) & (1 << index)]
        params = "" if args == "0" else ",".join(SAMPLE[c] for c in args)
        function = f"fn probe_{name}()->unit"
        call = f"{name}({params})"
        body = "{" + (call if ret == "4" else "let v=" + call + ";") + "}"
        clause = " needs{" + ",".join(effects) + "}" if effects else ""
        typed.append(function + clause + body)
        untyped.append(function + body)
        if ret == "5":
            expected.append(("unused-result", "v", []))
        if effects:
            expected.append(("missing-effect", name, effects))
    assert tested == known - {"print", "write"}
    assert len(typed) >= 60
    path = folder / "typed.oil"
    path.write_text("\n".join(typed + ["fn main()->unit{}"]))
    subprocess.run([folder / "compiler", "check", path], check=True, timeout=15)
    source = "\n".join(untyped).encode()
    commands = [[native]]
    if emulator:
        commands.append([emulator, other])
    for cmd in commands:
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
    if unknown:
        print("Unrecognized primitives, treated conservatively", sorted(unknown))


if __name__ == "__main__":
    verify(*sys.argv[1:])
