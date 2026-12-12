"""Exercise interleaved guarded enum arms on the self-hosted compilers."""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from generics.verify import build, hosts, verify


def interleaved(source):
    # Eight open guard chains, then revisit the tags in two different orders.
    # The parameters and six copies occupy 57 words. Only the payload fits.
    tags = range(8)
    lines = [
        "record Row(a:u64,b:u64,c:u64,d:u64,e:u64,f:u64,g:u64);",
        "enum Packet {" + ",".join(f"V{i}(Row)" for i in tags) + "}",
        "fn select(p:Packet, mode:u64)->Row {",
        *(f"let copy{i}=p;" for i in range(6)),
        "match copy5 {",
    ]
    for mode, order, guard in [
        (0, tags, "if first(row, mode)"),
        (1, reversed(tags), "if mode == 1"),
        (2, [2, 5, 0, 4, 1, 7, 6, 3], ""),
    ]:
        for i in order:
            lines.append(f"Packet.V{i}(row) {guard} {{ Row(d:{10*i+mode}, ..row) }}")
    lines.extend([
        "} }",
        "fn first(r:Row, mode:u64)->bool { r.a > r.g && mode == 0 }",
        "fn show(prefix:u64, r:Row)->unit needs{stdout}{print(prefix);",
        *(f"print(r.{field});" for field in "abcdefg"),
        "}",
        "fn main()->unit needs{stdout}{",
    ])
    output = []
    for i in tags:
        values = [str(2**64 - 10*i - j) for j in range(1, 8)]
        for mode in range(3):
            packet = f"Packet.V{i}(Row({','.join(values)}))"
            lines.append(f"show({i}, select({packet}, {mode}));")
            output.extend([str(i), *values[:3], str(10*i+mode), *values[4:]])
    source.write_text("\n".join(lines + ["}"]))
    return ("\n".join(output) + "\n").encode()


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.sh [COMPILER_DIRECTORY]")
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        if len(sys.argv) == 2:
            compilers = Path(sys.argv[1])
        else:
            compilers = tmp
            boot = HERE.parents[1]
            runners, targets = hosts()
            host = next(cpu for cpu, runner in runners.items() if not runner)
            for target in targets:
                build([boot / "seeds" / f"oil-{host}"], boot / "oil.oil",
                      tmp / f"oil-{target}", target)
        verify(tmp, compilers, HERE, interleaved)
