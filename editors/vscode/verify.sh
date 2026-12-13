#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) echo 'Need Linux x64 or ARM64' >&2; exit 1 ;;
esac
(cd bootstrap && grep "  seeds/oil-$host$" SHA256SUMS | sha256sum -c -)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cp -R bootstrap/examples/project "$work/counter 🌱"
cp -R bootstrap/examples/tiles "$work/tiles"
bootstrap/tools/oaddr/build.sh "$work/oaddr" "$host"
seed=$PWD/bootstrap/seeds/oil-$host
(
    cd "$work/tiles"
    files=(src/left.oil src/right.oil src/main.oil)
    "$seed" check --json --all --checked "${files[@]}"
    "$seed" build --checked --map "$work/map" "${files[@]}" -o "$work/app"
    test "$("$work/app")" = 3
)
if command -v gdb >/dev/null; then
    export OIL_VSCODE_TEST_GDB=1
elif [[ ${OIL_REQUIRE_GDB:-0} == 1 || -n ${OIL_VSCODE_BIN:-} ]]; then
    echo "GDB required for live Oil debugging" >&2
    exit 1
else
    echo "GDB unavailable, skipping live debugger checks"
fi
timeout 60 node editors/vscode/verify.js "$work"
if [[ -n ${OIL_VSCODE_BIN:-} ]]; then
    # Only the isolated profile and this freshly copied fixture are trusted.
    export OIL_EDITOR_TEST_PROJECT="$work/counter 🌱"
    runner=bootstrap/tools/oproject/oproject
    "$runner" test "$OIL_EDITOR_TEST_PROJECT" --checked > "$work/before.json"
    cp "$OIL_EDITOR_TEST_PROJECT/Oil.lock" "$work/original.lock"
    mkdir -p "$work/profile/User" "$work/extensions"
    echo '{"telemetry.telemetryLevel":"off","update.mode":"none","extensions.autoUpdate":false}' > "$work/profile/User/settings.json"
    if ! timeout 90 "$OIL_VSCODE_BIN" --new-window --disable-gpu --disable-extensions --disable-workspace-trust \
        --user-data-dir="$work/profile" --extensions-dir="$work/extensions" --disable-updates --skip-welcome \
        --extensionDevelopmentPath="$PWD/editors/vscode" --extensionTestsPath="$PWD/editors/vscode/verify-host.js" \
        "$OIL_EDITOR_TEST_PROJECT" > "$work/host.log" 2>&1 ||
        ! grep -F 'Oil extension host passed on VS Code ' "$work/host.log"; then
        tail -80 "$work/host.log" >&2
        exit 1
    fi
    cmp "$OIL_EDITOR_TEST_PROJECT/Oil.lock" "$work/original.lock"
    "$runner" test "$OIL_EDITOR_TEST_PROJECT" --checked --unlocked --baseline "$work/before.json"
fi
