"""Run the hosted CLI fixtures against freestanding Oil, with no host fallback."""

import json
import os
from dataclasses import dataclass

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


def select(only=(), pattern="", suite=SUITE):
    """Keep file and declaration order. Every omitted fixture must be explicit."""
    if len(only) != len(set(only)) or set(only) - PEERS.keys() or not isinstance(pattern, str):
        raise ValueError("invalid tool or case filter")
    cases = []
    groups = {}
    for path in sorted(suite.glob("*.json")):
        data = path.read_bytes()
        specs = json.loads(data)
        if not isinstance(specs, list) or not specs:
            raise ValueError(f"empty or malformed group {path.stem}")
        seen = set()
        start = len(cases)
        for spec in specs:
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
    if oil["status"] != row["expected"] or oil["sha256"] != native["sha256"]:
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
