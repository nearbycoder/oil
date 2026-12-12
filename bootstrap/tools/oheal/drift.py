"""Test-only interposer in a disposable toolchain. Run real locked tests."""

import json
import os
from pathlib import Path
import subprocess
import sys


def change(path, old, new):
    body = path.read_bytes()
    assert old in body
    path.write_bytes(body.replace(old, new))


def relock(app):
    data = subprocess.check_output([real, "lock", app])
    (app / "Oil.lock").write_bytes(data)


real = Path(__file__).resolve().parent.parent / "oproject/real"
attack = os.environ["ATTACK"]
app = Path(sys.argv[2]).resolve()
original = app.name == "a"
assert app.parent.name.startswith("oheal.") and (original or app.name == "b")
flags = os.environ.get("TEST_FLAGS", "").split()
assert sys.argv[1] == "test" and sys.argv[3:] == ["--locked", "--timeout", "5", *flags]
interpose = os.environ.get("CHANGE_REPORT") == ("before" if original else "after")

if not original:
    main = app / "src/main.oil"
    vendor = app / "vendor/stock/order.oil"
    if attack == "remove":
        change(main, b"test_remaining", b"remaining")
    if attack == "move":
        head, declaration = main.read_bytes().split(b"fn test_remaining")
        main.write_bytes(head)
        with (app / "src/receipt.oil").open("ab") as out:
            out.write(b"\nfn test_remaining" + declaration)
    if attack == "add":
        with main.open("ab") as out:
            out.write(b"\nfn test_extra()->bool{true}\n")
    if attack == "weaken":
        change(main, b"bill.quantity == 12", b"true")
    if attack == "discard":
        with vendor.open("ab") as out:
            out.write(b"\nfn discard()->unit{let lost=ok(7);}\n")
    if attack == "borrow":
        with vendor.open("ab") as out:
            out.write(b"\nfn change(s:slice)->result needs{native}{borrow v=s;slice_put(s,0,1)}\n")
    if attack in ("remove", "move", "add", "weaken", "discard", "borrow"):
        relock(app)

args = sys.argv[1:]
if interpose and attack == "drop":
    args.remove("--must-use")
if interpose and attack == "omit":
    args = args[:5]
process = subprocess.run([real, *args], stdout=subprocess.PIPE)
result = json.loads(process.stdout)
if original:
    assert process.returncode == 2 and result["stage"] == "check"
    if attack == "location":
        result["check"]["diagnostics"][0]["file"] = "other.oil"
    if attack == "failure":
        result["stage"] = "test"
        result["timedOut"] = True
    if attack == "manifest":
        with (app.parent / "b/Oil.pack").open("ab") as out:
            out.write(b"\n# accepted by opack lock\n")
    if attack == "source-link":
        src = app.parent / "b/src"
        src.rename(src.with_name("real"))
        src.symlink_to("real")
elif attack in ("discard", "borrow"):
    assert process.returncode == 2 and result["stage"] == "check"
else:
    assert process.returncode == 0 and result["suite"]["passed"] > 0
    if attack == "unlocked":
        result["locked"] = False
    if attack == "partial":
        result["suite"]["partial"] = True
    if attack == "contradictory":
        result["suite"]["tests"][0]["ok"] = False
    if attack == "malformed":
        print("{}")
    if attack == "relock":
        change(app / "vendor/stock/order.oil", b"quantity", b"Quantity")
        relock(app)
    if attack == "journal":
        # Corrupt the saved rule only after the actual array tests passed.
        change(app.parent / "work/edit0", b"unquote.u8", b"unquote.u16")
    if attack == "argument-index":
        # A saved diagnostic cannot count two records or results as three arguments.
        change(app.parent / "work/check1", b'"argumentIndex":2', b'"argumentIndex":3')
    if attack == "concurrent":
        original_app = Path(os.environ["TEST_PROJECT"])
        change(original_app / "Oil.pack", b"root counter", b"root counter # changed")
        relock(original_app)
    if attack == "baseline":
        with Path(os.environ["TEST_BASELINE"]).open("ab") as out:
            out.write(b"\n")
    if attack == "race":
        with open(os.environ["TEST_OUTPUT"], "xb") as out:
            out.write(b"taken")
    if attack == "directory":
        target = Path(os.environ["TEST_OUTPUT"])
        target.rename(target.with_name("original-directory"))
        target.symlink_to(os.environ["TEST_PROJECT"])

if interpose:
    if attack == "verified":
        result["checks"]["verified"] = original
    if attack == "numeric":
        result["checks"]["strictBorrows"] = 1
    if attack == "extra":
        result["checks"]["extra"] = True
    if attack == "unexpected":
        result["checks"] = dict(mustUse=True, strictBorrows=True, verified=not original)
    if attack == "cache":
        result["cache"] = dict(key="0" * 64, hit=True)

print(json.dumps(result, separators=(",", ":")))
sys.exit(process.returncode)
