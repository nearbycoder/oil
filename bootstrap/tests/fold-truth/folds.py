"""Check boolean fold outcomes against reads in the generated executables."""
from itertools import product
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
# Reuse the result-paths trace oracle, including its checks without writes.
sys.path.insert(0, str(HERE.parent / "result-paths"))
from verify import compare, program
from programs import BIND, BITS, boolean, case
from generics.verify import build, hosts

TICKET = "@ticket:result<bytes,bool>"


def matrix():
    # Run every count in each interval. A changing value may need a second
    # visit to witness a drop, so test negation over both parities.
    ranges = [("0", [0]), ("1", [1]), ("2", [2]),
              ("n", range(4)), ("n", range(1, 4))]
    steps = [
        ("b", lambda b, flag: b),
        ("let copy=b;let again=copy;again", lambda b, flag: b),
        ("invert(invert(b))", lambda b, flag: b),
        ("!b", lambda b, flag: not b),
        ("true", lambda b, flag: True),
        ("false", lambda b, flag: False),
        ("b||flag", lambda b, flag: b or flag),
        ("b&&flag", lambda b, flag: b and flag),
        ("if flag{b}else{false}", lambda b, flag: b and flag),
        ("if flag{true}else{b}", lambda b, flag: b or flag),
    ]
    for (limit, counts), seed, read in product(ranges, BITS, BITS):
        params = TICKET + ",flag:bool"
        if limit == "n":
            params += f",n:u64[{counts[0]}..={counts[-1]}]"
        for step, update in steps:
            if step == "!b" and limit == "2":
                continue  # Proving two flips cancel would require counting visits.
            guard = "paid" if read else "!paid"
            body = (BIND + f"let paid=fold i in range({limit}) with b={boolean(seed)}"
                    f'{{write("v");{step}}};if {guard}{{touch(ticket)}};if paid{{ok(1)}}else{{ok(0)}}')
            samples = []
            for n, flag, live in product(counts, BITS, BITS):
                args = f"issue({boolean(live)}),{boolean(flag)}" + (f",{n}" if limit == "n" else "")
                value = seed
                for _ in range(n):
                    value = update(value, flag)
                samples.append((args, "B" + "v" * n + "R" * (value == read) + f"={int(value)}"))
            yield case(params, body, samples)


def transfers():
    # A read on the wrong outcome must fail even after aliases, calls,
    # nested loops, enum guards or reuse of a local slot.
    padding = "".join(f"let pad{i}=0;" for i in range(59))
    for prefix, expr, value in [
        ("", "fold i in range(2) with b=true{b}", True),
        ("", "fold i in range(2) with b=false{if b{true}else{b}}", False),
        ("", "fold i in range(2) with b=true{for j in range(2){if b{continue};break};b}", True),
        ("", "fold i in range(2) with b=false{let x=!b;invert(x)}", False),
        ("", "fold i in range(2) with b=true{fold j in range(2) with c=false{b}}", True),
        ("", "fold i in range(2) with b=true{fold j in range(1) with c=b{c}}", True),
        ("", "fold i in range(2) with b=true{match issue(b){ok(x){true}err(e){false}}}", True),
        ("if true{let x=fold i in range(2) with a=true{a};};",
         "fold i in range(2) with b=false{b}", False),
        (padding, "fold i in range(2) with b=true{b}", True),  # accumulator in slot 63
    ]:
        for read in BITS:
            guard = "x" if read else "!x"
            body = (BIND + prefix + f"let paid={expr};let copy=paid;match Route.Sale(copy)"
                    f"{{Route.Sale(x) if {guard}{{touch(ticket)}} _{{}}}};ok(1)")
            yield case(TICKET, body, [("issue(true)", "B" + "R" * (value == read) + "=1")])

    # Unknown inputs and callback results cannot inherit the initial truth.
    for params, expr, samples in [
        ("seed:bool", "fold i in range(2) with b=seed{b}", [("false", "B=1"), ("true", "BR=1")]),
        ("f:fn(bool)->bool,n:u64[1..=2]", "fold i in range(n) with b=true{f(b)}",
         [("invert,1", "B=1"), ("invert,2", "BR=1")]),
        ("n:u64[1..=2]", "fold i in range(n) with b=true{if i==0{b}else{false}}",
         [("1", "BR=1"), ("2", "B=1")]),
    ]:
        body = BIND + f"let paid={expr};if paid{{touch(ticket)}};ok(1)"
        yield case(TICKET + "," + params, body, [(f"issue(true),{a}", trace) for a, trace in samples])

    for seed in BITS:
        prefix = BIND + f"let paid=fold i in range(2) with b={boolean(seed)}{{b}};"
        for action, skipped in [
            ("let valid=try start(paid);touch(ticket);", "!41"),
            ("for j in range(1){if !paid{continue};touch(ticket)};", "=1"),
            ("while true{if !paid{break};touch(ticket);break};", "=1"),
        ]:
            yield case(TICKET, prefix + action + "ok(1)", [("issue(true)", "BR=1" if seed else "B" + skipped)])

    # Only the empty exit owes a read. Route it to either branch.
    for guard, traces in [("", ["B=1", "BRR=1", "BRRR=1"]), ("!", ["BR=1", "BR=1", "BRR=1"])]:
        body = BIND + f"if {guard}(fold i in range(n) with b=false{{touch(ticket);true}}){{touch(ticket)}};ok(1)"
        yield case(TICKET + ",n:u64[0..=2]", body,
                   [(f"issue(true),{n}", trace) for n, trace in enumerate(traces)])

    # A fresh result is read on the first visit. The second visit may
    # take a different branch, even if the final boolean equals the seed.
    for read in BITS:
        action = "touch(ticket)" if read else "if b{touch(ticket)}"
        body = "let paid=fold i in range(2) with b=true{let @ticket=issue(b);" + BIND + action + ";!b};ok(1)"
        yield case("", body, [("", "BRB" + "R" * read + "=1")])


def exits():
    for before, (stop, visits) in product(BITS, [("stop()", 1), ("if !b{stop()}", 2), ("maybeStop(!b)", 2)]):
        early, late = ("touch(ticket);", "") if before else ("", "touch(ticket);")
        body = (BIND + early + 'let paid=fold i in range(2) with b=true{write("v");' +
                stop + ";!b};" + late + "ok(1)")
        yield case(TICKET, body, [("issue(false)", "B" + "R" * before + "v" * visits)], status=23)


def verify(compiler, host, tmp):
    path = tmp / "folds.oil"
    cases = [*matrix(), *transfers()]
    accepted = []
    for start in range(0, len(cases), 32):
        batch = cases[start:start + 32]
        results = compare(compiler, host, path, batch)
        accepted.extend(c for c, (drop, _) in zip(batch, results) if not drop)
    for c in exits():
        cases.append(c)
        (drop, _), = compare(compiler, host, path, [c])
        if not drop:
            accepted.append(c)
    path.write_text(program(accepted).replace("@", ""))
    plain, checked = tmp / "plain", tmp / "checked"
    build(compiler, path, plain, host)
    subprocess.run([*compiler, "build", "--must-use", "--strict-borrows", path, "-o", checked,
                    "--target", host], check=True, timeout=30)
    assert plain.read_bytes() == checked.read_bytes()
    print(f"{host} {len(accepted)} accepted, {len(cases) - len(accepted)} rejected, "
          f"{sum(len(c.samples) for c in cases)} executions, byte-identical accepted builds")


if __name__ == "__main__":
    if len(sys.argv) > 2 or not sys.platform.startswith("linux"):
        raise SystemExit("usage on Linux: verify.sh [COMPILERS_DIRECTORY]")
    runners, _ = hosts()
    native = next(host for host, runner in runners.items() if not runner)
    with tempfile.TemporaryDirectory() as folder:
        for host, runner in runners.items():
            tmp = Path(folder) / host
            tmp.mkdir()
            compilers = Path(sys.argv[1]).resolve() if len(sys.argv) == 2 else tmp
            stage = compilers / f"oil-{host}"
            if len(sys.argv) == 1:
                build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            verify([*runner, stage], host, tmp)
