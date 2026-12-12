"""Exercise final enum wildcards on the self-hosted compilers."""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from generics.verify import build, hosts, verify
from exclusive.verify import check


def widths(source):
    # Each packet uses eight words. The parameters and six copies leave
    # seven free slots for an explicit payload or the fallback's own row.
    tags = [2, 5, 0, 4, 1, 7, 6, 3]
    lines, variants, packets, values, arms = [], [], [], [], []
    for i in range(8):
        payload = "u64"
        if i:
            payload = f"Row{i}"
            fields = ",".join(f"x{j}:u64" for j in range(i))
            lines.append(f"record {payload}({fields});")
        variants.append(f"V{i}({payload})")
        row = [2**64 - 10 * i - j - 1 for j in range(max(i, 1))]
        values.append(row)
        arg = f"{payload}({','.join(map(str, row))})" if i else str(row[0])
        packets.append(f"Packet.V{i}({arg})")
        show = "".join(f"print(r.x{j});" for j in range(i)) or "print(r);"
        arms.append(f"Packet.V{i}(r) {{ print({i}); {show} }}")
    lines.extend(["enum Packet {" + ",".join(variants) + "}",
                  "fn show(p:Packet)->unit needs{stdout}{match p {", *arms, "} }"])

    calls, output = [], []
    for count in range(9):
        seen = tags[:count]
        lines.append(f"fn choose{count}(p:Packet, mode:u64)->Packet {{")
        lines.extend(f"let copy{i}=p;" for i in range(6))
        lines.append("match copy5 {")
        for i in seen:
            lines.append(f"Packet.V{i}(r) if mode == 0 {{ Packet.V{i}(r) }}")
        for i in reversed(seen):
            last = f"r.x{i-1}" if i else "r"
            lines.append(f"Packet.V{i}(r) if mode == 1 {{ Packet.V0({last}) }}")
        # A lone wildcard must work at 64 live slots, with no table row.
        lines.append("_ { let row=Row7(1,2,3,4,5,6,7); match p { _ { Packet.V7(row) } } } } }")
        for i, packet in enumerate(packets):
            for mode in range(3):
                calls.append(f"show(choose{count}({packet},{mode}));")
                if i in seen and mode == 0:
                    output.extend([i, *values[i]])
                elif i in seen and mode == 1:
                    output.extend([0, values[i][-1]])
                else:
                    output.extend([7, 1, 2, 3, 4, 5, 6, 7])
    source.write_text("\n".join([*lines, "fn main()->unit needs{stdout}{", *calls, "}"]))
    return "".join(f"{value}\n" for value in output).encode()


def origins(compiler, source):
    # A write must respect either possible source of the merged slice.
    for root in ("s", "t", "u"):
        source.write_text("""enum E { Data(slice), End(bool) }
fn main()->unit needs{native}{
    let s=packed_slice(0,1);
    let t=packed_slice(1,1);
    let u=packed_slice(2,1);
    let a=match E.Data(s) { E.Data(v) if slice_len(v)>0 { v } _ { t } };
    borrow view=ROOT;
    let w=slice_put(a,0,1);
}""".replace("ROOT", root))
        check(compiler, "--json", source)
        report = check(compiler, "--json", "--strict-borrows", source, ok=root == "u")
        if root != "u":
            issue, = report["diagnostics"]
            assert issue["message"] == "cannot write to slice while borrowed", issue


def obligations(compiler, source):
    # Each guard can read a result on both outcomes, or leave its false
    # path pending. A tag with no explicit arm bypasses all guard reads.
    for mask in range(32):
        guarded_b = mask & 1
        parts = []
        for tag, bit in (("A", 2), ("B", 4)):
            if tag == "B" and not guarded_b:
                continue
            guard = "take(status)" if mask & bit else "n"
            value = "take(status)" if mask & 8 else "n"
            parts.append(f"E.{tag}(n) if {guard}>0 {{{value}}}")
        fallback = "take(status)" if mask & 16 else "0"
        parts.append(f"_ {{{fallback}}}")
        source.write_text("enum E{A(u64),B(u64)}"
                          "fn take(r:result)->u64{match r{ok(n){n} err(e){e}}}"
                          "fn pick(e:E,status:result)->u64{match e{" + " ".join(parts) +
                          "}}fn main()->unit{}")
        all_guards = (mask & 2) and (not guarded_b or (mask & 4))
        ok = bool((all_guards or mask & 8) and ((guarded_b and all_guards) or mask & 16))
        report = check(compiler, "--json", "--strict-borrows", "--must-use", source, ok=ok)
        if not ok:
            issue, = report["diagnostics"]
            assert issue["code"] == "discarded-result", (mask, issue)
            assert issue["byte"] == source.read_bytes().index(b"status"), (mask, issue)


if __name__ == "__main__":
    if len(sys.argv) > 2:
        raise SystemExit("usage: verify.sh [COMPILER_DIRECTORY]")
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        runners, targets = hosts()
        if len(sys.argv) == 2:
            compilers = Path(sys.argv[1])
        else:
            compilers = tmp
            boot = HERE.parents[1]
            host = next(cpu for cpu, runner in runners.items() if not runner)
            for target in targets:
                build([boot / "seeds" / f"oil-{host}"], boot / "oil.oil",
                      tmp / f"oil-{target}", target)
        verify(tmp, compilers, HERE, widths, extra=" including 216 width and guard cases")
        for cpu, runner in runners.items():
            origins([*runner, compilers / f"oil-{cpu}"], tmp / "origins.oil")
            obligations([*runner, compilers / f"oil-{cpu}"], tmp / "obligations.oil")
            print(f"{cpu} verified merged slice origins and 32 wildcard result paths")
