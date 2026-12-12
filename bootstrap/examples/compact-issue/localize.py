"""Locate a compact compiler error and check it against the original program."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / "original"
ENTRY = "main.oil"
MODULE = "parcels.oil"


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def save(path, data):
    with path.open("xb") as output:
        output.write(data)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def localize(work, seed, runner):
    original, compact, maps, reports = (work / d for d in ("original", "compact", "maps", "reports"))
    for folder in (original, compact, maps, reports):
        folder.mkdir()

    def run(command, *args, cwd=work, data=b"", status=0, report=None):
        proc = subprocess.run([*runner, command, *args], cwd=cwd, input=data, capture_output=True, timeout=30)
        require(proc.returncode == status and not proc.stderr,
                (command, args, proc.returncode, proc.stdout[:300], proc.stderr[:300]))
        if report is None:
            return proc.stdout
        save(reports / report, proc.stdout)
        return json.loads(proc.stdout)

    def project(data):
        return (run(work / "ofmt", "--compact", data=data),
                run(work / "ofmt", "--compact", "--json", data=data))

    pins = {}
    for name in (ENTRY, MODULE):
        data = (SOURCE / name).read_bytes()
        pins[name] = digest(data)
        save(original / name, data)
        output, table = project(data)
        save(compact / name, output)
        save(maps / (name + ".json"), table)
    save(reports / "pins.json", (json.dumps(pins, indent=2) + "\n").encode())

    def diagnostic(folder):
        doc = run(seed, "check", "--json", ENTRY, cwd=folder, status=2, report=folder.name + ".json")
        require(doc["schema"] == "oil.check.v1" and doc["ok"] is False, doc)
        issue, = doc["diagnostics"]
        require(issue["file"] == MODULE, issue)
        require(issue["combinedByte"] == (folder / ENTRY).stat().st_size + 1 + issue["byte"], issue)
        return issue

    # Only use the compact diagnostic to select the file and offset.
    issue = diagnostic(compact)
    name = issue["file"]
    source, output, table = original / name, compact / name, maps / (name + ".json")

    def lookup(path, byte, status, report):
        result = run(work / "ounmap", "--expect-input", pins[name], path, output, table, str(byte),
                     status=status, report=report)
        require(result["schema"] == "oil.unmap.v1", result)
        return result

    hit = lookup(source, issue["byte"], 0, "mapped.json")
    require(hit["ok"] is True and hit["mapped"] == 1, hit)
    require(hit["inputSha256"] == pins[name] and hit["outputSha256"] == digest(output.read_bytes()), hit)
    row, = hit["results"]
    require(row["mapped"] is True and row["compactByte"] == issue["byte"], row)
    span = [row[key] for key in ("ordinal", "inputStart", "inputEnd", "compactStart", "compactEnd")]
    require(json.loads(table.read_bytes())["tokens"][row["ordinal"]] == span, span)
    token = source.read_bytes()[row["inputStart"]:row["inputEnd"]]
    require(token == output.read_bytes()[row["compactStart"]:row["compactEnd"]] == b"grams", row)
    translated = {**issue, **{key: row[key] for key in ("byte", "line", "column")}}
    translated["combinedByte"] = (original / ENTRY).stat().st_size + 1 + row["byte"]
    before = diagnostic(original)
    require(translated == before, (translated, before))

    # Erase an entire comment line in a separate file, keeping every span.
    line, = (line for line in source.read_bytes().splitlines(keepends=True) if line.lstrip().startswith(b"//"))
    drift = source.read_bytes().replace(line, b" " * len(line))
    require(project(drift) == (output.read_bytes(), table.read_bytes()), "drift changed the projection")
    changed = work / "changed.oil"
    save(changed, drift)
    stale = lookup(changed, issue["byte"], 2, "stale.json")
    require(stale["ok"] is False and stale["error"]["code"] == "input_digest" and "results" not in stale, stale)

    gap = output.read_bytes().index(b" ")
    miss = lookup(source, gap, 1, "gap.json")
    require(miss["ok"] is True and miss["mapped"] == 0, miss)
    require(miss["results"] == [{"compactByte": gap, "mapped": False, "reason": "gap"}], miss)

    evidence = dict(compact=issue, span=span, token=token.decode("ascii"), translated=translated,
                    original=before, stale=stale["error"], gap=miss["results"][0])
    save(reports / "evidence.json", (json.dumps(evidence, indent=2) + "\n").encode())


if __name__ == "__main__":
    localize(Path(sys.argv[1]).resolve(), sys.argv[2], sys.argv[3:])
