"""Ordered, cumulative edits to bootstrap/examples/project. Each anchor must be unique."""

from dataclasses import dataclass

PACK = "Oil.pack"
VENDOR = "vendor/stock/order.oil"
BILL = "src/receipt.oil"
APP = "src/main.oil"
SOURCES = (VENDOR, BILL, APP)  # Resolved order stays fixed across the package edit.
EXACT = "test_exact_stock"
REMAINING = "test_remaining"
SHORT = "test_shortfall"
RENAMED = "test_inventory"


@dataclass(frozen=True)
class Step:
    name: str
    edits: tuple = ()  # (relative file, old text, new text)
    only: tuple = (REMAINING, EXACT)
    failed: tuple = ()  # E081, including any failures outside the selection
    reuse: str | None = None  # Prior step with the same runner, else a new image
    stage: str = "test"
    guard: bool = False  # Also compare a full run with the initial successful suite
    invalid: bool = False  # E080, requires the whole-project fallback


def stock():
    yield Step("cold")
    yield Step("warm", reuse="cold")
    yield Step("unrelated", ((APP, "fn main", "fn allowance() -> u8 { 255 }\n\nfn main"),),
               reuse="cold")
    yield Step("unselected-error", ((APP, "{ 255 }", "{ 256 }"),), stage="check")
    yield Step("repeat-error", stage="check")
    sub = "wrap_sub(stock, requested)"
    yield Step("two-errors", ((VENDOR, sub, "missing()"),), stage="check")
    yield Step("repair", ((VENDOR, "missing()", sub), (APP, "{ 256 }", "{ 254 }")),
               reuse="cold")

    # Editing a real but unselected test can leave the focused run green.
    yield Step("outside-selection", ((BILL, "== 5", "== 6"),), failed=(SHORT,),
               reuse="cold", guard=True)
    yield Step("restore-unselected", ((BILL, "== 6", "== 5"),), reuse="cold")
    yield Step("assertion", ((APP, "== 12", "== 11"),), failed=(REMAINING,), guard=True)
    yield Step("repeat-failure", failed=(REMAINING,), reuse="assertion")
    yield Step("weakened", ((APP, "== 11", ">= 11"),), guard=True)
    yield Step("restore-assertion", ((APP, ">= 11", "== 12"),), reuse="cold")

    # Move receipt into a new package, keeping all resolved paths and bytes.
    yield Step("stale-graph", ((PACK, "dep stock\n  source src/main.oil",
                                "dep bills\n  source src/main.oil\n\npackage bills\n  dep stock"),),
               stage="pack")
    yield Step("relock-graph")
    # Replace a transitive call edge. An old dependency graph would get both
    # following edits wrong. The first two implementations agree on all inputs.
    helpers = "".join(f"fn {name}(s:u64, n:u64)->u64 {{ wrap_sub(s, n) }}\n"
                      for name in ("left_a", "left_b"))
    yield Step("add-edge", ((VENDOR, sub, "left_a(stock, requested)"),
                            (VENDOR, "fn test_exact_stock", helpers + "\nfn test_exact_stock")))
    yield Step("rewire", ((VENDOR, "left_a(stock", "left_b(stock"),))
    for label, name, failures, reuse in [
        ("old-leaf", "left_a", (), "rewire"),
        ("new-leaf", "left_b", (EXACT, REMAINING), None),
    ]:
        old = f"fn {name}(s:u64, n:u64)->u64 {{ wrap_sub(s, n) }}"
        yield Step(label, ((VENDOR, old, old.replace("wrap_sub", "wrap_add")),),
                   failed=failures, reuse=reuse)
    yield Step("restore-leaves", ((VENDOR, helpers.replace("wrap_sub", "wrap_add"), helpers),),
               reuse="rewire")

    # Keep the eight-word left argument live across an update of a second
    # eight-word value. Check both records, including every untouched field.
    fields = "abcdefgh"
    layout = ", ".join(f"{c}:u8" for c in fields)
    reverse = ", ".join(f"{c}:u8" for c in reversed(fields))
    checks = [f"{arg}.{field} == {value}" for arg, values in
              [("x", range(1, 9)), ("y", [11, 2, 3, 4, 5, 6, 7, 18])]
              for field, value in zip(fields, values, strict=True)]
    plain = "Lot(1,2,3,4,5,6,7,8)"
    labeled = "Lot(a:1,b:2,c:3,d:4,e:5,f:6,g:7,h:8)"
    code = (f"record Lot({layout});\nfn lot()->Lot {{ {plain} }}\n"
            f"fn both(x:Lot, y:Lot)->bool {{ {' && '.join(checks)} }}\n")
    yield Step("wide-record", ((BILL, "fn receipt", code + "fn receipt"),
                               (APP, "== 12", "== 12 && both(lot(), Lot(h:18, a:11, ..lot()))")))
    yield Step("reorder", ((BILL, layout, reverse),), failed=(REMAINING,))
    yield Step("label", ((BILL, plain, labeled),))
    # Force suite.oil's direct write for a single declaration over 64 KiB.
    yield Step("spill", ((BILL, labeled, "//" + "x" * 65536 + "\n" + labeled),))
    yield Step("spill-tail", ((BILL, "g:7", "g:9"),), failed=(REMAINING,))
    yield Step("spill-repair", ((BILL, "g:9", "g:7"),), reuse="spill")

    yield Step("rename", ((APP, REMAINING, RENAMED),), stage="discover", guard=True)
    yield Step("retarget", only=(RENAMED, EXACT))
    yield Step("invalid-signature", ((APP, RENAMED + "()", RENAMED + "(n:u8)"),),
               only=(RENAMED, EXACT), invalid=True)
    yield Step("repeat-invalid", only=(RENAMED, EXACT), invalid=True)


def tree(prefix, leaves):
    for i in range(2 * leaves - 1, 0, -1):
        expr = "1" if i >= leaves else f"wrap_add({prefix}{2*i}(),{prefix}{2*i+1}())"
        yield f"fn {prefix}{i}()->u64{{{expr}}}\n"


def wide():
    # As in oproject/benchmark.py, use balanced trees to bound call depth.
    selected = "".join(tree("kept", 4096))
    other = "".join(tree("other", 2048))
    yield Step("cold", ((VENDOR, "fn order", selected + other + "fn order"),
                        (APP, "== 12", "== 12 && kept1() == 4096"),
                        (BILL, "== 5", "== 5 && other1() == 2048")))
    yield Step("warm", reuse="cold")
    yield Step("unrelated", ((VENDOR, "other2048()->u64{1}", "other2048()->u64{2}"),),
               failed=(SHORT,), reuse="cold", guard=True)
    yield Step("selected", ((VENDOR, "kept4096()->u64{1}", "kept4096()->u64{2}"),),
               failed=(SHORT, REMAINING))
    yield Step("repeat-failure", failed=(SHORT, REMAINING), reuse="selected")
    yield Step("test-body", ((APP, "== 4096", "== 4097"),), failed=(SHORT,))
    yield Step("repair", ((VENDOR, "other2048()->u64{2}", "other2048()->u64{1}"),),
               reuse="test-body", guard=True)
