"""Fixed inputs and runtime expectations for the two Linux compilers."""

from importlib import import_module

from bench.language import workloads
from bench.language.workloads import Case

original = import_module("bench.agent.compiler-cost.run")

# Paths are relative to bootstrap/. Compile the same *old* oil.oil on both sides.
REAL = {name: original.APPS[name] for name in ("oil", "ojq", "oawk", "ofmt")}
REAL["wire"] = ["lib/wire/wire.oil", "lib/wire/examples/packet.oil", "lib/wire/examples/main.oil"]
REAL["snapshot"] = ["lib/snapshot/snapshot.oil", "lib/snapshot/tests.oil"]
REAL["reuse"] = ["lib/snapshot/snapshot.oil", "lib/snapshot/reuse.oil"]
REAL["frames"] = ["lib/frames/frames.oil", "lib/frames/tests/contracts.oil"]
STDOUT = {
    "wire": (b"Signal (dBm) -73\nUTC offset (min) -360\nUnix time (s) 1700000000\n"
             b"Temperature (0.01 C) -525\nElevation (mm) 1234567\n"),
    "reuse": b"live byte 7\nsaved byte 255\nsaved NUL 0\n",
}
# The final file of each input intentionally mutates a live view.
CHANGED = {"snapshot": b"packed_copy(15, 14, 4)", "reuse": b"slice_put(frame, 2, 7)",
           "frames": b"packed_set(600, packed_get(3 + i))"}

BASE, LOANS = 12_000_000, 60
FUNCTIONS, ROUNDS = 20, 80
NEAR = BASE + 16 * 29 + 8
FAR = NEAR + 16_000_000

HEADER = """fn expect(n:u64,want:u64)->unit needs{native}{
    if n!=want{process_exit(3)}
}
fn verify(r:result,want:u64)->unit needs{native}{
    match r{ok(n){expect(n,want)} err(e){process_exit(4)}}
}
"""
WRITES = ("expect(packed_set(dst,40),40);", "expect(put_cell(idx,41),41);",
          "verify(slice_put(writer,0,42),42);")


def bindings(count, dest):
    # Padding keeps every following token at the same offset in the controls.
    lines = [f"{'borrow' if i < count else 'let   '} v{i}=packed_slice({BASE + i * 16},8);"
             for i in range(LOANS)]
    lines.extend([f"let dst={dest};", f"let idx={dest // 8};", f"let writer=packed_slice({dest},8);"])
    return lines


def loans(count, where):
    dest = {"near": NEAR, "far": FAR}[where]
    body = bindings(count, dest) + list(WRITES) * ROUNDS
    body.append("expect(packed_get(dst),42);")
    body.extend(f"verify(slice_get(v{i},0),0);" for i in range(LOANS))
    lines = [HEADER]
    for i in range(FUNCTIONS):
        lines.extend([f"fn exercise{i}()->unit needs{{native}}{{", *body, "}"])
    lines.append("fn main()->unit needs{native,stdout}{")
    lines.extend(f"exercise{i}();" for i in range(FUNCTIONS))
    lines.append("print(42)}\n")
    return Case(f"{where}-{count}", {"main.oil": "\n".join(lines).encode()}, b"42\n")


def overlaps():
    # Untimed negative controls. Each store alone hits the first, middle or
    # last loan. A successful ordinary execution must observe the mutation.
    for i in (0, 29, LOANS - 1):
        for j, write in enumerate(WRITES):
            lines = [HEADER, "fn main()->unit needs{native,stdout}{",
                     *bindings(LOANS, BASE + 16 * i), write,
                     f"verify(slice_get(v{i},0),{40 + j});", f"print(packed_get(dst))}}\n"]
            op = ("packed_set", "put_cell", "slice_put")[j]
            source = "\n".join(lines).encode()
            case = Case(f"hit-{i}-{op}", {"main.oil": source}, f"{40 + j}\n".encode())
            yield case, source.index(op.encode() + b"(")


def inputs(root):
    for name, paths in REAL.items():
        yield Case(name, {p: (root / p).read_bytes() for p in paths}, STDOUT.get(name, b""))
    yield workloads.many_functions()
    yield workloads.fanout().with_reverse_order().forward
    yield original.records()
    for where in ("near", "far"):
        for count in (0, 1, LOANS):
            yield loans(count, where)


def smoke(case):
    return original.SMOKE.get(case.name, ([], b"", case.stdout))
