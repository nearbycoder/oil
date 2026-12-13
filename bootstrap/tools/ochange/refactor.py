"""Turn a bounded refactoring policy into declaration-local transaction edits."""

from bisect import bisect_right
import json
from pathlib import Path
import re
import subprocess
import tempfile

from journal import Refusal, require, wire


TOOLS = Path(__file__).resolve().parent.parent
SCHEMA = "oil.change.refactor.v1"
BASE = {"schema", "operation", "target", "allowApiChange", "reason"}
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,254}")


def identifier(name):
    require(isinstance(name, str) and IDENTIFIER.fullmatch(name),
            "invalid_name", "expected an ASCII identifier of 1 to 255 bytes")


def index(*args, cwd=None):
    result = subprocess.run(args, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True)
    if result.returncode:
        detail = (result.stdout or result.stderr).decode(errors="replace")[:1024].strip()
        code = json.loads(result.stdout).get("error", {}).get("code") if result.stdout else None
        raise Refusal(code or "index", detail or "the Oil index could not inspect this declaration")
    return result.stdout


def scan(ctx, extra, *args):
    """Run an Oil index query on the captured bytes, never live paths."""
    state = ctx.before
    seed = TOOLS.parent / "seeds" / ("oil-" + state["target"])
    files = [TOOLS / "oindex" / (name + ".oil")
             for name in ("scan", "declarations", "links", "query", "buffer", "json")]
    files.extend(TOOLS / source for source in extra)
    flags = ("--must-use", "--strict-borrows")
    with tempfile.TemporaryDirectory() as tmp:
        binary = Path(tmp) / "oindex"
        index(seed, "check", "--json", "--all", *flags, *files)
        index(seed, "build", *flags, *files, "-o", binary)
        source = Path(tmp) / "source"
        paths = [f["path"] for f in state["files"]]
        for relative, data in zip(paths, ctx.sources):
            path = source / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return json.loads(index(binary, *args, *paths, cwd=source))


def rename(ctx, location, kind, old, new):
    """Use oindex's conflict and scope checks for both declarations and members."""
    identifier(new)
    require(old != new, "empty_edit", "choose a different name")
    pos = [str(location[key]) for key in ("file", "line", "column")]
    report = scan(ctx, ("olint/builtins.oil", "oindex/rename.oil", "oindex/main.oil"),
                  "--rename-position", *pos, new, "--")
    plan = report["rename"]
    require(report["matched"] == 1 and plan["kind"] == kind and plan["name"] == old
            and plan["newName"] == new and all(plan["location"][k] == v for k, v in location.items()),
            "ambiguous_name", "index disagrees with the selected definition")
    rows = ctx.before["declarations"]
    starts = [(d["file"], d["start"]) for d in rows]
    edits = []
    for edit in plan["edits"]:
        site = edit["location"]
        f, start, end = (site[k] for k in ("file", "byte", "endByte"))
        owner = bisect_right(starts, (f, start)) - 1
        require(owner >= 0 and rows[owner]["file"] == f and end <= rows[owner]["end"]
                and ctx.sources[f][start:end] == old.encode() and edit["newText"] == new,
                "span", "rename site disagrees with the selected snapshot")
        edits.append(dict(id=owner, file=f, start=start, end=end, old=old, new=new))
    return sorted(edits, key=lambda e: (e["file"], e["start"]))


def reorder(ctx, spec, row, refs):
    """Keep each named parameter paired with its original scalar argument."""
    require(set(spec) == BASE | {"order", "remove"}
            and all(isinstance(spec[k], list) and all(isinstance(n, str) for n in spec[k])
                    for k in ("order", "remove")), "invalid_request",
            "expected order and remove arrays of parameter names")
    params = row["parameters"]
    names = [p["name"] for p in params]
    order, remove = spec["order"], spec["remove"]
    require(sorted(order + remove) == sorted(names), "parameter_order",
            "list each current parameter exactly once across order and remove")
    require(order != names, "empty_edit", "parameter order unchanged")
    require(all(p["type"] in ("u64", "bool", "bytes") for p in params),
            "signature", "only u64, bool and bytes parameters can move or be removed")
    facts = scan(ctx, ("ochange/signature.oil",), str(row["id"]), "", "")
    spans = facts["parameters"]
    require([s[0] for s in spans] == [p["location"]["byte"] for p in params]
            and facts["calls"] == [[r["file"], r["start"]] for r in refs],
            "ambiguous_caller", "parameter scan and context references disagree")
    for name in remove:
        require(not spans[names.index(name)][2], "used_parameter",
                "the body contains a reference or same-spelled token for " + name)
    keep = [names.index(name) for name in order]
    edits = []

    def rewrite(owner, file, pieces, declaration=False):
        source = ctx.sources[file]
        start, end = pieces[0][0], pieces[-1][1]
        items = [source[a:b] for a, b in pieces]
        gaps = [source[a[1]:b[0]] for a, b in zip(pieces, pieces[1:])]
        require(all(gap.strip() == b"," for gap in gaps)
                and (not declaration or b"//" not in source[start:end]),
                "list_comment", "move comments outside the list before reordering")
        if not keep:
            # Removing the final item also removes its optional trailing comma.
            tail = re.compile(rb"\s*(,?)\s*\)").match(source, end)
            require(tail, "list_comment", "move trailing comments outside the list")
            if tail[1]:
                end = tail.end(1)
        new = b"".join((gaps[i-1] if i else b"") + items[p] for i, p in enumerate(keep))
        old = source[start:end]
        if old != new:
            edits.append(dict(id=owner, file=file, start=start, end=end, old=old.decode(), new=new.decode()))

    rewrite(row["id"], row["file"], [s[:2] for s in spans], declaration=True)
    for ref in refs:
        rewrite(ref["owner"], ref["file"], ref["arguments"])
    return sorted(edits, key=lambda e: (e["file"], e["start"]))


def signature(ctx, spec, row, refs):
    """Require full, direct caller coverage before either signature operation."""
    require(row["kind"] == "function", "signature", "select a function")
    params = row["parameters"]
    for ref in refs:
        require(ref["kind"] == "call" and "arguments" in ref and all(ref["arguments"])
                and len(ref["arguments"]) == len(params), "ambiguous_caller",
                f"expected a direct call at file {ref['file']} byte {ref['start']} ({ref['kind']})")
    if "order" in spec or "remove" in spec:
        return reorder(ctx, spec, row, refs)
    parameter = spec.get("parameter")
    require(set(spec) == BASE | {"parameter", "replaceLiteral"}
            and isinstance(parameter, dict) and set(parameter) == {"name", "type", "default"}
            and type(spec["replaceLiteral"]) is bool, "invalid_request",
            "expected parameter {name,type,default} and replaceLiteral boolean")
    name, kind, value = (parameter[k] for k in ("name", "type", "default"))
    identifier(name)
    require(name not in ("none", "some", "true", "false", "ok", "err"), "reserved_name",
            "choose a parameter name distinct from a literal or constructor")
    require((kind == "u64" and type(value) is int and 0 <= value < 2**64)
            or (kind == "bool" and type(value) is bool)
            or (kind == "bytes" and isinstance(value, str)
                and all(ord(c) >= 32 or c in "\t\r\n" for c in value)),
            "argument_type", "provide a u64, bool or bytes JSON literal matching the parameter type")
    literal = wire(value).decode()
    require(len(literal.encode()) <= 256, "request_limit", "encoded default exceeds 256 bytes")
    require(len(params) < 16, "parameter_limit", "cannot add a seventeenth parameter")

    site = scan(ctx, ("ochange/signature.oil",), str(row["id"]), name,
                literal if spec["replaceLiteral"] else "")
    require(site["nameByte"] == row["location"]["byte"]
            and row["location"]["endByte"] < site["insert"] < row["bodyStart"],
            "span", "signature site disagrees with the selected snapshot")
    sep = ", " if params else ""
    at = site["insert"]
    edits = [dict(id=row["id"], file=row["file"], start=at, end=at, old="",
                  new=sep + name + ": " + kind)]
    if spec["replaceLiteral"]:
        start = site["literal"]
        edits.append(dict(id=row["id"], file=row["file"], start=start,
                          end=start + len(literal.encode()), old=literal, new=name))
    for ref in refs:
        at = ref["arguments"][-1][1] if params else ref["callEnd"] - 1
        edits.append(dict(id=ref["owner"], file=ref["file"], start=at, end=at,
                          old="", new=sep + literal))
    return sorted(edits, key=lambda e: (e["file"], e["start"]))


def proposal(ctx, spec):
    require(BASE <= spec.keys() and isinstance(spec["operation"], str)
            and isinstance(spec["reason"], str) and spec["reason"].strip()
            and isinstance(spec["target"], str) and spec["target"]
            and type(spec["allowApiChange"]) is bool, "invalid_request",
            "expected operation, target, reason and allowApiChange")
    require(len(wire(spec)) <= 16384, "request_limit", "refactoring policy exceeds 16 KiB")
    query = ctx.query(dict(mode="refs", name=spec["target"], sampleBytes=0))
    row, = query["declarations"]
    refs, op = query["references"], spec["operation"]
    require(row.get("private") or spec["allowApiChange"], "api", "authorize the shared API change")
    require(row["kind"] != "model", "model_identity", "keep replay model names and revisions stable")
    require(row["name"] != "main", "entry_point", "keep the application entry point stable")
    before = ctx.before
    test = dict(file=before["files"][row["file"]]["path"], name=row["name"])
    require(test not in before["tests"], "test_edit", "keep runnable test identities stable")
    effects = []
    if op == "renameSymbol":
        require(set(spec) == BASE | {"new"}, "invalid_request", "expected a new declaration name")
        name, new = row["name"], spec["new"]
        edits = rename(ctx, row["location"], row["kind"], name, new)
        # The context also returns fields and patterns owned by a type.
        # Their token text stays intact, even if identical to the type's.
        expected = [(row["id"], row["location"]["byte"])]
        expected.extend((r["owner"], r["start"]) for r in refs
                        if r["kind"] not in ("field", "variant", "pattern"))
        require([(e["id"], e["start"]) for e in edits] == sorted(expected),
                "ambiguous_caller", "rename plan and context references disagree")
        if row["effects"]:
            effects = sorted([
                dict(file=row["file"], name=name, before=row["effects"], after=[]),
                dict(file=row["file"], name=new, before=[], after=row["effects"]),
            ], key=lambda change: change["name"])
    elif op == "changeSignature":
        edits = signature(ctx, spec, row, refs)
    else:
        import variants
        require(op in variants.OPERATIONS, "unsupported_operation", "unknown refactoring operation")
        edits = variants.edits(ctx, spec, row, refs)
    require(1 <= len(edits) <= 16384, "request_limit", "expected 1 to 16384 transaction edits")
    intent = dict(kind="migration", reason=spec["reason"], allowApiChange=spec["allowApiChange"],
                  effectChanges=effects)
    request = dict(schema="oil.transaction.request.v1", before=before, intent=intent, edits=edits)
    return request, row["id"]


def audit(before, after, symbol, spec):
    """Re-resolve the candidate. The same callers must reach the same declaration."""
    prior, updated = (ctx.query(dict(mode="refs", id=symbol, sampleBytes=0)) for ctx in (before, after))
    if spec["operation"] not in ("renameSymbol", "changeSignature"):
        import variants
        return variants.audit(prior, updated, spec)
    left, right = prior["references"], updated["references"]
    require([(r["owner"], r["kind"]) for r in left] == [(r["owner"], r["kind"]) for r in right],
            "ambiguous_caller", "the candidate changed the selected declaration's incoming references")
    old, new = prior["declarations"][0], updated["declarations"][0]
    if spec["operation"] == "changeSignature":
        names = [p["name"] for p in old["parameters"]]
        keep = [names.index(n) for n in spec.get("order", names)]
        expected = [(names[i], old["parameters"][i]["type"]) for i in keep]
        if "parameter" in spec:
            expected.append((spec["parameter"]["name"], spec["parameter"]["type"]))
        require([(p["name"], p["type"]) for p in new["parameters"]] == expected,
                "signature", "candidate parameter list differs from the request")
        for original, site in zip(left, right):
            args = site["arguments"]
            require(len(args) == len(expected) and all(args), "ambiguous_caller",
                    "candidate arity differs from the request")
            actual = [after.sources[site["file"]][a:b] for a, b in args]
            if "order" in spec:
                previous = [before.sources[original["file"]][a:b] for a, b in original["arguments"]]
                matches = actual == [previous[i] for i in keep]
            else:
                matches = actual[-1] == wire(spec["parameter"]["default"])
            require(matches, "ambiguous_caller", "candidate arguments differ from the request")


def repair(spec, code):
    """Point a refused request at the policy field and live view needed to correct it."""
    if code in ("ambiguous_name", "missing_root", "wrong_kind", "entry_point", "test_edit"):
        return dict(field="target", view="symbols")
    if code in ("rename_conflict", "invalid_name", "reserved_name", "invalid_variant_name",
                "invalid_enum_name", "invalid_record_name"):
        field = "parameter.name" if spec.get("operation") == "changeSignature" else "new"
        return dict(field=field, view="source")
    if code in ("missing_literal", "ambiguous_literal", "argument_type"):
        return dict(field="parameter.default", view="source")
    if code == "ambiguous_caller":
        return dict(field="target", view="refs")
    if code in ("argument_order", "list_comment"):
        return dict(field="order", view="refs")
    if code in ("parameter_order", "used_parameter"):
        return dict(field="remove" if code == "used_parameter" else "order", view="source")
    if code == "missing_member":
        return dict(field="like" if spec.get("operation") == "addVariant" else "old", view="source")
