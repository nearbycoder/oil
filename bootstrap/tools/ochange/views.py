"""Small projections of live context and immutable evidence, with byte-bounded pages."""
import json
import re

from context03 import fit, pack
from journal import digest, require, wire


LIVE = ("files", "symbols", "source", "refs", "impact", "deps", "tests", "effects")
SAVED = ("files", "diff", "edits", "inverse", "tests", "effects", "impact", "checks", "policy",
         "affected", "repairs")
DEFAULT = 1024


def live(ctx, view, selector):
    """Select by qualified name or zero-based declaration ID in this snapshot."""
    state = ctx.before
    if view == "files":
        require(selector is None, "usage", "files takes no selector")
        return [dict(file=i, **row) for i, row in enumerate(state["files"])]
    if view in ("tests", "symbols", "effects") and selector is None:
        if view == "tests":
            return state["tests"]
        rows = ctx.query(dict(mode="all"))["declarations"]
    else:
        require(selector, "usage", "supply a name or declaration ID")
        key = dict(id=int(selector)) if re.fullmatch("[0-9]+", selector) else dict(name=selector)
        mode = dict(source="refs", symbols="refs", tests="impact", effects="effect").get(view, view)
        result = ctx.query(dict(mode=mode, sampleBytes=0, **key))
        rows = result["declarations"]
        if view == "source":
            row, = rows
            return ctx.sources[row["file"]][row["start"]:row["end"]].decode()
        if view == "refs":
            return [pack("references", ref)[1:] for ref in result["references"]]
        if view == "tests":
            return result["tests"]

    if view == "effects":
        return [dict(id=d["id"], name=d["qualified"], effects=d["effects"])
                for d in rows if d["effects"]]
    if view == "symbols":
        return [{k: d[k] for k in ("id", "qualified", "file", "start", "end", "signature")} for d in rows]
    return [dict(id=d["id"], name=d["qualified"], distance=d["distance"], effects=d["effects"])
            for d in rows]


def changed_files(tx):
    paths = [a["path"] for a, b in zip(tx["before"]["files"], tx["after"]["files"])
             if a["sha256"] != b["sha256"]]
    if tx["lock"]["before"] != tx["lock"]["after"]:
        paths.append("Oil.lock")
    return paths


def saved(plan, view):
    tx = plan["transaction"]
    if view == "files":
        return changed_files(tx)
    if view == "diff":
        return plan["diff"]
    if view == "edits":
        return tx["edits"]
    if view == "repairs":
        return [[tx["before"]["files"][e["file"]]["path"], e["start"], e["end"], e["old"], e["new"]]
                for e in tx["edits"]]
    if view == "inverse":
        return tx["inverse"]["edits"]
    if view == "policy":
        return [plan["policy"]]
    if view == "checks":
        return [dict(plan["checks"], images=tx["images"],
                     locks={s: tx[s]["lockSha256"] for s in ("before", "after")})]
    if view == "effects":
        return tx["intent"]["effectChanges"]
    if view == "tests":
        return tx["after"]["tests"]
    report = plan["invalidation"]
    require(report, "unavailable", "plan has no oinvalidate report")
    if view == "affected":
        return report["tests"]["affected"]
    return [{k: row[k] for k in ("id", "distance", "causes", "reasons")}
            for row in report["declarations"] if row["distance"] is not None]


def diagnostic(report):
    """Extract the failing sites when otransaction returned a complete driver message."""
    message = report["error"]["message"]
    match = re.fullmatch(r"(?:oagent|oproject) exited [0-9]+ (\{.*\})", message)
    if match:
        try:
            driver = json.loads(match.group(1))
            failed = driver.get("detail", {}).get("diagnostics") or [
                t for t in driver.get("suite", {}).get("tests", []) if not t["ok"]]
            if failed:
                return failed
        except (ValueError, KeyError, TypeError, AttributeError):
            pass
    return [report["error"]]


def page(args, binding, data):
    """Reuse ocontext03's size search. Measure the entire envelope, including LF."""
    header = dict(schema="oil.change.page.v1", ok=True, view=args.view, **binding)
    budget = args.budget
    require(256 <= budget <= 65536, "invalid_budget", "expected 256 to 65536 bytes")
    seed = digest(wire([header, args.selector, data]))
    is_text = isinstance(data, str)
    size = 1 if is_text else len(data)

    def cursor(row, offset=0):
        if row == size:
            return None
        pos = "%x.%x." % (row, offset)
        return pos + digest((seed + pos).encode())[:24]

    i = char = 0
    if args.cursor is not None:
        token = args.cursor
        require(re.fullmatch(r"[0-9a-f]{1,8}\.[0-9a-f]{1,8}\.[0-9a-f]{24}", token),
                "invalid_cursor", "restart this view")
        i, char = [int(part, 16) for part in token.split(".")[:2]]
        require(i < size and token == cursor(i, char), "invalid_cursor", "restart this view")

    def count(line):
        return len(line.encode())

    if not is_text and not char:
        def whole(n):
            return dict(header, rows=data[i:i+n], next=cursor(i+n))

        if not size:
            return whole(0)
        result = fit(size - i, whole, budget, count)
        if result:
            return result

    # Long JSON rows split only between Unicode scalars. Plain source and
    # diff are already text and need no second JSON decoding step.
    text = data if is_text else wire(data[i]).decode()
    require(char < len(text), "invalid_cursor", "restart this view")

    def part(n):
        more = char + n < len(text)
        following = cursor(i, char+n) if more else cursor(i+1)
        piece = text[char:char+n]
        if is_text:
            return dict(header, text=piece, next=following)
        return dict(header, fragment=piece, more=more, next=following)

    result = fit(len(text) - char, part, budget, count)
    require(result, "invalid_budget", "increase the page budget")
    return result
