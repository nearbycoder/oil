"""Check concrete option successes, register layout and diagnostics on native Oil."""
import argparse
from importlib import import_module
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]
from cases import B, S, DROP, invalid, programs, strict_errors
from const.verify import run
from generics.verify import hosts

STRICT = ["--must-use", "--strict-borrows"]


def check(compiler, path, flags, error=False):
    p = run([*compiler, "check", "--json", *flags, path], 2 if error else 0)
    report = json.loads(p.stdout)
    assert not p.stderr and report["schema"] == "oil.check.v1", p
    assert report["ok"] is (not error) and bool(report["diagnostics"]) == error, p
    return report["diagnostics"]


def examples(tmp):
    for path in sorted(HERE.glob("*.oil")):
        yield path, path.with_suffix(".out").read_bytes()
    for name, source, expected in programs():
        path = tmp / f"{name}.oil"
        path.write_text(source)
        yield path, expected


def success(compiler, runner, host, targets, tmp, good, images):
    for path, output in good:
        check(compiler, path, ["--all", *STRICT])
        for target in targets:
            linux = target.startswith("linux-")
            suffix = ["--target", target] if linux else []
            modes = [("plain", []), ("strict", STRICT)]
            if linux:
                modes.append(("reachable", [*STRICT, "--reachable"]))
            for mode, flags in modes:
                exe = tmp / f"{path.stem}-{target}-{mode}"
                p = run([*compiler, "build", *flags, path, "-o", exe, *suffix])
                assert not p.stdout and not p.stderr, p
                data = exe.read_bytes()
                # A reachable build can omit the unused parameter-table padding.
                key = (path.stem, target, mode == "reachable")
                assert data and images.setdefault(key, data) == data, (host, key)
                if host == target and runner is not None:
                    execution = run([*runner, exe])
                    assert not execution.stderr and execution.stdout == output, (path, execution)
    for target in targets:
        for reachable in ([False, True] if target.startswith("linux-") else [False]):
            assert images["direct", target, reachable] == images["record", target, reachable], target


def failures(compiler, targets, tmp):
    base, strict = list(invalid()), list(strict_errors())
    for i, (marked, message) in enumerate(base + strict):
        before, after = ("// π\n" + marked).encode().split(b"@")
        path = tmp / f"bad-{i}.oil"
        path.write_bytes(before + after + b"\nfn main()->unit{}")
        if i >= len(base):
            check(compiler, path, [])
            flag = "--must-use" if message == DROP else "--strict-borrows"
            issue, = check(compiler, path, [flag], error=True)
        else:
            issue, = check(compiler, path, [], error=True)
        assert [issue] == check(compiler, path, STRICT, error=True), (path, issue)
        assert issue["message"] == message and issue["file"] == str(path), (path, issue, message)
        assert issue["byte"] == issue["combinedByte"] == len(before), (path, issue, len(before))
        assert issue["line"] == 1 + before.count(b"\n") and issue["column"] == len(before) - before.rfind(b"\n")
        if message == DROP:
            assert issue["code"] == "discarded-result", issue
        for target in targets:
            exe = tmp / f"bad-{i}-{target}"
            mapping = exe.with_suffix(".map")
            linux = target.startswith("linux-")
            flags = ["--reachable", "--map", mapping] if linux else []
            suffix = ["--target", target] if linux else []
            p = run([*compiler, "build", *STRICT, *flags, path, "-o", exe, *suffix], 2)
            assert not p.stdout and p.stderr == f"{message} {len(before)}\n".encode(), p
            assert not exe.exists() and not mapping.exists(), (exe, mapping)
    return len(base) + len(strict)


def diagnostics(compiler, tmp):
    path = tmp / "detail.oil"
    # Locate the correct parameter after the commas inside the first type.
    start = (f"fn take(a:{B},item:{S})->unit{{let _discard_a=a;let _discard_b=item;}}"
             f"fn source()->{B}{{err(0)}}fn main()->unit{{take(ok(none),")
    path.write_text(start + "source())}")
    issue, = check(compiler, path, ["--detail", *STRICT], error=True)
    assert (issue["code"], issue["argumentIndex"], issue["parameter"]) == ("call.type", 1, "item"), issue
    assert (issue["expectedType"], issue["actualType"]) == (S, B), issue
    assert (issue["byte"], issue["endByte"]) == (len(start), len(start + "source()")), issue
    assert issue["declaration"]["byte"] == start.index("item:"), issue

    path = tmp / "errors.oil"
    path.write_text("""fn missing()->unit{let x=ok(none);}
fn nested()->result<option<u64>,u64>{ok(some(some(1)))}
fn bad(x:result<option<bool>,u64>)->result<option<bytes>,u64>{x}
fn correct()->result<option<u64>,u64>{ok(none)}
fn main()->unit{let x=correct();}""")
    issues = check(compiler, path, ["--all", *STRICT], error=True)
    assert [(issue["line"], issue["message"]) for issue in issues] == [
        (1, "cannot infer option payload"), (2, "invalid option payload type"),
        (3, "return type mismatch"), (5, DROP)], issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stages", type=Path, nargs="?", help="directory of rebuilt oil-HOST compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    parser.add_argument("--darwin", type=Path, help="Apple silicon compiler or Linux-hosted oil-cross")
    args = parser.parse_args()
    runners, targets = hosts()
    if args.both and (args.darwin or len(runners) != 2):
        parser.error("--both requires Linux and a configured emulator for the other CPU")
    if args.darwin and args.stages:
        parser.error("choose --darwin or a stages directory")
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        if args.darwin:
            targets = ["macos-arm64"]
            runners = {"macos-arm64": runners.get("macos-arm64")}
            compilers = {"macos-arm64": [args.darwin.resolve()]}
        elif "macos-arm64" in runners and not args.stages:
            run([BOOT / "targets/macos/rebuild.sh", tmp / "mac"])
            compilers = {"macos-arm64": [tmp / "mac/oil-macos"]}
        else:
            folder = args.stages.resolve() if args.stages else import_module("generic-records.verify").stage(tmp)
            compilers = {host: [*runner, folder / f"oil-{host}"] for host, runner in runners.items()}
        images = {}
        good = list(examples(tmp))
        for host, compiler in compilers.items():
            folder = tmp / host
            folder.mkdir()
            success(compiler, runners[host], host, targets, folder, good, images)
            count = failures(compiler, targets, folder)
            diagnostics(compiler, folder)
            action = "built only" if runners[host] is None else "executed"
            print(f"{host} {action} {len(good)} programs, matched direct and record layouts, "
                  f"verified {count} rejections, --detail and --all")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so all checks are active")
    main()
