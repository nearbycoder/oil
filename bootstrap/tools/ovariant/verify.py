"""Check the public ochange workflow, including the new tag's behavior."""

import json
from pathlib import Path
import runpy
import tempfile


HERE = Path(__file__).resolve().parent
# Reuse the CLI client, page reader and read-only tree checks.
helpers = runpy.run_path(str(HERE.parent / "ochange/verify.py"))
Client, tree, check, encode = (helpers[k] for k in ("Client", "tree", "check", "encode"))
RUN, FLAGS = helpers["RUN"], helpers["FLAGS"]
GATE, DESK, MAIN = "vendor/tickets/gate.oil", "src/desk.oil", "src/main.oil"
OUTPUT = b"Admission.Enter(p) { p.seat }\n42\n40\n99\n7\n"


def policy(name):
    return json.loads((HERE / (name + ".json")).read_bytes())


def run_app(app, image, expected=None):
    build = json.loads(check(RUN, "build", app, *FLAGS, "-o", image))
    assert build["ok"] and build["locked"] and check(image) == OUTPUT
    if expected:
        assert build["artifact"]["sha256"] == expected


def observe(app, seed, image):
    # Exercise both directions of the nested match, two guards, a fallback
    # and a wildcard-only match. The original suite never creates Reenter.
    files = [app / GATE, app / DESK, HERE / "observe.oil"]
    check(seed, "check", "--json", "--all", *FLAGS, *files)
    check(seed, "build", *FLAGS, *files, "-o", image)
    assert check(image) == b"99\n2\n42\n50\n1\n9\n10\n5\n17\n0\n"


def verify_source(app, name):
    gate, desk, main = [(app / path).read_bytes() for path in (GATE, DESK, MAIN)]
    original = [(HERE / "desk" / path).read_bytes() for path in (GATE, DESK, MAIN)]
    # Sentinels include old and new spellings in another type, a payload
    # binding, a label, a projection, a comment and a string.
    assert gate.splitlines()[0] == original[0].splitlines()[0]
    assert desk.split(b"fn pair")[0] == original[1].split(b"fn pair")[0]
    assert main.splitlines()[1] == original[2].splitlines()[1]
    if name == "rename-field":
        assert b"Pass(place: seat, ..ticket)" in gate and b"Pass(1, 40)" in gate
        assert b"wrap_add(p.place, q.place)" in desk and b"Pass(price: 42, place: 2)" in desk
    elif name == "rename-variant":
        assert b"Admission.Arrive(p) if p.seat" in gate and b"Admission.Arrive(q)" in desk
        assert b"Admission.Arrive(Pass(22, 40))" in main
    else:
        assert b"Leave(u64),\n    Reenter(Pass)," in gate
        assert desk.count(b"Admission.Reenter(q)") == 2
        assert desk.count(b"_ {") == original[1].count(b"_ {") and main == original[2]


def cycle(work, name):
    client = Client(work, HERE / "desk")
    app = client.app
    original = tree(app)
    spec = policy(name)
    start = client.call("inspect", app)
    before = start["snapshot"]
    assert start["packages"] == 2 and start["tests"] == 3
    assert client.pages("page", app, before, "refs", spec["target"], budget=8192)
    run_app(app, work / "before")
    reply = client.call("plan", app, before, data=encode(spec))
    key, after = reply["planSha256"], reply["after"]
    plan = client.report(key)
    tx = plan["transaction"]
    assert reply["operation"] == spec["operation"] and reply["affected"] == 2
    assert reply["tests"] == 3 and reply["edits"] == (6 if name == "add-variant" else 10)
    assert tx["before"]["tests"] == tx["after"]["tests"] and not tx["intent"]["effectChanges"]
    assert client.pages("show", key, "policy") == [spec]
    assert client.pages("show", key, "edits") == tx["edits"]
    assert client.pages("show", key, "inverse") == tx["inverse"]["edits"]
    assert client.pages("show", key, "diff") == plan["diff"] and "+++ b/Oil.lock" in plan["diff"]
    affected = client.pages("show", key, "affected")
    assert set(affected) == {"tickets::vendor/tickets/gate.oil::test_vendor", "desk::src/desk.oil::test_fee"}
    client.call("validate", app, before, key)
    client.call("apply", app, before, key)
    client.call("apply", app, before, key, error="stale_snapshot")
    verify_source(app, name)
    run_app(app, work / "after", tx["images"]["after"])
    if name == "add-variant":
        observe(app, HERE.parents[1] / "seeds" / ("oil-" + start["target"]), work / "observer")
    else:
        assert tx["images"]["before"] == tx["images"]["after"]
    client.call("rollback", app, after, key)
    assert tree(app) == original
    run_app(app, work / "restored", tx["images"]["before"])
    return dict(operation=reply["operation"], edits=reply["edits"], checks=plan["checks"],
                images=tx["images"], tests=reply["tests"], affected=affected)


def nested_guard(work):
    client = Client(work, HERE / "desk")
    app = client.app
    extra = b"""
fn repeat(first: Key, second: Key) -> Key {
    match first {
        Key.Enter(n) if match second {
            Key.Enter(m) { match first { Key.Enter(k) { k == m } _ { false } } }
            _ { false }
        } {
            // } Key.Enter(n) {
            Key.Enter(n)
        }
        _ { second }
    }
}

fn order(scan: Key) -> u64 { match scan { Key.Arrive(v) { v } _ { 5 } } }
"""
    source = app / DESK
    source.write_bytes((source.read_bytes() + extra).replace(b"\n", b"\r\n"))
    (app / "Oil.lock").write_bytes(check(RUN, "lock", app))
    original = tree(app)
    before = client.call("inspect", app)["snapshot"]
    spec = dict(policy("add-variant"), target="desk::Key")
    reply = client.call("plan", app, before, "--checked", data=encode(spec))
    key = reply["planSha256"]
    assert reply["edits"] == 5 and client.pages("show", key, "checks")[0]["flags"] == ["--checked"]
    client.call("apply", app, before, key, "--checked")
    text = source.read_bytes()
    assert text.count(b"Key.Reenter(m)") == 2 and text.count(b"            Key.Enter(n)\r\n") == 2
    assert text.count(b"Key.Reenter(k)") == text.count(b"Key.Enter(k)") == 4
    assert b"match scan { Key.Arrive(v) { v } _ { 5 } }" in text
    assert b"\n" not in text.replace(b"\r\n", b"")
    client.call("rollback", app, reply["after"], key, "--checked")
    assert tree(app) == original


def queue_edits(work):
    """Exercise two concrete instances, empty tags and a separate same-named tag."""
    source = work / "source"
    source.mkdir(parents=True)
    (source / "Oil.pack").write_text("root demo\npackage demo\n  source queue.oil\n  source main.oil\n")
    (source / "queue.oil").write_bytes((HERE / "queue.oil").read_bytes().replace(b"\n", b"\r\n"))
    (source / "main.oil").write_text("""fn main() -> unit needs { stdout } {
    print("Queue.Empty");
    print(reading(Queue.Value(2), Queue.Empty));
    print(reading(Queue.Empty, Queue.Value(true)));
    print(signal(Light.Empty))
}
""")
    (source / "Oil.lock").write_bytes(check(RUN, "lock", source))
    client = Client(work, source)
    app = client.app
    original = tree(app)
    start = client.call("inspect", app)
    before = start["snapshot"]
    seed = HERE.parents[1] / "seeds" / ("oil-" + start["target"])
    flags = ["--checked"]
    for i, (owner, tag, new, observer, expected) in enumerate([
        ("Queue", "Empty", "Closed", "", b""),
        ("Queue", "Value", "Open", "", b""),
        ("Queue", "Empty", "Pending", """
            print(reading(Queue.Pending, Queue.Value(true)));
            print(reading(Queue<u64, bytes>::Pending, Queue.Pending))
        """, b"7\n0\n"),
        ("Queue", "Value", "Available", """
            print(reading(Queue.Available(41), Queue.Empty));
            print(reading(Queue<u64, bytes>.Available(2), Queue.Empty));
            print(reading(Queue.Empty, Queue::Available(true)))
        """, b"41\n3\n7\n"),
        ("Light", "Empty", "Offline", "print(signal(Light::Offline))", b"15\n"),
    ]):
        spec = dict(policy("add-variant" if observer else "rename-variant"),
                    target="demo::" + owner, new=new, reason="Exercise both queue instances.")
        spec["like" if observer else "old"] = tag
        reply = client.call("plan", app, before, *flags, data=encode(spec))
        key = reply["planSha256"]
        tx = client.report(key)["transaction"]
        assert tx["before"]["tests"] == tx["after"]["tests"] and reply["tests"] == 1
        assert client.pages("show", key, "inverse", budget=8192) == tx["inverse"]["edits"]
        client.call("apply", app, before, key, *flags)
        text = (app / "queue.oil").read_bytes()
        assert text.startswith(b"// Queue.Empty and Light.Empty") and b"\n" not in text.replace(b"\r\n", b"")
        assert b"Light.Empty if true" in text
        image = work / f"queue-{i}"
        check(RUN, "build", app, *flags, "-o", image)
        assert check(image) == b"Queue.Empty\n3\n7\n15\n"
        if not observer:
            assert tx["images"]["before"] == tx["images"]["after"]
            assert b"Queue<u64, bytes>::" + new.encode() in text
        else:
            if owner == "Light":
                assert b"enum Light { Idle, Empty, Offline }" in text
            elif tag == "Empty":
                assert b"Empty,\r\n    Pending," in text and b"Pending(" not in text
                assert text.count(b"Queue<bool, bytes>::Pending") == 2
                assert text.count(b"let sentinel = Queue<u64, bytes>.Empty;") == 2
            else:
                assert b"Empty,\r\n    Available(V)," in text and b"Queue::Available(n)" in text
            # The project's tests construct only pre-existing tags.
            trial = work / f"trial-{i}.oil"
            trial.write_text("fn main()->unit needs{stdout}{" + observer + "}")
            binary = work / f"trial-{i}"
            check(seed, "check", "--json", "--all", *flags, app / "queue.oil", trial)
            check(seed, "build", *flags, app / "queue.oil", trial, "-o", binary)
            assert check(binary) == expected
        client.call("rollback", app, reply["after"], key, *flags)
        assert tree(app) == original


def reject(work):
    client = Client(work, HERE / "desk")
    app = client.app
    before = client.call("inspect", app)["snapshot"]

    def refuse(name, code, **updates):
        spec = dict(policy(name), **updates)
        return client.call("plan", app, before, data=encode(spec), error=code)["error"]

    refuse("rename-field", "api", allowApiChange=False)
    refuse("rename-field", "wrong_kind", target="tickets::Admission")
    refuse("rename-field", "rename_conflict", new="price")
    refuse("rename-field", "reserved_name", new="if")
    refuse("rename-field", "invalid_name", new="seat.x")
    err = refuse("rename-variant", "missing_member", old="Arrive")
    assert err["repair"] == dict(field="old", view="source")
    refuse("rename-variant", "invalid_variant_name", new="arrive")
    refuse("rename-variant", "rename_conflict", new="Leave")
    err = refuse("add-variant", "missing_member", like="Arrive")
    assert err["repair"] == dict(field="like", view="source")
    refuse("add-variant", "invalid_request", body="false")
    refuse("add-variant", "policy", wildcards="drop")
    refuse("add-variant", "rename_conflict", new="Enter")

    extra = b"enum Full { A(u64), B(u64), C(u64), D(u64), E(u64), F(u64), G(u64), H(u64) }\n"
    (app / GATE).write_bytes(extra + (app / GATE).read_bytes())
    (app / "Oil.lock").write_bytes(check(RUN, "lock", app))
    refuse("rename-field", "stale_snapshot")
    before = client.call("inspect", app)["snapshot"]
    refuse("add-variant", "variant_limit", target="tickets::Full", like="A")

    # Each copied parent must also include the new arm in its nested match.
    # Stop before an exponential expansion can exceed the project limit.
    expr = "1"
    for i in range(17):
        expr = f"match key {{ Key.Enter(v{i}) {{ {expr} }} _ {{ 0 }} }}"
    with (app / DESK).open("a") as stream:
        stream.write("fn nested(key: Key) -> u64 { " + expr + " }\n")
    (app / "Oil.lock").write_bytes(check(RUN, "lock", app))
    before = client.call("inspect", app)["snapshot"]
    refuse("add-variant", "source_limit", target="desk::Key")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        reject(root / "conflicts")
        nested_guard(root / "guard")
        queue_edits(root / "queue")
        print(json.dumps({name: cycle(root / name, name)
                          for name in ("rename-field", "rename-variant", "add-variant")}, indent=2))
