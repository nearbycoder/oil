#!/usr/bin/env bash
# Run from the Oil root. Read a pinned local Crude commit without changing it.
set -euo pipefail
[[ $# == 1 ]] || { echo "usage: CRUDE_ROOT=/path/to/crude $0 NEW_EXECUTABLE" >&2; exit 2; }
: "${CRUDE_ROOT:?set CRUDE_ROOT to your local Crude checkout}"
case "$(uname -s)-$(uname -m)" in
    Linux-x86_64) host=linux-x64 ;;
    Linux-aarch64) host=linux-arm64 ;;
    *) echo "Build on Linux x64 or ARM64" >&2; exit 2 ;;
esac
target=${OIL_TARGET:-$host}
oil=${OIL_COMPILER:-bootstrap/seeds/oil-$host}
if [[ $(realpath "$oil") == "$(realpath "bootstrap/seeds/oil-$host")" ]]; then
    (cd bootstrap && sha256sum --check <(grep "  seeds/oil-$host$" SHA256SUMS)) >&2
fi
desktop=bootstrap/examples/relay/desktop
crude=$(<"$desktop/crude.rev")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
GIT_NO_LAZY_FETCH=1 git -C "$CRUDE_ROOT" archive "$crude" src tests/display.oil | tar -x -C "$work"
native() {
    local image=$1
    shift
    "$oil" check --json --all --checked "$@" >&2
    "$oil" build --checked "$@" -o "$image" --target "$target"
}
native "$1" "$work"/src/{surface,hd_font,hd,png,x11,x11_wait}.oil \
    "$work"/src/{x11_glyphs,x11_text,x11_clipboard,x11_viewport,x11_access}.oil \
    bootstrap/lib/{ascii,parse_u64}.oil bootstrap/lib/http/{core,request,headers,trailers,framing,chunks,parser,response}.oil \
    bootstrap/lib/codec/{common,wire,base64}.oil bootstrap/lib/utf8/{codec,validate,packed,packed_scan}.oil \
    bootstrap/lib/websocket/frame.oil bootstrap/lib/web/live/upgrade.oil bootstrap/lib/web/client/{client,socket}.oil \
    bootstrap/lib/json/{strings,parse,navigation,values,quote,builder}.oil \
    "$desktop"/{board,sync,edit,type,view,input,access,main}.oil
if [[ -n ${RELAY_TEST_PEER:-} ]]; then
    native "$RELAY_TEST_PEER" "$work"/src/{surface,png,x11}.oil "$work/tests/display.oil" \
        bootstrap/lib/{ascii,parse_u64}.oil "$desktop/tests/peer.oil"
fi
