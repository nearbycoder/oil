"""Exercise both result arms for every pair of scalar type arguments."""
import itertools
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from generics.verify import main, sample


def display(kind, value):
    if kind == 1:
        return f'if {value} {{ "yes" }} else {{ "no" }}'
    if kind == 3:
        return f"slice_len({value})"
    return value


def matrix(source):
    lines = [
        "fn make<T,E>(use_x:bool,x:T,y:E)->result<T,E>{if use_x {ok(x)} else {err(y)}}",
        "fn relay<E,T>(r:result<T,E>)->result<T,E>{let x=try r; ok(x)}",
        "fn main()->unit needs{stdout}{",
    ]
    output = []
    for row, (a, b) in enumerate(itertools.product(range(4), repeat=2)):
        x, success = sample(a, row, 0)
        y, error = sample(b, row, 1)
        for flag in ("true", "false"):
            lines.append(f"match relay(make({flag},{x},{y})) {{"
                         f"ok(value) {{print({display(a, 'value')})}}"
                         f"err(problem) {{print({display(b, 'problem')})}} }};")
        output.extend((success, error))
    source.write_text("\n".join(lines + ["}"]))
    return ("\n".join(output) + "\n").encode()


if __name__ == "__main__":
    main(HERE, matrix, extra=" including both arms of all 16 scalar pairs")
