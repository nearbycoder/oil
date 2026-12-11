#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export LC_ALL=C

rg=rg
awk=gawk
jq=jq
check=false
for option in "$@"; do
    case "$option" in
        --oil)
            rg=../../out/bin/ogrep
            awk=../../out/bin/oawk
            jq=../../out/bin/ojq
            ;;
        --check) check=true ;;
        *)
            echo "Usage: $0 [--oil] [--check]" >&2
            exit 2
            ;;
    esac
done

for tool in "$rg" "$awk" "$jq"; do
    if ! command -v "$tool" >/dev/null; then
        echo "Missing command: $tool" >&2
        exit 127
    fi
done

pipelines() {
    "$rg" --no-config -F ' ERROR ' fixtures/requests.log |
        "$awk" '{ ms += $4 } END { print NR, "failed requests took", ms, "ms" }'

    printf '\nEnabled API routes\n'
    "$jq" -r '.[] | select(.enabled) | .path' fixtures/routes.json |
        "$rg" --no-config '^/api/'
}

if "$check"; then
    pipelines | diff -u expected.txt -
else
    pipelines
fi
