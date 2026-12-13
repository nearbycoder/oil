#!/usr/bin/env bash
# Materialize a locked project with its vendored sources and generated contract.
set -euo pipefail
if [[ $# != 1 ]]; then echo "Usage: $0 NEW_DIRECTORY" >&2; exit 2; fi
out=$(realpath -- "$1")
cd -- "$(dirname -- "$0")/../../.."
example=bootstrap/examples/notebook
lib=bootstrap/lib
compiler=bootstrap/seeds/oil-linux-x64
if [[ $(uname -m) == aarch64 ]]; then compiler=bootstrap/seeds/oil-linux-arm64; fi
mkdir -- "$out"
bootstrap/tools/oapi/oapi "$example/models.oil" "$example/routes.json" -o "$out/api"
shared=("$lib"/http/{core,request,headers,trailers,framing,chunks,parser,query,response,emit}.oil
        "$lib"/json/{strings,parse,navigation,values,quote,format,builder}.oil
        "$example/models.oil" "$out/api/codec.oil")
client=("${shared[@]}" "$lib/http/local.oil" "$out/api/client.oil" "$example/client.oil")
"$compiler" check --json --all --checked "${client[@]}"
"$compiler" build --checked "${client[@]}" -o "$out/client"
project="$out/project"
mkdir -p "$project"/{vendor,src}
{
    printf 'root notebook\npackage notebook\n  dep support\n'
    for src in "$example"/{service,main}.oil; do
        cp -- "$src" "$project/src/"
        printf '  source src/%s\n' "${src##*/}"
    done
    printf 'package support\n'
    for src in "${shared[@]}" "$lib"/web/{router,pool}.oil "$out/api/server.oil" "$lib/store/store.oil"; do
        dest="vendor/${src##*/}"
        test ! -e "$project/$dest"
        cp -- "$src" "$project/$dest"
        printf '  source %s\n' "$dest"
    done
} > "$project/Oil.pack"
runner=bootstrap/tools/oproject/oproject
"$runner" lock "$project" > "$project/Oil.lock"
"$runner" check "$project" --checked
"$runner" test "$project" --checked --timeout 5
"$runner" build "$project" --checked -o "$out/notebook"
