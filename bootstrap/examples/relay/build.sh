#!/usr/bin/env bash
# Build the service from a locked snapshot of the sources it uses.
set -euo pipefail
if [[ $# != 1 ]]; then echo "usage: $0 NEW_DIRECTORY" >&2; exit 2; fi
out=$(realpath -- "$1")
cd "$(dirname "$0")/../../.."
app=bootstrap/examples/relay
lib=bootstrap/lib
runner=bootstrap/tools/oproject/oproject
(cd bootstrap && sha256sum -c SHA256SUMS)
mkdir -- "$out"
project="$out/project"
mkdir -p "$project"/{src,vendor}
{
    echo "root relay"
    echo "package relay"
    echo "  dep support"
    for file in "$app"/{board,service,main}.oil; do
        cp -- "$file" "$project/src/"
        echo "  source src/${file##*/}"
    done
    echo "package support"
    for file in "$lib"/http/{core,request,headers,trailers,framing,chunks,parser,query,response,emit}.oil \
                "$lib"/json/{strings,parse,navigation,values,quote,builder}.oil \
                "$lib"/codec/{common,wire,base64}.oil "$lib"/utf8/{codec,validate,packed,packed_scan}.oil \
                "$lib"/websocket/frame.oil "$lib"/web/live/{upgrade,events,server}.oil \
                "$lib"/web/{router,identity}.oil "$lib"/store/{store,durable}.oil; do
        test ! -e "$project/vendor/${file##*/}"
        cp -- "$file" "$project/vendor/"
        echo "  source vendor/${file##*/}"
    done
} > "$project/Oil.pack"
"$runner" lock "$project" > "$project/Oil.lock"
"$runner" check "$project" --checked
"$runner" test "$project" --checked --timeout 5
"$runner" build "$project" --checked -o "$out/relay"
cp -- "$app"/{web/index.html,init.sh} "$out/"
if [[ -n ${CRUDE_ROOT:-} ]]; then
    "$app/desktop/build.sh" "$out/desktop"
    crude=$(<"$app/desktop/crude.rev")
    git -C "$CRUDE_ROOT" show "$crude:LICENSE" > "$out/crude-LICENSE.txt"
    git -C "$CRUDE_ROOT" show "$crude:docs/hd-LICENSE.txt" > "$out/hd-LICENSE.txt"
fi
