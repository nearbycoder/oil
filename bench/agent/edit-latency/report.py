"""Generate the per-edit tables from a verified pair of recordings."""

import argparse
from pathlib import Path

from . import builds, editor, run


def ms(ns):
    return f"{ns / 1e6:.2f}"


def gap(pair):
    lo, hi = pair["interval95Ns"]
    return f"{ms(pair['medianNs'])} [{ms(lo)}, {ms(hi)}]"


def build_row(label, result, reused="–"):
    pair = result["firstVsClean"]
    times = " | ".join(ms(result["medianNs"][p]) for p in builds.PHASES)
    return (f"| {label} | {times} | {reused} | {gap(pair)} | {pair['speedup']:.3f}× | "
            f"{pair['wins']}/{pair['pairs']} | {gap(result['firstVsCold'])} |")


def markdown(build_data, editor_data):
    b = run.summarize_builds(build_data["samplesNs"])
    e = editor.summarize(editor_data["samplesNs"])
    toolchain = build_data["toolchain"]
    pin = toolchain["revision"]
    server = editor_data["toolchain"]["editor"]["revision"]
    lines = [
        "# BUILD-4 measurements by edit", "",
        f"Native Linux x64, CPU 20, compiler and obuild at `{pin}`,",
        f"oprojls at `{server}`. Both use",
        "`--must-use --strict-borrows`. Builds include `--map`.",
        "See [method and limitations](README.md) and the raw [build](builds.json)",
        "and [editor](editor.json) recordings.", "",
        "## Build requests", "",
        "Times are medians in milliseconds. Each difference is the median of",
        "paired differences with its 95% sign interval. Positive values mean",
        "the first request took longer. Speedup is the median of each pair's",
        "clean time divided by first time. Wins count faster first requests against clean.",
        "Reuse counts bodies on the first request. A dash denotes a pooled group",
        "or a rejection with no cache report. Groups overlap.", "",
    ]
    for name in builds.fixtures.PROJECTS:
        lines.extend([
            f"### {name.title()} graph", "",
            "| Class | Clean | Cold | First | Repeat | Reused | First − clean | Speedup | Wins | First − cold |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ])
        for label, result in b[name]["groups"].items():
            lines.append(build_row(f"**{label}**", result))
        for edit, result in b[name]["edits"].items():
            reuse = build_data["audit"][name][edit]["reuse"]["first"]
            lines.append(build_row(f"`{edit}`", result, reuse["reused"] if reuse else "–"))
        lines.append("")
    lines.extend([
        "## Editor requests", "",
        "Milliseconds per full-document change, including intermediate states.",
        "A multi-file edit contributes one response per changed file.",
        "The main group includes the frozen rollback. The last row adds all other resets.", "",
        "| Edit | Requests per graph | Small median | Small P95 | Small max | Large median | Large P95 | Large max |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ])
    for edit in [*editor.EDITS, "rollback", "changes", "singleDocument", "includingResets"]:
        rows = [data[edit] if edit in data else data["edits"][edit] for data in e.values()]
        values = " | ".join(ms(row[k]) for row in rows for k in ("medianNs", "p95Ns", "maxNs"))
        label = {"changes": "**All changes**", "singleDocument": "**Single file**",
                 "includingResets": "**With resets**"}.get(edit, f"`{edit}`")
        lines.append(f"| {label} | {rows[0]['requests']} | {values} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("directory", type=Path, nargs="?", default=run.HERE)
    directory = cli.parse_args().directory
    print(markdown(run.read(directory / "builds.json"), run.read(directory / "editor.json")), end="")
