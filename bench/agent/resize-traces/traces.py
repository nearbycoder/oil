"""Cumulative checks across resizes, signature edits and real stock-project changes."""

from dataclasses import dataclass

from bench.agent.incremental import cases, risk_cases


@dataclass(frozen=True)
class Frame:
    name: str
    data: bytes
    skipped: int | None
    error: tuple = ()  # token, code, message


def frames(imported):
    base = (
        b"fn main()->unit{let qty=stock(8);}\n"
        b"fn test_remaining()->bool{stock(6)==5}\n"
        b"fn units(n:u64)->u64{n/2}\n"
        b"fn stock(n:u64[1..=9])->u64{wrap_add(units(n),cost(n))}\n"
        b"fn cost(n:u64)->u64{n/3}\n"
    )
    both = base.replace(b"/2", b"/2+1").replace(b"/3", b"/3+2")
    first = base.replace(b"/2", b"/2+1")
    last = base.replace(b"/3", b"/3+2")
    wide = base.replace(b"/2", b"/12").replace(b"/3", b"/30")
    yield Frame("cold", base, 0)
    yield Frame("repeat", base, 5)
    yield Frame("grow-two", both, 3)
    yield Frame("shrink-one", first, 4)
    yield Frame("cancel-deltas", last, 3)
    yield Frame("repeat-balanced", last, 5)
    yield Frame("swap-back", first, 3)
    yield Frame("shrink-other", base, 4)
    yield Frame("widen-two", wide, 3)
    yield Frame("narrow-two", base, 3)
    yield Frame("widen-one", base.replace(b"/2", b"/12"), 0)
    yield Frame("undo-width", base, 0)
    yield Frame("late-zero", both.replace(b"/3+2", b"/3/0"), None,
                ("/0", "range", "possible division by zero"))
    yield Frame("repair", both, 0)
    yield Frame("repeat-repair", both, 5)
    # A changed header invalidates an unchanged caller and the speculative cache.
    bound = base.replace(b"..=9", b"..=7")
    yield Frame("narrow-signature", bound, None, ("8)", "range", "argument outside declared range"))
    fixed = bound.replace(b"stock(8)", b"stock(7)")
    yield Frame("repair-caller", fixed, 0)
    yield Frame("repeat-caller", fixed, 5)
    yield Frame("widen-signature", base, 0)
    yield Frame("regrow", both, 3)
    assertion = both.replace(b"==5", b"==8")
    yield Frame("change-test-body", assertion, 4)
    renamed = assertion.replace(cases.REMAINING.encode(), cases.RENAMED.encode())
    yield Frame("rename-test", renamed, 0)
    yield Frame("repeat-rename", renamed, 5)
    invalid = renamed.replace(b"test_inventory()", b"test_inventory(n:u8)")
    yield Frame("parameterized-test", invalid, 0)
    yield Frame("repeat-parameterized", invalid, 5)
    yield Frame("restore-name", both, 0)
    yield Frame("unknown-callee", both.replace(b"stock(6)", b"stale(6)"), None,
                ("stale(6)", "name", "unknown function"))
    yield Frame("repair-name", both, 0)
    yield Frame("repeat-name", both, 5)
    constant = b"const PACK_SIZE:u64=4;\n" + both.replace(b"stock(8)", b"stock(PACK_SIZE)")
    yield Frame("constant", constant, 0)
    yield Frame("change-constant", constant.replace(b"=4;", b"=5;"), 0)
    yield Frame("repeat-constant", constant.replace(b"=4;", b"=5;"), 0)
    yield Frame("restore-eligible", both, 0)
    yield Frame("warm-before-import", both, 5)
    for step in ("import", "repeat-import"):
        yield Frame(step, imported, None, ("use receipt;", "check", "ocheck does not support imports"))
    yield Frame("after-import", both, 0)
    yield Frame("repeat-after-import", both, 5)


def membership():
    # Apply the stock trace's membership edits directly to the original example.
    for step in cases.stock():
        if step.name in ("cold", "warm", "rename", "retarget", "invalid-signature", "repeat-invalid"):
            yield risk_cases.Change(**vars(step))
    yield risk_cases.Change("restore-signature",
                            ((cases.APP, cases.RENAMED + "(n:u8)", cases.RENAMED + "()"),),
                            only=(cases.RENAMED, cases.EXACT), reuse="retarget", guard=False)
    yield risk_cases.Change("restore-name", ((cases.APP, cases.RENAMED, cases.REMAINING),), reuse="cold")


PROJECTS = {"imported": risk_cases.imported, "membership": membership}
