# Clean a gauge log

A rain gauge logs a pulse count every minute. A blank line means the
gauge missed a sample. A zero means it measured no rain. This filter
keeps one output line per minute, even when a reading is corrupt.

## Try it

From the repository root in Bash on Linux, build a temporary compiler
with support for `result<option<u64>, u64>`, then compile [main.oil](main.oil).

```bash
(
    set -euo pipefail
    case $(uname -m) in
        x86_64) target=linux-x64 ;;
        aarch64) target=linux-arm64 ;;
    esac
    tmp=$(mktemp -d)
    trap 'rm -rf -- "$tmp"' EXIT
    seed=bootstrap/seeds/oil-$target
    src=bootstrap/examples/gauge-log/main.oil
    strict=(--must-use --strict-borrows)
    "$seed" check "${strict[@]}" bootstrap/oil.oil
    "$seed" build "${strict[@]}" bootstrap/oil.oil -o "$tmp/oil" --target "$target"
    "$tmp/oil" check --json --all "${strict[@]}" "$src"
    "$tmp/oil" build "${strict[@]}" "$src" -o "$tmp/gauge" --target "$target"
    printf '17\n\n0\n?\n12x\n0042\n' | "$tmp/gauge"
)
```

The filter prints

```text
17
missing
0
invalid at byte 0
invalid at byte 2
42
```

Each LF ends a row. EOF also ends a nonempty final row. A reading takes
1–20 ASCII decimal digits, including any leading zeros, and must fit in
`u64`. Spaces, signs, CR and NUL are invalid. Offsets start at zero in
each row and identify the first non-digit, overflow or excess byte.

The fold starts at `ok(none)`. The pure `append_digit` function returns
`ok(some(n))` for a valid prefix, including zero and 18446744073709551615.
Its `try` propagates the first `err(offset)` unchanged. The driver retains
at most 21 bytes across reads, enough to detect an overlong row and
resume at the next LF.

Invalid rows are data and the filter exits 0 at EOF. Read errors report
the Linux error number on stderr and exit 2 without publishing the
unfinished row. A reported write failure exits 2 and may leave a partial
line on stdout.

## Verify

Run [verify.sh](verify.sh) with Bash and Python 3. It builds temporary
compilers by default or accepts a directory of staged Linux compilers.
Both targets build with both strict flags. Set `QEMU_AARCH64` on x64 or
`QEMU_X86_64` on ARM64 to a user-mode emulator path to run both targets
and compare the two compilers' binaries per target. The [oracle](oracle.py)
checks every byte at each input position through the width limit, integer
boundaries, recovery, output before EOF on a bytewise pipe and I/O errors.
