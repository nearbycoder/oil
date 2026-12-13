#!/usr/bin/env bash
# Start exactly one private checker and hand the editor's stdio to olsp.
set -euo pipefail
if (( $# != 2 )) && [[ $# != 3 || ( $3 != --strict-borrows && $3 != --checked ) ]]; then
    echo "Usage: $0 PATH_TO_OLSP PATH_TO_CHECKER [--strict-borrows|--checked]" >&2
    exit 2
fi
if [[ ! -x $1 || ! -x $2 ]]; then
    echo 'Expected executable olsp and checker paths' >&2
    exit 2
fi
tmp=$(mktemp -d /tmp/olsp.XXXXXXXXXX)
server_pid=
stop_olsp_session() {
    for pid in "$server_pid" "${OIL_CHECKER_PID:-}"; do
        if [[ -n $pid ]]; then
            kill "$pid" 2>/dev/null || true
            wait "$pid" 2>/dev/null || true
        fi
    done
    rm -rf -- "$tmp"
}
trap stop_olsp_session EXIT
trap 'exit 2' HUP TERM INT
coproc OIL_CHECKER { exec "$2" '<editor>' "$tmp/checker" "${@:3}"; }
if ! read -r -t 10 ready <&"${OIL_CHECKER[0]}" || [[ "$ready" != ready ]]; then
    echo "Cannot start olsp checker" >&2
    exit 2
fi
"$1" --check "$tmp/checker" <&0 &
server_pid=$!
status=0
wait "$server_pid" || status=$?
server_pid=
exit "$status"
