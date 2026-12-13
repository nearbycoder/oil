#!/usr/bin/env bash
# Create the account keys once in a fresh, private application directory.
set -euo pipefail
if [[ $# != 1 ]]; then echo "usage: $0 NEW_DATA_DIRECTORY" >&2; exit 2; fi
umask 077
mkdir -- "$1"
for user in avery sam ellis; do
    od -An -N16 -tx1 /dev/urandom | tr -d ' ' > "$1/$user.key"
    test "$(wc -c < "$1/$user.key")" -eq 33
done
