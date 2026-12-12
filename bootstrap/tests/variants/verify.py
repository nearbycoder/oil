"""Check enum construction, matching and storage on the self-hosted compilers."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from generics.verify import main


def widths(source):
    # All eight tags share the widest layout. Reuse the same binding in
    # each arm and read every field, including the high bit of each word.
    records, variants, arms, calls, output = [], ["Empty(bool)"], [], [], []
    for n in range(1, 8):
        fields = ",".join(f"x{i}:u64" for i in range(n))
        records.append(f"record Row{n}({fields});")
        variants.append(f"Item{n}(Row{n})")
        values = [str(2**64 - 10 * n - i) for i in range(n)]
        output.extend(values)
        calls.append(f"show(Row.Item{n}(Row{n}({','.join(values)})));")
        body = "".join(f"print(r.x{i});" for i in range(n))
        arms.append(f"Row.Item{n}(r) {{ {body} }}")
    source.write_text("\n".join([
        *records,
        "enum Row { " + ", ".join(variants) + " }",
        "fn main()->unit needs{stdout}{", *calls, "show(Row.Empty(true)) }",
        "fn show(row:Row)->unit needs{stdout}{ match row {",
        *reversed(arms), 'Row.Empty(r) { print(if r { "end" } else { "bad" }) }',
        "} }",
    ]))
    return ("\n".join(output) + "\nend\n").encode()


if __name__ == "__main__":
    main(HERE, widths)
