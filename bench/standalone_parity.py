"""Compare self-hosted freestanding Oil tools to native commands on trusted CLI fixtures.

  python3 bench/standalone_parity.py --json > x64.json
  python3 bench/standalone_parity.py --check x64.json --details
  python3 bench/standalone_parity.py --check x64.json --gaps
  python3 bench/standalone_parity.py --baseline x64.json --json > next.json
  python3 bench/standalone_parity.py --target linux-arm64 --details
  python3 bench/standalone_parity.py --tool ogrep --case context

Linux x64 hosts can execute x64 directly and ARM64 through qemu-aarch64.
Exit 0 means all selected cases match, 1 indicates differences and 2 means
there are invalid inputs or incomplete observations. With --baseline, exit 1
means new differences or changed Oil failures. Use matching targets, filters,
native binaries and fixture sets. Oil and its self-hosted compiler may change.
For search fixtures, a temporary root inside a repository or under ignore rules
is replaced with a clean system temporary directory. Builds still use TMPDIR.
"""

import argparse
import json
import os
import platform
import re
import selectors
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from select import PIPE_BUF

if __package__:
    from . import fixtures, freestanding
else:
    import fixtures
    import freestanding

BOOT = freestanding.BOOT
SUITE = BOOT.parent / "tests/cases"
sha = freestanding.run.sha
PEERS = {"ogrep": "rg", "ofd": "fd", "odu": "du", "ojq": "jq", "oawk": "gawk"}
ENV = {"LC_ALL": "C", "PATH": os.environ["PATH"], "HOME": "/nonexistent", "TZ": "UTC"}
PREVIEW = 200
SEARCH_POLICY = "outside repository and ignore rules"


@dataclass(frozen=True)
class Case:
    group: str
    spec: dict

    @property
    def tool(self):
        return self.group.split("-", 1)[0]

    def identity(self):
        return {
            "group": self.group,
            "name": self.spec["name"],
            "expected": self.spec["status"],
            "sort": self.spec.get("sort"),
        }


def unique_fields(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate JSON key")
    return obj


def select(only=(), pattern="", suite=SUITE):
    """Keep file and declaration order. Every omitted fixture must be explicit."""
    if len(only) != len(set(only)) or set(only) - PEERS.keys() or not isinstance(pattern, str):
        raise ValueError("invalid tool or case filter")
    cases = []
    groups = {}
    for path in sorted(suite.glob("*.json")):
        data = path.read_bytes()
        specs = json.loads(data, object_pairs_hook=unique_fields)
        if not isinstance(specs, list) or not specs:
            raise ValueError(f"empty or malformed group {path.stem}")
        seen = set()
        start = len(cases)
        for spec in specs:
            require(isinstance(spec, dict), f"malformed scenario in {path.stem}")
            case = Case(path.stem, spec)
            if case.tool not in PEERS:
                raise ValueError(f"unknown tool for group {case.group}")
            name = spec.get("name")
            if not isinstance(name, str) or not name or name in seen:
                raise ValueError(f"missing or duplicate scenario in {path.stem}: {name!r}")
            seen.add(name)
            if (
                type(spec.get("status")) is not int
                or not 0 <= spec["status"] <= 255
                or not isinstance(spec.get("args"), list)
                or not all(isinstance(x, str) and "\0" not in x for x in spec["args"])
                or not isinstance(spec.get("stdin", ""), str)
                or spec.get("sort") not in (None, "lines", "nul")
            ):
                raise ValueError(f"malformed scenario in {path.stem}: {name}")
            if (not only or case.tool in only) and pattern.casefold() in name.casefold():
                cases.append(case)
        groups[path.stem] = {
            "cases_sha256": sha(data),
            "available": len(specs),
            "selected": len(cases) - start,
        }
    if not cases:
        raise ValueError("no cases selected")
    return cases, groups


@dataclass
class Capture:
    status: int | None
    stdout: bytes = b""
    stderr: bytes = b""
    error: str | None = None

    def describe(self, order):
        # Canonicalize the normalized tuple back to bytes for the recorded
        # digest. The final record, delimiters and duplicates remain significant.
        data = self.stdout
        if order:
            records, tail = fixtures.normalize(data, order)
            data = (b"\n" if order == "lines" else b"\0").join([*records, tail])
        info = {"status": self.status, "bytes": len(data), "sha256": sha(data)}
        if self.error:
            info["error"] = self.error
        if self.stderr:
            info["stderr"] = repr(self.stderr[:PREVIEW])
        return info


def outcome(row):
    native = row["native"]
    oil = row["oil"]
    if native.get("error") or native["status"] != row["expected"]:
        return "skipped"
    if oil.get("error") or oil["status"] < 0:
        return "error"
    if (
        oil["status"] != row["expected"]
        or oil["sha256"] != native["sha256"]
        or oil["bytes"] != native["bytes"]
    ):
        return "different"
    return "match"


def compare(case, native, oil):
    order = case.spec.get("sort")
    row = case.identity()
    row["native"] = native.describe(order)
    row["oil"] = oil.describe(order) if oil else None
    row["result"] = outcome(row)
    if oil is not None:
        # Compare the actual normalized bytes, independent of hashing.
        same = fixtures.normalize(native.stdout, order) == fixtures.normalize(oil.stdout, order)
        if not same:
            if row["result"] == "match":
                raise ValueError("normalized output digest collision")
            row["native"]["stdout"] = repr(native.stdout[:PREVIEW])
            row["oil"]["stdout"] = repr(oil.stdout[:PREVIEW])
    return row


TIMEOUT = 5
PIPE_LIMIT = 1 << 20


def execute(command, spec, root, env=ENV, *, timeout=TIMEOUT, limit=PIPE_LIMIT):
    """Pipe all three streams, with one deadline and a hard cap per output."""
    outputs = {"stdout": bytearray(), "stderr": bytearray()}
    payload = memoryview(spec.get("stdin", "").encode())
    deadline = time.monotonic() + timeout
    try:
        with (
            subprocess.Popen(
                [*command, *spec["args"]],
                cwd=root,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
            ) as child,
            selectors.DefaultSelector() as io,
        ):
            try:
                if payload:
                    io.register(child.stdin, selectors.EVENT_WRITE, "stdin")
                else:
                    child.stdin.close()
                for stream in outputs:
                    io.register(getattr(child, stream), selectors.EVENT_READ, stream)
                while io.get_map():
                    ready = io.select(max(0, deadline - time.monotonic()))
                    if not ready or time.monotonic() > deadline:
                        return Capture(None, error="timeout")
                    for key, _ in ready:
                        if key.data == "stdin":
                            try:
                                payload = payload[os.write(key.fd, payload[:PIPE_BUF]) :]
                            except BrokenPipeError:
                                payload = b""
                            if payload:
                                continue
                        else:
                            output = outputs[key.data]
                            chunk = os.read(key.fd, min(65536, limit + 1 - len(output)))
                            if chunk:
                                output.extend(chunk)
                                if len(output) > limit:
                                    return Capture(None, error=key.data + "-limit")
                                continue
                        io.unregister(key.fileobj)
                        key.fileobj.close()
                status = child.wait(timeout=max(0, deadline - time.monotonic()))
                return Capture(status, bytes(outputs["stdout"]), bytes(outputs["stderr"]))
            finally:
                if child.poll() is None:
                    child.kill()
    except subprocess.TimeoutExpired:
        return Capture(None, error="timeout")
    except OSError as exc:
        return Capture(None, stderr=str(exc).encode(), error="exec-error")


def fixture_parent(tools):
    # Both fd and rg inspect parent directories. In particular, a .git
    # ancestor activates .gitignore inside nominally non-repository fixtures.
    preferred = Path(tempfile.gettempdir()).resolve()
    if "ofd" not in tools and "ogrep" not in tools:
        return preferred
    markers = {".git", ".gitignore", ".ignore"}
    if "ofd" in tools:
        markers.add(".fdignore")
    if "ogrep" in tools:
        markers.add(".rgignore")
    for candidate in (preferred, Path("/tmp").resolve()):
        if not any(
            (ancestor / name).exists()
            for ancestor in (candidate, *candidate.parents)
            for name in markers
        ):
            if candidate != preferred:
                print(
                    "Using /tmp for cases to avoid inherited repository or ignore rules",
                    file=sys.stderr,
                )
            return candidate
    raise ValueError("search fixtures require TMPDIR outside repositories and ignore rules")


def experiment(case, reference, command, env=ENV, *, parent=None):
    """Run the original argv and stdin in the same fresh tree as the native peer."""
    with tempfile.TemporaryDirectory(prefix="oil-conformance-", dir=parent) as folder:
        root = Path(folder)
        try:
            fixtures.prepare(root, case.spec)
        except (OSError, ValueError) as exc:
            return compare(
                case, Capture(None, stderr=str(exc).encode(), error="fixture-error"), None
            )
        native = execute([reference], case.spec, root)
        oil = None
        if not native.error and native.status == case.spec["status"]:
            oil = execute(command, case.spec, root, env)
        return compare(case, native, oil)


HOST = "linux-x64"
ARM = "linux-arm64"


def describe_program(name, env):
    path = shutil.which(name, path=env["PATH"])
    if path is None:
        raise ValueError(f"missing executable: {name}")
    path = Path(path).absolute()
    version = subprocess.check_output(
        [path, "--version"], env=env, timeout=TIMEOUT, text=True, stderr=subprocess.STDOUT
    ).splitlines()
    if not version:
        raise ValueError(f"missing version: {name}")
    return path, {"version": version[0], "sha256": sha(path.read_bytes())}


def runner(target, qemu=None):
    if target == HOST and not qemu:
        return [], ENV, {"kind": "native"}
    if target != ARM:
        raise ValueError("QEMU is only supported for linux-arm64")
    name = qemu or os.getenv("QEMU_ARM64") or os.getenv("QEMU_AARCH64") or "qemu-aarch64"
    # The local emulator can have shared libraries outside the system path.
    # The ELF guest is freestanding. Keep the native reference environment clean.
    env = ENV.copy()
    if os.getenv("LD_LIBRARY_PATH"):
        env["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH"]
    executable, info = describe_program(name, env)
    return [executable], env, {"kind": "qemu", **info}


def build(root, tools, target, prefix=(), env=ENV):
    """Rebuild seed and images from a private source snapshot.

    ARM cross-builds are also reproduced by the ARM compiler under QEMU for
    live runs. Rechecking the same image hashes offline needs no emulator.
    """
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        raise ValueError("freestanding parity requires a Linux x64 build host")
    if target not in (HOST, ARM):
        raise ValueError("unknown target")
    native = root / HOST
    native.mkdir()
    info = freestanding.build_tools(root, native, tools)
    lab = root / target
    digest = info["compiler_sha256"]
    if target == ARM:
        lab.mkdir()
        seed = f"seeds/oil-{target}"
        digest = sha((BOOT / seed).read_bytes())
        sums = [line.split() for line in (BOOT / "SHA256SUMS").read_text().splitlines()]
        if [h for h, path in sums if path == seed] != [digest]:
            raise ValueError("ARM64 seed checksum mismatch")
        for program, sources in {"oil": ["oil.oil"], **info["sources"]}.items():
            image = lab / program
            args = ["build", *sources, "-o"]
            subprocess.run(
                [root / "oil", *args, image, "--target", target],
                cwd=root,
                env={},
                check=True,
                timeout=60,
            )
            if program == "oil" and sha(image.read_bytes()) != digest:
                raise ValueError("ARM64 compiler did not reproduce the checked seed")
            if prefix:
                peer = lab / (program + ".guest")
                subprocess.run(
                    [*prefix, lab / "oil", *args, peer, "--target", target],
                    cwd=root,
                    env=env,
                    check=True,
                    timeout=60,
                )
                if peer.read_bytes() != image.read_bytes():
                    raise ValueError(f"ARM64 compiler produced a different image for {program}")
        subprocess.run(
            [
                sys.executable,
                BOOT / "tests/targets/check_elf.py",
                target,
                lab / "oil",
                *(lab / tool for tool in tools),
            ],
            check=True,
        )
    return {
        **info,
        "target_seed_sha256": digest,
        "images": {tool: sha((lab / tool).read_bytes()) for tool in tools},
    }


SCHEMA = "oil.standalone-parity.v1"
LIMITS = {"seconds": TIMEOUT, "bytes_per_pipe": PIPE_LIMIT, "preview_bytes": PREVIEW}


def summary(rows):
    counts = {}
    for row in rows:
        for name in ("total", row["group"].split("-", 1)[0]):
            stats = counts.setdefault(
                name,
                {
                    "selected": 0,
                    "match": 0,
                    "nonzero_matches": 0,
                    "different": 0,
                    "error": 0,
                    "skipped": 0,
                },
            )
            stats["selected"] += 1
            stats[row["result"]] += 1
            if row["expected"] and row["result"] == "match":
                stats["nonzero_matches"] += 1
    return counts


def measure(target=HOST, only=(), pattern="", qemu=None):
    cases, groups = select(only, pattern)
    tools = sorted({case.tool for case in cases})
    parent = fixture_parent(tools)
    prefix, env, engine = runner(target, qemu)
    references = {}
    paths = {}
    missing = {}
    for tool in tools:
        try:
            paths[tool], info = describe_program(PEERS[tool], ENV)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            info = {"error": "reference-error"}
            missing[tool] = Capture(None, stderr=str(exc).encode(), error="reference-error")
        references[tool] = {"name": PEERS[tool], **info}
    with tempfile.TemporaryDirectory(prefix="oil-parity-") as folder:
        root = Path(folder)
        provenance = build(root, tools, target, prefix, env)
        rows = []
        for case in cases:
            tool = case.tool
            if tool in missing:
                rows.append(compare(case, missing[tool], None))
            else:
                # Use the exact path hashed above even after chdir into the fixture.
                rows.append(
                    experiment(
                        case, paths[tool], [*prefix, root / target / tool], env, parent=parent
                    )
                )
    return {
        "schema": SCHEMA,
        "target": target,
        "runner": engine,
        "limits": LIMITS.copy(),
        "selection": {"tools": sorted(only), "case": pattern},
        "search_fixtures": SEARCH_POLICY,
        "fixtures_sha256": sha(Path(fixtures.__file__).read_bytes()),
        "groups": groups,
        "references": references,
        "build": provenance,
        "summary": summary(rows),
        "records": rows,
    }


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def valid_digest(value):
    return isinstance(value, str) and re.fullmatch("[a-f0-9]{64}", value) is not None


def valid_program(entry):
    version = entry["version"]
    return (
        isinstance(version, str)
        and bool(version.strip())
        and version.isprintable()
        and valid_digest(entry["sha256"])
    )


def same_metadata(recorded, expected):
    # Python equality accepts 1.0 and true in place of an integer count.
    return json.dumps(recorded, sort_keys=True) == json.dumps(expected, sort_keys=True)


def validate_observation(obs, label):
    status = obs["status"]
    size = obs["bytes"]
    if "error" in obs:
        require(
            status is None
            and size == 0
            and obs["error"]
            in {
                "reference-error",
                "exec-error",
                "fixture-error",
                "timeout",
                "stdout-limit",
                "stderr-limit",
            },
            f"invalid failure for {label}",
        )
    else:
        require(type(status) is int and -127 <= status <= 255, f"invalid status for {label}")
    require(
        type(size) is int
        and 0 <= size <= PIPE_LIMIT
        and valid_digest(obs["sha256"])
        and (size == 0) == (obs["sha256"] == sha(b"")),
        f"invalid stdout for {label}",
    )
    for field in ("stdout", "stderr"):
        if field in obs:
            require(
                isinstance(obs[field], str)
                and len(obs[field]) <= PREVIEW * 4 + 3
                and obs[field].isprintable(),
                f"invalid {field} preview for {label}",
            )


def validate(report, *, current=True):
    """Check all fixture and result invariants. Never run commands from a report."""
    target = report["target"]
    require(report["schema"] == SCHEMA and target in (HOST, ARM), "incompatible report")
    require(report.get("search_fixtures") == SEARCH_POLICY, "unverified search fixture isolation")
    require(same_metadata(report["limits"], LIMITS), "measurement limits changed")
    require(
        report["fixtures_sha256"] == sha(Path(fixtures.__file__).read_bytes()),
        "fixture helper changed",
    )
    selection = report["selection"]
    only = selection["tools"]
    require(isinstance(only, list) and sorted(only) == only, "invalid selection")
    cases, groups = select(only, selection["case"])
    require(same_metadata(report["groups"], groups), "stale fixture groups")
    tools = sorted({case.tool for case in cases})
    engine = report["runner"]
    if target == HOST:
        require(engine == {"kind": "native"}, "invalid x64 runner")
    else:
        require(
            engine["kind"] == "qemu" and valid_program(engine),
            "invalid ARM64 runner",
        )
    refs = report["references"]
    info = report["build"]
    require(
        sorted(refs) == sorted(info["sources"]) == sorted(info["images"]) == tools,
        "tool set changed",
    )
    for field in ("compiler_sha256", "compiler_source_sha256", "target_seed_sha256"):
        require(valid_digest(info[field]), f"invalid {field}")
    if target == HOST:
        require(info["compiler_sha256"] == info["target_seed_sha256"], "inconsistent seed")
    for tool in tools:
        ref = refs[tool]
        require(
            ref == {"name": PEERS[tool], "error": "reference-error"}
            or ("error" not in ref and ref["name"] == PEERS[tool] and valid_program(ref)),
            f"invalid reference for {tool}",
        )
        sources = info["sources"][tool]
        require(
            sources
            and all(
                name.endswith(".oil") and valid_digest(digest) for name, digest in sources.items()
            )
            and valid_digest(info["images"][tool]),
            f"incomplete build for {tool}",
        )
    rows = report["records"]
    require(len(rows) == len(cases), "unexpected record count")
    for case, row in zip(cases, rows, strict=True):
        label = f"{case.group} / {case.spec['name']}"
        require(
            type(row["expected"]) is int and case.identity().items() <= row.items(),
            f"wrong case or order for {label}",
        )
        native = row["native"]
        validate_observation(native, label)
        require(
            ("error" in refs[case.tool]) == (native.get("error") == "reference-error"),
            f"wrong reference availability for {label}",
        )
        ran = not native.get("error") and native["status"] == case.spec["status"]
        require(ran == (row["oil"] is not None), f"invalid skip for {label}")
        if ran:
            oil = row["oil"]
            validate_observation(oil, label)
            same = oil["sha256"] == native["sha256"]
            require(
                not same or oil["bytes"] == native["bytes"],
                f"inconsistent output length for {label}",
            )
            require(
                all(("stdout" in obs) != same for obs in (native, oil)),
                f"inconsistent output preview for {label}",
            )
            require(
                row["oil"].get("error") not in ("fixture-error", "reference-error"),
                f"invalid Oil error for {label}",
            )
        require(row["result"] == outcome(row), f"incorrect result for {label}")
    require(same_metadata(report["summary"], summary(rows)), "incorrect totals")
    if current:
        # Rebuild only from the local manifest. No report-supplied file paths,
        # native reference tools, QEMU or network access enter this step.
        with tempfile.TemporaryDirectory(prefix="oil-check-") as folder:
            expected = build(Path(folder), tools, target)
        require(info == expected, "stale seeds, sources or tool images")


def load_report(path, *, current=True):
    try:
        report = json.loads(path.read_text(), object_pairs_hook=unique_fields)
        validate(report, current=current)
        # Recompute any comparison using the requested baseline, never a cached delta.
        report.pop("comparison", None)
        return report
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError(f"{path}: invalid parity report ({exc})") from exc


def progress(previous, current):
    """Compare reports validated against the same suite, allowing Oil changes."""
    for field in ("target", "runner", "limits", "selection", "groups"):
        require(previous[field] == current[field], f"incompatible baseline {field}")
    require(status(previous) != 2, "incomplete baseline")
    for tool, ref in current["references"].items():
        if "error" not in ref:
            require(
                ref == previous["references"][tool], f"incompatible baseline references for {tool}"
            )
    before = previous["build"]
    after = current["build"]
    if before["target_seed_sha256"] == after["target_seed_sha256"]:
        for tool in previous["references"]:
            if list(before["sources"][tool].items()) == list(after["sources"][tool].items()):
                require(
                    before["images"][tool] == after["images"][tool],
                    f"image changed without new inputs for {tool}",
                )
    changes = {
        "prior_matches": previous["summary"]["total"]["match"],
        "prior_images": before["images"],
        "fixed": [],
        "regressions": [],
        "changed_failures": [],
        "changed_native": [],
    }
    for old, new in zip(previous["records"], current["records"], strict=True):
        scenario = {"group": new["group"], "name": new["name"]}
        if new["result"] in ("error", "skipped"):
            continue  # These always fail the run, even when present in a baseline.
        # Native output may include run-specific values (e.g. paths and times).
        # Preserve both exact gates, and disclose drift independently.
        if old["native"]["sha256"] != new["native"]["sha256"]:
            changes["changed_native"].append(scenario)
        if old["result"] != new["result"]:
            bucket = "fixed" if new["result"] == "match" else "regressions"
            changes[bucket].append(scenario)
        elif new["result"] == "different" and any(
            new["oil"][field] != old["oil"][field] for field in ("status", "sha256")
        ):
            changes["changed_failures"].append(scenario)
    return changes


def gap_groups(rows):
    """Group observed differences by symptom, without guessing a root cause."""
    groups = {}
    for row in rows:
        if row["result"] != "different":
            continue
        native, oil = row["native"], row["oil"]
        tool = row["group"].split("-", 1)[0]
        symptom = (
            native["status"],
            oil["status"],
            native["sha256"] != oil["sha256"],
            oil.get("stderr", ""),
        )
        groups.setdefault(tool, {}).setdefault(symptom, []).append(row)
    return groups


def describe_gaps(rows):
    print("Most frequent differences by exit status, stdout and Oil diagnostic preview")
    for tool, groups in gap_groups(rows).items():
        ranked = sorted(groups.items(), key=lambda item: -len(item[1]))
        for (expected, actual, stdout, diagnostic), cases in ranked[:3]:
            issue = "stdout differs" if stdout else "same stdout"
            first = cases[0]
            print(
                f"{tool}  {len(cases)}x  {PEERS[tool]} exit {expected}, Oil exit {actual}, {issue}  {diagnostic}".rstrip()
            )
            print(f"  {first['group']} / {first['name']}")
        if len(ranked) > 3:
            print(
                f"  {sum(len(rows) for _, rows in ranked[3:])} more differences in {len(ranked) - 3} groups"
            )


def describe(report, details=False):
    available = sum(group["available"] for group in report["groups"].values())
    total = report["summary"]["total"]
    print(
        f"{report['target']} ({report['runner']['kind']})  {total['selected']}/{available} cases selected"
    )
    print("tool         matched    incl. nonzero    different    errors    skipped")
    for key in [*sorted(report["references"]), "total"]:
        stats = report["summary"][key]
        ratio = f"{stats['match']}/{stats['selected']}"
        print(
            f"{key:<8} {ratio:>11} {stats['nonzero_matches']:>16} {stats['different']:>12} {stats['error']:>9} {stats['skipped']:>10}"
        )
    print(
        f"Each process has {TIMEOUT} seconds and {PIPE_LIMIT} bytes per output pipe. Stderr is diagnostic only."
    )
    if delta := report.get("comparison"):
        print(
            f"Baseline matched {delta['prior_matches']}/{total['selected']}. "
            f"{len(delta['fixed'])} fixed, {len(delta['regressions'])} new differences, "
            f"{len(delta['changed_failures'])} changed Oil failures, "
            f"{len(delta['changed_native'])} changed native outputs."
        )
        for key in ("regressions", "changed_failures", "fixed", "changed_native"):
            if details or key in ("regressions", "changed_failures"):
                for case in delta[key]:
                    print(f"  {key}  {case['group']} / {case['name']}")
    for row in report["records"]:
        if row["result"] in ("skipped", "error") or (details and row["result"] == "different"):
            print(
                f"{row['result']}  {row['group']} / {row['name']}  expected exit {row['expected']}"
            )
            for name in ("native", "oil"):
                if obs := row[name]:
                    status = obs.get("error", f"exit {obs['status']}")
                    print(
                        f"  {name} {status}  {obs.get('stdout', '')}  {obs.get('stderr', '')}".rstrip()
                    )


def status(report):
    stats = report["summary"]["total"]
    if stats["error"] or stats["skipped"]:
        return 2
    if delta := report.get("comparison"):
        return int(bool(delta["regressions"] or delta["changed_failures"]))
    return int(bool(stats["different"]))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--target", choices=(HOST, ARM), help="default linux-x64")
    parser.add_argument(
        "--baseline", type=Path, help="gate on new differences or changed Oil failures"
    )
    parser.add_argument(
        "--check", type=Path, help="validate a report and rebuild its images offline"
    )
    parser.add_argument("--qemu", help="path to qemu-aarch64 (or set QEMU_AARCH64)")
    parser.add_argument("--tool", choices=PEERS, action="append", default=[])
    parser.add_argument(
        "--case", default="", help="case-insensitive substring in the scenario name"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--json", action="store_true", help="print all ordered observations")
    mode.add_argument("--details", action="store_true", help="show each difference and diagnostic")
    mode.add_argument(
        "--gaps", action="store_true", help="show the three most frequent failure patterns per tool"
    )
    args = parser.parse_args(argv)
    try:
        prior = load_report(args.baseline, current=False) if args.baseline else None
        if args.check:
            if args.target or args.tool or args.case or args.qemu:
                parser.error("--check uses the target and selection from the report")
            report = load_report(args.check)
        else:
            report = measure(args.target or HOST, args.tool, args.case, args.qemu)
        if prior is not None:
            report["comparison"] = progress(prior, report)
        if args.json:
            print(json.dumps(report, indent=2))
        else:
            describe(report, args.details)
            if args.gaps:
                describe_gaps(report["records"])
        return status(report)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    raise SystemExit(main())
