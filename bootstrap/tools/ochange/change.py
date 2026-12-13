"""One checked edit cycle over the checkout's context, migration and transaction tools."""
import argparse
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import json
import os
from pathlib import Path
import platform
import re
import sys
import tempfile


HERE = Path(__file__).resolve().parent
TOOLS = HERE.parent
sys.path[:0] = [str(HERE), str(TOOLS / "omigrate"), str(TOOLS / "ocontext03"), str(TOOLS / "ovariant")]
from context03 import Context, ContextError, HOSTS
from journal import Refusal, digest, locked, publish, regular, require, wire
import refactor
import views

# The checkout's Python migration driver is an extensionless executable.
# Use its planner, validator and publication code under the same directory lock.
loader = SourceFileLoader("omigrate", str(TOOLS / "omigrate/omigrate"))
migrate = module_from_spec(spec_from_loader(loader.name, loader))
loader.exec_module(migrate)

SCHEMA = "oil.change.v1"
REPLACE = "oil.change.replace.v1"
PLAN = "oil.change.plan.v1"
USAGE = """ochange inspect PROJECT
       ochange page PROJECT SNAPSHOT VIEW [NAME_OR_ID]
       ochange plan PROJECT SNAPSHOT [--checked] < POLICY.json
       ochange show PLAN_SHA256 VIEW
       ochange validate|apply PROJECT BEFORE_SNAPSHOT PLAN_SHA256 [--checked]
       ochange rollback PROJECT AFTER_SNAPSHOT PLAN_SHA256 [--checked]
       ochange diagnostic DIAGNOSTIC_SHA256
Page, show and diagnostic take [--budget BYTES] [--cursor NEXT].
Use a private OCHANGE_DIR outside PROJECT. See README.md for the tutorial."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Refusal("usage", message)


def arguments():
    parser = Parser(usage=USAGE, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("inspect", "page", "plan", "show", "validate", "apply", "rollback", "diagnostic"):
        cmd = commands.add_parser(name, allow_abbrev=False)
        cmd.set_defaults(selector=None)
        if name not in ("show", "diagnostic"):
            cmd.add_argument("project", type=Path)
            if name != "inspect":
                cmd.add_argument("snapshot")
        if name in ("show", "validate", "apply", "rollback"):
            cmd.add_argument("planSha256")
        if name in ("plan", "validate", "apply", "rollback"):
            cmd.add_argument("--checked", action="store_true")
        if name == "diagnostic":
            cmd.add_argument("diagnosticSha256")
            cmd.set_defaults(view=name)
        if name in ("page", "show"):
            cmd.add_argument("view", choices=views.LIVE if name == "page" else views.SAVED)
        if name == "page":
            cmd.add_argument("selector", nargs="?")
        if name in ("page", "show", "diagnostic"):
            cmd.add_argument("--budget", type=int, default=views.DEFAULT)
            cmd.add_argument("--cursor")
    args = parser.parse_args()
    for key in ("snapshot", "planSha256", "diagnosticSha256"):
        if hasattr(args, key):
            require(re.fullmatch("[0-9a-f]{64}", getattr(args, key)), "usage", "expected SHA-256 for " + key)
    if hasattr(args, "project"):
        args.project = args.project.resolve(strict=True)
    return args


def private_directory(project):
    folder = Path(os.environ.get("OCHANGE_DIR") or "~/.local/state/ochange").expanduser().resolve()
    require(project != folder and project not in folder.parents, "unsafe_store",
            "choose OCHANGE_DIR outside the project")
    if project is None:
        require(folder.is_dir(), "missing_report", "check OCHANGE_DIR")
    else:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = folder.stat()
    require(info.st_uid == os.getuid() and not info.st_mode & 0o077,
            "unsafe_store", "OCHANGE_DIR must be private to this user")
    return folder


def save(folder, obj):
    data = wire(obj)
    require(len(data) < migrate.LIMIT, "request_limit", "report exceeds 64 MiB")
    key = digest(data)
    # Readers see only complete objects, even for concurrent identical plans.
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as stream:
        path = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(path, folder / (key + ".json"))
        finally:
            path.unlink(missing_ok=True)
    return key, len(data)


def load(folder, key, schemas):
    path = folder / (key + ".json")
    require(path.exists(), "missing_report", "check the digest and OCHANGE_DIR")
    require(regular(path) & 0o077 == 0, "unsafe_store", "expected a private report")
    with path.open("rb") as stream:
        data = stream.read(migrate.LIMIT)
    require(len(data) < migrate.LIMIT and digest(data) == key, "report_changed", "report digest differs")
    obj = json.loads(data)
    require(isinstance(obj, dict) and obj.get("schema") in schemas and data == wire(obj),
            "invalid_report", "expected a canonical report of the requested kind")
    return obj


def checks(target, checked=False):
    compiler = TOOLS.parent / "seeds" / ("oil-" + target)
    return dict(target=target, compiler=compiler.name, compilerSha256=digest(compiler.read_bytes()),
                flags=["--checked"] if checked else migrate.FLAGS)


def replacement(ctx, spec):
    """Only exact, unambiguous function edits. Keep shared signatures and every test."""
    migrate.fields(spec, "schema reason changes effectChanges")
    require(spec["schema"] == REPLACE, "unsupported_version", "expected " + REPLACE)
    require(isinstance(spec["changes"], list) and 1 <= len(spec["changes"]) <= 16384,
            "invalid_request", "expected 1 to 16384 replacements")
    for change in spec["changes"]:
        migrate.fields(change, "file name old new")
        require(all(isinstance(s, str) and "\0" not in s for s in change.values()) and change["old"],
                "invalid_request", "expected nonempty original text and NUL-free strings")
    before = ctx.before
    edits = sorted(migrate.changes(spec, before, ctx.sources), key=lambda e: (e["file"], e["start"]))
    intent = dict(kind="replace", reason=spec["reason"], allowApiChange=False, effectChanges=spec["effectChanges"])
    return dict(schema="oil.transaction.request.v1", before=before, intent=intent, edits=edits)


def proposal(project, ctx, spec, work, checked):
    symbol = rename = None
    if spec["schema"] == refactor.SCHEMA:
        request, symbol = refactor.proposal(ctx, spec)
        if spec["operation"] == "renameSymbol":
            rename = (symbol, spec["new"])
    else:
        request = replacement(ctx, spec)
    tx = migrate.validate(project, request, checked=checked, rename=rename)
    original, candidate = migrate.replay(project, tx)
    migrate.write_tree(work / "before", original)
    migrate.write_tree(work / "after", candidate)
    if symbol is not None:
        refactor.audit(ctx, Context(work / "after", tx["after"]), symbol, spec)
    tool = TOOLS / "oinvalidate/oinvalidate"
    invalidation = json.loads(migrate.run(tool, "project", "before", "after", cwd=work))
    require(invalidation.get("ok") is True, "invalidation", "project comparison failed")
    evidence = dict(checks(tx["before"]["target"], checked), timeoutSeconds=5, suites=["before", "after"])
    plan = dict(schema=PLAN, ok=True, policy=spec, transaction=tx, checks=evidence,
                diff=migrate.diff(original, candidate), invalidation=invalidation)
    if symbol is not None:
        plan["symbol"] = symbol
    return plan, original, candidate


def execute(command, project, plan, work, checked):
    """Validate again before either publication. Reverse through a private restored tree."""
    tx = plan["transaction"]
    reverse = command == "rollback"
    source = project
    if reverse:
        rename = None
        if plan["policy"].get("operation") == "renameSymbol":
            symbol = plan["symbol"]
            rename = (symbol, tx["before"]["declarations"][symbol]["name"])
        undo = migrate.validate(project, tx["inverse"], checked=checked, rename=rename)
        current, restored = migrate.replay(project, undo)
        source = work / "restored"
        migrate.write_tree(source, restored)
    ctx = Context(source, tx["before"])
    verified, original, candidate = proposal(source, ctx, plan["policy"], work, checked)
    require(wire(verified) == wire(plan), "plan_changed", "review a fresh plan")
    if reverse:
        require(current == candidate and restored == original and undo["after"] == tx["before"]
                and undo["images"] == dict(before=tx["images"]["after"], after=tx["images"]["before"]),
                "inverse", "inverse did not reproduce the original")
        tx, original, candidate = undo, current, restored
    if command != "validate":
        publish(project, original, candidate)
    return dict(before=tx["before"]["snapshot"], after=tx["after"]["snapshot"],
                target=tx["after"]["target"], images=tx["images"], tests=tx["after"]["tests"],
                changed=[p for p in original if original[p] != candidate[p]])


def run(args, folder, work):
    command = args.command
    reply = dict(schema=SCHEMA, command=command, ok=True)
    if command == "diagnostic":
        report = load(folder, args.diagnosticSha256, ("oil.change.diagnostic.v1",))
        return views.page(args, dict(diagnosticSha256=args.diagnosticSha256), views.diagnostic(report))
    if hasattr(args, "planSha256"):
        plan = load(folder, args.planSha256, (migrate.PLAN, PLAN))
        if command == "show":
            return views.page(args, dict(planSha256=args.planSha256), views.saved(plan, args.view))
        side = "after" if command == "rollback" else "before"
        require(args.snapshot == plan["transaction"][side]["snapshot"], "stale_snapshot",
                "confirm the plan's " + side + " snapshot")
        require(plan["checks"]["flags"] in (migrate.FLAGS, migrate.CHECKED), "invalid_report",
                "unknown compiler checks")
        checked = plan["checks"]["flags"] == migrate.CHECKED
        require(not args.checked or checked, "flags", "replan with --checked")
        args.checked = checked
        replay = migrate.execute if plan["schema"] == migrate.PLAN else execute
        report = replay(command, args.project, plan, work, checked=checked)
        if checked:
            reply["checked"] = True
        return dict(reply, planSha256=args.planSha256, target=report["target"],
                    before=report["before"], after=report["after"], images=report["images"],
                    changed=len(report["changed"]), tests=len(report["tests"]))

    try:
        ctx = Context(args.project)
    except ContextError as exc:
        if exc.code in ("check", "lock"):
            # Context gives only a code. Ask the locked transaction reader
            # for the actual compiler location or lock mismatch, without tests.
            migrate.run(TOOLS / "otransaction/otransaction", "describe", args.project)
        raise
    state = ctx.before
    if command == "inspect":
        return dict(reply, snapshot=state["snapshot"], target=state["target"],
                    sourceBytes=sum(map(len, ctx.sources)), files=len(state["files"]),
                    packages=len({f["package"] for f in state["files"]}),
                    declarations=len(state["declarations"]), tests=len(state["tests"]))
    require(args.snapshot == state["snapshot"], "stale_snapshot", "inspect the current project")
    if command == "page":
        return views.page(args, dict(snapshot=args.snapshot), views.live(ctx, args.view, args.selector))

    spec = args.policy
    require(isinstance(spec, dict), "invalid_request", "expected a policy object")
    if spec.get("schema") in (REPLACE, refactor.SCHEMA):
        plan = proposal(args.project, ctx, spec, work, args.checked)[0]
    else:
        plan = migrate.plan(args.project, spec, work, state, checked=args.checked)[0]
    key, size = save(folder, plan)
    tx = plan["transaction"]
    if spec["schema"] == refactor.SCHEMA:
        reply.update(operation=spec["operation"], affected=len(views.saved(plan, "affected")))
    if args.checked:
        reply["checked"] = True
    return dict(reply, planSha256=key, planBytes=size, before=args.snapshot, after=tx["after"]["snapshot"],
                target=state["target"], edits=len(tx["edits"]), tests=len(state["tests"]),
                effectChanges=len(tx["intent"]["effectChanges"]), changed=len(views.changed_files(tx)))


def failure(args, folder, exc):
    code = getattr(exc, "code", "driver")
    message = str(exc).encode(errors="replace").decode()
    detail = dict(code=code, message=message)
    error = dict(code=code)
    policy = getattr(args, "policy", None)
    if isinstance(policy, dict) and policy.get("schema") == refactor.SCHEMA:
        repair = refactor.repair(policy, code)
        if repair:
            detail["repair"] = error["repair"] = repair
    if folder and args.command not in ("show", "diagnostic"):
        binding = {k: getattr(args, k) for k in ("snapshot", "planSha256") if hasattr(args, k)}
        report = dict(schema="oil.change.diagnostic.v1", command=args.command, error=detail, **binding)
        target = HOSTS.get((platform.system(), platform.machine()))
        try:
            if hasattr(args, "policy"):
                report["policySha256"] = digest(wire(args.policy))
            if target:
                report["checks"] = dict(checks(target, getattr(args, "checked", False)),
                                        projectCheck=["check", "--json"])
            error["diagnosticSha256"] = save(folder, report)[0]
        except (OSError, Refusal):
            pass
    reply = dict(schema=SCHEMA, ok=False, error=error)
    if message != code and len(wire(dict(reply, error=dict(error, message=message)))) < 256:
        error["message"] = message
    return reply


def main():
    os.umask(0o077)
    folder = args = None
    try:
        args = arguments()
        project = getattr(args, "project", None)
        folder = private_directory(project)
        if project is None:
            return run(args, folder, None)
        if args.command == "plan":
            args.policy = migrate.read_input()
        mode = args.command if args.command in ("apply", "rollback") else "plan"
        with locked(project, mode), tempfile.TemporaryDirectory(dir=folder) as tmp:
            os.environ["TMPDIR"] = tempfile.tempdir = tmp
            return run(args, folder, Path(tmp))
    except (KeyError, IndexError, TypeError, AttributeError):
        if not (hasattr(args, "planSha256") or hasattr(args, "diagnosticSha256")):
            raise
        return failure(args, folder, Refusal("invalid_report", "malformed saved report"))
    except (Refusal, ContextError, OSError, ValueError, RecursionError) as exc:
        return failure(args, folder, exc)


if __name__ == "__main__":
    result = main()
    sys.stdout.buffer.write(wire(result) + b"\n")
    sys.exit(0 if result["ok"] else 2)
