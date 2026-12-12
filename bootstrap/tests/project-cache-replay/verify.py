"""Replay locked project edits and interrupted cache writes on Linux."""
import argparse
from hashlib import sha256
import itertools
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile

BOOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BOOT / "tests"))
from generics.verify import hosts

BOTH = ("--must-use", "--strict-borrows")
FOCUS = ("--only", "test_clipped")
MAIN, VIEW = "src/main.oil", "src/view.oil"


def script(path, body):
    path.write_text("#!/usr/bin/env bash\nset -eu\n" + body)
    path.chmod(0o700)


def toolchain(work, target, runner, env):
    # Exercise a linked packager with its own library tree. Only edit copies.
    pack = work / "pack"
    shutil.copytree(BOOT / "tools/opack", pack / "tools/opack")
    (pack / "lib").mkdir()
    shutil.copyfile(BOOT / "lib/ascii.oil", pack / "lib/ascii.oil")
    (pack / "targets").symlink_to(BOOT / "targets")
    shutil.copytree(BOOT / "tools/oproject", work / "tools/oproject")
    (work / "tools/opack").symlink_to(pack / "tools/opack")
    for path in ("lib", "tools/oindex"):
        (work / path).symlink_to(BOOT / path)

    (work / "seeds").mkdir()
    (pack / "seeds").symlink_to(work / "seeds")
    seed = work / "seeds" / f"oil-{target}"
    env.update(SEED=str(BOOT / "seeds" / seed.name), EMULATOR="", IMAGES=str(work / "images"))
    if runner:
        # As in oproject's mode_driver, Bash stays native. Each cached
        # launcher identifies one guest ELF. Leave application ELFs intact.
        cpu = {"linux-arm64": "aarch64", "linux-x64": "x86_64"}[target]
        script(work / "bin/uname", f"echo Linux {cpu}\n")
        env["EMULATOR"], = runner
        (work / "images").mkdir()
    script(seed, r"""
compiler=("$SEED")
if [[ -n $EMULATOR ]]; then compiler=("$EMULATOR" "$SEED"); fi
if [[ $1 != build ]]; then
    if [[ ${!#} != ../probe.oil ]]; then echo "$1" >> "$TRACE"; fi
    exec "${compiler[@]}" "$@"
fi
"${compiler[@]}" "$@"
while [[ $1 != -o ]]; do shift; done
echo "${2##*/}" >> "$TRACE"
if [[ -n $EMULATOR && $2 != */image ]]; then
    digest=$(sha256sum < "$2")
    image=$IMAGES/${digest%% *}
    mv -- "$2" "$image"
    printf '#!/usr/bin/env bash\nexec %q %q "$@"\n' "$EMULATOR" "$image" > "$2"
    chmod +x "$2"
fi
""")
    return work / "tools/oproject/oproject"


# Stop the actual driver at a rename boundary. Delegate every other move
# (including those in the guest launcher) to the original system utility.
INTERRUPT = r"""
if [[ $PPID == "$DRIVER_PID" && ${3:-} == */.pending.*/* ]]; then
    if [[ $STOP == helper && ${3##*/} == opack ]]; then
        "$MV" -- "$3" "${!#}/"
    elif [[ ${3##*/} =~ ^[a-f0-9]{64}$ ]]; then
        if [[ $STOP == before ]]; then kill -KILL "$DRIVER_PID"; exit 0; fi
        if [[ $STOP != after ]]; then exec "$MV" "$@"; fi
        "$MV" "$@"
    else
        exec "$MV" "$@"
    fi
    kill -TERM "$DRIVER_PID"
    exit 0
fi
exec "$MV" "$@"
"""


class Project:
    def __init__(self, work, target, runner):
        self.work, self.target, self.runner = work, target, runner
        self.app = shutil.copytree(BOOT / "examples/tiles", work / "app")
        self.entries = work / "cache/oproject-v1"
        self.outputs = itertools.count()
        self.trace = work / "compiler-calls"
        (work / "bin").mkdir()
        self.env = dict(os.environ, TMPDIR=str(work), TRACE=str(self.trace))
        self.driver = toolchain(work, target, runner, self.env)
        self.env.update(PATH=str(work / "bin") + os.pathsep + os.environ["PATH"],
                        MV=shutil.which("mv"), DRIVER_PID="", STOP="")
        script(work / "bin/mv", INTERRUPT)

    def run(self, *args, status=0, stop=""):
        if stop:
            args = ("bash", "-c", 'export DRIVER_PID=$$; exec "$@"', "replay", *args)
        p = subprocess.run(args, cwd=self.app, env=dict(self.env, STOP=stop),
                           capture_output=True, timeout=30)
        assert p.returncode == status and not p.stderr, p
        return p.stdout

    def lock(self):
        (self.app / "Oil.lock").write_bytes(self.run(self.driver, "lock"))

    def temporary(self):
        return {*self.work.glob("oproject.*"), *self.work.glob(".oproject.*"),
                *self.entries.glob(".pending.*")}

    def call(self, cmd, *args, cached=True, status=0, stage=None, stop="", output=b"3\n"):
        self.trace.write_text("")
        leftovers = self.temporary()
        image = self.work / f"output-{next(self.outputs)}"
        if cmd == "build":
            args += ("-o", image)
        if cached:
            args += ("--cache-dir", self.entries.parent)
        if stop:
            status = -signal.SIGKILL if stop == "before" else -signal.SIGTERM
        raw = self.run(self.driver, cmd, *args, status=status, stop=stop)
        if stop != "before":
            assert not self.temporary() - leftovers, self.temporary()
        if status:
            assert not os.path.lexists(image)
        if stop:
            assert not raw, raw
            return
        data = json.loads(raw)
        assert data["schema"] == "oil.project.v1" and data["command"] == cmd, data
        assert data["target"] == self.target and data["locked"], data
        assert data["stage"] == (stage or cmd) and data["ok"] is (status == 0), data
        binary = None
        if cmd == "build" and not status:
            binary = image.read_bytes()
            assert data["artifact"] == dict(bytes=len(binary), sha256=sha256(binary).hexdigest())
            assert self.run(*self.runner, image) == output
        return data, binary

    def compare(self, cmd, *args, hit=False, runner_hit=None, repeat=True, **options):
        clean, binary = self.call(cmd, *args, cached=False, **options)
        actual, image = self.call(cmd, *args, **options)
        info = actual["cache"]
        assert actual == dict(clean, cache=info) and image == binary, (clean, actual)
        assert info["hit"] is hit, info
        calls = self.trace.read_text().splitlines()
        assert calls.count("check") == int(not hit and actual["stage"] != "baseline"), (actual, calls)
        if cmd == "build":
            assert calls.count("image") == int(not hit and actual["ok"]), (actual, calls)
        warm = dict(info, hit=True)
        if runner_hit is not None:
            assert info["runner"]["hit"] is runner_hit, info
            assert calls.count("tests") == int(not runner_hit), (actual, calls)
            warm["runner"] = dict(info["runner"], hit=True)
        if repeat:
            again, image = self.call(cmd, *args, **options)
            assert again == dict(clean, cache=warm) and image == binary, again
            assert self.trace.read_text().splitlines() == (["opack"] if cmd == "check" else []), again
        return actual


def identities(p):
    original = p.compare("build", *BOTH)
    full = p.compare("test", *BOTH)
    focused = p.compare("test", *BOTH, *FOCUS, runner_hit=False)
    before = p.work / "before.json"
    before.write_text(json.dumps(full))
    rows = full["suite"]["tests"]
    assert len(rows) == 4 and all(row["file"] == MAIN for row in rows)

    # Only a path and its manifest entry change. Every test keeps its
    # original name, declaration, position, result and place in the suite.
    (p.app / MAIN).rename(p.app / VIEW)
    manifest = p.app / "Oil.pack"
    manifest.write_text(manifest.read_text().replace(MAIN, VIEW))
    p.lock()
    moved = p.compare("build", *BOTH)
    assert moved["artifact"] == original["artifact"]
    current = p.compare("test", *BOTH, *FOCUS, runner_hit=False)
    assert current["cache"]["runner"]["key"] != focused["cache"]["runner"]["key"]
    assert current["suite"]["tests"] == [dict(focused["suite"]["tests"][0], file=VIEW)]
    for hit in (False, True):
        refused = p.compare("test", *BOTH, "--baseline", before, status=1,
                            stage="baseline", hit=hit, repeat=False)
        missing = [dict(file=MAIN, name=row["name"]) for row in rows]
        assert refused["baseline"] == dict(ok=False, required=4, discovered=4, missing=missing,
                                           added=[dict(row, file=VIEW) for row in missing])
        assert "suite" not in refused
        if not hit:
            new = p.compare("test", *BOTH)
            assert new["cache"] == refused["cache"]
            assert new["suite"]["tests"] == [dict(row, file=VIEW) for row in rows]
    return original, moved


def helpers(p, original, moved):
    # Simulate a regression in the linked packager's ASCII predicate.
    # "view" now fails validation, while the original "main" still works.
    source = p.work / "pack/lib/ascii.oil"
    text = source.read_text()
    changed = text.replace("c <= 122", "c <= 117")
    source.write_text(changed)
    for cmd in ("build", "test"):
        clean = p.call(cmd, *BOTH, cached=False, stage="pack", status=2)
        assert p.call(cmd, *BOTH, stage="pack", status=2) == clean
        assert "invalid source path: " + VIEW in clean[0]["message"] and "cache" not in clean[0]

    view = p.app
    p.app = shutil.copytree(BOOT / "examples/tiles", p.work / "other")
    opack = p.entries / "opack"
    good = opack.read_bytes()
    stamps = {p.entries / name: (p.entries / name).read_bytes() for name in ("pack-hashes", "helpers")}
    p.call("build", *BOTH, stop="helper")
    assert opack.read_bytes() != good and all(path.read_bytes() == data for path, data in stamps.items())

    # Revert the toolchain after only opack was replaced. Both stamps now
    # match the source again, but executing that opack would reject view.
    source.write_text(text)
    p.app = view
    p.compare("test", *BOTH, hit=True, repeat=False)
    assert p.trace.read_text().splitlines() == ["opack", "suite"] and opack.read_bytes() == good
    recovered, _ = p.call("build", *BOTH)
    assert recovered == dict(moved, cache=dict(moved["cache"], hit=True)) and not p.trace.read_text()

    # A library-only change still partitions successful build and test
    # entries on a project for which both versions accept identical inputs.
    p.app = p.work / "other"
    source.write_text(changed)
    revised = p.compare("build", *BOTH)
    assert revised["artifact"] == original["artifact"]
    p.compare("test", *BOTH, *FOCUS, runner_hit=False)
    source.write_text(text)
    p.app = view
    p.compare("build", *BOTH, hit=True)
    p.compare("test", *BOTH, *FOCUS, hit=True, runner_hit=True)


def policies(p):
    left, right = (p.app / "src" / name for name in ("left.oil", "right.oil"))
    saved = {path: path.read_text() for path in (left, right)}
    left.write_text(saved[left] + "fn save() -> unit { let saved = ok(42); }\n")
    right.write_text(saved[right] +
                     "fn reset(s: slice) -> result needs { native } { borrow old = s; slice_put(s, 0, 0) }\n")
    p.lock()

    # The same snapshot has a different first error under each rule.
    # Replay an intact permissive entry under each rejected policy's key.
    for cmd, args in (("check", ()), ("build", ()), ("test", FOCUS)):
        accepted = p.compare(cmd, *args, runner_hit=False if args else None)
        weak = p.entries / accepted["cache"]["key"]
        for flags, file, code in [(BOTH[:1], left, "discarded-result"), (BOTH[1:], right, "check"),
                                  (BOTH, left, "discarded-result")]:
            bad = p.compare(cmd, *args, *flags, status=2, stage="check", repeat=False)
            issue, = bad["check"]["diagnostics"]
            assert issue["file"] == str(file.relative_to(p.app)) and issue["code"] == code, bad
            key = p.entries / bad["cache"]["key"]
            assert not key.exists() and "runner" not in bad["cache"] and "suite" not in bad
            shutil.copyfile(weak, key)
            again, _ = p.call(cmd, *args, *reversed(flags), status=2, stage="check")
            calls = ["opack", "check"] if cmd == "check" else ["check"]
            assert again == bad and p.trace.read_text().splitlines() == calls, again
        warm, _ = p.call(cmd, *args)
        assert warm["cache"]["hit"] and warm["cache"]["key"] == weak.name
    for path, source in saved.items():
        path.write_text(source)
    p.lock()


def publication(p, moved):
    right = p.app / "src/right.oil"
    text, stat = right.read_text(), right.stat()
    right.write_text(text.replace("pixel / 64 + 1", "pixel / 64 + 0"))
    os.utime(right, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    p.lock()

    # The runner commits before the check. On retry only that runner may
    # hit, and its result must reflect the new rounding error.
    before = set(p.entries.iterdir())
    p.call("test", *BOTH, *FOCUS, stop="after")
    runner, = set(p.entries.iterdir()) - before
    failed = p.compare("test", *BOTH, *FOCUS, status=1, runner_hit=True)
    assert failed["cache"]["runner"]["key"] == runner.name
    row, = failed["suite"]["tests"]
    assert row["name"] == FOCUS[1] and row["diagnostic"]["code"] == "E081", row

    # Kill the driver just before the sealed entry's rename. Retry with
    # the abandoned workspace in place, then stop after the rename but
    # before linking the destination. Neither attempt may publish an app.
    p.call("build", *BOTH, stop="before")
    pending, = p.entries.glob(".pending.*/*")
    staged = pending.read_bytes()
    key = p.entries / pending.name
    assert not key.exists()
    p.call("build", *BOTH, stop="after")
    assert key.read_bytes() == staged
    edited = p.compare("build", *BOTH, hit=True, output=b"2\n")
    assert edited["cache"]["key"] == key.name and moved["check"] == edited["check"]
    assert edited["artifact"] != moved["artifact"]

    # A partial restore left the report but lost the image. A killed repair
    # must leave the previous bytes untouched until a complete replacement.
    good = key.read_bytes()
    broken = good[:-edited["artifact"]["bytes"]]
    key.write_bytes(broken)
    p.call("build", *BOTH, stop="before")
    assert key.read_bytes() == broken
    p.compare("build", *BOTH, output=b"2\n")
    assert key.read_bytes() == good
    right.write_text(text)
    p.lock()
    original = p.compare("build", *BOTH, hit=True)
    assert original == dict(moved, cache=dict(moved["cache"], hit=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    args = parser.parse_args()
    runners, targets = hosts()
    if "linux-x64" not in targets:
        parser.error("requires Linux x64 or ARM64")
    if args.both and len(runners) != 2:
        parser.error("set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    for target, runner in runners.items():
        with tempfile.TemporaryDirectory() as tmp:
            p = Project(Path(tmp).resolve(), target, runner)
            original, moved = identities(p)
            print(f"{target} verified moved tests and locked baselines", flush=True)
            helpers(p, original, moved)
            print(f"{target} verified shared helper invalidation and interrupted replacement", flush=True)
            policies(p)
            print(f"{target} verified mixed check policies and stale permissive entries", flush=True)
            publication(p, moved)
            print(f"{target} verified runner, image and repair interruption recovery", flush=True)


if __name__ == "__main__":
    main()
