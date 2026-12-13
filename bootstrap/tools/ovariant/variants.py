"""Resolve guarded member edits for ochange against one locked project."""

from collections import Counter

from journal import require


OPERATIONS = ("renameField", "renameVariant", "addVariant")


def edits(ctx, spec, row, refs):
    from refactor import BASE, identifier, rename

    adding = spec["operation"] == "addVariant"
    field = spec["operation"] == "renameField"
    keys = {"like", "new", "wildcards"} if adding else {"old", "new"}
    require(spec.keys() == BASE | keys, "invalid_request", "expected " + ", ".join(sorted(BASE | keys)))
    old, new = spec["like" if adding else "old"], spec["new"]
    identifier(old)
    identifier(new)
    if not field:
        require("A" <= new[0] <= "Z", "invalid_variant_name", "variant names begin with A to Z")

    kind, owner = ("field", "record") if field else ("variant", "enum")
    require(row["kind"] == owner, "wrong_kind", "expected target kind " + owner)
    members = {m["name"]: m for m in row[kind + "s"]}
    require(old in members, "missing_member", "no such " + kind + " in " + row["qualified"])
    require(new not in members, "rename_conflict", "choose a fresh " + kind + " in " + row["qualified"])
    references = [ref for ref in refs if ref["name"] == old]
    if adding:
        require(spec["wildcards"] == "preserve", "policy", "explicitly preserve existing wildcards")
        require(len(members) < 8, "variant_limit", "an enum supports at most eight variants")
        patterns = [ref for ref in references if ref["kind"] == "pattern"]
        return add_variant(ctx, row, patterns, members[old], new)

    # Require agreement on the exact definition and every caller, including
    # tests. Type references may share the spelling but have a different role.
    location = members[old]["location"]
    sites = [(row["file"], location["byte"], location["endByte"], row["id"])]
    roles = ("field",) if field else ("variant", "pattern")
    sites.extend((ref["file"], ref["start"], ref["end"], ref["owner"])
                 for ref in references if ref["kind"] in roles)
    result = rename(ctx, location, kind, old, new)
    require([(e["file"], e["start"], e["end"], e["id"]) for e in result] == sorted(sites),
            "ambiguous_caller", "member rename differs from the resolved references")
    return result


def audit(prior, updated, spec):
    """Check the re-indexed candidate's member layout and resolved callers."""
    adding = spec["operation"] == "addVariant"
    fields = spec["operation"] == "renameField"
    key = "fields" if fields else "variants"
    old, new = spec["like" if adding else "old"], spec["new"]

    def layout(query):
        return [(m["name"], m["type"]) for m in query["declarations"][0][key]]

    def parameters(query):
        return [p["name"] for p in query["declarations"][0].get("typeParameters", ())]

    require(parameters(prior) == parameters(updated), "signature", "type parameter list changed")
    expected = layout(prior)
    if adding:
        expected.append((new, dict(expected)[old]))
    else:
        expected = [(new if name == old else name, ty) for name, ty in expected]
    require(layout(updated) == expected, "signature", "unexpected change in member order, names or types")

    roles = ("field",) if fields else ("variant", "pattern")

    def sites(query):
        return [(r["owner"], r["kind"], r["name"]) for r in query["references"]]

    before, after = sites(prior), sites(updated)
    if adding:
        # A copy may itself contain constructors and nested matches. Every
        # original use must survive in order. No caller should construct the
        # new tag, and every template pattern must have a new counterpart.
        remaining = iter(after)
        templates = Counter(owner for owner, role, name in after if role == "pattern" and name == old)
        copies = Counter(owner for owner, role, name in after if role == "pattern" and name == new)
        require(all(site in remaining for site in before) and templates == copies
                and not any(role == "variant" and name == new for _, role, name in after),
                "ambiguous_caller", "candidate patterns differ from the selected variant's coverage")
    else:
        renamed = [(owner, role, new if role in roles and name == old else name) for owner, role, name in before]
        require(after == renamed, "ambiguous_caller", "candidate member references differ from the plan")


def collect(ctx, row, like):
    """Get arm extents from Oil's token and delimiter links, on captured bytes."""
    from refactor import scan

    extra = ("../lib/utf8/codec.oil", "../lib/utf8/packed.oil", "../targets/macos/sha256.oil",
             "osession/snapshot.oil", "ovariant/arms.oil")
    report = scan(ctx, extra, row["name"], like)
    require(report["sessionSnapshot"] == ctx.before["sessionSnapshot"] and report["enum"] == row["id"],
            "stale_snapshot", "arm scan differs from the locked project")
    return report


def spacing(source, at):
    """Preserve the arm's indentation and LF or CRLF, including inline arms."""
    lf = source.rfind(b"\n", 0, at)
    indent = source[lf + 1:at]
    if lf < 0 or indent.strip(b" \t"):
        return b" "
    return (b"\r\n" if source[lf-1:lf] == b"\r" else b"\n") + indent


def add_variant(ctx, row, patterns, like, new):
    report = collect(ctx, row, like["name"])
    arms = report["arms"]
    require([(owner, member) for owner, _, member, _ in arms] ==
            [(r["owner"], r["start"]) for r in patterns],
            "ambiguous_caller", "pattern scan differs from the resolved references")
    require(len(arms) < 16384, "request_limit", "too many arms for one transaction")
    remaining = 2097152 - sum(map(len, ctx.sources)) - len(ctx.sources) + 1
    result = []

    def insert(owner, file, pos, text):
        nonlocal remaining
        remaining -= len(text)
        require(remaining >= 0, "source_limit", "expanded project exceeds 2 MiB")
        result.append(dict(id=owner, file=file, start=pos, end=pos, old="", new=text.decode()))

    # Append after the last complete variant, before a possible trailing comma.
    # Existing variant ordinals, constructors and pattern order stay fixed.
    tail = row["variants"][-1]
    last = tail["location"]["byte"]
    source = ctx.sources[row["file"]]
    pos = report["insert"]
    end = tail["location"]["endByte"]
    require(last < end <= pos < row["end"] and source[last:end] == tail["name"].encode()
            and (pos == end if tail["type"] is None else source[pos-1:pos] == b")"),
            "span", "invalid enum tail")
    payload = "" if like["type"] is None else "(" + like["type"] + ")"
    insert(row["id"], row["file"], pos, b"," + spacing(source, last) + (new + payload).encode())

    # Copy each explicit arm immediately before its template, changing only
    # the pattern tag. A nested match needs the new arms in both copies.
    # Splice every descendant's insertion at its original position. The
    # copy of a child arm contains its own edits, but its original also
    # needs the deeper insertions when embedded in the new parent.
    pending = []
    for ref, (owner, begin, member, end) in reversed(list(zip(patterns, arms))):
        file = ref["file"]
        source = ctx.sources[file]
        cursor = ref["end"]
        require(begin < member < cursor < end <= len(source) and source[end-1:end] == b"}"
                and source[member:cursor] == like["name"].encode(),
                "ambiguous_caller", "could not isolate a complete match arm")
        chunks = [source[begin:member], new.encode()]
        for child_file, start, stop, addition in reversed(pending):
            if child_file != file or start >= end:
                break
            require(cursor <= start < stop < end, "span", "match arms overlap")
            chunks.extend([source[cursor:start], addition])
            cursor = start
        chunks.extend([source[cursor:end], spacing(source, begin)])
        copied = b"".join(chunks)
        insert(owner, file, begin, copied)
        pending.append((file, begin, end, copied))
    return sorted(result, key=lambda e: (e["file"], e["start"]))
