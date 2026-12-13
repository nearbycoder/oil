"""Verify SAFE-1 ownership model: 277 legacy 0.2 cases + differential witnesses."""
import argparse
from collections import Counter, defaultdict
from itertools import accumulate
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
TESTS = HERE.parent
BOOT = TESTS.parent
REGIONS = BOOT / "lib/regions/regions.oil"
REPRO_DIR = HERE / "repros"
sys.path[:0] = [str(HERE), str(TESTS)]

from generics.verify import build, hosts
import model
from programs import cases

DIAG_WORDS = (
    "borrow", "loan", "overlap", "alias", "region",
    "reset", "stale", "unknown", "dynamic", "write",
)

# Minimal standalone repros in repros/, verified alongside the full suite.
REPRO_SPECS = (
    ("third-store.oil", b"", False, b"65\n35\n"),
    ("second-capture.oil", b"", False, b"65\n35\n"),
    ("dynamic-copy-length.oil", b"\x03", False, b"65\n90\n"),
    ("dynamic-capture-loop.oil", b"\x02", False, b"65\n33\n"),
    ("forwarded-subslice.oil", b"", False, b"65\n35\n"),
    ("forwarded-branch-addr.oil", b"", False, b"65\n35\n"),
    ("region-reset-helper.oil", b"", True, b"65\n0\n"),
)


def run(*args, stdin=b"", timeout=30):
    return subprocess.run(args, input=stdin, capture_output=True, timeout=timeout)


def strip_markers(marked):
    raw = marked.encode("utf-8")
    parts = raw.split(b"@")
    sites = list(accumulate(len(p) for p in parts[:-1]))
    return b"".join(parts), sites


def check_oil(compiler, sources, flags=()):
    proc = run(*compiler, "check", "--json", *flags, *sources)
    assert not proc.stderr, proc
    report = json.loads(proc.stdout)
    rows = report["diagnostics"]
    assert report["schema"] == "oil.check.v1" and report["ok"] is (not rows), proc
    assert proc.returncode == (2 if rows else 0), proc
    if not rows:
        return None
    issue, = rows
    return issue["file"], issue["message"], issue["byte"], issue["combinedByte"]


def build_and_run(compiler, host, sources, stem, suffix, flags, expected_err, expected_out, stdin=b""):
    image = stem.with_suffix(f".{suffix}")
    side = stem.with_suffix(f".{suffix}.map")
    mapped = host.startswith("linux-")
    maps = ["--map", side] if mapped else []
    target = ["--target", host] if mapped else []
    proc = run(*compiler, "build", "--must-use", *flags, *maps, *sources, "-o", image, *target)
    if expected_err is not None:
        _, message, _, combined_byte = expected_err
        assert proc.returncode == 2 and not proc.stdout, proc
        assert proc.stderr == f"{message} {combined_byte}\n".encode(), proc
        assert not image.exists() and not side.exists(), (image, side)
        return None
    assert proc.returncode == 0 and not proc.stdout and not proc.stderr, proc
    assert image.is_file() and side.is_file() == mapped, (image, side)
    exec_proc = run(*compiler[:-1], image, stdin=stdin)
    assert exec_proc.returncode == 0 and not exec_proc.stderr, (stem, exec_proc)
    assert exec_proc.stdout == expected_out, (stem, expected_out, exec_proc.stdout)
    return image.read_bytes(), (side.read_bytes() if mapped else None)


def replay_legacy(compilers_dir, require_both, host_names, policy="--strict-borrows"):
    """Replay all 277 legacy 0.2 strict cases with --exact and verify counts."""
    suites = (
        (
            "ownership-probes",
            TESTS / "ownership-probes/verify.py",
            r"^(?P<host>\S+) 87 ordinary executions, 37 stable controls, 4 required strict rejections, 0 accepted mutations, 46 newly protected probes$",
            (87, 37, 50),
        ),
        (
            "helper-chains",
            TESTS / "helper-chains/verify.py",
            r"^(?P<host>\S+) 78 ordinary executions, 41 stable controls, 0 conservative rejections, 3 required rejections, 0 accepted mutations, 34 newly protected$",
            (78, 41, 37),
        ),
        (
            "capture-edge",
            TESTS / "capture-edge/verify.py",
            r"^(?P<host>\S+) verified 45 exact rejections, 55 untouched controls, 3 ownership capture probes, diagnostic recovery, 12 protected and 0 documented limit probes$",
            (112, 55, 57),
        ),
    )
    summary = {}
    for name, script, pattern, (total, stable, rejected) in suites:
        cmd = [sys.executable, "-IB", str(script), str(compilers_dir), "--exact"]
        if policy == "--checked":
            cmd.append("--checked")
        if require_both:
            cmd.append("--both")
        proc = run(*cmd, timeout=240)
        if proc.returncode != 0:
            sys.stderr.write(proc.stdout.decode(errors="replace"))
            sys.stderr.write(proc.stderr.decode(errors="replace"))
            raise SystemExit(f"legacy 0.2 suite {name} failed with exit {proc.returncode}")
        seen = set()
        for line in proc.stdout.decode().splitlines():
            m = re.match(pattern, line.strip())
            if m:
                seen.add(m.group("host"))
        assert seen == set(host_names), (name, seen, host_names, proc.stdout.decode())
        summary[name] = {"total": total, "stable": stable, "rejected": rejected, "gaps": 0}
    grand_total = sum(v["total"] for v in summary.values())
    grand_stable = sum(v["stable"] for v in summary.values())
    grand_rejected = sum(v["rejected"] for v in summary.values())
    assert (grand_total, grand_stable, grand_rejected) == (277, 133, 144), summary
    return summary


def verify_witnesses(compiler, host, tmp, suite, verbose, policy="--strict-borrows"):
    decisions = {}
    counts = Counter()
    family_counts = defaultdict(Counter)
    gap_names = []

    for case in suite:
        expected_out, overlapped, mutated, before, after = case.run_model()
        plain_bytes, sites = strip_markers(case.marked)
        source = tmp / f"{case.name}.oil"
        source.write_bytes(plain_bytes)
        sources = ([REGIONS, source] if case.use_regions else [source])
        try:
            # Ordinary mode must always check cleanly and match the differential model.
            assert check_oil(compiler, sources) is None, case.name
            assert check_oil(compiler, sources, ("--must-use",)) is None, case.name
            plain_pair = build_and_run(
                compiler, host, sources, source, "plain", (), None, expected_out, stdin=case.stdin,
            )

            # Strict mode must agree with and without --must-use.
            strict_issue = check_oil(compiler, sources, (policy,))
            assert check_oil(compiler, sources, ("--must-use", policy)) == strict_issue, (case.name, strict_issue)

            if case.required:
                assert overlapped and mutated and len(sites) == 1, (case.name, sites)
                assert strict_issue is not None, (case.name, "missing required rejection")
                issue_file, message, byte, _ = strict_issue
                assert issue_file == str(source) and message == case.required and byte == sites[0], (
                    case.name, strict_issue, sites,
                )
                build_and_run(
                    compiler, host, sources, source, "strict", (policy,),
                    strict_issue, expected_out, stdin=case.stdin,
                )
                verdict = "tracked"
            elif not case.expected_mutation:
                assert not sites and strict_issue is None, (case.name, sites, strict_issue)
                strict_pair = build_and_run(
                    compiler, host, sources, source, "strict", (policy,),
                    None, expected_out, stdin=case.stdin,
                )
                assert strict_pair == plain_pair, (case.name, "strict/plain image or map mismatch")
                verdict = "stable"
            else:
                assert overlapped and mutated and sites, (case.name, overlapped, mutated, sites)
                if strict_issue is None:
                    strict_pair = build_and_run(
                        compiler, host, sources, source, "strict", (policy,),
                        None, expected_out, stdin=case.stdin,
                    )
                    assert strict_pair == plain_pair, (case.name, "strict/plain image or map mismatch")
                    verdict = "gap"
                    gap_names.append(case.name)
                else:
                    issue_file, message, byte, _ = strict_issue
                    assert issue_file == str(source) and byte in sites, (case.name, strict_issue, sites)
                    assert any(word in message.lower() for word in DIAG_WORDS), (case.name, strict_issue)
                    build_and_run(
                        compiler, host, sources, source, "strict", (policy,),
                        strict_issue, expected_out, stdin=case.stdin,
                    )
                    verdict = "protected"
        except Exception:
            print(host, case.name, source.read_text(encoding="utf-8"), sep="\n", file=sys.stderr)
            raise

        counts[verdict] += 1
        family_counts[case.family][verdict] += 1
        norm_issue = (strict_issue[1], strict_issue[2]) if strict_issue else None
        decisions[case.name] = (verdict, norm_issue, before, after)
        if verbose:
            detail = f" {norm_issue}" if norm_issue else ""
            print(f"{host} {case.name:34} {verdict:9} {before!r} -> {after!r}{detail}")

    return decisions, counts, family_counts, gap_names


def verify_repros(compiler, host, tmp, verbose, policy="--strict-borrows"):
    repro_results = {}
    repro_gaps = []
    for filename, stdin, use_regions, expected_out in REPRO_SPECS:
        path = REPRO_DIR / filename
        assert path.is_file(), f"missing repro {path}"
        sources = ([REGIONS, path] if use_regions else [path])
        stem = tmp / f"repro-{path.stem}"
        assert check_oil(compiler, sources) is None, filename
        assert check_oil(compiler, sources, ("--must-use",)) is None, filename
        plain_pair = build_and_run(
            compiler, host, sources, stem, "plain", (), None, expected_out, stdin=stdin,
        )
        strict_issue = check_oil(compiler, sources, (policy,))
        assert check_oil(compiler, sources, ("--must-use", policy)) == strict_issue, (filename, strict_issue)
        if strict_issue is None:
            strict_pair = build_and_run(
                compiler, host, sources, stem, "strict", (policy,), None, expected_out, stdin=stdin,
            )
            assert strict_pair == plain_pair, filename
            verdict = "gap"
            repro_gaps.append(filename)
            norm_issue = None
        else:
            issue_file, message, byte, _ = strict_issue
            assert issue_file == str(path), (filename, strict_issue)
            assert any(word in message.lower() for word in DIAG_WORDS), (filename, strict_issue)
            build_and_run(
                compiler, host, sources, stem, "strict", (policy,), strict_issue, expected_out, stdin=stdin,
            )
            verdict = "protected"
            norm_issue = (message, byte)
        repro_results[filename] = (verdict, norm_issue)
        if verbose:
            detail = f" {norm_issue}" if norm_issue else ""
            print(f"{host} repro/{filename:28} {verdict:9} {expected_out!r}{detail}")
    return repro_results, repro_gaps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compilers", nargs="?", type=Path, help="directory of staged native compilers")
    parser.add_argument("--both", action="store_true", help="require both Linux hosts")
    parser.add_argument("--verbose", action="store_true", help="show every witness verdict and trace")
    parser.add_argument("--exact", action="store_true", help="fail if any mutation probe or repro remains a gap")
    parser.add_argument("--emit", metavar="NAME", help="print one standalone SAFE-1 Oil program and exit")
    parser.add_argument("--json", action="store_true", help="print a machine-readable JSON summary")
    parser.add_argument("--skip-legacy", action="store_true", help="skip replaying the 277 legacy 0.2 cases")
    parser.add_argument("--checked", action="store_true", help="use the checked profile for the strict half")
    args = parser.parse_args()
    policy = "--checked" if args.checked else "--strict-borrows"

    model.self_check()
    suite = list(cases())
    assert len({c.name for c in suite}) == len(suite), "duplicate case names"
    assert len({c.marked for c in suite}) == len(suite), "duplicate witness programs"

    if args.emit:
        for case in suite:
            if case.name == args.emit:
                plain, _ = strip_markers(case.marked)
                sys.stdout.buffer.write(plain)
                return
        parser.error("unknown case, use --verbose to see case names")

    runners, _ = hosts()
    if args.both and len(runners) != 2:
        parser.error("--both requires QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    native = next(host for host, runner in runners.items() if not runner)
    host_names = list(runners)

    reference = None
    ref_repros = None
    legacy_summary = None
    last_gaps = []
    last_repro_gaps = []
    host_reports = {}

    with tempfile.TemporaryDirectory() as folder:
        root_tmp = Path(folder)
        if args.compilers:
            staged_dir = args.compilers.resolve()
        elif host_names == ["macos-arm64"]:
            staged_dir = (BOOT / "seeds").resolve()
        else:
            staged_dir = root_tmp / "staged"
            staged_dir.mkdir()
            for host in host_names:
                build([BOOT / "seeds" / f"oil-{native}"], BOOT / "oil.oil", staged_dir / f"oil-{host}", host)

        if not args.skip_legacy:
            legacy_summary = replay_legacy(staged_dir, args.both, host_names, policy)
            if not args.json:
                print(
                    f"Replayed 277 legacy 0.2 cases on {', '.join(host_names)}: "
                    f"133 stable controls, 144 strict rejections, 0 gaps",
                    flush=True,
                )

        for host, runner in runners.items():
            tmp = root_tmp / host
            tmp.mkdir()
            compiler = [*runner, staged_dir / f"oil-{host}"]
            decisions, counts, family_counts, gap_names = verify_witnesses(
                compiler, host, tmp, suite, args.verbose, policy,
            )
            repro_results, repro_gaps = verify_repros(compiler, host, tmp, args.verbose, policy)

            # Enforce minimum SAFE-1 coverage floors across every family.
            assert counts["tracked"] >= 2, counts
            assert counts["stable"] >= 35, counts
            assert counts["gap"] + counts["protected"] >= 45, counts
            for fam in ("three", "dynamic", "alias", "reset", "generated"):
                assert family_counts[fam]["stable"] >= 5, (fam, family_counts[fam])
                assert family_counts[fam]["gap"] + family_counts[fam]["protected"] >= 6, (fam, family_counts[fam])

            if not args.json:
                fam_text = ", ".join(
                    f"{fam}={family_counts[fam]['stable']}s/{family_counts[fam]['protected']}p/{family_counts[fam]['gap']}g"
                    for fam in ("three", "dynamic", "alias", "reset", "generated")
                )
                print(
                    f"{host} SAFE-1 {len(suite)} witnesses: "
                    f"{counts['stable']} stable controls, {counts['tracked']} tracked 0.2 baselines, "
                    f"{counts['protected']} protected, {counts['gap']} gaps "
                    f"({fam_text}); repros: {len(REPRO_SPECS) - len(repro_gaps)}/{len(REPRO_SPECS)} protected",
                    flush=True,
                )

            if reference is not None:
                for name, res in decisions.items():
                    assert res == reference[name], (name, reference[name], res)
                assert repro_results == ref_repros, (ref_repros, repro_results)
                if not args.json:
                    print("Both Linux compilers agreed on SAFE-1 diagnostics, repros and executable traces", flush=True)
            reference = decisions
            ref_repros = repro_results
            last_gaps = gap_names
            last_repro_gaps = repro_gaps
            host_reports[host] = {
                "witnesses": len(suite),
                "counts": dict(counts),
                "families": {fam: dict(family_counts[fam]) for fam in ("three", "dynamic", "alias", "reset", "generated")},
                "gaps": gap_names,
                "repros": {k: {"verdict": v[0], "diagnostic": v[1]} for k, v in repro_results.items()},
            }

    if args.json:
        doc = {
            "schema": "oil.safe1.v1",
            "policy": policy,
            "legacy": legacy_summary,
            "hosts": host_reports,
            "exact": args.exact,
            "ok": not (args.exact and (last_gaps or last_repro_gaps)),
        }
        print(json.dumps(doc, indent=2))

    if args.exact and (last_gaps or last_repro_gaps):
        raise SystemExit(
            f"{len(last_gaps)} SAFE-1 witness gaps and {len(last_repro_gaps)} repro gaps remain "
            f"(first 5: {', '.join(last_gaps[:5])})"
        )


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to enable test assertions")
    main()
