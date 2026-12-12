"""Check the shared fixed-array fixtures with the current Linux compiler."""
import json
from pathlib import Path
import runpy
import sys

HERE = Path(__file__).resolve().parents[2] / "tests/native-arrays"
native = runpy.run_path(str(HERE / "verify.py"))


def prepare(folder, compiler, host):
    folder.mkdir()
    arrays, expected = native["matrix"](False)
    records, _ = native["matrix"](True)
    full = (native["FULL"] + "fn main()->unit needs{stdout}{"
            f"print(full([8,8,8,8,8,8,8,8],{native['WIDE']})[7])}}")
    window = (HERE / "window.oil").read_text()
    programs = []
    for name, source, output in [
        ("arrays", arrays, expected), ("records", records, expected), ("full", full, b"7\n"),
        ("window", window, b"10\n20\n30\n20\n18446744073709551615\n0\n2\n0\n7\n42\n"),
    ]:
        path = folder / f"{name}.oil"
        path.write_text(source)
        exe = folder / name
        native["run"]([compiler, "build", *native["FLAGS"], path, "-o", exe, "--target", host])
        result = native["run"]([exe])
        assert not result.stderr and result.stdout == output, name
        if name == "window":
            # Wasm has no callback parameters. Keep the array parameter
            # and forward call, specializing apply to its only callback.
            source = source.replace("apply([40, 41], increment)", "apply([40, 41])").replace(
                ", f: fn(u64) -> u64", "").replace("f(pair[1])", "increment(pair[1])")
        programs.append(dict(name=name, source=source, output=output.decode()))

    # Check the markers, native reports and failed builds before using
    # these messages and byte offsets as the Wasm diagnostic oracle.
    count = native["rejections"]([compiler], folder, [host])
    cases = list(native["invalid"]())
    assert count == len(cases)
    return dict(programs=programs, cases=cases)


if __name__ == "__main__":
    json.dump(prepare(Path(sys.argv[1]) / "arrays", *sys.argv[2:]), sys.stdout)
