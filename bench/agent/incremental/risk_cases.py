"""Small cumulative changes to the same locked stock project as the timing study."""

from dataclasses import dataclass

from .cases import APP, BILL, EXACT, PACK, REMAINING, RENAMED, SHORT, VENDOR, Step

NORMAL = "Remaining stock: 12\n"
# Keep the original resolved order without a use directive. This lets odelta
# compute a targeted plan in the traces that don't exercise imports.
EXPLICIT = ((PACK, "source src/main.oil\n  source src/receipt.oil",
                   "source src/receipt.oil\n  source src/main.oil"), (APP, "use receipt;\n\n", ""))


@dataclass(frozen=True)
class Change(Step):
    guard: bool = True
    output: str | None = NORMAL
    error: tuple = ()  # path, token, code, message


def requests(expr):
    """Use the same input in main and test_remaining. Anchor each call separately."""
    return tuple((APP, f"order(20, 8));\n{after}", f"order(20, {expr}));\n{after}")
                 for after in ("    write", "    bill.filled"))


def imported():
    yield Change("cold", (
        (BILL, "record Receipt", "const PACK_SIZE: u64 = 4;\nrecord Receipt"),
        (APP, "fn main", "const REQUESTED: u64[0..=20] = PACK_SIZE * 2;\nfn main"),
        *requests("REQUESTED")), guard=False)
    yield Change("resize-pack", ((BILL, "= 4;", "= 5;"),), failed=(REMAINING,),
                 output="Remaining stock: 10\n")
    yield Change("move-expectation", ((APP, "== 12", "== 10"),), output="Remaining stock: 10\n")
    error = (APP, "REQUESTED", "range", "constant outside declared range")
    yield Change("over-limit", ((BILL, "= 5;", "= 11;"),), stage="check", error=error, output=None)
    yield Change("repeat-error", stage="check", error=error, output=None)
    yield Change("restore", ((BILL, "= 11;", "= 4;"), (APP, "== 10", "== 12")), reuse="cold")


def private():
    sub = "wrap_sub(requested, stock)"
    # The helper stays inside the stock module, behind its public order function.
    yield Change("cold", (*EXPLICIT,
        (VENDOR, "enum Order", "// ovis export Order\n// ovis export order\nenum Order"),
        (BILL, "record Receipt", "// ovis export Receipt\n// ovis export receipt\nrecord Receipt"),
        (VENDOR, sub, "short_by(requested, stock)"),
        (VENDOR, "fn order", "fn reserve()->u64 { 0 }\n"
         f"fn short_by(requested:u64, stock:u64)->u64 {{ {sub} }}\nfn order"),
        (APP, "fn main", "fn requested_units()->u64 { 8 }\nfn main"),
        *requests("requested_units()")), guard=False)
    yield Change("unused", ((VENDOR, "{ 0 }", "{ 1 }"),), reuse="cold")
    yield Change("shortfall", ((VENDOR, sub, "wrap_add(requested, stock)"),), failed=(SHORT,))
    yield Change("changed-risk", ((APP, "{ 8 }", "{ 4 + 4 }"),), failed=(SHORT,))
    yield Change("both-branches", ((VENDOR, "requested <= stock", "requested < stock"),),
                 failed=(EXACT, SHORT))
    yield Change("repair-boundary", ((VENDOR, "requested < stock", "requested <= stock"),),
                 failed=(SHORT,), reuse="changed-risk")
    yield Change("repair-shortfall", ((VENDOR, "wrap_add(requested, stock)", sub),))
    yield Change("swap-parameters", ((VENDOR, "requested:u64, stock:u64", "stock:u64, requested:u64"),),
                 failed=(SHORT,))
    yield Change("restore", ((VENDOR, "stock:u64, requested:u64", "requested:u64, stock:u64"),),
                 reuse="repair-shortfall")
    yield Change("rename", ((APP, REMAINING, RENAMED),), stage="discover")
    yield Change("restore-name", ((APP, RENAMED, REMAINING),), reuse="restore")


def generic():
    layout = "stock:T, demand:T"
    yield Change("cold", (*EXPLICIT, (BILL, "record Receipt", f"record Pair<T>({layout});\nrecord Receipt"),
        (BILL, "fn receipt", "fn sample()->Pair<u64> { Pair(20, 8) }\nfn receipt"),
        *requests("sample().demand")), guard=False)
    yield Change("reorder", ((BILL, layout, "demand:T, stock:T"),), failed=(REMAINING,),
                 output="Remaining stock: 0\n")
    yield Change("label", ((BILL, "Pair(20, 8)", "Pair(stock:20, demand:8)"),))
    yield Change("update", ((BILL, "Pair(stock:20, demand:8)", "Pair(demand:8, ..Pair(9, 20))"),))
    yield Change("wrong-type", ((BILL, "demand:8", "demand:true"),), stage="check", output=None,
                 error=(BILL, "Pair(9, 20)", "check", "record update base type mismatch"))
    yield Change("restore", ((BILL, "demand:true", "demand:8"),), reuse="update")


def options():
    choice = ("fn requested(present:bool)->option<u64> { if present { some(8) } else { none } }\n"
              "fn quantity(q:option<u64>)->u64 { match q { some(n) { n } none { 7 } } }\n")
    yield Change("cold", (*EXPLICIT, (BILL, "fn receipt", choice + "fn receipt"),
        (BILL, "order(2, 7)", "order(2, quantity(requested(false)))"),
        *requests("quantity(requested(true))")), guard=False)
    yield Change("some-zero", ((BILL, "{ none }", "{ some(0) }"),), failed=(SHORT,))
    yield Change("none", ((BILL, "{ some(0) }", "{ none }"),), reuse="cold")
    yield Change("wrong-payload", ((BILL, "some(8)", "some(false)"),), stage="check", output=None,
                 error=(BILL, "}\nfn quantity", "check", "branches have different types"))
    yield Change("restore", ((BILL, "some(false)", "some(8)"),), reuse="cold")


TRACES = {"imported": imported, "private": private, "generic": generic, "options": options}
