#!/usr/bin/env bash
# Usage: tests/unique.sh [emulator] path/to/unique
set -euo pipefail
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
run=("$@")

check_example() {
    "${run[@]}" <"$d/input" >"$d/actual"
    cmp "$d/expected" "$d/actual"
}

: >"$d/input"
: >"$d/expected"
check_example

# Empty records, binary content, nonadjacent repeats and a missing LF.
printf '\n\nA\000\377\nA\000\377\nA\000\376\n\nA\000\377\nA\000\377' >"$d/input"
printf '\nA\000\377\nA\000\376\n\nA\000\377\n' >"$d/expected"
check_example
printf 'one\none\r\none\r\ntwo' >"$d/input"
printf 'one\none\r\ntwo\n' >"$d/expected"
check_example

# Exercise both live vectors through every doubling and compare the tail.
printf '%65535s\n%65535s\n%65534sx' '' '' '' >"$d/input"
printf '%65535s\n%65534sx\n' '' '' >"$d/expected"
check_example

# An oversized record must not leak a prefix or erase earlier output.
printf 'ok\n%65536s\n' '' >"$d/input"
printf 'ok\n' >"$d/expected"
printf 'line exceeds byte limit 65535\n' >"$d/diagnostic"
status=0
"${run[@]}" <"$d/input" >"$d/actual" 2>"$d/error" || status=$?
[[ $status == 1 ]]
cmp "$d/expected" "$d/actual"
cmp "$d/diagnostic" "$d/error"
