"""Check indexed headers with python3 -m bench.sprint01.declarations.check BEFORE AFTER."""

import argparse
import tempfile
from pathlib import Path

from bootstrap.tests.forward import verify

from ...language import run as language


def check(folder, compilers, runners):
    # Fill the descriptor table exactly. The two widget names share a bucket
    # across the boundary between the compiled prefix and the pending suffix.
    # Query the pinned compilers. The active checkout can register more
    # primitives than the two historical versions in this experiment.
    paths = verify.sources(folder, "probe", ["fn main()->unit{}"])
    counts = set()
    for command in compilers.values():
        report = verify.check(command, paths, True)
        counts.add(report["tokenSlots"] - report["tokens"] - 1)  # omit EOF
    assert len(counts) == 1, "the comparison requires matching builtin tables"
    count = 16384 - counts.pop()
    prefix = "fn widget0018()->u64{18}"
    caller = "fn main()->unit needs{stdout}{print(widget0102())}"
    leaf = "export fn widget0102()->u64{wrap_add(widget0018(),84)}"
    rest = "".join(f"fn f{i}()->u64{{{i}}}\n" for i in range(count - 3))
    pending = [prefix, caller, rest, leaf]
    ordered = [prefix, leaf, caller, rest]
    images = verify.accept(folder, compilers, runners, "pending", pending, count, b"102\n")
    direct = verify.accept(folder, compilers, runners, "ordered", ordered, count, b"102\n")
    assert images == direct, "reordered bodies changed the expected DFS postorder"

    # A duplicate still takes precedence over the capacity diagnostic.
    verify.reject(folder, compilers, "full-duplicate", pending + ["fn widget0018@()->unit{}"],
                  "duplicate function", "check")
    verify.reject(folder, compilers, "overflow", pending + ["fn extra@()->unit{}"],
                  "too many functions", "check")

    # Indexed names also have to respect builtins, special forms, output
    # aliases and nominal types. @ marks the exact diagnostic byte.
    for name in ("wrap_add", "ok", "and_then", "match", "print", "write"):
        parts = [prefix, caller, leaf, f"fn {name}@()->unit{{}}"]
        verify.reject(folder, compilers, name, parts, "duplicate function", "check")
    parts = ["record Widget(id:u64);", prefix, caller, leaf, "fn @Widget()->unit{}"]
    verify.reject(folder, compilers, "record", parts, "duplicate function", "check")
    verify.reject(folder, compilers, "direct", [prefix, "fn widget0018@()->unit{}"],
                  "duplicate function", "check")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    compilers = {"before": [args.before.resolve()], "after": [args.after.resolve()]}
    runners = {cpu: language.runner("linux-" + cpu, language.HOST) for cpu in verify.TARGETS}
    with tempfile.TemporaryDirectory() as tmp:
        check(Path(tmp), compilers, runners)
    print("Verified both Linux targets at the function limit and checked duplicate diagnostics")


if __name__ == "__main__":
    main()
