"""Build a self-contained, offline version of the three-way tool charts."""

import json
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
source = json.loads(Path(sys.argv[1]).read_text())
script = (
    (here.parent / "site/charts.mjs")
    .read_text()
    .replace("export function ", "function ")
    .replace("export const ", "const ")
)
page = (here / "chart.template.html").read_text().rstrip()
page = page.replace("/*GRAPH_STYLES*/", (here.parent / "site/graphs.css").read_text())
page = page.replace("<!-- graph art -->", (here.parent / "site/stream.svg").read_text())
payload = json.dumps(source, separators=(",", ":")).replace("<", "\\u003c")
print(page.replace("/*LIBRARY*/", script).replace("/*DATA*/", payload))
