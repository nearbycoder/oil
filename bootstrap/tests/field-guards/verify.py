"""Compare direct field guards with the exact reachable interval in each arm."""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from generics.verify import main
from ranges.verify import MAX, OPS


def matrix(source):
    records, declarations, calls, expected = [], [], [], []
    for lo in (0, 7, MAX - 3):
        hi = lo + 3
        kind = f"Row{lo}"
        records.append(f"record {kind}(x:u64[{lo}..={hi}]);")
        for n in range(max(0, lo - 1), min(MAX, hi + 1) + 1):
            for symbol, op in OPS.items():
                for reverse in (False, True):
                    name = f"test{len(declarations)}"
                    test = f"{n}{symbol}r.x" if reverse else f"r.x{symbol}{n}"
                    arms = {True: [], False: []}
                    for value in range(lo, hi + 1):
                        result = op(n, value) if reverse else op(value, n)
                        arms[result].append(value)
                        calls.append(f"print({name}({kind}({value})));")
                        expected.append(f"{int(result)}\n")
                    code = []
                    for result, values in arms.items():
                        check = ""
                        if values:
                            check = f"let v:u64[{min(values)}..={max(values)}]=r.x;"
                        code.append("{" + check + str(int(result)) + "}")
                    declarations.append(f"fn {name}(r:{kind})->u64{{if {test}{code[0]}else{code[1]}}}")
    # Exercise the last nominal descriptor, the eighth field and the
    # final local slot with two independent guard proofs active.
    records.append("record Wide(a:u64,b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64);")
    records.extend(f"record Pad{i}(flag:bool);" for i in range(255 - len(records)))
    records.append("record Last<T>(v:T);")
    declarations.extend([
        "fn full(x:Wide)->u64{",
        *(f"let p{i}=0;" for i in range(55)),
        "let y=Last(x.h);",
        "if x.h>0 {if y.v>0 {42/y.v + 42/x.h} else {1}} else {0}}",
    ])
    calls.append("print(full(Wide(0,0,0,0,0,0,0,7)));")
    expected.append("12\n")
    source.write_text("\n".join([*records, *declarations, "fn main()->unit needs{stdout}{", *calls, "}"]))
    return "".join(expected).encode()


if __name__ == "__main__":
    main(HERE, matrix)
