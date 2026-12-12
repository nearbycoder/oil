"""Compare raw JSON from oindex --calls --impact and the oagent context helper.

Run from the repository root with
uv run --no-project --with tiktoken==0.14.0 python bench/agent/context_cost.py
"""
from hashlib import sha256
import json
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile

import tiktoken

BOOTSTRAP = Path(__file__).resolve().parents[2] / "bootstrap"
SHARED = [
    "tools/oindex/scan.oil", "tools/oindex/declarations.oil", "tools/oindex/links.oil",
    "tools/oindex/query.oil", "tools/oindex/buffer.oil", "tools/oindex/json.oil",
    "tools/olint/builtins.oil", "tools/oindex/rename.oil",
]
TOOLS = {"oindex": "tools/oindex/main.oil", "context": "tools/oagent/context.oil"}
# Use project-relative paths in lockfile order. The compiler is a single source.
CASES = {
    "stock": ("examples/project", ["vendor/stock/order.oil", "src/receipt.oil", "src/main.oil"],
              ["receipt", "order"]),
    "frames": ("examples/frames", ["src/protocol.oil", "src/main.oil"], ["decode", "validate"]),
    "compiler": (".", ["oil.oil"], ["lex", "field_index", "emit"]),
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def cost(raw, encodings):
    # Include the trailing newline and JSON escapes, exactly as received.
    text = raw.decode()
    return {"bytes": len(raw), "tokens": {e.name: len(e.encode_ordinary(text)) for e in encodings}}


def compare(work, directory, files, name, encodings):
    query = ["--impact", name, *files]
    full = subprocess.check_output([work / "oindex", "--calls", *query], cwd=directory)
    compact = subprocess.check_output([work / "context", *query], cwd=directory)
    index, context = json.loads(full), json.loads(compact)
    rows = context["declarations"]
    if not (index["ok"] and context["ok"] and context["mode"] == "impact"
            and context["root"] == name
            and files == context["files"] == [f["path"] for f in index["files"]]
            and index["total"] == context["total"] == context["omitted"] + len(rows)
            and index["matched"] == context["matched"] == len(rows) == len(index["declarations"])):
        raise ValueError(f"{name}: inconsistent impact report")
    for row, ref in zip(rows, index["declarations"]):
        if any(row[key] != ref[key] for key in ("id", "name", "kind", "distance")):
            raise ValueError(f"{name}: different selections")
        file = ref["location"]["file"]
        base = index["files"][file]["start"]
        if (row["file"], row["start"], row["end"]) != (file, ref["start"] - base, ref["end"] - base):
            raise ValueError(f"{name}: different source ranges")
    root, = (row for row in rows if row["distance"] == 0)
    source = (directory / files[root["file"]]).read_bytes()[root["start"]:root["end"]]
    if root["name"] != name or not source or root["source"].encode() != source:
        raise ValueError(f"{name}: incomplete root source")
    return {"total": index["total"], "matched": len(rows), "root_bytes": len(source),
            "oindex": cost(full, encodings), "context": cost(compact, encodings)}


def measure(work):
    host = platform.machine()
    if platform.system() != "Linux" or host not in ("x86_64", "aarch64"):
        raise SystemExit("Requires Linux x64 or arm64")
    compiler = "seeds/oil-linux-x64" if host == "x86_64" else "seeds/oil-linux-arm64"
    encodings = [tiktoken.get_encoding(x) for x in ("o200k_base", "cl100k_base")]
    # Hash and query the same bytes even while the checkout is being edited.
    sources = [*SHARED, *TOOLS.values()]
    inputs = [Path(folder) / path for folder, files, _ in CASES.values() for path in files]
    for path in [compiler, *sources, *inputs]:
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(BOOTSTRAP / path, work / path)
    for tool, main in TOOLS.items():
        subprocess.run([work / compiler, "build", *SHARED, main, "-o", tool],
                       cwd=work, check=True, stdout=subprocess.DEVNULL)
    results = {}
    for project, (folder, files, roots) in CASES.items():
        directory = work / folder
        results[project] = {
            "directory": folder,
            "files": {path: digest(directory / path) for path in files},
            "impact": {name: compare(work, directory, files, name, encodings) for name in roots},
        }
    return {
        "host": host, "compiler_sha256": digest(work / compiler), "tokenizer": tiktoken.__version__,
        "tool_sources": {path: digest(work / path) for path in sources},
        "tool_sha256": {tool: digest(work / tool) for tool in TOOLS},
        "results": results,
    }


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        print(json.dumps(measure(Path(tmp)), indent=2))
