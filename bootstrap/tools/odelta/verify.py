"""Exercise the Oil planner via verify.sh, comparing both targets when available."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

commands = [[sys.argv[1]]]
if len(sys.argv) > 2:
    commands.append(sys.argv[2:])


def run(*args, error=None):
    outputs = []
    for command in commands:
        p = subprocess.run([*command, *args], capture_output=True, input=b"", timeout=15)
        assert p.returncode == (2 if error else 0) and not p.stderr, (p.args, p.returncode, p.stdout[:500], p.stderr)
        outputs.append(p.stdout)
    assert outputs[0] == outputs[-1], (args, "target outputs differ")
    data = json.loads(outputs[0])
    assert data["ok"] is (error is None), data
    if error:
        assert data["error"]["code"] == error and "affected" not in data, data
        assert data["schema"] == ("oil.delta.v1" if error == "usage" else "oil.index.v1"), data
        return data["error"]
    assert data["schema"] == "oil.delta.v1", data
    return data


def check(before, after, *, unchanged="", changed="", added="", removed="", affected="", tests="", reasons=""):
    # Reuse paths across edits to catch stale decisions based on path or size.
    files = {}
    summaries = {}
    args = []
    for side, sources in (("before", before), ("after", after)):
        if isinstance(sources, str):
            sources = [sources]
        if side == "after" and len(args) + len(sources) > 2:
            args.append("--")
        size = len(sources) - 1  # synthetic newlines
        for i, source in enumerate(sources):
            if isinstance(source, Path):
                path = source
                files[path] = path.read_bytes()
            else:
                path = tmp / f'{side} "{i}".oil'
                files[path] = source.encode()
                path.write_bytes(files[path])
            size += len(files[path])
            args.append(path)
        summaries[side] = (len(sources), size)
    plan = run(*args)
    assert all(path.read_bytes() == source for path, source in files.items())
    for side, counts in summaries.items():
        summary = plan[side]
        assert (summary["files"], summary["bytes"]) == counts, summary
        extra = "removed" if side == "before" else "added"
        assert summary["declarations"] == len(plan["unchanged"]) + len(plan["changed"]) + len(plan[extra])
    assert plan["full"] is bool(reasons), plan
    expected = dict(unchanged=unchanged, changed=changed, added=added, removed=removed,
                    affected=affected, tests=tests, reasons=reasons)
    for key, names in expected.items():
        wanted = names.split() if isinstance(names, str) else names
        assert plan[key] == wanted, (key, plan[key][:25], wanted[:25])


def private_functions():
    # The helper and its private caller have the same names in both files.
    # Only the shared entry points are independently runnable tests.
    def source(side, value):
        return (f"private fn helper()->u64{{{value}}}"
                "private fn test_local()->bool{helper()==1}"
                f"fn test_{side}()->bool{{test_local()}}")

    def names(i, side):
        return [f"private[{i}] helper", f"private[{i}] test_local", f"test_{side}"]

    left, right = source("left", 1), source("right", 2)
    a, b = tmp / "left.oil", tmp / "right.oil"
    a.write_text(left)
    b.write_text(right)
    original = names(0, "left") + names(1, "right")
    swapped = names(0, "right") + names(1, "left")
    check([a, b], [a, b], unchanged=original)
    check([a, b], [b, a], unchanged=swapped)
    check([a, b], [right, left], unchanged=swapped)
    check([a, b], [b, source("left", 2)], unchanged=swapped[:3] + swapped[4:],
          changed=swapped[3:4], affected=swapped[3:], tests="test_left")
    check([a, b], [left, source("right", 3)], unchanged=original[:3] + original[4:],
          changed=original[3:4], affected=original[3:], tests="test_right")
    check([b], [a, b], unchanged=original[3:], added=original[:3], affected=original[:3], tests="test_left")
    check([a, b], [b], unchanged=swapped[:3], removed=original[:3])

    # Both copies changed under a different root. Use their filenames
    # even when the new paths have the reverse order.
    copies = tmp / "copies"
    copies.mkdir()
    (copies / a.name).write_text(source("left", 3))
    (copies / b.name).write_text("// moved\n" + right)
    check([a, b], [copies / b.name, copies / a.name], unchanged=swapped[:3] + swapped[4:],
          changed=swapped[3:4], affected=swapped[3:], tests="test_left")

    # An identical new copy ahead of the existing path cannot claim its
    # peer. Repeated path arguments also denote separate input files.
    helper = "private fn helper()->u64{1}"
    a.write_text(helper)
    b.write_text(helper)
    h0, h1 = "private[0] helper", "private[1] helper"
    check([a], [b, a], unchanged=[h1], added=[h0], affected=[h0])
    check([b, a], [a], unchanged=[h0], removed=[h0])
    check([a, a], [a, a], unchanged=[h0, h1])
    shared = "fn helper()->u64{1}"
    check(shared, helper, added=[h0], removed="helper", affected=[h0])
    check(helper, shared, added="helper", removed=[h0], affected="helper")

    # A caller moving between helpers changes its binding even when all
    # declarations have identical bytes. Its transitive test must run.
    peer = "private fn helper()->u64{2}"
    caller = "fn read()->u64{helper()}"
    test = "fn test_read()->bool{read()==1}"
    check([helper + caller + test, peer], [helper + test, peer + caller],
          unchanged=[h0, "test_read", h1, "read"], affected="test_read read", tests="test_read")
    check([helper, caller + test], [helper, caller + test], unchanged=[h0, "read", "test_read"],
          affected=[h0, "read", "test_read"], tests="test_read", reasons="unresolved")

    # Removing a local builtin override must walk the old graph only in
    # its file. Adding it back exercises the corresponding new edges.
    override = "private fn len(x:bytes)->u64{7}"
    first = 'fn test_first()->bool{len("a")==1}'
    second = override + 'fn test_second()->bool{len("b")==7}'
    stable = ["test_first", "private[1] len", "test_second"]
    check([override + first, second], [first, second], unchanged=stable, removed=["private[0] len"],
          affected="test_first", tests="test_first")
    check([first, second], [override + first, second], unchanged=stable, added=["private[0] len"],
          affected=["private[0] len", "test_first"], tests="test_first")


with tempfile.TemporaryDirectory() as folder:
    tmp = Path(folder)
    assert "odelta" in run("--help")["usage"]
    check("", "// no declarations")
    example = Path("tools/odelta/examples")
    orders = (example / "orders.oil").read_text()
    check([(example / "before.oil").read_text(), orders], [(example / "after.oil").read_text(), orders],
          unchanged="delivery_cost test_large_order test_sku main", changed="free_shipping",
          affected="free_shipping delivery_cost test_large_order main", tests="test_large_order")
    private_functions()
    leaf = "fn leaf()->u64{1}"
    edit = "fn leaf()->u64{2}"
    total = "fn total()->u64{wrap_add(leaf(),leaf())}"
    test = "export fn test_total()->bool needs{}{total()==2}"
    other = "fn test_other()->bool{true}"
    users = test + other + total

    # Cross-file forward calls, repeated edges and callers earlier than their
    # dependencies. An unrelated pure test must stay outside the closure.
    check([users, leaf], [users, edit], unchanged="test_total test_other total",
          changed="leaf", affected="test_total total leaf", tests="test_total")
    check([users, leaf], [leaf + "// no final LF", total, test + other],
          unchanged="leaf total test_total test_other")
    check(leaf + users, "// moved\r\n" + users + "\n" + leaf,
          unchanged="test_total test_other total leaf")
    check(leaf, "fn leaf()->u64{ // inside\n1}", changed="leaf", affected="leaf")
    check(leaf + users, leaf + users.replace("==2", "==3"), unchanged="leaf test_other total",
          changed="test_total", affected="test_total", tests="test_total")

    # Rename by removing the old key and adding the new one. Removing a
    # whole branch must not schedule absent tests or unrelated callees.
    check(leaf + users, (users + leaf).replace("leaf", "part"), unchanged="test_total test_other",
          changed="total", added="part", removed="leaf", affected="test_total total part", tests="test_total")
    check(leaf + users, other, unchanged="test_other", removed="leaf test_total total")
    check(leaf, users + leaf, unchanged="leaf", added="test_total test_other total",
          affected="test_total test_other total", tests="test_total test_other")

    # Only current pure, zero-parameter bool tests qualify.
    filters = ("fn test_arg(x:u64)->bool{leaf()==x} fn test_wrong()->u64{leaf()}"
               "fn test_io()->bool needs{stdout}{print(leaf());true} fn contest_foo()->bool{leaf()==0}")
    check(leaf + filters + users, edit + filters + users,
          unchanged="test_arg test_wrong test_io contest_foo test_total test_other total",
          changed="leaf", affected="leaf test_arg test_wrong test_io contest_foo test_total total", tests="test_total")
    check(other, other.replace("()", "(n:u64)"), changed="test_other", affected="test_other")

    # Signature-only edits and nominal dependencies via annotations,
    # constructors and enum payloads. Identical field spellings stay distinct.
    for prefix in ["export " + leaf, "fn leaf()->u64[1..=2]{1}"]:
        check(leaf + users, prefix + users, unchanged="test_total test_other total",
              changed="leaf", affected="leaf test_total total", tests="test_total")
    caller = "fn test_id()->bool{id(true)}"
    check("fn id<T>(x:T)->T{x}" + caller, "fn id(x:bool)->bool{x}" + caller,
          unchanged="test_id", changed="id", affected="id test_id", tests="test_id")
    record = "record Box(value:u64);"
    clients = ("enum Item{Some(Box)} fn read(b:Box)->u64{b.value} fn make()->Item{Item.Some(Box(1))}"
               "fn test_read()->bool{read(Box(1))==1} record Other(value:u64); fn spare(o:Other)->u64{o.value}")
    check(record + clients, "record Box(value:u64[0..=9]);" + clients,
          unchanged="Item read make test_read Other spare", changed="Box",
          affected="Box Item read make test_read", tests="test_read")
    graph = Path("tests/forward/graph-order.oil").read_text()
    check(graph, graph.replace("ok((n & 255)", "ok((n & 127)"),
          unchanged="seed main unused show origin combine other step",
          changed="fallback finish start", affected="main fallback finish start")
    cycle = "fn a()->u64{b()} fn b()->u64{wrap_add(a(),leaf())} fn test_cycle()->bool{a()==2}"
    check(cycle + leaf, cycle + edit, unchanged="a b test_cycle",
          changed="leaf", affected="a b test_cycle leaf", tests="test_cycle")
    model = "model leaf { initial 0; step leaf; }"
    check(leaf + model, edit + model, unchanged=["model leaf"], changed="leaf", affected=["leaf", "model leaf"])
    check(record, "enum Box{Value(u64)}", changed="Box", affected="Box")

    # The new graph alone has no edge to the removed declaration when a
    # caller's name resolves to a builtin again.
    custom = "fn len(x:bytes)->u64{7}"
    lookup = 'fn size()->u64{len("a")} fn test_size()->bool{size()==1}' + other
    check(custom + lookup, lookup, unchanged="size test_size test_other", removed="len",
          affected="size test_size", tests="test_size")

    # Each side has its own namespace. Losing or gaining a definition
    # must not let resolution on one side mask a stale reference on the other.
    check(leaf + users, users, unchanged="test_total test_other total", removed="leaf",
          affected="test_total test_other total", tests="test_total test_other", reasons="unresolved")
    check(users, leaf + users, unchanged="test_total test_other total", added="leaf",
          affected="leaf test_total test_other total", tests="test_total test_other", reasons="unresolved")
    read = "fn read(b:Box)->u64{b.value}"
    check(record + read + other, read + other, unchanged="read test_other", removed="Box",
          affected="read test_other", tests="test_other", reasons="unresolved")
    make = "fn make()->Box{Box(value:1)}"
    check(record + make + other, "record Box(count:u64);" + make + other,
          changed="Box", unchanged="make test_other", affected="Box make test_other",
          tests="test_other", reasons="unresolved")
    for before, after in [("use dep;" + other, other), (other, "use dep;" + other)]:
        check(before, after, unchanged="test_other", affected="test_other", tests="test_other", reasons="imports")
    unknown = "fn io()->unit needs{unknown}{}"
    check(unknown + other, "use dep;" + other, unchanged="test_other", removed="io",
          affected="test_other", tests="test_other", reasons="imports unresolved")

    # Both sides can fill the declaration table. Walk a reverse-ordered
    # chain ending at the final legal declaration and cross the output buffer.
    names = [f"f{i}" for i in range(16383)]
    chain = "".join(f"fn {name}()->u64{{{target}()}}" for name, target in zip(names, names[1:] + ["leaf"]))
    check(chain + leaf, chain + edit, unchanged=names, changed="leaf", affected=names + ["leaf"])

    a, b, bad = tmp / "one", tmp / "two", tmp / 'bad "é".oil'
    a.write_text(leaf)
    b.write_text(other)
    no_change = run(a, a)
    assert no_change["unchanged"] == ["leaf"] and not no_change["affected"]
    assert no_change["before"] == no_change["after"]
    bundle = run(a, "--", b, a)
    assert bundle["before"]["tokens"] == 9 and bundle["after"]["tokens"] == 18
    for args in [(), (a,), (a, b, a), ("--", a), (a, "--"), (a, "--", b, "--", a), ("--help", b)]:
        run(*args, error="usage")
    assert run(a, "--", b, bad, error="open")["file"] == str(bad)
    for text, code in [(leaf, "duplicate_declaration"), ("fn broken()->u64{", "unclosed_body"),
                       ("// bad\0", "nul")]:
        bad.write_text(text)
        for args in [(a, bad, "--", b), (b, "--", a, bad)]:
            assert run(*args, error=code)["file"] == str(bad)
    # Source and token space are shared by the two snapshots.
    check(leaf, " " * (2097152 - len(leaf)), removed="leaf")
    bad.write_bytes(b" " * (2097153 - len(leaf)))
    run(a, bad, error="source_limit")
    bad.write_text(";" * (524289 - bundle["before"]["tokens"]))
    run(a, bad, error="token_limit")
    bad.write_text(chain + leaf + other)
    run(a, bad, error="declaration_limit")

print("Verified odelta declaration changes, affected callers, test selection, conservative plans and input errors")
