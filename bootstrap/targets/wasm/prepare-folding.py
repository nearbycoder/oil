"""Adapt the native arithmetic oracle to the Wasm source and function limits."""
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests/constant-folding"))
import cases


def batches(source):
    # Each call line prints the inline expression and the constant read.
    # Keep both functions with it and reserve one of the 256 slots for main.
    definitions, body = source.split("fn main()->unit needs{stdout}{\n")
    calls = body.splitlines()[:-1]
    lines = definitions.splitlines()
    constants = [line for line in lines if line.startswith("const ")]
    functions = lines[len(constants):]
    assert len(calls) == 468 and len(functions) == 2 * len(calls)
    for i in range(0, len(calls), 127):
        end = i + 127
        yield "\n".join([*constants, *functions[2*i:2*end], cases.main(calls[i:end])])


def prepare(folder):
    folder.mkdir()

    def save(name, source):
        path = folder / (name + ".oil")
        path.write_bytes(source.encode())
        return str(path)

    programs = []
    for program in cases.programs(0xC0FFEE):
        # Supply dependencies once as explicit inputs, before main.
        paths = []
        for name in sorted(program.files, key=lambda name: name == "main"):
            source = re.sub(r"^(?:use \w+; *)+", "", program.files[name], flags=re.M)
            paths.append(save(program.name + "-" + name, source))
        output = "".join(f"{n}\n" for n in program.output)
        pair = dict(name=program.name, paths=paths, literal=program.literal, output=output)
        if program.name == "singletons":
            pair["batches"] = list(zip(batches(program.files["main"]), batches(program.literal)))
        programs.append(pair)

    rejected = []
    for i, failure in enumerate(cases.failures()):
        marked = failure.marked
        reason = failure.message
        # Preserve Wasm's diagnostic wording and its first-digit location
        # for overflowing decimals in function bodies.
        if reason == "possible underflow" and marked.startswith("fn "):
            reason = "possible subtraction underflow"
        if reason == "expected expression":
            reason = "expected identifier"
        if reason == "integer overflow":
            marked = re.sub(r"(\d+)@}", r"@\1}", marked)
        before, after = marked.split("@")
        source = before + after
        if "fn main(" not in source:
            source += "\nfn main()->unit{}"
        rejected.append(dict(path=save(f"bad-{i}", source), size=len(source.encode()),
                             reason=reason, offset=len(before.encode())))

    # The native token-limit fixture exceeds both Wasm source limits.
    # Also exercise the longest such sum fitting each Wasm input buffer.
    flat = {}
    for limit in (65536, 262144):
        count = (limit - len(cases.flat(0))) // 2
        # The native token budget may leave out the optional semicolon.
        # Fill one odd byte with whitespace to test the exact Wasm limit.
        source = cases.flat(count).ljust(limit)
        assert len(source) == limit
        flat[limit] = dict(source=source, output=f"{count + 1}\n")
    return dict(programs=programs, rejected=rejected, flat=flat)


if __name__ == "__main__":
    json.dump(prepare(Path(sys.argv[1]) / "folding"), sys.stdout)
