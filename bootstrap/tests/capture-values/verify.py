"""Check strict capture commits selected by known workspace bytes on Linux."""
import argparse
from importlib import import_module
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
checks = import_module("helper-loans.verify")
local = import_module("capture-loans.verify")

# Probe the interior of a nonzero window, after a period boundary.
FILL = """for k in range(22) {
    let stored = packed_set(wrap_add(k, 37), wrap_add(wrap_add(13, k) % 9, 43));
};"""
WINDOW = bytes(43 + (13 + k) % 9 for k in range(22))
GUARD = f"packed_get(45) == {WINDOW[8]}"


def witness(name, setup, output, data, *, dest="8", cap="4", start=8, capacity=4, helpers=""):
    # The loan covers the first byte of cell 10. Compare that byte and
    # the entire five-cell window, including overflow and spare cells.
    memory = bytearray([255]) * 40
    if len(data) <= capacity:
        at = (start - 8) * 8
        memory[at:at + 8 * len(data)] = b"".join(b.to_bytes(8, "little") for b in data)
        finish = f"expect(capture_end(), {len(data)});"
    else:
        finish = "failed(capture_end(), 27);"
    if memory[16] != 255:
        finish = finish.replace("capture_end()", "@capture_end()")
    source = local.HEADER + f"""
fn main()->unit needs{{native,stdout}}{{
    for j in range(40) {{ let seed=packed_set(j+64,255); }};
    {setup}
    borrow view=packed_slice(80,1);
    let before=value(slice_get(view,0));
    expect(capture_begin({dest}, {cap}), 0);
    {output}
    {finish}
    let a=emit_byte(before);
    let b=emit_byte(value(slice_get(view,0)));
    expect(packed_write(64,40),40)
}}
{helpers}
"""
    return name, source, bytes([255, memory[16]]) + memory


def choices():
    # Change which arm runs and which arm overlaps independently. A
    # capacity enclosing the loan cannot distinguish any of these pairs.
    for first, predicate in [(True, GUARD), (False, f"{WINDOW[8]} != packed_get(45)")]:
        for hit in (True, False):
            def select(long, short):
                a, b = (long, short) if first == hit else (short, long)
                return f"if {predicate} {{ {a} }} else {{ {b} }}"

            suffix = ("then" if first else "else") + ("-hit" if hit else "-safe")
            text = select('"é!"', '"é"')
            yield witness("bytes-" + suffix, FILL, f"write({text});", ("é!" if hit else "é").encode())
            number = select("100", "99")
            yield witness("integer-" + suffix, FILL, f"let number={number}; write(number);",
                          b"100" if hit else b"99")
            n = 3 if hit else 2
            count = select("3", "2")
            yield witness("count-" + suffix, FILL, f"expect(packed_write(37, {count}),{n});", WINDOW[:n])
            yield witness("dest-" + suffix, FILL, 'write("x");', b"x",
                          dest=select("10", "11"), start=10 if hit else 11)
            yield witness("capacity-" + suffix, FILL, 'write("abc");', b"abc", cap=count, capacity=n)


def stores():
    yield "zero-byte", "let z=packed_set(51,0);", "packed_get(51)==0"
    yield "last-byte", "let z=packed_set(33554431,255);", "packed_get(33554431)>=255"
    yield "point-update", FILL + "let z=packed_set(45,17);", "17==packed_get(45)"
    yield "repeat", "let z=packed_set(51,9);let y=packed_set(51,11);", "packed_get(51)==11"
    yield "one", "for k in range(1){let s=packed_set(wrap_add(33,k),7);};", "packed_get(33)==7"
    yield "checked-add", "for k in range(9){let s=packed_set(33+k,70+k);};", "packed_get(41)==78"
    yield "constant", "for k in range(23){let s=packed_set(k,87);};", "packed_get(19)==87"
    yield "period", "for k in range(300){let s=packed_set(200+k,k%256);};", "packed_get(499)==43"
    yield "saved", FILL + f"let chosen={GUARD}; let z=put_cell(5,0);", "chosen"
    yield "disjoint", FILL + "let z=packed_set(11,0);let y=packed_set(12,0);", GUARD
    yield "last-window", "for k in range(9){let s=packed_set(33554423+k,77+k);};", "packed_get(33554431)==85"


def controls():
    # Each runtime predicate is false. A stale entry, missed transfer or
    # unexecuted store could incorrectly select the long arm.
    yield "no-init", "", GUARD, ""
    yield "partial", "for k in range(9){if k==4{break};let z=packed_set(37+k,46);};", GUARD, ""
    yield "skipped", "for k in range(9){if k==8{continue};let z=packed_set(37+k,46);};", GUARD, ""
    yield "empty", "for k in range(0){let z=packed_set(wrap_add(45,k),46);};", GUARD, ""
    yield "conditional", "for k in range(9){if k<7{let z=packed_set(37+k,46);};};", GUARD, ""
    yield "two-writes", FILL.replace("};", "let z=packed_set(45,0);};"), GUARD, ""
    yield "unknown", "let address=put_cell(0,45);" + FILL + "let z=packed_set(cell(0),0);", GUARD, ""
    yield "cell", FILL + "let z=put_cell(5,0);", GUARD, ""
    yield "alias", FILL + "expect(slice_put(packed_slice(44,3),1,0),0);", GUARD, ""
    yield "copy", FILL + "let z=packed_copy(45,0,1);", GUARD, ""
    yield "helper", FILL + "outer();", GUARD, """
fn outer()->unit needs{native}{inner()}
fn inner()->unit needs{native}{let a=packed_set(0,1);let b=packed_set(45,0);}
"""
    yield "deferred", FILL + "expect(run(defer(change,45),0),0);", GUARD, """
fn change(i:u64,x:u64)->result needs{native}{ok(packed_set(i,x))}
"""
    yield "prior-commit", FILL + 'expect(capture_begin(5,1),0);write("Q");expect(capture_end(),1);', GUARD, ""
    yield "branch-store", FILL + "if true {let x=packed_set(45,0);};", GUARD, ""
    yield "back-edge", FILL + "while packed_get(45)!=0 {let x=packed_set(45,0);};", GUARD, ""


def programs():
    yield from choices()
    yield witness("read-helper", FILL + "let x=read();", f'print(if {GUARD} {{99}} else {{9}});', b"99\n",
                  helpers="fn read()->u64 needs{native}{packed_get(45)}")
    yield witness("saved-length", FILL + f'let text=if {GUARD} {{"abc"}} else {{"a"}};let z=put_cell(5,0);',
                  "write(text);", b"abc")
    for name, setup, predicate in stores():
        output = f'let text:bytes=if {predicate} {{"ab!"}} else {{"ab"}}; let copy=text; write(((copy)));'
        yield witness(name, setup, output, b"ab!")
    for name, setup, predicate, helpers in controls():
        output = f'write(if {predicate} {{"ab!"}} else {{"ab"}});'
        yield witness(name, setup, output, b"ab", helpers=helpers)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", type=Path, nargs="?", help="directory of staged Linux compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    args = parser.parse_args()
    runners, _ = checks.hosts()
    if not __debug__ or not sys.platform.startswith("linux"):
        parser.error("requires Linux with Python assertions enabled")
    if args.both and len(runners) != 2:
        parser.error("--both requires QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    native = next(host for host, runner in runners.items() if not runner)
    cases = list(programs())
    assert len({name for name, _, _ in cases}) == len(cases)
    for host, runner in runners.items():
        with tempfile.TemporaryDirectory() as folder:
            tmp = Path(folder)
            stage = (args.compilers or tmp).resolve() / f"oil-{host}"
            if not args.compilers:
                checks.build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stage, host)
            compiler = [*runner, stage]
            rejected = 0
            for name, source, trace in cases:
                path = tmp / f"{name}.oil"
                try:
                    errors = checks.decisions(compiler, path, source)
                    checks.images(compiler, host, path, errors, output=trace)
                    rejected += len(errors)
                except Exception:
                    print(host, name, source, sep="\n", file=sys.stderr)
                    raise
            print(f"{host} verified {len(cases)} executions, {rejected} exact capture_end rejections "
                  f"and {len(cases) - rejected} stable controls", flush=True)


if __name__ == "__main__":
    main()
