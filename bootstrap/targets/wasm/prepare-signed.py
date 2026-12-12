"""Share the native signed arithmetic and width oracles with both Wasm modes."""
import json
from pathlib import Path
import re
import runpy
import sys

TESTS = Path(__file__).resolve().parents[2] / "tests"
native = runpy.run_path(str(TESTS / "signed-native/verify.py"))
narrow = runpy.run_path(str(TESTS / "signed-narrow/verify.py"))


def batches(source):
    # Keep each generated function with its calls. The full arithmetic
    # matrix exceeds even the runtime byte limit. Compare the concatenated
    # output in the original order, including every guard and operator.
    entry = "fn main()->unit needs{stdout}{"
    definitions, body = source.split(entry)
    rows = re.split(r"\n(?=fn )", definitions.strip())
    calls = body.strip()[:-1].splitlines()
    calls = [line for line in calls if line]
    per_row, leftover = divmod(len(calls), len(rows))
    assert per_row and not leftover
    for start in range(0, len(rows), 64):
        stop = start + 64
        part = "\n".join([*rows[start:stop], entry, *calls[start*per_row:stop*per_row], "}"])
        assert len(part.encode()) <= 65536
        yield part


def prepare(folder, seed, host):
    def compare_native(label, text, expected):
        path = folder / f"signed-{label}.oil"
        path.write_text(text)
        exe = path.with_suffix("")
        native["build"]([seed], path, exe, host)
        assert native["run"]([exe]) == expected, label

    source, output, rejected = native["arithmetic"]()
    programs = []
    for label, text, expected in [*native["programs"](), ("arithmetic", source, output)]:
        compare_native(label, text, expected)
        if label == "flow":
            # Native capture immediately replays the exact bytes. Wasm
            # delivers them directly to the host's emit_byte import.
            text = text.replace("let start=capture_begin(0,23);", "").replace(
                "match capture_end(){ok(n){let sent=write_cells(0,n);} err(e){print(e)}};", "")
            assert "capture_" not in text
        parts = list(batches(text)) if label in ("arithmetic", "guards") else [text]
        programs.append(dict(label=label, parts=parts, expected=expected.decode()))

    for label, text, values in narrow["programs"]():
        expected = native["decimal_lines"](values)
        compare_native("narrow-" + label, text, expected)
        programs.append(dict(label="narrow-" + label, parts=[text], expected=expected.decode(),
                             expanded=narrow["explicit"](text)))

    # Wasm has no indexed-parameter or range side tables. Its own signature
    # boundaries are exercised separately, including the last return pair.
    for marked, message in (*native["failures"](), *narrow["failures"]()):
        if message not in ("too many indexed parameters (limit 8192)", "too many signature ranges"):
            rejected.append((marked, message))
    return dict(programs=programs, rejected=rejected)


if __name__ == "__main__":
    json.dump(prepare(Path(sys.argv[1]), *sys.argv[2:]), sys.stdout)
