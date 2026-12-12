"""Check file-local calls, callbacks and diagnostics on generated Linux Oil graphs."""
import argparse
from pathlib import Path
import random
import sys
import tempfile

BOOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BOOT / "tests"))
from forward.verify import run
from generics.verify import build, hosts
from multi.verify import check


def source(folder, name, body):
    path = folder / f"{name}.oil"
    path.write_bytes(body.encode())
    return path


def accepted(compiler, folder, size):
    # Every node returns a distinct value through an ordinary function.
    # The two private names share a hash bucket. Even and odd files also
    # disagree on which argument of their private apply is the callback.
    rng = random.Random(size)
    bodies, imports, values = [], [], []
    for i in range(size):
        parents = [] if i == 0 else [i - 1, rng.randrange(i)]
        salt, scale = rng.getrandbits(64), 2 * i + 3
        values.append(((salt + sum(values[j] for j in parents)) * scale) % (1 << 64))
        expr = str(salt)
        for j in parents:
            expr = f"wrap_add({expr},node{j}())"
        params = ["f:fn(u64)->u64", "x:u64"]
        args = ["widget0102", expr]
        if i % 2:
            params.reverse()
            args.reverse()
        tag = 'let tag="discarded callback";' if i == size - 1 else ""
        lines = [
            f"private fn widget0102(x:u64)->u64{{{tag}wrap_mul(x,{scale})}}",
            f"private fn apply({','.join(params)})->u64{{f(x)}}",
            f"private fn widget0018()->u64{{apply({','.join(args)})}}",
            f"fn node{i}()->u64{{widget0018()}}",
        ]
        bodies.append(lines)
        imports.append("".join(f"use m{j};" for j in reversed(parents)))

    # The last node is imported but unreachable. Its private functions
    # have the same spellings as the ones required by every live node.
    expected = "".join(f"{n}\n" for n in values[:-1]).encode()
    prints = ";".join(f"print(node{i}())" for i in range(size - 1))
    bodies.append(["fn main()->unit needs{stdout}{" + prints + "}"])
    imports.append(f"use m{size-1};use m{size-2};use m{size-1};")
    indices = list(range(size + 1))
    shuffled = rng.sample(indices, len(indices))
    for uses, forward, roots in [(False, False, indices), (False, True, indices[::-1]),
                                 (False, True, shuffled), (True, True, [size]),
                                 (True, False, [size // 2, size, 0])]:
        files = []
        for i, lines in enumerate(bodies):
            prefix = imports[i] if uses else ""
            body = "\n".join(reversed(lines) if forward else lines)
            files.append(source(folder, f"m{i}", prefix + body))
        paths = [files[i] for i in roots]
        report = check(compiler, *paths, flags=("--json",), ok=True)
        assert report["count"] == 4 * size + 1, report
        assert report["sourceBytes"] == sum(p.stat().st_size + 1 for p in files) - 1, report
        assert check(compiler, *paths, ok=True) == report
        for flags in [(), ("--reachable",)]:
            exe = folder / "app"
            p = run([*compiler, "build", *flags, *paths, "-o", exe])
            assert not p.stdout and not p.stderr, p
            data = exe.read_bytes()
            assert (b"discarded callback" in data) == (not flags), (size, roots, flags)
            p = run([*compiler[:-1], exe])
            assert p.stdout == expected and not p.stderr, (size, roots, flags, expected, p)
            exe.unlink()


def location(order, path, marker, name=None):
    data = path.read_bytes()
    token = marker.encode()
    assert data.count(token) == 1, (path, marker)
    start = data.index(token)
    base = sum(p.stat().st_size + 1 for p in order[:order.index(path)])
    span = dict(file=str(path), byte=start, combinedByte=base + start,
                line=1 + data.count(b"\n", 0, start), column=start - data.rfind(b"\n", 0, start))
    if name is not None:
        assert marker.startswith(name)
        span["endByte"] = start + len(name.encode())
    return span


def rejected(compiler, paths, issue, detail=None, others=()):
    for flags, expected in [((), [issue]), (("--all",), [issue, *others]), (("--detail",), [detail or issue])]:
        rows = check(compiler, *paths, flags=("--json", *flags))["diagnostics"]
        assert rows == expected, (paths, flags, rows, expected)
    exe = paths[0].parent / "invalid"
    mapping = exe.with_suffix(".map")
    for flags in [(), ("--reachable",)]:
        p = run([*compiler, "build", *flags, "--map", mapping, *paths, "-o", exe], status=2)
        assert not p.stdout and p.stderr == f"{issue['message']} {issue['combinedByte']}\n".encode(), p
        assert not exe.exists() and not mapping.exists(), p


def diamond(folder, bodies):
    # Combined offsets follow explicit inputs then first discovery. The
    # compiler checks declarations in dependency-first order instead.
    imports = ["", "use m0;", "use m0;", "use m2;use m1;use m2;"]
    for uses, roots, discovery, declarations in [
        (False, "0123", "0123", "0123"), (False, "3210", "3210", "3210"),
        (True, "3", "3201", "0213"), (True, "13", "1302", "0123"),
    ]:
        files = [source(folder, f"m{i}", (imports[i] if uses else "") + "\r\n" + body)
                 for i, body in enumerate(bodies)]
        paths = [files[int(i)] for i in roots]
        yield files, paths, [files[int(i)] for i in discovery], [int(i) for i in declarations]


def faults(compiler, folder):
    # Only m1 requires a flag. Dropping it would be valid against any of
    # the other three signatures. Even the reachable build must reject it.
    bodies = [f"fn node{i}(x:u64)->u64{{local(x)}}\nprivate fn local(x:u64)->u64{{x}}" for i in range(4)]
    bodies[3] += "\nfn main()->unit{}"
    for args, marker, bad, code, message, fields in [
        ("x", ")}", "", "missing", "too few arguments", dict(expectedCount=2, actualCount=1)),
        ("x,42", "42", "42", "type", "argument type mismatch", dict(actualType="u64")),
        ("x,true,42", "42", "42", "excess", "too many arguments", dict(expectedCount=2, actualCount=3)),
    ]:
        bodies[1] = (f'fn node1(x:u64)->u64{{let tag="λ";local({args})}}\r\n'
                     'private fn local(x:u64,keep:bool)->u64{if keep{x}else{0}}')
        for files, paths, order, _ in diamond(folder, bodies):
            path = files[1]
            issue = dict(location(order, path, f"local({args})"), code="check", message="invalid arguments")
            detail = dict(location(order, path, marker, bad), code=f"call.{code}", message=message,
                          callee="local", **fields)
            if code == "excess":
                detail.update(argumentIndex=2, declaration=location(order, path, "local(x:", "local"))
            else:
                detail.update(argumentIndex=1, expectedType="bool", parameter="keep",
                              declaration=location(order, path, "keep:", "keep"))
            rejected(compiler, paths, issue, detail)

    # Removing a private definition must not bind to a matching peer.
    bodies[1] = "fn node1(x:u64)->u64{local(x)}"
    for files, paths, order, _ in diamond(folder, bodies):
        issue = dict(location(order, files[1], "local"), code="name", message="unknown function")
        rejected(compiler, paths, issue)

    # An ordinary declaration conflicts with all private peers. The
    # diagnostic selects the opening parenthesis of the later declaration.
    bodies[1] += "\nprivate fn local(x:u64)->u64{x}"
    bodies[3] = bodies[3].replace("private ", "")
    for files, paths, order, declarations in diamond(folder, bodies):
        second = declarations[1] if declarations[0] == 3 else 3
        issue = dict(location(order, files[second], "(x:u64)->u64{x}"),
                     code="check", message="duplicate function")
        rejected(compiler, paths, issue)


def failed_callbacks(compiler, folder):
    # Only m0's caller should be suppressed. m1 has a valid callback and
    # a later error of its own, while m2 has no callback in scope.
    bodies = [
        "fn apply(f:fn(u64)->u64,x:u64)->u64{f(x)}\n"
        "fn node0(x:u64)->u64{apply(tune,x)}\nprivate fn tune(x:u64)->u64{broken}",
        "fn node1(x:u64)->u64{let y=apply(tune,x);unrelated}\nprivate fn tune(x:u64)->u64{x}",
        "fn node2(x:u64)->u64{apply(tune,x)}",
        "fn main()->unit{let n=node0(3);}",
    ]
    for files, paths, order, declarations in diamond(folder, bodies):
        first = dict(location(order, files[0], "broken"), code="name", message="unknown binding")
        peers = {
            1: dict(location(order, files[1], "unrelated"), code="name", message="unknown binding"),
            2: dict(location(order, files[2], "tune"), code="name", message="unknown function"),
        }
        rejected(compiler, paths, first, others=[peers[i] for i in declarations if i in peers])


def cycles(compiler, folder):
    # The import diamond stays acyclic. The call ring closes on a private
    # turn in m0 or m3, through a direct call or a callback respectively.
    bodies = []
    for i in range(4):
        expr = "apply(turn,x)" if i == 3 else "turn(x)"
        bodies.append(f"private fn turn(x:u64)->u64{{node{(i + 1) % 4}(x)}}\r\n"
                      f"fn node{i}(x:u64)->u64{{{expr}}}")
    bodies[0] += "\nfn apply(f:fn(u64)->u64,x:u64)->u64{f(x)}"
    bodies[3] += "\nfn main()->unit{}"
    for files, paths, order, declarations in diamond(folder, bodies):
        first = declarations[0]
        edges = []
        for step in range(4):
            i = (first + step) % 4
            j = (i + 1) % 4
            here, there = files[i], files[j]
            edges.append(dict(location(order, here, f"node{j}(x)", f"node{j}"),
                              caller="turn", callee=f"node{j}", kind="call",
                              declaration=location(order, there, f"node{j}(x:", f"node{j}")))
            edges.append(dict(location(order, there, "turn," if j == 3 else "turn(x)", "turn"),
                              caller=f"node{j}", callee="turn", kind="callback" if j == 3 else "call",
                              declaration=location(order, there, "turn(x:", "turn")))
        message = "recursive call cycle"
        closing = "turn," if first == 3 else "turn(x)"
        issue = dict(location(order, files[first], closing), code="name", message=message)
        detail = dict(edges[-1], code="call.cycle", message=message, cycle=edges)
        rejected(compiler, paths, issue, detail)

    # A use cycle is diagnosed during loading, before the call cycle.
    files = [source(folder, f"m{i}", f"use m{(i + 1) % 4};\n" + body) for i, body in enumerate(bodies)]
    issue = dict(location(files, files[-1], "m0;"), code="check", message="cyclic import")
    rejected(compiler, files[:1], issue)


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     epilog="Set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64 to run both.")
    parser.add_argument("stages", nargs="?", type=Path,
                        help="compiler directory (default builds temporary stages from bootstrap/oil.oil)")
    stages = parser.parse_args().stages
    if not sys.platform.startswith("linux"):
        raise SystemExit("Requires Linux x64 or ARM64")
    runners, targets = hosts()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        if stages is None:
            stages = folder
            native = next(cpu for cpu, runner in runners.items() if not runner)
            for target in targets:
                build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", stages / f"oil-{target}", target)
        for host, runner in runners.items():
            compiler = [*runner, stages.resolve() / f"oil-{host}"]
            for size in (8, 17):
                accepted(compiler, folder, size)
            faults(compiler, folder)
            failed_callbacks(compiler, folder)
            cycles(compiler, folder)
            print(f"{host} verified private call graphs, reordered imports, diagnostics and cycles")


if __name__ == "__main__":
    main()
