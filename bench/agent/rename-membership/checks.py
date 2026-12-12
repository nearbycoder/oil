"""Replay both locked edit pipelines using only their pinned Git objects."""

import difflib
import json
import os
import shutil
import subprocess

from bench.selfhost import archive, sha

REVISIONS = {
    "parent": "93fb8d6d93d7e245942ca500b78f7796e68111b7",
    "change": "bc0e42be3ab4080ab019005fc345eb4c64b505d3",
}
X64, ARM = "linux-x64", "linux-arm64"
AGENT, PROJECT = "tools/oagent/oagent", "tools/oproject/oproject"
APP = "examples/project"
STOCK, RECEIPT, MAIN = FILES = ["vendor/stock/order.oil", "src/receipt.oil", "src/main.oil"]
TESTS = ["test_exact_stock", "test_shortfall", "test_remaining"]
ADDED = dict(file=STOCK, name="test_saved")
MISSING = dict(file=STOCK, name=TESTS[0])
EDIT = ("receipt", "make_receipt")
CONFLICT = ("receipt", "order")
OUTPUT = b"Remaining stock: 12\n"
SOURCES = {
    "lib": "ascii",
    "lib/json": "strings parse navigation values",
    "targets/macos": "sha256",
    "tools/oagent": "context rewrite label",
    "tools/oindex": "scan declarations links query buffer json rename",
    "tools/olint": "builtins",
    "tools/opack": "manifest order imports main",
    "tools/oproject": "baseline suite",
}


def read_tree(root):
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def prepare(work):
    seeds = [f"seeds/oil-{target}" for target in (X64, ARM)]
    executables = [AGENT, PROJECT, "tools/opack/build.sh", *seeds]
    paths = executables + ["SHA256SUMS"] + [f"{APP}/{p}" for p in ["Oil.pack", "Oil.lock", *FILES]]
    paths += [f"{d}/{name}.oil" for d, names in SOURCES.items() for name in names.split()]
    roots, drivers = {}, {}
    for side, revision in REVISIONS.items():
        folder = work / side
        archive(folder, revision, {"bootstrap/" + p for p in paths})
        root = roots[side] = folder / "bootstrap"
        for path in executables:
            (root / path).chmod(0o700)
        manifest = (root / "SHA256SUMS").read_text().splitlines()
        for path in seeds:
            assert f"{sha((root / path).read_bytes())}  {path}" in manifest
        inputs = read_tree(root)
        drivers[side] = sha(inputs.pop(AGENT))
        if side == "parent":
            common = inputs
        else:
            assert inputs == common
    assert drivers["change"] != drivers["parent"]
    return roots, dict(revisions=REVISIONS, drivers=drivers,
                       shared={p: sha(data) for p, data in common.items()})


# The host shell needs launchers for intermediate ARM binaries. Preserve
# application ELFs and bind each launcher to the digest of its own ELF.
GUEST = r"""#!/usr/bin/env bash
set -eu
if [[ $1 != build ]]; then exec "$QEMU_AARCH64" "$ARM_SEED" "$@"; fi
"$QEMU_AARCH64" "$ARM_SEED" "$@"
while [[ $1 != -o ]]; do shift; done
case ${2##*/} in
    opack|context|label|rewrite|suite|tests)
        mv "$2" "$2.elf"
        printf '#!/bin/sh\n# %s\nexec "$QEMU_AARCH64" "$0.elf" "$@"\n' "$(sha256sum <"$2.elf")" > "$2"
        chmod +x "$2" ;;
esac
"""


def write_candidate(root, sources):
    # Substitute only the rewriter in an untimed private copy. All downstream
    # lock, test, membership, image and publication steps are the real ones.
    lines = ["fn main() -> unit needs { native, stdout } {"]
    for path in FILES:
        for field in (path, sources[path].decode()):
            lines.append(f"out({json.dumps(field)}); out_byte(0);")
    lines.append("out_byte(0); flush() }")
    (root / "tools/oagent/rewrite.oil").write_text("\n".join(lines))


def edited(files):
    result = dict(files)
    for path, count in [(RECEIPT, 2), (MAIN, 2)]:
        assert files[path].count(b"receipt(") == count
        result[path] = files[path].replace(b"receipt(", b"make_receipt(")
    return result


def lock(files):
    return "".join(f"{sha(files[p])}  {p}\n" for p in ["Oil.pack", *FILES]).encode()


def expected_patch(original, expected):
    return b"".join(line for p in [*FILES, "Oil.lock"] for line in difflib.diff_bytes(
        difflib.unified_diff, original[p].splitlines(True), expected[p].splitlines(True),
        f"a/{p}".encode(), f"b/{p}".encode()))


def command(root, token, names, patch):
    return [root / AGENT, "rename", root / APP, *names, "--snapshot", token, "-o", patch]


class Audit:
    def __init__(self, work, source, target):
        self.work, self.target = work, target
        self.root = shutil.copytree(source, work / "bootstrap")
        self.app = self.root / APP
        self.env = dict(os.environ, TMPDIR=str(work), GIT_CEILING_DIRECTORIES=str(work))
        self.compiler = source / "seeds" / f"oil-{target}"
        self.runner = []
        if target == ARM:
            self.runner = [self.env["QEMU_AARCH64"]]
            self.env.update(ARM_SEED=str(self.compiler), PATH=str(work) + os.pathsep + self.env["PATH"])
            (work / "uname").write_text("#!/bin/sh\necho Linux aarch64\n")
            (work / "uname").chmod(0o700)
            launcher = self.root / "seeds" / self.compiler.name
            launcher.write_text(GUEST + "# " + sha(self.compiler.read_bytes()) + "\n")
        self.rows = {}

    def call(self, *args, status=0, cwd=None, stderr=b""):
        proc = subprocess.run(args, cwd=cwd or self.work, env=self.env, capture_output=True, timeout=30)
        assert proc.returncode == status and proc.stderr == stderr, proc
        return proc.stdout

    def token(self):
        raw = self.call(self.root / AGENT, "context", self.app, EDIT[0])
        doc = json.loads(raw)
        assert doc["ok"] and doc["stage"] == "context" and doc["target"] == self.target
        view = doc["context"]
        assert (view["root"], view["files"], view["tests"]) == (EDIT[0], FILES, TESTS[1:])
        return doc["snapshot"]

    def rename(self, case, token, stage, names=EDIT):
        before = read_tree(self.app)
        patch = self.work / (case + ".patch")
        publish = stage == "publish"
        status = 0 if publish else 2
        stderr = f"opack: Oil.lock mismatch: {STOCK}\n".encode() if stage == "pack" else b""
        raw = self.call(*command(self.root, token, names, patch), status=status, stderr=stderr)
        doc = json.loads(raw)
        assert raw.count(b"\n") == 1 and doc["schema"] == "oil.agent.v1"
        assert doc["ok"] is publish and doc["stage"] == stage, doc
        assert read_tree(self.app) == before and os.path.lexists(patch) == publish
        assert not list(self.work.glob(".oagent.*")) and not list(self.work.glob("oagent.*"))
        if stage != "pack":
            assert (doc["snapshot"] == token) == (stage != "snapshot")
        record = self.rows[case] = dict(exit=status, stage=stage, report=sha(raw))
        if publish:
            assert doc["target"] == self.target and doc["patchSha256"] == sha(patch.read_bytes())
            record.update(patch=doc["patchSha256"], image=doc["imageSha256"])
        else:
            assert "patchSha256" not in doc and "imageSha256" not in doc
            record["message"] = doc["message"]
            if stage == "rename":
                record["code"] = doc["detail"]["error"]["code"]
        return raw, patch

    def check_publication(self, case, raw, patch, expected, added=False):
        original = read_tree(self.app)
        expected = {**expected, "Oil.lock": lock(expected)}
        assert patch.read_bytes() == expected_patch(original, expected)
        copy = shutil.copytree(self.app, self.work / (case + "-applied"))
        self.call("git", "apply", "--check", patch, cwd=copy)
        self.call("git", "apply", patch, cwd=copy)
        assert read_tree(copy) == expected
        doc = json.loads(raw)
        baseline = self.work / (case + ".json")
        images = []
        for phase, project in [("before", self.app), ("after", copy)]:
            assert (project / "Oil.lock").read_bytes() == self.call(self.root / PROJECT, "lock", project)
            guard = ["--baseline", baseline] if phase == "after" else []
            report = self.call(self.root / PROJECT, "test", project, "--timeout", "5", *guard)
            if not guard:
                baseline.write_bytes(report)
            tests = [dict(file=p, name=n) for p, n in zip(FILES, TESTS)]
            if guard and added:
                tests.insert(1, ADDED)
            data = json.loads(report)
            assert doc[phase] == data and data["ok"] and data["locked"] and data["target"] == self.target
            suite = data["suite"]
            assert suite["passed"] == len(tests) and suite["failed"] == 0
            assert [dict(file=t["file"], name=t["name"]) for t in suite["tests"] if t["ok"]] == tests
            image = self.work / (case + "-" + phase)
            flags = ["--must-use", "--strict-borrows", *FILES]
            check = self.call(*self.runner, self.compiler, "check", "--json", "--all", *flags, cwd=project)
            assert json.loads(check)["ok"]
            self.call(*self.runner, self.compiler, "build", *flags, "-o", image, cwd=project)
            images.append(image.read_bytes())
            assert self.call(*self.runner, image) == OUTPUT
        assert images[0] == images[1] and sha(images[0]) == doc["imageSha256"]
        assert doc["after"]["baseline"] == dict(ok=True, required=3, discovered=3 + added,
                                                 missing=[], added=[ADDED] if added else [])

    def replay(self, side):
        token = self.token()
        files = read_tree(self.app)
        assert files["Oil.lock"] == lock(files)
        raw, patch = self.rename("edit", token, "publish")
        self.check_publication("edit", raw, patch, edited(files))
        refused, _ = self.rename("conflict", token, "rename", CONFLICT)
        self.rename("identity", token, "rename", (TESTS[1], "test_other"))
        assert self.rows["conflict"]["code"] == "rename_conflict"
        assert self.rows["identity"]["code"] == "test_identity"
        gold = token, {"edit": (raw, patch.read_bytes()), "conflict": (refused, None)}

        # Add a private helper in the vendor file, outside receipt's impact.
        files[STOCK] += b"\nprivate fn test_saved() -> bool { true }\n"
        (self.app / STOCK).write_bytes(files[STOCK])
        self.rename("lock", token, "pack")
        (self.app / "Oil.lock").write_bytes(lock(files))
        self.rename("stale", token, "snapshot")
        clean = edited(files)
        promote = clean[STOCK].replace(b"private fn test_saved", b"        fn test_saved")
        assert promote != clean[STOCK] and len(promote) == len(clean[STOCK])
        for case in ("unchanged-suite", "add", "remove", "swap", "fail", "image"):
            candidate = dict(clean)
            if case in ("add", "swap"):
                candidate[STOCK] = promote
            if case in ("remove", "swap"):
                candidate[STOCK] = candidate[STOCK].replace(
                    b"fn test_exact_stock", b"private fn test_exact_stock")
            if case == "fail":
                candidate[MAIN] = candidate[MAIN].replace(b"== 12", b"== 13")
            if case == "image":
                candidate[MAIN] = candidate[MAIN].replace(b"Remaining stock:", b"Unexpected stock:")
            write_candidate(self.root, candidate)
            publish = case == "unchanged-suite" or (case == "add" and side == "parent")
            stage = "publish" if publish else ("build" if case == "image" else "test")
            raw, patch = self.rename(case, self.token(), stage)
            doc = json.loads(raw)
            if case == "add":
                self.addition = doc["snapshot"], doc["after" if publish else "detail"]
            if publish:
                self.check_publication(case, raw, patch, candidate, case == "add")
            elif case == "image":
                assert doc["message"] == "edit changed the executable"
            else:
                detail = doc["detail"]
                if case == "add":
                    assert doc["message"] == "candidate added tests"
                    assert detail["ok"] and detail["suite"]["passed"] == 4
                elif case == "fail":
                    assert detail["stage"] == "test" and detail["suite"]["failed"] == 1
                else:
                    assert detail["stage"] == "baseline" and not detail["ok"] and "suite" not in detail
                    assert detail["baseline"] == dict(
                        ok=False, required=3, discovered=2 + (case == "swap"),
                        missing=[MISSING], added=[ADDED] if case == "swap" else [])
        return gold


def audit(work, roots):
    evidence = {}
    for target in (X64, ARM):
        rows, additions = {}, {}
        for side, root in roots.items():
            trial = Audit(work / target / side, root, target)
            gold = trial.replay(side)
            rows[side] = trial.rows
            additions[side] = trial.addition
            if target == X64 and side == "parent":
                reference = gold
            assert gold[1]["edit"][1] == reference[1]["edit"][1]
            if target == X64:
                assert gold == reference
        common = {k: v for k, v in rows["parent"].items() if k != "add"}
        assert common == {k: v for k, v in rows["change"].items() if k != "add"}
        assert additions["parent"] == additions["change"]
        evidence[target] = dict(both=common, add={side: v["add"] for side, v in rows.items()},
                                forward=additions["parent"][1])
    return reference, evidence
