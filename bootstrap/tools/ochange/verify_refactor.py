"""Exercise typed refactor requests with the same public client as the original policies."""

import json
from pathlib import Path
import sys
import tempfile


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from client import FLAGS, MIGRATE, RUN, Client, check, encode, tree


SIGNATURE = json.loads((HERE / "change-signature.json").read_bytes())
RENAME = json.loads((HERE / "rename-symbol.json").read_bytes())
ORDER = json.loads((HERE / "reorder.json").read_bytes())
EXPECTED = b"charge(2)\n6\n15\n6\n27\n8\n"
AFFECTED = ["rates::vendor/rates.oil::test_standard_rate", "invoices::vendor/invoices.oil::test_invoice",
            "billing::src/main.oil::test_total"]


def exercise(work, spec):
    signature = spec["operation"] == "changeSignature"
    client = Client(work, HERE / "billing")
    app = client.app
    original = tree(app)
    start = client.call("inspect", app)
    assert start["packages"] == 3 and start["tests"] == 4
    before = start["snapshot"]
    flags = ["--checked"] if signature else FLAGS
    extra = flags if signature else []
    args = ("plan", app, before, *extra)
    result = client.call(*args, data=encode(spec))
    key, after = result["planSha256"], result["after"]
    plan = client.report(key)
    tx = plan["transaction"]
    assert client.call(*args, data=encode(spec)) == result
    assert result["tests"] == 4 and result["affected"] == 3 and result["changed"] == 4
    assert result["edits"] == (5 if spec == ORDER else 10 if signature else 9)
    assert client.pages("show", key, "affected", budget=256) == AFFECTED
    assert client.pages("show", key, "tests") == tx["before"]["tests"] == tx["after"]["tests"]
    assert client.pages("show", key, "inverse") == tx["inverse"]["edits"]
    assert client.pages("show", key, "checks")[0]["flags"] == flags
    assert client.pages("show", key, "diff") == plan["diff"] and "+++ b/Oil.lock" in plan["diff"]
    # Rebuild source from the compact, byte-bounded instructions alone.
    repairs = client.pages("show", key, "repairs", budget=256)
    files = {path: data for path, (_, data) in original.items() if path.endswith(".oil")}
    assert len(repairs) == result["edits"]
    for path, first, end, old, new in reversed(repairs):
        data = files[path]
        assert data[first:end] == old.encode()
        files[path] = data[:first] + new.encode() + data[end:]
    main = files["src/main.oil"]
    assert b"charge(0) in a comment" in main and b'let charge = 2;' in main and b'print("charge(2)")' in main
    if spec == ORDER:
        assert b"line_item(4, charge)" in main and b"line_item(6, 2,)" in files["vendor/invoices.oil"]
        assert b"fn line_item(surcharge: u64, units: u64,)" in files["vendor/rates.oil"]
    elif signature:
        assert b"charge(charge(3, 3), 3)" in main and b"charge(1, 3,)" in files["vendor/invoices.oil"]
        assert b"fn charge(units: u64, cents: u64,)" in files["vendor/rates.oil"]
    else:
        assert b"charge_cents(charge)" in main and b"charge_cents(charge_cents(3))" in main
        assert tx["images"]["before"] == tx["images"]["after"]
        client.call("apply", app, before, key, "--checked", error="flags")

    def behavior(stage):
        image = work / stage
        build = json.loads(check(RUN, "build", app, *flags, "-o", image))
        assert build["artifact"]["sha256"] == tx["images"]["after" if stage == "after" else "before"]
        assert check(image) == EXPECTED

    behavior("before")
    valid = client.call("validate", app, before, key, *extra)
    # Omit --checked on purpose. The stored plan must still enforce it.
    applied = client.call("apply", app, before, key)
    assert applied == dict(valid, command="apply") and applied.get("checked", False) == signature
    assert all((app / path).read_bytes() == data for path, data in files.items())
    assert client.call("inspect", app)["snapshot"] == after
    client.call("apply", app, before, key, error="stale_snapshot")
    behavior("after")
    if signature:
        seed = HERE.parents[1] / "seeds" / plan["checks"]["compiler"]
        observer = "observe-rate.oil" if spec == SIGNATURE else "observe-order.oil"
        files = [app / "vendor/rates.oil", HERE / observer]
        image = work / "observer"
        check(seed, "check", "--json", "--all", *flags, *files)
        check(seed, "build", *flags, *files, "-o", image)
        assert check(image) == b"".join(f"{n * p if spec == SIGNATURE else n * 2 + p}\n".encode()
                                       for n in range(17) for p in range(9))
    undone = client.call("rollback", app, after, key)
    assert undone["after"] == before and undone.get("checked", False) == signature and tree(app) == original
    behavior("restored")
    return dict(operation=spec["operation"], target=spec["target"], checks=plan["checks"], tests=4, affected=AFFECTED,
                edits=result["edits"], images=tx["images"])


def reject(work):
    client = Client(work, HERE / "billing")
    app = client.app
    before = client.call("inspect", app)["snapshot"]

    def refuse(spec, code, **updates):
        return client.call("plan", app, before, data=encode(dict(spec, **updates)), error=code)["error"]

    refuse(RENAME, "api", allowApiChange=False)
    refuse(RENAME, "invalid_request", allowApiChange=1)
    refuse(RENAME, "invalid_request", changes=[])
    refuse(RENAME, "invalid_request", reason="  ")
    refuse(RENAME, "invalid_name", new="field.x")
    refuse(RENAME, "rename_conflict", new="standard")
    refuse(RENAME, "reserved_name", new="print")
    refuse(RENAME, "unsupported_operation", operation="unspecified")
    refuse(RENAME, "test_edit", target="test_invoice")
    refuse(RENAME, "entry_point", target="main")
    refuse(RENAME, "request_limit", reason="a" * 16384)
    refuse(SIGNATURE, "invalid_request", replaceLiteral=1)
    refuse(SIGNATURE, "invalid_request", parameter=dict(SIGNATURE["parameter"], expression="4"))
    for n in (True, -1, 2**64, "3", {"raw": "3"}):
        refuse(SIGNATURE, "argument_type", parameter=dict(SIGNATURE["parameter"], default=n))
    refuse(SIGNATURE, "rename_conflict", parameter=dict(SIGNATURE["parameter"], name="units"))
    refuse(SIGNATURE, "missing_literal", parameter=dict(SIGNATURE["parameter"], default=42))
    refuse(ORDER, "parameter_order", order=["units", "units"])
    refuse(ORDER, "parameter_order", remove=[])
    refuse(ORDER, "used_parameter", order=["archived", "units"], remove=["surcharge"])
    refuse(ORDER, "empty_edit", order=["units", "surcharge", "archived"], remove=[])
    failure = refuse(SIGNATURE, "ambiguous_caller", target="standard")
    assert failure["repair"] == dict(field="target", view="refs")
    assert client.pages("diagnostic", failure["diagnosticSha256"])[0]["repair"] == failure["repair"]
    # Callback uses can migrate under a rename, with no hand-written edits.
    key = client.call("plan", app, before, data=encode(dict(RENAME, target="standard",
                                                           new="regular")))["planSha256"]
    assert "with_rate(regular, 2)" in client.pages("show", key, "diff")
    # Dropping a syntactically unused argument must never discard a side effect.
    main = app / "src/main.oil"
    main.write_bytes(b"fn trace_flag() -> bool needs { stdout } { print(8); false }\n" +
                     main.read_bytes().replace(b"charge, 4, false", b"charge, 4, trace_flag()"))
    (app / "Oil.lock").write_bytes(check(RUN, "lock", app))
    before = client.call("inspect", app)["snapshot"]
    refuse(ORDER, "argument_order")
    refuse(ORDER, "argument_order", order=["archived", "units", "surcharge"], remove=[])
    rates = app / "vendor/rates.oil"
    rates.write_bytes(rates.read_bytes().replace(b"wrap_mul(units, 3)", b"let prior = 3; wrap_mul(units, 3)"))
    (app / "Oil.lock").write_bytes(check(RUN, "lock", app))
    before = client.call("inspect", app)["snapshot"]
    refuse(SIGNATURE, "ambiguous_literal")


def other_symbols(work):
    client = Client(work, MIGRATE / "route")
    app = client.app
    snap = client.call("inspect", app)["snapshot"]
    failure = client.call("plan", app, snap, data=encode(dict(RENAME, target="selected")),
                          error="ambiguous_name")["error"]
    assert failure["repair"] == dict(view="symbols", field="target")

    def preview(spec, **updates):
        result = client.call("plan", app, snap, data=encode(dict(spec, **updates)))
        return client.pages("show", result["planSha256"], "repairs")

    alias = "transit::src/editor.oil::selected"
    edits = preview(RENAME, target=alias, allowApiChange=False, new="chosen")
    assert len(edits) == 3 and all(edit[0] == "src/editor.oil" for edit in edits)
    edits = preview(SIGNATURE, target=alias, replaceLiteral=False,
                    parameter=dict(name="visible", type="bool", default=True))
    assert [edit[4] for edit in edits] == ["visible: bool", "true", "true"]
    assert len(preview(RENAME, target="Route", new="Journey")) == 16
    assert len(preview(RENAME, target="RouteError", new="Problem")) == 4

    # Keep a constant and an effectful function outside the measured fixture.
    source = app / "src/main.oil"
    source.write_bytes(b'const COPIES: u64 = 2;\nfn retired(flag: bool,) -> unit {}\n'
                       b'fn display() -> unit needs { stdout } {\n'
                       b'    print("batch"); print(COPIES)\n}\n' +
                       source.read_bytes().replace(b"let old = selected();",
                                                   b"display(); retired(true,); let old = selected();"))
    (app / "Oil.lock").write_bytes(check(RUN, "lock", app))
    snap = client.call("inspect", app)["snapshot"]
    assert len(preview(RENAME, target="COPIES", new="COUNT")) == 2
    assert [e[4] for e in preview(ORDER, target="retired", order=[], remove=["flag"])] == ["", ""]
    assert len(preview(SIGNATURE, target="display", parameter=dict(name="label", type="bytes",
                                                                   default="batch"))) == 3
    result = client.call("plan", app, snap, data=encode(dict(RENAME, target="display", new="render")))
    assert result["effectChanges"] == 2
    assert client.pages("show", result["planSha256"], "effects") == [
        dict(file=2, name="display", before=["stdout"], after=[]),
        dict(file=2, name="render", before=[], after=["stdout"]),
    ]


def verify():
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        results = [exercise(root / str(i), spec) for i, spec in enumerate((RENAME, SIGNATURE, ORDER))]
        reject(root / "reject")
        other_symbols(root / "other")
        return results


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
