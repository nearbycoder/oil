#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../../.."
here=bootstrap/examples/relay
work=$(mktemp -d)
server=
cleanup() {
    if [[ -n $server ]]; then
        kill "$server" 2>/dev/null || :
        wait "$server" 2>/dev/null || :
    fi
    rm -rf -- "$work"
}
trap cleanup EXIT
"$here/build.sh" "$work/build"
python3 -IB "$here/verify.py" "$work/build"
if [[ -n ${CRUDE_ROOT:-} ]]; then
    python3 -IB "$here/desktop/verify.py" "$work/build/relay"
fi
if [[ -n ${PLAYWRIGHT_MODULE:-} ]]; then
    "$work/build/init.sh" "$work/live"
    (cd "$work/live" && exec ../build/relay ../build/index.html) >"$work/port" &
    server=$!
    for attempt in {1..500}; do
        [[ -s "$work/port" ]] && break
        kill -0 "$server"
        sleep .01
    done
    export RELAY_AVERY="$(<"$work/live/avery.key")"
    export RELAY_SAM="$(<"$work/live/sam.key")"
    export RELAY_ELLIS="$(<"$work/live/ellis.key")"
    node "$here/web/check.mjs" "http://127.0.0.1:$(<"$work/port")"
fi
if [[ -n ${CADDY:-} ]]; then
    python3 -IB "$here/deploy/check.py" "$work/build"
fi
