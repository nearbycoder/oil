# Resolve two live Oil stacks on Linux

[checkout](main.oil) asks [subtotal](invoice.oil) for the cost of seven
items at six each. Just before multiplying, `subtotal` calls `yield_cpu()`.
[GDB](capture.gdb) runs the fixture, records the stack inside that builtin,
then records it again immediately after the return. The program prints
`42` and `paid` on separate lines and exits normally.

The same address means two different things at these stops. As a saved
return it identifies the call to `yield_cpu()`. As the current PC it
identifies the multiplication. Both stacks come directly from GDB.
The debugger has no map input or hard-coded code addresses.

## Run and replay

Use native Linux x64 or ARM64, Bash, Python 3.8+, the checked-in Linux
seed and an executable temporary filesystem. GNU GDB must support
`catch syscall sched_yield`, `$_isvoid`, `stepi` and `set logging enabled on`.
The kernel must allow GDB to trace its own child. The native capture
was tested with GDB 18.1 on x64. A restricted container may deny tracing.
In that case verification fails without substituting any frames.

From the repository root, run the check in a temporary directory.

```bash
python3 -IB bootstrap/examples/live-stack/verify.py
```

To retain a build and both captures, give `--out` a **new** directory.
Replay from there so that the two source names match their map paths.

```bash
set -euo pipefail
out=$(mktemp -d)
python3 -IB bootstrap/examples/live-stack/verify.py --out "$out/run"
(
    cd "$out/run"
    cat gdb.log yield.stack resume.stack
    reader=(./oaddr --image invoice --source main.oil --source invoice.oil --expect "$(cat stamp)")
    "${reader[@]}" --stack resume.stack --json invoice.map | cmp - resume.json
    status=0
    "${reader[@]}" --stack yield.stack invoice.map || status=$?
    test "$status" -eq 1
)
```

The first lookup should compare silently. The second returns 1 because
the builtin PC is outside the mapped user functions. [oaddr](../../tools/oaddr/)
still reports every caller. Inspect `yield.json` and `resume.json` for
the original addresses, lookup addresses, ranges and source excerpts.

| Frame | In `yield.stack` | In `resume.stack` |
| --- | --- | --- |
| Runtime | `pc` unmapped | Already returned |
| `subtotal` | `return` at `invoice.oil:3:5` | `pc` at `invoice.oil:4:5` |
| `checkout` | `return` at `main.oil:4:5` | Same saved return |
| `main` | `return` at `main.oil:9:5` | Same saved return |

## Capture without the Python verifier

Run this Bash block from the repository root. Use a fresh directory each
time because the compiler creates new outputs and GDB appends to its logs.

```bash
set -euo pipefail
boot="$PWD/bootstrap"
example="$boot/examples/live-stack"
case $(uname -sm) in
    'Linux x86_64') host=linux-x64 ;;
    'Linux aarch64') host=linux-arm64 ;;
    *) exit 2 ;;
esac
out=$(mktemp -d)
cp "$example"/{main,invoice}.oil "$out/"
(
    cd "$out"
    seed="$boot/seeds/oil-$host"
    OIL_SEED="$seed" "$boot/tools/oaddr/build.sh" "$out/oaddr" "$host"
    "$seed" build --strict-borrows --must-use --map invoice.map main.oil -o invoice --target "$host"
    files=(--image invoice --source main.oil --source invoice.oil)
    ./oaddr "${files[@]}" --snapshot invoice.map > stamp
    DEBUGINFOD_URLS= LC_ALL=C gdb -nx -q -batch -iex 'set auto-load off' -x "$example/capture.gdb"
    ./oaddr "${files[@]}" --expect "$(cat stamp)" --stack resume.stack invoice.map
)
```

## What is checked

* The script launches only `./invoice`. It uses a syscall catchpoint, no
  attach, instruction decoding or executable patching. At syscall entry,
  the frameless builtin's return is on top of the x64 stack or in ARM64
  register `x30`. After the syscall exit stop, one instruction returns
  to Oil. At each stop GDB reads two more returns through `rbp` or `x29`.
  Each frame stores the previous frame pointer and then the saved return.
  This depends on the current Linux compiler and this fixed call depth.
* [verify.py](verify.py) checks the program output, exit status, frame
  order, function and statement ranges, exact source bytes, lines and
  columns. Only `return` uses the preceding byte for lookup. The script
  checks that the first saved return becomes the second PC exactly at
  the next statement boundary and that both outer callers stay unchanged.
* Keep the build-time `stamp` with the trusted image, map and sources.
  The verifier recomputes its SHA-256 independently. Moving the product
  two columns right while removing spaces around `*` leaves identical
  image bytes. The stale map passes `--image` alone and reports column 7.
  The saved `--expect` rejects it and catches a same-length source edit.
  A truncated map and an image built with a different price also fail.
  All four failures must exit 2 with empty stdout.

Optionally set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to the
absolute path of a local QEMU user-mode emulator supporting
`-one-insn-per-tb -d exec,nochain`. The extra check builds the other
Linux target and resolves the guest PCs from its execution log in order,
including unmapped startup and runtime code. This checks the executed
statements separately. Native stack capture still requires GDB on that CPU.
