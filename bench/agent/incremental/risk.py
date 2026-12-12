"""Replay cheap project checks against clean tests and the stock counter's output."""

import argparse
import json
import platform
import subprocess
import tempfile
from dataclasses import replace
from pathlib import Path

from bench import selfhost

from . import run
from .cases import PACK, REMAINING, SOURCES, VENDOR
from .oracle import History, PROJECT, ROOT, outcome, position, require, sha, snapshots
from .risk_cases import NORMAL, TRACES

PIN = "d853660b6bb704159203c63cb66b26ac021b787d"
SAVED = Path(__file__).with_name("risk-d853660.json")
DELTA = [f"bootstrap/tools/{name}.oil" for name in
         ("oindex/scan", "oindex/declarations", "oindex/links", "oindex/buffer",
          "olint/builtins", "odelta/main")]
VIS = [f"bootstrap/tools/{name}.oil" for name in
       ("oindex/query", "oindex/json", "oindex/rename", "ovis/project", "ovis/surface",
        "ovis/scopes", "ovis/check", "ovis/main")]


def invoke(app, *args):
    return subprocess.run(args, cwd=app, stdin=subprocess.DEVNULL, capture_output=True,
                          timeout=30, env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "TZ": "UTC",
                                           "TMPDIR": tempfile.gettempdir()})


def prepare(root):
    # Use the existing replay's input list, but execute only the archived tools.
    original = run.inputs()
    paths = {p for p in original if p.startswith("bootstrap/")}
    paths.update(DELTA, VIS, ["bootstrap/SHA256SUMS", "bootstrap/tools/ovis/build.sh"])
    selfhost.archive(root, PIN, paths)
    for file in (PACK, "Oil.lock", *SOURCES):
        path = (PROJECT / file).relative_to(ROOT)
        require(sha((PROJECT / file).read_bytes()), sha((root / path).read_bytes()), file)
    seed = root / run.SEED.relative_to(ROOT)
    driver = root / run.DRIVER.relative_to(ROOT)
    digest = sha(seed.read_bytes())
    manifest = (root / "bootstrap/SHA256SUMS").read_text().splitlines()
    require(manifest.count(f"{digest}  seeds/oil-linux-x64"), 1, "seed checksum")
    for exe in (seed, driver, root / "bootstrap/tools/opack/build.sh"):
        exe.chmod(0o700)
    invoke(root, seed, "build", *DELTA, "-o", "odelta").check_returncode()
    invoke(root, "bash", "bootstrap/tools/ovis/build.sh", "ovis", "linux-x64").check_returncode()
    scripts = [Path(__file__), Path(__file__).with_name("risk_cases.py"), Path(selfhost.__file__)]
    inputs = {p: h for p, h in original.items() if p.startswith("bench/")}
    inputs.update({str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in scripts})
    return seed, driver, dict(revision=PIN, seed=digest, odelta=sha((root / "odelta").read_bytes()),
                              ovis=sha((root / "ovis").read_bytes()), runner=inputs)


def project(app, driver, cmd, *args):
    return run.decode(invoke(app, driver, cmd, "--locked", *args))


def pair(app, driver, cmd, *args):
    # Executables must be published to new paths on both invocations.
    def output(mode):
        return ("-o", mode) if cmd == "build" else ()

    fresh = project(app, driver, cmd, *args, *output("fresh"))
    cached = project(app, driver, cmd, *args, *output("cached"), "--cache-dir", app.parent / "cache")
    cache = cached["report"].pop("cache", None)
    require(cached, fresh, f"{app.name} cached vs clean {cmd}")
    if cache is None and fresh["report"]["stage"] != "discover":
        raise ValueError(f"{app.name}: missing {cmd} cache observation")
    if fresh["exit"] == 2 and (app.parent / "cache/oproject-v1" / cache["key"]).exists():
        raise ValueError(f"{app.name}: published rejected {cmd}")
    return fresh, cache


def diagnostic(step, files):
    path, token, code, message = step.error
    pos = position(files, path, token)
    base = sum(len(files[p]) + 1 for p in SOURCES[:SOURCES.index(path)])
    return dict(**pos, combinedByte=base + pos["byte"], code=code, message=message)


def expected_test(step, files, full=False):
    if not step.error:
        return outcome(step, files, full=full)
    data = outcome(step, files)
    data["report"]["check"]["diagnostics"] = [diagnostic(step, files)]
    if full:
        data["report"]["baseline"] = dict(ok=True, required=3, discovered=3, missing=[], added=[])
    return data


def check_build(app, seed, driver, step, files, lock, seen):
    direct = run.decode(invoke(app, seed, "check", "--json", *SOURCES))
    check = direct["report"]
    require(direct["exit"], 2 if step.error else 0, step.name)
    require(check["diagnostics"], [diagnostic(step, files)] if step.error else [], step.name)
    require(check["ok"], not step.error, step.name)
    if not step.error:
        require(check["sourceBytes"], sum(len(files[p]) for p in SOURCES) + len(SOURCES) - 1, step.name)
        require(check["reused"], 0, step.name)
    hits = {}
    for cmd in ("check", "build"):
        actual, cache = pair(app, driver, cmd)
        # No paths or options change within a trace. Only successful snapshots
        # should ever be served, including when undoing a failed edit.
        identity = cmd, lock
        if identity not in seen and cache["key"] in seen.values():
            raise ValueError(f"{step.name}: stale {cmd} key")
        require(cache, dict(key=seen.get(identity, cache["key"]), hit=identity in seen),
                f"{step.name} {cmd} cache")
        if not step.error:
            seen[identity] = cache["key"]
        hits[cmd] = cache["hit"]
        expected = dict(schema="oil.project.v1", command=cmd, locked=True, target="linux-x64",
                        stage="check" if step.error else cmd, ok=not step.error,
                        checkTarget="linux-x64", check=check)
        if step.error:
            expected["message"] = "compiler rejected project"
        elif cmd == "build":
            image = (app / "fresh").read_bytes()
            require((app / "cached").read_bytes() == image, True, f"{step.name} image equality")
            expected["artifact"] = dict(sha256=sha(image), bytes=len(image))
        require(actual, dict(exit=direct["exit"], report=expected), f"{step.name} {cmd}")
    if step.error:
        if any((app / p).exists() for p in ("fresh", "cached")):
            raise ValueError(f"{step.name}: rejected build published an image")
        return hits, None, None
    program = invoke(app, "./fresh")
    program.check_returncode()
    require(program.stderr.decode(), "", step.name)
    stdout = program.stdout.decode()
    require(stdout, step.output, f"{step.name} application stdout")
    return hits, sha(image), stdout


def selection(names):
    return [arg for name in names for arg in ("--only", name)]


def plan(root, prev, app):
    result = run.decode(invoke(app, root / "odelta", *(prev / p for p in SOURCES), "--", *SOURCES))
    data = result["report"]
    require((result["exit"], data["schema"], data["ok"]), (0, "oil.delta.v1", True), app.name)
    require(data["full"], bool(data["reasons"]), f"{app.name} fallback")
    changed = data["changed"] + ["+" + n for n in data["added"]] + ["-" + n for n in data["removed"]]
    return dict(changed=changed, reasons=data["reasons"], tests=data["tests"])


def failures(data):
    return [test["name"] for test in data["report"]["suite"]["tests"] if not test["ok"]]


def planned_tests(app, driver, step, files, tests):
    # Empty --only lists would execute *all* tests. Model a skipped run explicitly.
    if not tests:
        return []
    actual = project(app, driver, "test", *selection(tests))
    selected = replace(step, stage="test", only=tuple(tests))
    require(actual, expected_test(selected, files), f"{step.name} planned")
    return failures(actual)


def score(row):
    """Compare candidate pass predictions with an uncached, guarded release check."""
    if row["diagnostic"]:
        return dict(rejected=["check"], wrong=[], missed={})
    failed = row["full"]["failed"]
    reasons = failed + ["missing " + name for name in row["full"]["missing"]]
    if row["stdout"] != NORMAL:
        reasons.append("stdout")
    # A red selection can still omit a different failing test.
    wrong = ["check"] if reasons else []
    missed = {}
    for policy, errors in row["selections"].items():
        if bool(reasons) != bool(errors):
            wrong.append(policy)
        lost = [name for name in failed if name not in errors]
        if lost:
            missed[policy] = lost
    return dict(rejected=reasons, wrong=wrong, missed=missed)


def snapshot(app, driver, files, lock):
    for path, content in files.items():
        (app / path).parent.mkdir(parents=True, exist_ok=True)
        (app / path).write_bytes(content)
    candidate = invoke(app, driver, "lock")
    candidate.check_returncode()
    if candidate.stderr or candidate.stdout != lock:
        raise ValueError(f"{app.name}: lock differs from independent hashes")
    (app / "Oil.lock").write_bytes(lock)


def full_suite(app, driver, step, files, baseline):
    guard = ("--baseline", baseline) if step.guard else ()
    full = project(app, driver, "test", *guard)
    require(full, expected_test(step, files, full=True), f"{step.name} full")
    report = full["report"]
    if not step.guard:
        baseline.write_text(json.dumps(report) + "\n")
    if report["stage"] == "check":
        return report["check"]["diagnostics"][0], None
    if report["stage"] == "baseline":
        return None, dict(failed=[], missing=[item["name"] for item in report["baseline"]["missing"]])
    return None, dict(failed=failures(full), missing=[])


def trace(root, seed, driver, name, make):
    rows = []
    prev = None
    pending = []
    history = History()
    seen = {}
    baseline = root / name / "baseline.json"
    for step, files, lock, _ in snapshots(make()):
        app = root / name / step.name
        snapshot(app, driver, files, lock)
        if name == "private":
            vis = run.decode(invoke(app, root / "ovis", "check"))
            require((vis["exit"], vis["report"]["ok"]), (0, True), f"{step.name} visibility")
            vendor = next(m for m in vis["report"]["modules"] if m["path"] == VENDOR)
            require(vendor["exports"], ["Order", "order"], f"{step.name} stock exports")
        delta = plan(root, prev, app) if prev else None
        hits, image, stdout = check_build(app, seed, driver, step, files, lock, seen)
        focused, cache = pair(app, driver, "test", *selection(step.only))
        require(focused, expected_test(step, files), f"{step.name} focused")
        history.verify(step, lock, cache)
        hits.update(test=cache and cache["hit"], runner=cache["runner"]["hit"] if step.stage == "test" else None)
        selections = {}
        if not step.error:
            selections["fixed"] = failures(focused) if step.stage == "test" else ["unknown " + REMAINING]
            if delta:
                only = delta["tests"]
                carry = list(dict.fromkeys(only + pending))
                if carry != only:
                    delta["carried"] = carry[len(only):]
                selected = planned_tests(app, driver, step, files, only)
                pending = selected if carry == only else planned_tests(app, driver, step, files, carry)
                selections.update(delta=selected, carry=pending)

        # Nothing from the verifier enters the planner or its failure history.
        issue, full = full_suite(app, driver, step, files, baseline)
        row = dict(step=step.name, lock=sha(lock), cache=hits, plan=delta, image=image, stdout=stdout,
                   diagnostic=issue, selections=selections, full=full)
        rows.append(dict(**row, **score(row)))
        prev = app
    return rows


def summarize(traces):
    rows = [r for trace in traces.values() for r in trace]
    edits = [r for r in rows if r["plan"] is not None]
    hits = {k: sum(r["cache"][k] is True for r in rows) for k in ("check", "build", "test", "runner")}
    policies = {}
    for name in ("check", "fixed", "delta", "carry"):
        wrong = [r for r in edits if name in r["wrong"]]
        policies[name] = dict(false_pass=sum(bool(r["rejected"]) for r in wrong),
                              false_reject=sum(not r["rejected"] for r in wrong))
        if name != "check":
            policies[name]["missed_tests"] = sum(len(r["missed"].get(name, [])) for r in edits)
    return dict(snapshots=len(rows), hits=hits, transitions=len(edits),
                rejected=sum(bool(r["rejected"]) for r in edits), predictions=policies)


def collect():
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("requires Linux x64")
    with tempfile.TemporaryDirectory(prefix="oil-risk-") as tmp:
        root = Path(tmp)
        seed, driver, inputs = prepare(root)
        traces = {name: trace(root, seed, driver, name, make) for name, make in TRACES.items()}
    return dict(schema="oil.agent.risk.v1", inputs=inputs, summary=summarize(traces), traces=traces)


def compare(actual, saved):
    # Name the first mismatched step instead of dumping the entire report.
    require(sorted(saved), sorted(actual), "report fields")
    for key in ("schema", "inputs", "summary"):
        require(saved[key], actual[key], key)
    require(sorted(saved["traces"]), sorted(actual["traces"]), "traces")
    for name, rows in actual["traces"].items():
        recorded = saved["traces"][name]
        require(len(recorded), len(rows), name)
        for row, earlier in zip(rows, recorded, strict=True):
            require(earlier, row, f"{name}/{row['step']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true", help="write new observations to stdout")
    args = parser.parse_args()
    data = collect()
    if args.record:
        print(json.dumps(data, indent=2))
    else:
        compare(data, json.loads(SAVED.read_bytes()))
        print(json.dumps(data["summary"], indent=2))
        for name, rows in data["traces"].items():
            for row in rows:
                if row["wrong"] or row["missed"]:
                    verdict = ", ".join(row["rejected"]) or "passed"
                    print(f"{name}/{row['step']}  verifier={verdict}  wrong={','.join(row['wrong'])}"
                          f"  missed={json.dumps(row['missed'])}")


if __name__ == "__main__":
    main()
