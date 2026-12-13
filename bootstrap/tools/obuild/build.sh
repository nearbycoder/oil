#!/usr/bin/env bash
# Compose a native compiler and install its offline cache launcher alongside it.
set -euo pipefail
case "$(uname -sm)" in
    "Linux x86_64") host=linux-x64 ;;
    "Linux aarch64") host=linux-arm64 ;;
    *) echo "Requires Linux x64 or ARM64" >&2; exit 2 ;;
esac
if [[ $# -lt 1 || $# -gt 2 || ! ${2:-$host} =~ ^linux-(x64|arm64)$ || -z $1 ]]; then
    echo "usage: build.sh OUTPUT [linux-x64|linux-arm64]" >&2
    exit 2
fi
if [[ -e $1 || -L $1 || -e $1.native || -L $1.native || -e $1.worker || -L $1.worker ]]; then
    echo "choose new launcher and compiler paths" >&2
    exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
seed=${OIL_SEED:-"$here/../../seeds/oil-$host"}
runner=()
if [[ -n ${OIL_RUNNER:-} ]]; then runner=("$OIL_RUNNER"); fi
tmp=$(mktemp -d -- "$(dirname "$1")/.obuild.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
"${runner[@]}" "$seed" build "$here/../ocheck/prepare.oil" -o "$tmp/prepare"
"${runner[@]}" "$tmp/prepare" 'fn header(' 'fn compile_body(' 'fn dependency(' \
    'fn load_imports(' 'fn compile(' 'fn main(' <"$here/../../oil.oil" >"$tmp/compiler.oil"
"${runner[@]}" "$seed" build "$tmp/compiler.oil" "$here/shared.oil" "$here/reuse.oil" \
    -o "$tmp/engine" --target "${2:-$host}"
"${runner[@]}" "$tmp/prepare" 'fn runtime(' <"$here/../../oil.oil" >"$tmp/template.oil"
"${runner[@]}" "$seed" build "$tmp/template.oil" "$here/builder.oil" -o "$tmp/builder"
"${runner[@]}" "$tmp/prepare" 'fn module_arg(' 'fn link(' 'fn runtime(' 'fn lex(' 'fn header(' 'fn emit_known(' 'fn compile_body(' \
    'fn check_module_file(' 'fn finish_module(' 'fn load_imports(' 'fn compile(' 'fn main(' \
    <"$here/../../oil.oil" >"$tmp/session.oil"
"${runner[@]}" "$tmp/builder" build "$tmp/session.oil" "$here/shared.oil" "$here/tokens.oil" "$here/session.oil" \
    -o "$tmp/worker" --target "${2:-$host}"
link "$tmp/worker" "$1.worker"
cp "$here/obuild" "$tmp/launcher"
link "$tmp/engine" "$1.native"
link "$tmp/launcher" "$1"
