"""Untimed checks for returning a fixed array straight from a result arm."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from . import run

MAX = 2**64 - 1


def matrix():
    """Both arm orders, all widths, full frames, miss and near-match bodies."""
    functions, body, expected = [], [], []
    for n in range(1, 8):
        row = [2**63 + i + 10 * n for i in range(n)]
        array = f"[u64;{n}]"
        show = "".join(f"print(x[{i}]);" for i in range(n))
        functions.append(f"fn show{n}(x:{array})->unit needs{{stdout}}{{{show}}}")
        # One scalar and n argument words. The last array ends at slot 64.
        for kind, hit in (("first", "changed"), ("last", "changed"),
                          ("alias", "a"), ("copy", "let y=changed;y")):
            slots = 63 - (3 if kind == "copy" else 2) * n
            padding = "".join(f"let p{i}=0;" for i in range(slots))
            arms = [f"ok(changed){{{hit}}}", "err(e){a}"]
            if kind == "last":
                arms.reverse()
            name = f"{kind}{n}"
            functions.append(f"fn {name}(a:{array},i:u64)->{array}{{{padding}"
                             f"match array_set(a,i,{MAX}){{{' '.join(arms)}}}}}")
            for index in (*range(n), n, MAX):
                body.append(f"show{n}({name}({row},{index}));")
                values = row.copy()
                if index < n and kind != "alias":
                    values[index] = MAX
                expected.extend(values)
    source = "\n".join([*functions, "fn main()->unit needs{stdout}{", *body, "}"])
    return source, "".join(f"{x}\n" for x in expected).encode()


def controls(work, study, qemu):
    source, expected = matrix()
    for name in ["matrix", *study.prior.cases.TRACES]:
        if name != "matrix":
            source = (study.prior.HERE / f"{name}.oil").read_text()
        # Grouping the return value is operationally redundant in C and
        # deliberately disables P's single-token optimization.
        bare = "{changed}" if name == "matrix" else "{ updated }"
        grouped = source.replace(bare, "{(" + bare[1:-1].strip() + ")}")
        assert grouped != source
        for target in study.base.TARGETS:
            images = {}
            for side, text in (("C", source), ("C-group", grouped),
                               ("P-group", grouped), ("P", source)):
                image = work / f"{name}-{target}-{side}"
                path = image.with_suffix(".oil")
                path.write_text(text)
                compiler = work / side[0] / "oil"
                study.base.checked([compiler, "check", *study.base.STRICT, path])
                study.base.checked([compiler, "build", *study.base.STRICT, path,
                                    "-o", image, "--target", target])
                images[side] = image.read_bytes()
                if name == "matrix":
                    prefix = qemu if target == study.selfhost.ARM else []
                    study.base.checked([*prefix, image], expected=expected,
                                       env=os.environ if prefix else None)
            assert images["C"] == images["C-group"] == images["P-group"]
            saved = len(images["C"]) - len(images["P"])
            assert saved > 0
            print(f"{name}/{target} grouped control reproduced C, bare P saved {saved} bytes")


def capacity(work, study, qemu):
    # Eliding the spill must not allow a binding beyond the 64th slot.
    source = work / "overflow.oil"
    padding = "".join(f"let p{i}=0;" for i in range(51))
    text = ("fn f(a:[u64;7])->[u64;7]{" + padding +
            "match array_set(a,0,1){ok(changed){changed}err(e){a}}}fn main()->unit{}")
    source.write_text(text)
    for side in "CP":
        for compiler in ([work / side / "oil"], [*qemu, work / side / "oil-arm64"]):
            p = subprocess.run([*compiler, "check", "--json", *study.base.STRICT, source],
                               capture_output=True, timeout=30)
            assert p.returncode == 2 and not p.stderr
            issue, = json.loads(p.stdout)["diagnostics"]
            assert issue["message"] == "too many local slots (limit 64)"
            assert issue["byte"] == text.index("changed")
    print("both compiler hosts rejected an array binding through slot 65 in C and P")


def array_set_suite(work, study):
    # The verifier rebuilds both compilers from the patched source with the
    # original seeds. Give it only the test and tool dependencies it needs.
    root = work / "P"
    study.selfhost.archive(root, run.REVISION, {
        f"bootstrap/tests/{path}" for path in
        ("array-set/update.oil", "array-set/verify.py", "const/verify.py", "generics/verify.py")
    })
    for name in ("seeds", "tools"):
        shutil.copytree(work / "C/bootstrap" / name, root / "bootstrap" / name)
    (root / "bootstrap/tools/oarray/build.sh").chmod(0o700)
    subprocess.run([sys.executable, "-IB", root / "bootstrap/tests/array-set/verify.py"],
                   cwd=root, check=True)


def main():
    if not __debug__:
        raise SystemExit("Run without -O to keep assertions active")
    with run.settings() as study, tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve()
        qemu = study.runner(study.selfhost.ARM, study.selfhost.X64)
        study.tools(work, qemu)
        controls(work, study, qemu)
        capacity(work, study, qemu)
        array_set_suite(work, study)


if __name__ == "__main__":
    main()
