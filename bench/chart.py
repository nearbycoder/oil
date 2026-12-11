"""Build a self-contained comparison from a completed lab run."""

import json
import sys
from pathlib import Path

source = json.loads(Path(sys.argv[1]).read_text())
labels = {
    "count": "Sparse search",
    "dense": "Dense search",
    "find": "List .rs files",
    "usage": "Disk usage",
    "names": "JSON names",
    "sum": "Column sum",
}
rows = []
for key, result in source["results"].items():
    tools = result["tools"]
    reference = next(name for name in tools if name not in ("oil",) and not name.startswith("b"))
    blood = next(name for name in tools if name.startswith("b"))
    rows.append(
        [labels[key], [[tool, tools[tool]["median"]] for tool in ("oil", blood, reference)]]
    )
page = (Path(__file__).parent / "chart.template.html").read_text().rstrip()
print(
    page.replace("/*DATA*/", json.dumps(rows, separators=(",", ":"))).replace(
        "N_RUNS", str(source["environment"]["runs"])
    )
)
