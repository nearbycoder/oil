"""Exercise record updates on the self-hosted compilers."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from generics.verify import main


def subsets(source):
    # Keep the first argument live while producing the second. Reverse the
    # overrides so stack order differs from the declaration's register order.
    records, functions, calls, output = [], [], [], []
    for n in range(1, 9):
        fields = "abcdefgh"[:n]
        declaration = ", ".join(f"{f}: u64" for f in fields)
        body = " ".join(f"print({arg}.{f});" for arg in ("left", "right") for f in fields)
        records.append(f"record Row{n}({declaration});")
        functions.append(f"fn copy{n}(row: Row{n}) -> Row{n} {{ row }}")
        functions.append(f"fn show{n}(left: Row{n}, right: Row{n}) -> unit needs {{ stdout }} {{ {body} }}")
        base = [str(i + 1) for i in range(n)]
        calls.append(f"let base{n} = Row{n}({', '.join(base)});")
        for mask in range(1 << n):
            values = base.copy()
            args = []
            for i in reversed(range(n)):
                if mask & (1 << i):
                    values[i] = str(i + 11)
                    args.append(f"{fields[i]}: {values[i]}")
            args.append(f"..copy{n}(base{n})")
            calls.append(f"show{n}(base{n}, Row{n}({', '.join(args)}));")
            output.extend(base + values)
    source.write_text("\n".join([
        *records, *functions, "fn main() -> unit needs { stdout } {", *calls, "}",
    ]))
    return ("\n".join(output) + "\n").encode()


if __name__ == "__main__":
    main(HERE, subsets, extra=" including all 510 subsets for records of one to eight fields")
