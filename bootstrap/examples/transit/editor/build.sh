#!/usr/bin/env bash
# Run from Oil's repository root. Never build in the Crude checkout.
set -euo pipefail
[[ $# == 1 ]] || { echo "usage: CRUDE_ROOT=/path/to/crude $0 NEW_DIRECTORY" >&2; exit 2; }
: "${CRUDE_ROOT:?set CRUDE_ROOT to your local Crude checkout}"
editor=bootstrap/examples/transit/editor
transit=${TRANSIT_ROOT:-bootstrap/examples/transit}
revision=860a1c642f2572e2612486e943a921f7d059d0f7
case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) target=linux-x64 ;;
    Linux-aarch64) target=linux-arm64 ;;
    *) echo "Build on Linux x64 or ARM64" >&2; exit 2 ;;
esac
oil=bootstrap/seeds/oil-$target
(cd bootstrap && sha256sum --check <(grep "  seeds/oil-$target$" SHA256SUMS)) >&2
mkdir -- "$1"
out=$(realpath "$1")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
GIT_NO_LAZY_FETCH=1 git -C "$CRUDE_ROOT" archive "$revision" src tools/density.sh tests/{display,live}.oil \
    LICENSE docs/hd-LICENSE.txt oil.lock | tar -x -C "$work"
test "$(cat "$work/oil.lock")" = 7f8c078f3cdfca4fc3184e1ba5fbecab2998840d
bash "$work/tools/density.sh" > "$work/grid.oil"
common=("$transit/events/events.oil" "$transit/core/sim.oil" "$work/grid.oil"
        "$work"/src/{density,hd_font,hd,semantics}.oil "$editor"/{editor,view,snapshot}.oil)
window=("${common[@]}" "$work/src/x11.oil" "$editor/window.oil")
native() {
    local image=$1
    shift
    "$oil" check --json --all --must-use --strict-borrows "$@" >&2
    "$oil" build --must-use --strict-borrows "$@" -o "$image" --target "$target"
}
native "$out/crossing" "${window[@]}" "$editor/desktop.oil"
native "$out/replay" "${window[@]}" "$work/tests/display.oil" "$editor/replay.oil"
if [[ -n ${VERIFY_PEER:-} ]]; then
    native "$VERIFY_PEER" "$work"/src/{surface,png,x11}.oil "$work"/tests/{display,live}.oil
fi
"$oil" build bootstrap/targets/wasm/{source,binary,compile}.oil -o "$work/oil-wasm" --target "$target"
"$work/oil-wasm" --runtime --locations "${common[@]}" "$editor/web.oil" -o "$out/crossing.wasm"
cp "$work/LICENSE" "$out/crude-LICENSE.txt"
cp "$work/docs/hd-LICENSE.txt" "$out/"
python3 - "$editor" "$out" "$target" "$oil" "$revision" "$transit" <<'PY'
import base64
import hashlib
import json
import pathlib
import subprocess
import sys

editor, out, target, seed, crude, transit = sys.argv[1:]
editor, out, transit = map(pathlib.Path, (editor, out, transit))
page = (editor / "index.html").read_text()
wasm = base64.b64encode((out / "crossing.wasm").read_bytes()).decode()
(out / "index.html").write_text(page.replace("INLINE_WASM", wasm))
def digest(file):
    return hashlib.sha256(pathlib.Path(file).read_bytes()).hexdigest()
report = {
    "crude": crude, "oil": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
    "seed": seed, "seedSha256": digest(seed), "target": target,
    "flags": ["--must-use", "--strict-borrows"], "wasmFlags": ["--runtime", "--locations"],
    "inputs": {p.name: digest(p) for p in [
        transit / "events/events.oil", transit / "core/sim.oil", *sorted(editor.glob("*.oil")),
        editor / "index.html", editor / "build.sh",
        *(pathlib.Path("bootstrap/targets/wasm") / f"{stem}.oil" for stem in ("source", "binary", "compile"))
    ]},
    "artifacts": {p.name: digest(p) for p in sorted(out.iterdir())},
}
(out / "build.json").write_text(json.dumps(report, indent=2) + "\n")
PY
