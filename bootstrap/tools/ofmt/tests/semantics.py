"""Perturb source trivia, then compare compiled images and runtime behavior."""
import json
import random
import subprocess
import sys
from pathlib import Path

from corpus import tokens


def perturb(source, rng):
    pieces = []
    for token in tokens(source):
        pieces.append(rng.choice([b"\t", b"\r\n", b" ", b"\n\n", b" // test ) \" }\n"]))
        pieces.append(token)
        if token.startswith(b"//"):
            pieces.append(b"\n")
    return b"".join(pieces)


def generated():
    # Every declaration runs. Keep a separate mathematical oracle for the
    # result so two incorrectly compiled images cannot silently agree.
    functions, calls, results = [], [], []
    for i in range(128):
        functions.append(f"""fn calc_{i}(n:u64)->u64{{
            let v=fold k in range({i}) with s=n{{wrap_add(s,k)}};
            wrap_add(0,if (v&1)==0{{v/2}}else{{wrap_mul(v,3)}})
        }}""")
        calls.append(f"print(calc_{i}({i}));")
        value = i + i * (i - 1) // 2
        results.append(str(value // 2 if value % 2 == 0 else value * 3))
    main = "fn main()->unit needs{stdout}{" + "".join(calls) + "}"
    return ("\n".join(functions) + main).encode(), ("\n".join(results) + "\n").encode()


def run(command, args, status):
    result = subprocess.run([*command, *args], capture_output=True, timeout=15)
    assert (result.returncode, result.stderr) == (status, b""), result
    return result.stdout


def verify(temp, host, other, emulator):
    work = Path(temp)
    compiler = work / "compiler"
    rng = random.Random(1963)
    program, expected = generated()
    cases = [(name, "build", (Path(name + ".oil").read_bytes(),), (), 0)
             for name in ("effects", "while", "divisors", "result-fold")]
    cases.append(("generated", "build", (program,), (), 0))
    for variant, status in [("bug", 1), ("fixed", 0)]:
        files = tuple(Path("models", name + ".oil").read_bytes() for name in (variant, "counter"))
        cases.append((variant, "model", files, ("--seed", "42"), status))
    for name, verb, files, args, status in cases:
        versions = {tag: [] for tag in ("original", "perturbed", "formatted", "narrow-crlf")}
        for index, source in enumerate(files):
            shuffled = perturb(source, rng)
            formatted = subprocess.check_output([work / host], input=shuffled, timeout=15)
            assert tokens(shuffled) == tokens(formatted), name
            assert subprocess.check_output([work / host], input=formatted, timeout=15) == formatted
            narrow = [work / host, "--width", "40", "--crlf"]
            windows = subprocess.check_output(narrow, input=shuffled, timeout=15)
            assert tokens(shuffled) == tokens(windows), name
            assert subprocess.check_output(narrow, input=windows, timeout=15) == windows
            for tag, payload in zip(versions, (source, shuffled, formatted, windows)):
                path = work / f"{name}-{index}-{tag}.oil"
                path.write_bytes(payload)
                versions[tag].append(path)
        outputs = []
        for arch in (host, other):
            images = []
            for tag, paths in versions.items():
                exe = work / f"{name}-{tag}-{arch}"
                subprocess.run([compiler, verb, *paths, "-o", exe, "--target", f"linux-{arch}"],
                               check=True, timeout=15)
                images.append(exe.read_bytes())
            assert all(image == images[0] for image in images), (name, arch)
            if arch != host and not emulator:
                continue
            # The last image came from the reformatted input.
            output = run([exe] if arch == host else [emulator, exe], args, status)
            if name == "generated":
                assert output == expected
            if verb == "model":
                report = json.loads(output)
                assert report["ok"] == (status == 0)
                if status:
                    replay = ("--replay", report["replay"])
                    trace = run([exe] if arch == host else [emulator, exe], replay, 1)
                    assert json.loads(trace)["trace"] == report["trace"]
            outputs.append(output)
        assert outputs[0] == outputs[-1], name
    print("Verified generated folds, effects, while, guards and replay after whitespace and comment changes")


if __name__ == "__main__":
    verify(*sys.argv[1:])
