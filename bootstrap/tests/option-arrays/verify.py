"""Check native option arrays against independent predictions and oarray."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent), str(BOOT / "targets")]
from cases import DROP, invalid, programs, strict_errors
from const.verify import run
from generics.verify import hosts
from macos.verify import verify_image
from targets.check_elf import check_elf

STRICT = ["--must-use", "--strict-borrows"]
MAC = "macos-arm64"


def check(compiler, path, flags, error=False):
    p = run([*compiler, "check", "--json", *flags, path], 2 if error else 0)
    report = json.loads(p.stdout)
    assert not p.stderr and report["schema"] == "oil.check.v1", p
    assert report["ok"] is (not error) and bool(report["diagnostics"]) == error, p
    return report["diagnostics"]


def build(compiler, path, dest, target, flags=STRICT):
    suffix = [] if target == MAC else ["--target", target]
    p = run([*compiler, "build", *flags, path, "-o", dest, *suffix])
    assert not p.stdout and not p.stderr, p
    image = dest.read_bytes()
    if target == MAC:
        verify_image(image)
    else:
        check_elf(image, target)
    return image


def stage(tmp, runners, targets):
    # Each seed and each freshly built compiler must agree per target.
    images, compilers = {}, {}
    for host, runner in runners.items():
        seed = [*runner, BOOT / "seeds" / f"oil-{host}"]
        compiler = [*runner, tmp / f"{host}-seed-{host}"]
        for label, driver in [("seed", seed), ("self", compiler)]:
            check(driver, BOOT / "oil.oil", ["--all", *STRICT])
            for target in targets:
                dest = tmp / f"{host}-{label}-{target}"
                image = build(driver, BOOT / "oil.oil", dest, target)
                assert images.setdefault(target, image) == image, dest
        compilers[host] = compiler
    return compilers


def examples(tmp):
    for path in sorted(HERE.glob("*.oil")):
        yield path, path.with_suffix(".out").read_bytes()
    for name, body, output in programs():
        path = tmp / f"{name}.oil"
        path.write_text(body)
        yield path, output


def lower(tmp, good):
    tool = tmp / "oarray"
    run([BOOT / "tools/oarray/build.sh", tool])
    controls = {}
    for path, _ in good:
        if path.stem in {"matrix", "order", "labels", "contexts", "slots"}:
            p = run([tool], input=path.read_bytes())
            assert not p.stderr and b"record Oarray" in p.stdout
            assert all(name not in p.stdout for name in (b"array_get(", b"array_set(", b"array_with("))
            controls[path] = tmp / f"lowered-{path.name}"
            controls[path].write_bytes(p.stdout)
    return controls


def execute(runner, exe, output):
    p = run([*runner, exe])
    assert not p.stderr and p.stdout == output, (exe, p.stdout, output)


def success(compiler, runner, host, targets, tmp, good, controls, images):
    for path, output in good:
        check(compiler, path, ["--all", *STRICT])
        if path in controls:
            dest = tmp / f"control-{path.stem}"
            build([*runner, BOOT / "seeds" / f"oil-{host}"], controls[path], dest, host)
            execute(runner, dest, output)
        for target in targets:
            modes = [("plain", []), ("strict", STRICT)]
            if target != MAC:
                modes.append(("reachable", [*STRICT, "--reachable"]))
            for mode, flags in modes:
                dest = tmp / f"{path.stem}-{target}-{mode}"
                image = build(compiler, path, dest, target, flags)
                key = (path.stem, target, mode == "reachable")
                assert images.setdefault(key, image) == image, dest
                if target == host and runner is not None:
                    execute(runner, dest, output)
    for target in targets:
        for reachable in ([False] if target == MAC else [False, True]):
            assert images["direct", target, reachable] == images["records", target, reachable], target


def failures(compiler, targets, tmp):
    base, strict = list(invalid()), list(strict_errors())
    for i, (marked, message) in enumerate(base + strict):
        before, after = ("// π\r\n" + marked).encode().split(b"@")
        path = tmp / f"bad-{i}.oil"
        path.write_bytes(before + after + b"\nfn main()->unit{}")
        if i >= len(base):
            check(compiler, path, [])
        issue, = check(compiler, path, STRICT, error=True)
        assert (issue["message"], issue["byte"], issue["file"]) == (message, len(before), str(path)), (marked, issue)
        assert issue["line"] == 1 + before.count(b"\n") and issue["column"] == len(before) - before.rfind(b"\n")
        if message == DROP:
            assert issue["code"] == "discarded-result", issue
        if message.startswith(("option array length", "array index out", "possible ", "integer overflow")):
            assert issue["code"] == "range", issue
        for target in targets:
            exe = tmp / f"bad-{i}-{target}"
            mapping = exe.with_suffix(".map")
            flags = [] if target == MAC else ["--reachable", "--map", mapping]
            suffix = [] if target == MAC else ["--target", target]
            p = run([*compiler, "build", *STRICT, *flags, path, "-o", exe, *suffix], 2)
            assert not p.stdout and p.stderr == f"{message} {len(before)}\n".encode(), p
            assert not exe.exists() and not mapping.exists(), exe
    return len(base) + len(strict)


def diagnostics(compiler, tmp):
    path = tmp / "detail.oil"
    for expected, actual, expr in [
        ("[option<bytes>;4]", "[option<bool>;2]", "[some(false),none]"),
        ("result<[option<bytes>;2],u64>", "result<[option<bool>;1],u64>", "array_set([some(false)],0,none)"),
        ("result<option<u64>,u64>", "result<option<bool>,u64>", "array_get([some(false)],0)"),
    ]:
        start = (f"fn take(first:result<option<bool>,u64>,row:{expected})->unit{{"
                 "let _discard_a=first;let _discard_b=row;}fn main()->unit{take(ok(none),")
        path.write_text(start + expr + ")}")
        issue, = check(compiler, path, ["--detail", *STRICT], error=True)
        assert (issue["code"], issue["argumentIndex"], issue["parameter"]) == ("call.type", 1, "row"), issue
        assert (issue["expectedType"], issue["actualType"]) == (expected, actual), issue
        assert (issue["byte"], issue["endByte"]) == (len(start), len(start + expr)), issue
    # Recovery must not fall back to the intrinsic after a forward helper fails.
    path = tmp / "recovery.oil"
    path.write_text("""fn missing()->unit{let a=[none,some(0)];}
fn wrong()->[option<bytes>;1]{[some(false)]}
fn valid()->[option<bool>;2]{[none,none]}
fn unused()->unit{let r=array_get(valid(),1);}
fn main()->unit{let x=array_set(1);}
fn array_set(i:u64)->u64{unknown}""")
    issues = check(compiler, path, ["--all", *STRICT], error=True)
    assert [(i["line"], i["message"]) for i in issues] == [
        (1, "cannot infer option payload"), (2, "return type mismatch"), (4, DROP), (6, "unknown binding")], issues


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stages", nargs="?", type=Path, help="directory of rebuilt oil-HOST compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    parser.add_argument("--darwin", type=Path, help="Apple silicon compiler or Linux-hosted oil-cross")
    args = parser.parse_args()
    runners, targets = hosts()
    if args.both and (args.darwin or len(runners) != 2):
        parser.error("--both requires Linux and an emulator for the other CPU")
    if args.darwin and args.stages:
        parser.error("choose --darwin or a stages directory")
    with tempfile.TemporaryDirectory() as directory:
        tmp = Path(directory)
        if args.darwin:
            targets, runners = [MAC], {MAC: runners.get(MAC)}
            compilers = {MAC: [args.darwin.resolve()]}
        elif args.stages:
            compilers = {h: [*r, args.stages.resolve() / f"oil-{h}"] for h, r in runners.items()}
        elif MAC in runners:
            run([BOOT / "targets/macos/rebuild.sh", tmp / "mac"])
            compilers = {MAC: [tmp / "mac/oil-macos"]}
        else:
            compilers = stage(tmp, runners, targets)
        images = {}
        good = list(examples(tmp))
        controls = {} if MAC in runners else lower(tmp, good)
        for host, compiler in compilers.items():
            folder = tmp / host
            folder.mkdir()
            success(compiler, runners[host], host, targets, folder, good, controls, images)
            count = failures(compiler, targets, folder)
            diagnostics(compiler, folder)
            action = "built only" if runners[host] is None else "executed"
            print(f"{host} {action} {len(good)} programs, verified 30 slots, record layout, "
                  f"{len(controls)} oarray comparisons, {count} rejections, detail and recovery")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O so all checks are active")
    main()
