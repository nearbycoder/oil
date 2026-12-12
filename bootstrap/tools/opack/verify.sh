#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")/../.."
case "$(uname -sm)" in
    'Linux x86_64') host=linux-x64; other=linux-arm64; emulator=${QEMU_AARCH64:-} ;;
    'Linux aarch64') host=linux-arm64; other=linux-x64; emulator=${QEMU_X86_64:-} ;;
    *) echo 'Need a Linux x64 or ARM64 host' >&2; exit 1 ;;
esac
sha256sum -c SHA256SUMS
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
dir=tools/opack
sources=(lib/ascii.oil targets/macos/sha256.oil "$dir"/{manifest,order,imports,main}.oil)
example="$dir/example"
inputs=("$example"/vendor/{base/name,greet/greeting,greet/prefix,label/label}.oil "$example/src/main.oil")
(cd "$example" && sha256sum -c Oil.lock)
"seeds/oil-$host" check "${sources[@]}"
for target in "$host" "$other"; do
    "$dir/build.sh" "$tmp/$target" "$target"
    "seeds/oil-$host" build "${inputs[@]}" -o "$tmp/direct-$target" --target "$target"
    python3 tests/targets/check_elf.py "$target" "$tmp/$target" "$tmp/direct-$target"
    if [[ -n $emulator ]]; then
        "$emulator" "seeds/oil-$other" build "${sources[@]}" -o "$tmp/other-$target" --target "$target"
        cmp "$tmp/$target" "$tmp/other-$target"
    fi
done
for target in "$host" "$other"; do
    runner=()
    if [[ $target == "$other" ]]; then
        if [[ -z $emulator ]]; then
            echo "Skipped $target execution and second-seed comparison (no emulator configured)"
            continue
        fi
        runner=("$emulator")
    fi
    cmd=("${runner[@]}" "$tmp/$target")
    python3 -B "$dir/verify.py" "seeds/oil-$target" "${cmd[@]}"
    "${cmd[@]}" lock "$example" | cmp - "$example/Oil.lock"
    "${cmd[@]}" locked "$example" | "${runner[@]}" "seeds/oil-$target" >"$tmp/hello-$target"
    cmp "$tmp/direct-$target" "$tmp/hello-$target"
    chmod +x "$tmp/hello-$target"
    "${runner[@]}" "$tmp/hello-$target" Ada | cmp - <(printf 'Hello, Ada\n')
    "${runner[@]}" "$tmp/hello-$target" | cmp - <(printf 'Welcome, visitor\n')
    echo "opack $target: verified local packages, lock, compiler pipe and executable"
done
