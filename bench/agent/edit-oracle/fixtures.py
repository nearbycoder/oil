"""Materialize a frozen Oil project in a new directory, without a compiler."""

import argparse
import hashlib
import json
from pathlib import Path


# (zones, rides per zone). Each zone has its own binary reduction tree.
PROJECTS = {"small": (2, 2), "large": (16, 128)}
EDITS = (
    "base", "body", "signature", "constant", "effect", "dependency", "rename",
    "delete", "layout", "location", "test-rename", "test-move",
    "failed", "bad-effect", "bad-layout", "bad-test", "rollback",
)


def predecessor(edit):
    if edit == "base":
        return None
    return "failed" if edit == "rollback" else "base"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def zone_source(zone, rides, edit):
    # Changing this file's helper must leave the other private names alone.
    expr = "wrap_add(fare(id), 1)" if zone == 0 and edit == "body" else "fare(id)"
    lines = [f"private fn charge(id: u64) -> u64 {{ {expr} }}",
             "private fn test_hidden() -> bool { false }"]
    prefix = f"zone{zone}_"
    for i in range(2 * rides - 1, 0, -1):
        if i >= rides:
            value = f"charge({zone * rides + i - rides})"
        else:
            value = f"wrap_add({prefix}{2*i}(), {prefix}{2*i+1}())"
        lines.append(f"fn {prefix}{i}() -> u64 {{ {value} }}")
    return "\n".join(lines) + "\n"


def project(name, edit):
    """Return exact project bytes and the expected opack graph in build order."""
    zones, rides = PROJECTS[name]
    if edit not in EDITS:
        raise ValueError(edit)
    sources, packages, modules = {}, [], []

    def package(key, deps, code):
        prefix = "".join(f"use {dep};\n" for dep in deps)
        data = (prefix + code).encode()
        path = f"{key}.oil"
        sources[path] = data
        packages.append(dict(name=key, dependencies=deps))
        modules.append(dict(package=key, path=path, sha256=sha(data),
                            imports=[f"{dep}.oil" for dep in deps]))

    package("rates", [], f"const FARE: u64 = {4 if edit == 'constant' else 3};\n")
    issue = "sell" if edit == "rename" else "issue"
    signature = edit in ("signature", "failed")
    param = ", extra: u64" if signature else ""
    amount = "wrap_add(FARE, extra)" if signature else "FARE"
    field = "zone: u64, " if edit in ("layout", "bad-layout") else ""
    init = "zone: 1, " if edit == "layout" else ""
    package("tickets", ["rates"], (
        f"record Ticket(id: u64, {field}cost: u64);\n"
        f"fn {issue}(id: u64{param}) -> Ticket {{\n"
        f"    Ticket(id: id, {init}cost: wrap_add(id, {amount}))\n"
        "}\n"
    ))
    arg = ", 2" if edit == "signature" else ""
    comparison = "!=" if edit == "bad-test" else "=="
    package("prices", ["tickets"], (
        "export fn fare(id: u64) -> u64 {\n"
        f"    let ticket = {issue}(id{arg});\n"
        "    ticket.cost\n"
        "}\n"
        f"fn test_fare() -> bool {{ fare(7) {comparison} wrap_add(fare(0), 7) }}\n"
    ))

    branches = [f"zone{i}" for i in range(zones)]
    total = "fn network() -> u64 {\n    let n0 = 0;\n"
    for i, key in enumerate(branches):
        package(key, ["prices"], zone_source(i, rides, edit))
        total += f"    let n{i+1} = wrap_add(n{i}, {key}_1());\n"
    total += f"    n{zones}\n}}\n"
    test = "test_total" if edit == "test-rename" else "test_network"
    row = f"fn {test}() -> bool {{ network() >= wrap_mul(fare(0), {zones * rides}) }}\n"
    if edit == "location":
        total += "// Station Å\n"
    package("network", branches, total + ("" if edit == "test-move" else row))

    # A separate branch with a real observable effect and no fare references.
    effect = " needs { stdout }" if edit in ("effect", "bad-effect") else ""
    deps, value = [], "0"
    if edit != "delete":
        body = "print(8); 9" if effect else "9"
        package("clock", [], f"fn hour() -> u64{effect} {{ {body} }}\n")
        deps, value = ["clock"], "hour()"
    if edit == "dependency":
        package("holiday", [], "fn delay() -> u64 { 2 }\n")
        deps.append("holiday")
        value = "wrap_add(hour(), delay())"
    package("schedule", deps, f"fn departure() -> u64{effect} {{ {value} }}\n")
    caller = "" if edit == "bad-effect" else effect
    package("app", ["network", "schedule"], (
        f"fn display() -> u64{caller} {{ wrap_add(network(), departure()) }}\n"
        "fn main() -> unit needs { stdout } { print(display()) }\n"
    ) + (row if edit == "test-move" else ""))

    manifest = "root app\n"
    for pkg in reversed(packages):
        manifest += f"package {pkg['name']}\n"
        manifest += "".join(f"  dep {dep}\n" for dep in pkg["dependencies"])
        manifest += f"  source {pkg['name']}.oil\n"
    files = {"Oil.pack": manifest.encode(), **sources}
    files["Oil.lock"] = "".join(f"{sha(data)}  {path}\n" for path, data in files.items()).encode()
    graph = dict(schema="oil.pack.graph.v1", root="app", manifestSha256=sha(files["Oil.pack"]),
                 packages=packages, modules=modules)
    return files, graph


def materialize(name, edit, directory):
    """Write a fresh locked project. Return ordered project-relative paths."""
    files, graph = project(name, edit)
    directory.mkdir(parents=True)
    for path, data in files.items():
        (directory / path).write_bytes(data)
    return [module["path"] for module in graph["modules"]]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", choices=PROJECTS)
    parser.add_argument("edit", choices=EDITS)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    print(json.dumps(materialize(args.project, args.edit, args.directory)))
