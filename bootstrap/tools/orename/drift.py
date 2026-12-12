"""Only invoked from verify.py's private copy in place of oproject."""

import json
import os
from pathlib import Path
import subprocess
import sys


real = Path(__file__).resolve().parents[1] / "oproject/real"
app = Path(sys.argv[2]).resolve()
assert app.parent.name.startswith("orename.") and app.name in ("a", "b")
attack = os.environ["DRIFT"]
if sys.argv[1] == "lock":
    print(subprocess.check_output([real, *sys.argv[1:]]).decode(), end="")
    if attack == "lock":
        print()
    sys.exit(0)

assert sys.argv[1] == "test" and sys.argv[3:6] == ["--locked", "--timeout", "5"]
candidate = app.name == "b"
assert candidate == ("--baseline" in sys.argv)
if candidate:
    source = app / "src/main.oil"
    body = source.read_bytes()
    if attack == "add":
        body += b"\nfn test_extra()->bool{true}\n"
    if attack in ("remove", "move"):
        body, test = body.split(b"fn test_other")
        if attack == "move":
            with (app / "src/adjust.oil").open("ab") as out:
                out.write(b"\nfn test_other" + test)
    if attack == "fail":
        body = body.replace(b"other.value == 1", b"false")
    if attack == "image":
        body = body.replace(b'print("s.value")', b'print("changed")')
    if attack == "drift":
        body += b"\n// invisible to tests and machine code\n"
    source.write_bytes(body)
    (app / "Oil.lock").write_bytes(subprocess.check_output([real, "lock", app]))

p = subprocess.run([real, *sys.argv[1:]], capture_output=True)
data = json.loads(p.stdout)
if candidate and attack in ("move", "remove"):
    assert p.returncode == 1 and data["stage"] == "baseline" and data["baseline"]["missing"]
elif candidate and attack == "fail":
    assert p.returncode == 1 and data["suite"]["failed"] == 1
else:
    assert p.returncode == 0 and data["ok"]
if candidate:
    if attack == "add":
        assert data["baseline"]["ok"] and len(data["baseline"]["added"]) == 1
    if attack == "name":
        data["suite"]["tests"][0]["name"] = "test_other"
    if attack == "position":
        data["suite"]["tests"][-1]["byte"] -= 1
    if attack == "file":
        data["suite"]["tests"][-1]["file"] = "src/adjust.oil"
    if attack == "partial":
        data["suite"]["partial"] = True
    if attack == "race":
        Path(os.environ["DEST"]).write_bytes(b"taken")
    if attack == "live":
        project = Path(os.environ["LIVE"])
        with (project / "Oil.pack").open("ab") as out:
            out.write(b"# concurrent change\n")
        (project / "Oil.lock").write_bytes(subprocess.check_output([real, "lock", project]))
elif attack == "unlocked":
    data["locked"] = False
print(json.dumps(data, separators=(",", ":")))
sys.exit(p.returncode)
