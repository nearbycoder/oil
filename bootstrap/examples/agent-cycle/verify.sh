#!/usr/bin/env bash
set -euo pipefail
unset OIL_SEED OIL_EMULATOR
here=$(cd -- "$(dirname -- "$0")" && pwd)
root=$(cd -- "$here/../.." && pwd)
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; guest=linux-arm64; cpu=aarch64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; guest=linux-x64; cpu=x86_64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Linux x64 or ARM64 required' >&2; exit 1 ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT

# These variants still pass oheal. Each extra check must block acceptance.
reject() {
    local name=$1 source=$2 change=$3 report=$4 reason=$5
    local example="$tree/examples/$name" work="$tree/$name"
    mkdir "$example"
    cp -R "$here"/{run.py,project} "$example/"
    sed "$change" "$here/project/$source" >"$example/project/$source"
    "$tree/tools/oproject/oproject" lock "$example/project" >"$example/project/Oil.lock"
    if python3 -IB "$example/run.py" "$work" >"$work.out" 2>"$work.err"; then
        echo "$name unexpectedly passed" >&2
        exit 1
    fi
    if [[ -s $work.out || -e $work/accepted || ! -s $work/repair.diff ]] ||
       ! grep -Fq "$reason" "$work/$report.json"; then
        cat "$work.err" >&2
        exit 1
    fi
}

verify() {
    local tree="$tmp/$1" example="$tmp/$1/examples/agent-cycle"
    mkdir -p "$example"
    cp -R "$here"/{run.py,project} "$example/"
    python3 -IB "$example/run.py" "$tree/run" >"$tree/result.json"
    diff -u "$here/expected.json" "$tree/result.json"
    diff -r "$here/project" "$example/project"
    grep -Fq "\"target\":\"$1\"" "$tree/run/repair.json"
    reject lost src/main.oil 's/try slice_put/slice_put/' strict discarded-result
    reject loan src/main.oil '/let written/i\    borrow early = packet;' strict 'cannot write to slice while borrowed'
    reject hidden vendor/volume.oil '/ovis export/d' visibility private_reference
    reject exposed src/main.oil '1i\// ovis export preview' visibility disallowed_capability
    echo "Verified $1 repair, rollback, strict checks, permissions and exact output"
}

mkdir "$tmp/$host"
ln -s "$root"/{tools,seeds} "$tmp/$host/"
verify "$host"
if [[ -z $emulator ]]; then
    echo "Skipping $guest without QEMU"
    exit 0
fi

# As in tools/oheal/verify.py, make the drivers select the guest in a
# disposable tree. Launch every guest image, including test runners, via QEMU.
tree="$tmp/$guest"
mkdir -p "$tree"/{bin,seeds,tools}
cp -R "$root"/tools/{oheal,opack,oproject,orepair,ofix,ovis} "$tree/tools/"
ln -s "$root"/tools/{oindex,olint} "$tree/tools/"
ln -s "$root"/{lib,targets} "$tree/"
printf '#!/bin/sh\necho Linux %s\n' "$cpu" >"$tree/bin/uname"
export PATH="$tree/bin:$PATH"
export GUEST_SEED="$root/seeds/oil-$guest" EMULATOR="$emulator"
cat >"$tree/seeds/oil-$guest" <<'LAUNCHER'
#!/usr/bin/env bash
set -eu
if [[ $1 != build ]]; then exec "$EMULATOR" "$GUEST_SEED" "$@"; fi
"$EMULATOR" "$GUEST_SEED" "$@"
while [[ $1 != -o ]]; do shift; done
mv "$2" "$2.elf"
printf '#!/bin/sh\n# %s\nexec "$EMULATOR" "$0.elf" "$@"\n' "$(sha256sum <"$2.elf")" >"$2"
chmod +x "$2"
LAUNCHER
chmod +x "$tree/bin/uname" "$tree/seeds/oil-$guest"
verify "$guest"
cmp "$tmp/$host/run/repair.diff" "$tmp/$guest/run/repair.diff"
diff -r "$tmp/$host/run/accepted" "$tmp/$guest/run/accepted"

# Cross-build the same strict application in the opposite direction too.
cd "$tmp/$host/run/accepted"
build=(build --must-use --strict-borrows vendor/volume.oil src/main.oil)
"$root/seeds/oil-$host" "${build[@]}" -o "$tmp/to-guest" --target "$guest"
"$emulator" "$GUEST_SEED" "${build[@]}" -o "$tmp/to-host" --target "$host"
cmp "$tmp/to-guest" "$tmp/$guest/run/mixer.elf"
cmp "$tmp/to-host" "$tmp/$host/run/mixer"
echo "Matched patches, accepted trees and both Linux images across seeds"
