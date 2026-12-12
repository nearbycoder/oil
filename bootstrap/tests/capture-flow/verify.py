"""Check local capture commits across conditions, branches and counted loops."""
import argparse
from dataclasses import replace
from importlib import import_module
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
edge = import_module("capture-edge.verify")
from programs import Case, LOW_WINDOW, make_program, std_case

# Force analysis of both arms even when the runtime test selects one.
OPAQUE = "fn opaque(b: bool) -> bool { b }"


def outputs():
    yield "then", 'if opaque(true) { write("xy") };', b"xy"
    yield "else", 'if opaque(false) { write("x") } else { print("yz") };', b"yz\n"
    yield "nested", ('write("+"); if opaque(true) { if false { write("abc") } '
                     'else { write("12") } } else { write("xy") }; write("-");'), b"+12-"
    yield "selected", 'let flag = false; if flag { print("xyz") } else { write("!"); };', b"!"
    yield "exits", 'if opaque(false) { write("abcd"); process_exit(7) } else { write("!"); };', b"!"
    yield "loop", 'write("!"); for i in range(3) { write("λ"); }; write("?");', "!λλλ?".encode()
    yield "nested-loop", ('let n = 2; for i in range(n) { for j in range(3) { '
                          'let b = emit_byte(wrap_add(48, j)); }; };'), b"012012"
    yield "fold", 'let n = fold i in range(3) with a = 0 { print(7); wrap_add(a, i) };', b"7\n" * 3
    yield "uniform", 'for i in range(3) { if i == 1 { write(".") } else { write("-") }; };', b"-.-"
    yield "empty-loop", 'write("x"); for i in range(0) { write("yz"); }; write(".");', b"x."
    yield "loop-in-arm", 'if opaque(true) { for i in range(2) { write("xx"); }; };', b"xxxx"
    yield "skip-end", ('write("."); if false && value(capture_end()) == 1 { process_exit(3) }; '
                       'write("!");'), b".!"


def programs():
    targets = {"limit.if-cond-end", "limit.branch-write", "limit.loop-write"}
    for case in edge.cases():
        if case.name in targets:
            targets.remove(case.name)
            yield replace(case, limit=False)
    assert not targets, targets

    # One captured byte occupies one complete destination cell. Give
    # adjacent controls spare capacity extending across the loan.
    for name, code, data in outputs():
        n = len(data)
        end = 8 * (2 + n)
        yield std_case(name + ".last", end - 1, 1, 2, n, code, data, helpers=OPAQUE)
        yield std_case(name + ".adjacent", end, 1, 2, n + 2, code, data, helpers=OPAQUE, mark_end=False)
        yield std_case(name + ".overflow", 16, 1, 2, n - 1, code, data, helpers=OPAQUE, overflow=True)

    for name, code, data in [
        ("false", 'if false { write("x") };', b""),
        ("false-comparison", 'if 1 == 2 { write("x") };', b""),
        ("false-signed", 'if -2 > -1 { write("x") };', b""),
        ("false-bool", 'if true == false { write("x") };', b""),
        ("skipped-else", 'if true {} else { write("x") };', b""),
        ("zero", 'for i in range(0) { write("x"); };', b""),
        ("break", 'for i in range(4) { write("."); break; };', b"."),
        ("continue", 'for i in range(4) { continue; write("x"); };', b""),
        ("uneven", 'for i in range(4) { if i == 1 { write(".") }; };', b"."),
    ]:
        yield std_case(name, 16 + len(data) * 8, 1, 2, 5, code, data, mark_end=False)

    for name, expr in [("rhs", "2 != value({}capture_end())"),
                       ("logical", "true && value({}capture_end()) != 2"),
                       ("negated", "!(value(({}capture_end())) == 2)")]:
        for position in [31, 32]:
            condition = expr.format("@" if position == 31 else "")
            action = ('let b = value(capture_begin(2, 4)); write("ab"); '
                      f'if {condition} {{ process_exit(4) }};')
            marked = make_program(LOW_WINDOW, f"packed_slice({position}, 1)", action)
            yield Case(f"condition.{name}.{position}", marked, range(position, position + 1),
                       LOW_WINDOW, ((2, b"ab"),))


def check_large_count(compiler, tmp):
    # Two bytes per visit would wrap the total to two. Check without
    # executing the 2**63 + 1 iterations.
    source = tmp / "huge.oil"
    source.write_text(std_case("huge", 16, 1, 2, 4,
                               'for i in range(9223372036854775809) { write("!!"); };',
                               b"", overflow=True).marked)
    for extra in [(), ("--must-use",)]:
        assert not edge.check(compiler, source, (edge.STRICT, *extra))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="directory of staged Linux compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    args = parser.parse_args()
    if not __debug__ or not sys.platform.startswith("linux"):
        parser.error("requires Linux with Python assertions enabled")
    runners, _ = edge.hosts()
    if args.both and len(runners) != 2:
        parser.error("--both requires QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    native = next(host for host, runner in runners.items() if not runner)
    suite = list(programs())
    assert len({case.name for case in suite}) == len(suite)
    for host, runner in runners.items():
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                edge.build([edge.BOOT / "seeds" / f"oil-{native}"], edge.BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            _, counts = edge.verify_cases(compiler, host, tmp, suite, False)
            check_large_count(compiler, tmp)
            print(f"{host} verified {counts['rejected']} exact rejections, {counts['stable']} controls "
                  "and a large-count check", flush=True)


if __name__ == "__main__":
    main()
