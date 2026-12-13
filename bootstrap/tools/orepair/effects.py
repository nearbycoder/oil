"""Add missing needs clauses to a proposed body edit on a locked application."""
from collections import defaultdict
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS / "ochange"))
import change
from change import Context, ContextError, Refusal, digest, locked, migrate, publish, require, views, wire


POLICY = "oil.repair.effects.v1"
PLAN = "oil.repair.effects.plan.v1"
REPLY = "oil.repair.effects.reply.v1"
USAGE = """orepair inspect PROJECT
       orepair page PROJECT SNAPSHOT VIEW [NAME_OR_ID]
       orepair plan PROJECT SNAPSHOT [--checked] < POLICY.json
       orepair show PLAN_SHA256 VIEW
       orepair validate PROJECT BEFORE PLAN_SHA256 [--checked]
       orepair apply PROJECT BEFORE PLAN_SHA256 --approve-effects NAME[,NAME...] [--checked]
       orepair rollback PROJECT AFTER PLAN_SHA256 [--checked]
       orepair diagnostic DIAGNOSTIC_SHA256
Page, show and diagnostic take [--budget BYTES] [--cursor NEXT].
Use a private OCHANGE_DIR outside PROJECT. Planning runs both project suites."""


def arguments():
    parser = change.Parser(usage=USAGE, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    for name in ("plan", "validate", "apply", "rollback", "show"):
        cmd = commands.add_parser(name, allow_abbrev=False)
        if name != "show":
            cmd.add_argument("project", type=Path)
            cmd.add_argument("snapshot")
            cmd.add_argument("--checked", action="store_true")
        if name != "plan":
            cmd.add_argument("planSha256")
        if name == "apply":
            cmd.add_argument("--approve-effects", required=True)
        if name == "show":
            cmd.add_argument("view", choices=views.SAVED + ("witnesses",))
            cmd.set_defaults(selector=None)
            cmd.add_argument("--budget", type=int, default=views.DEFAULT)
            cmd.add_argument("--cursor")
    args = parser.parse_args()
    for key in ("snapshot", "planSha256"):
        if hasattr(args, key):
            require(re.fullmatch("[0-9a-f]{64}", getattr(args, key)), "usage", "expected SHA-256 for " + key)
    if hasattr(args, "project"):
        args.project = args.project.resolve(strict=True)
    return args


def draft(ctx, policy, directory):
    """Only body edits can precede inference. Track their effect on later headers."""
    migrate.fields(policy, "schema reason changes")
    require(policy["schema"] == POLICY, "unsupported_version", "expected " + POLICY)
    require(isinstance(policy["reason"], str) and policy["reason"].strip(),
            "invalid_request", "explain the change")
    request = change.replacement(ctx, dict(policy, schema=change.REPLACE, effectChanges=[]))
    rows = ctx.query(dict(mode="all", sampleBytes=0))["declarations"]
    parts = [bytearray() for _ in ctx.sources]
    cursors = [0] * len(parts)
    growth = defaultdict(int)
    for edit in request["edits"]:
        row = rows[edit["id"]]
        f, a, b = (edit[k] for k in ("file", "start", "end"))
        require(row["bodyStart"] < a < b < row["end"], "body", "edit inside the function body")
        require(cursors[f] <= a, "overlap", "overlapping body edits")
        require(edit["old"] != edit["new"], "empty_edit", "identical replacement")
        replacement = edit["new"].encode()
        parts[f].extend(ctx.sources[f][cursors[f]:a])
        parts[f].extend(replacement)
        cursors[f] = b
        growth[row["id"]] += len(replacement) - (b - a)
    files = request["before"]["files"]
    migrate.write_tree(directory, {info["path"]: bytes(parts[i]) + ctx.sources[i][cursors[i]:]
                                   for i, info in enumerate(files)})
    shifts = defaultdict(int)
    functions = []
    for row in rows:
        if row["kind"] == "function":
            functions.append((row, shifts[row["file"]]))
            shifts[row["file"]] += growth[row["id"]]
    return request, functions


def infer(binary, directory, paths):
    result = subprocess.run([binary, "--all", "--", *paths], cwd=directory,
                            stdin=subprocess.DEVNULL, capture_output=True)
    require(result.stdout, "inference", "oeffects failed without a report")
    report = json.loads(result.stdout)
    if not report.get("ok"):
        raise Refusal(report["error"]["code"], result.stdout.decode()[:1024])
    require(result.returncode in (0, 1) and report["schema"] == "oil.effects.v1"
            and [item["path"] for item in report["files"]] == paths,
            "inference", "expected complete ordered oeffects rows")
    return report["functions"]


def extend(ctx, request, functions, inferred):
    """Map header fixes back to original bytes. Preserve every existing grant."""
    before = request["before"]
    tests = {(t["file"], t["name"]) for t in before["tests"]}
    changes = request["intent"]["effectChanges"]
    require(len(functions) == len(inferred), "declarations", "function count changed")
    for (row, shift), item in zip(functions, inferred):
        f, name, existing = row["file"], row["name"], row["effects"]
        require(item["file"] == f and item["name"] == name and item["byte"] == row["location"]["byte"] + shift
                and set(item["declared"]) == set(existing), "declarations", "function header changed")
        missing = item.get("missing")
        if not missing:
            continue
        require((before["files"][f]["path"], name) not in tests,
                "test_effect", "a runnable test would gain effects: " + row["qualified"])
        fix = item["fix"]
        a, b = fix["byte"] - shift, fix["endByte"] - shift
        clause = fix["expected"].encode()
        require(row["location"]["endByte"] <= a <= b <= row["bodyStart"]
                and ctx.sources[f][a:b] == clause, "span", "needs clause disagrees with snapshot")
        if existing:
            # Append after the final identifier, preserving surrounding whitespace.
            last = existing[-1].encode()
            at = clause.rfind(last)
            require(at >= 0, "span", "missing final effect token")
            a = b = a + at + len(last)
            old, new = "", ", " + ", ".join(missing)
        else:
            old, new = fix["expected"], fix["replacement"]
        request["edits"].append(dict(id=row["id"], file=f, start=a, end=b, old=old, new=new))
        changes.append(dict(file=f, name=name, before=existing, after=existing + missing))
    require(changes, "no_repair", "no missing effects, use ochange for a plain edit")
    changes.sort(key=lambda e: (e["file"], e["name"]))
    request["edits"].sort(key=lambda e: (e["file"], e["start"]))


def witnesses(rows, changes):
    """Share suffixes of witness paths. Offsets address the repaired snapshot."""
    lookup = {(r["file"] if r.get("private") else None, r["name"]): i for i, r in enumerate(rows)}
    needed = defaultdict(set)
    by_name = {(r["file"], r["name"]): i for i, r in enumerate(rows)}
    pending = [(by_name[c["file"], c["name"]], bit) for c in changes
               for bit in c["after"] if bit not in c["before"]]
    while pending:
        index, bit = pending.pop()
        if bit in needed[index]:
            continue
        needed[index].add(bit)
        site, = [s for s in rows[index]["via"] if bit in s["effects"]]
        if "call" in site:
            pending.append((lookup[site.get("callFile"), site["call"]], bit))
    result = []
    for index in sorted(needed):
        row = rows[index]
        via = [dict(s, effects=sorted(needed[index].intersection(s["effects"])))
               for s in row["via"] if needed[index].intersection(s["effects"])]
        result.append(dict(file=row["file"], name=row["name"], via=via))
    return result


def plan(project, ctx, policy, work, checked):
    request, functions = draft(ctx, policy, work / "draft")
    paths = [f["path"] for f in request["before"]["files"]]
    binary = work / "oeffects"
    migrate.run(TOOLS / "oeffects/build.sh", binary)
    extend(ctx, request, functions, infer(binary, work / "draft", paths))
    tx = migrate.validate(project, request, checked=checked)
    original, candidate = migrate.replay(project, tx)
    tests = {(t["file"], t["name"]) for t in tx["before"]["tests"]}
    for a, b in zip(tx["before"]["declarations"], tx["after"]["declarations"]):
        require(a["signature"] == b["signature"], "signature", "keep all signatures stable")
        path = paths[a["file"]]
        if (path, a["name"]) in tests:
            require(original[path][a["start"]:a["end"]] == candidate[path][b["start"]:b["end"]],
                    "test_edit", "test bytes changed")
    migrate.write_tree(work / "before", original)
    migrate.write_tree(work / "after", candidate)
    rows = infer(binary, work / "after", paths)
    require(not any(r.get("missing") for r in rows), "inference", "candidate still lacks effects")
    evidence = witnesses(rows, tx["intent"]["effectChanges"])
    invalidation = json.loads(migrate.run(TOOLS / "oinvalidate/oinvalidate", "project", "before", "after", cwd=work))
    require(invalidation.get("ok") is True, "invalidation", "project comparison failed")
    checks = dict(change.checks(tx["before"]["target"], checked), timeoutSeconds=5,
                  suites=["before", "after"], oeffectsSha256=digest(binary.read_bytes()))
    report = dict(schema=PLAN, ok=True, policy=policy, transaction=tx, checks=checks,
                  diff=migrate.diff(original, candidate), invalidation=invalidation, witnesses=evidence)
    return report, original, candidate


def grants(tx):
    return sorted({bit for c in tx["intent"]["effectChanges"] for bit in c["after"] if bit not in c["before"]})


def execute(args, store, work):
    command, project = args.command, args.project
    summary = dict(schema=REPLY, ok=True, command=command)
    if command == "plan":
        ctx = Context(project)
        require(ctx.before["snapshot"] == args.snapshot, "stale_snapshot", "inspect again")
        report = plan(project, ctx, args.policy, work, args.checked)[0]
        key, size = change.save(store, report)
        tx = report["transaction"]
        summary.update(planBytes=size, edits=len(tx["edits"]), grants=grants(tx),
                       effectChanges=len(tx["intent"]["effectChanges"]))
    else:
        key = args.planSha256
        report = change.load(store, key, (PLAN,))
        tx = report["transaction"]
        reverse = command == "rollback"
        require(args.snapshot == tx["after" if reverse else "before"]["snapshot"],
                "stale_snapshot", "confirm the correct side of this plan")
        if command == "apply":
            require(sorted(args.approve_effects.split(",")) == grants(tx),
                    "approval", "review and approve the exact added effects")
        flags = report["checks"]["flags"]
        require(flags in (migrate.FLAGS, migrate.CHECKED) and (not args.checked or flags == migrate.CHECKED),
                "flags", "replan with --checked")
        args.checked = flags == migrate.CHECKED
        source = project
        if reverse:
            undo = migrate.validate(project, tx["inverse"], checked=args.checked)
            current, restored = migrate.replay(project, undo)
            source = work / "restored"
            migrate.write_tree(source, restored)
        verified, original, candidate = plan(source, Context(source, tx["before"]), report["policy"],
                                             work, args.checked)
        require(wire(report) == wire(verified), "plan_changed", "review a fresh plan")
        if reverse:
            require(current == candidate and restored == original and undo["after"] == tx["before"]
                    and undo["images"] == dict(before=tx["images"]["after"], after=tx["images"]["before"]),
                    "inverse", "inverse did not reproduce the original")
            original, candidate, tx = current, restored, undo
        if command != "validate":
            publish(project, original, candidate)
        summary.update(images=tx["images"])
    return dict(summary, planSha256=key, target=tx["before"]["target"], checked=args.checked,
                before=tx["before"]["snapshot"], after=tx["after"]["snapshot"],
                changed=len(views.changed_files(tx)), tests=len(tx["before"]["tests"]))


def main():
    if sys.argv[1:2] in (["inspect"], ["page"], ["diagnostic"]):
        return change.main()
    os.umask(0o077)
    os.environ.pop("OIL_SEED", None)
    args = store = None
    try:
        args = arguments()
        store = change.private_directory(getattr(args, "project", None))
        if args.command == "show":
            report = change.load(store, args.planSha256, (PLAN,))
            data = report["witnesses"] if args.view == "witnesses" else views.saved(report, args.view)
            return views.page(args, dict(planSha256=args.planSha256), data)
        if args.command == "plan":
            args.policy = migrate.read_input()
        with locked(args.project, args.command), tempfile.TemporaryDirectory(dir=store) as tmp:
            os.environ["TMPDIR"] = tempfile.tempdir = tmp
            return execute(args, store, Path(tmp))
    except (Refusal, ContextError, OSError, ValueError, RecursionError) as exc:
        return dict(change.failure(args, store, exc), schema=REPLY)
    except (KeyError, IndexError, TypeError, AttributeError):
        if not hasattr(args, "planSha256"):
            raise
        error = Refusal("invalid_report", "malformed saved report")
        return dict(change.failure(args, store, error), schema=REPLY)


if __name__ == "__main__":
    result = main()
    sys.stdout.buffer.write(wire(result) + b"\n")
    sys.exit(0 if result["ok"] else 2)
