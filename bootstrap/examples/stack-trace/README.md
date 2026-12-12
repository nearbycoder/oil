# Trace a tide gauge reading

The gauge reads 18 mm against a reference level of 25 mm. Run the
[program](main.oil) to get `pier -7 mm`. Where did the negative value
come from? Resolve a sample at the subtraction and follow the two calls
back to `main`.

[The imported module](gauge.oil) stores a station label and a signed
reading in `Sample<T>`. Here `T` is `bytes`. The measurement and the
reference are each `i64[-1000..=1000]`, so their difference fits in
`i64[-2000..=2000]`. The compiler checks the unused `above` helper too.
[`--reachable`](../../tests/reachable/) omits it from the image and map.

## Build and resolve the sample

Start at the repository root in Bash on Linux x64 or ARM64 with Python 3.
Use a fresh directory on an executable filesystem. Keep the example
directory as the working directory through the lookup.

```bash
set -euo pipefail
cd bootstrap/examples/stack-trace
case $(uname -m) in
    x86_64) host=linux-x64 ;;
    aarch64) host=linux-arm64 ;;
esac
out=$(mktemp -d)
"../../seeds/oil-$host" build ../../oil.oil -o "$out/oil" --target "$host"
../../tools/oaddr/build.sh "$out/oaddr" "$host"
"$out/oil" build --reachable --map "$out/gauge.map" main.oil -o "$out/gauge" --target "$host"
files=(--image "$out/gauge" --source main.oil --source gauge.oil)
"$out/oaddr" "${files[@]}" --snapshot "$out/gauge.map" > "$out/stamp"
"$out/gauge"
```

Save the snapshot with the trusted build. It binds the executable, map
and both source files. List every input in map order with the exact
compiled paths, including `gauge.oil` loaded by `use gauge;`. Recomputing
a stamp after an edit would lose the check against the original build.

```bash
reader=("$out/oaddr" "${files[@]}" --expect "$(cat "$out/stamp")")
"${reader[@]}" --functions "$out/gauge.map" |
    python3 -IB frames.py "$out/gauge" > "$out/stack"
cat "$out/stack"
"${reader[@]}" --stack "$out/stack" "$out/gauge.map"
"${reader[@]}" --stack - --json "$out/gauge.map" < "$out/stack" | python3 -m json.tool
```

The file and pipe forms take the same frames. In the JSON report, use
`location.fileIndex` to find each path in `files`. The checked snapshot
also lets [oaddr](../../tools/oaddr/) include `location.text`.

| Input kind | Function | Statement location | Source |
| --- | --- | --- | --- |
| `pc` | `height` | `gauge.oil:4:5` | `sample.mm - datum` |
| `return` | `report` | `main.oil:5:5` | `let delta = height(sample, 25);` |
| `return` | `main` | `main.oil:12:5` | `report();` |

## Where the addresses come from

The stack is **synthetic**. The program exits normally. [frames.py](frames.py)
reconstructs a sample from instructions in the just-built ELF. It uses
the checked function ranges and looks for one subtraction in `height`,
one direct call from `report` to `height` and one from `main` to `report`.
It never uses statement locations to choose the addresses.

The PC is the address of the subtraction. Each saved return is the address
immediately after a call, five bytes past an x64 `call rel32` or four past
an ARM64 `bl`. Keep the raw return in the file. The reader subtracts one
byte for the lookup, so the last frame lands on `report();`. Look up that
same address as a PC to see the next statement on line 13 instead.

```bash
tail -n 1 "$out/stack" | sed 's/^return /pc /' |
    "${reader[@]}" --stack - "$out/gauge.map"
```

The byte patterns depend on this program and the current Linux code
generator. They can change with the compiler. The helper rejects absent
or ambiguous matches. It does no general disassembly or stack walking.
For an actual incident, supply PCs and saved returns collected by a
debugger or recorder from the matching build.

## Compare with a live stop on Linux x64

With GDB and permission to debug a child process, use the sample PC
as a breakpoint. At this instruction the Oil x64 prologue has saved
the caller's frame pointer at `$rbp` and the return address eight bytes
above it. Follow that pointer once to get the next return address.

```bash
pc=$(awk 'NR == 1 { print $2 }' "$out/stack")
DEBUGINFOD_URLS= gdb -nx -q -batch -iex 'set auto-load off' \
    -ex 'set disable-randomization off' -ex "break *$pc" -ex run \
    -ex 'printf "pc %#lx\nreturn %#lx\nreturn %#lx\n", $pc, *(long*)($rbp+8), *(long*)(*(long*)$rbp+8)' \
    -ex continue "$out/gauge" | grep -E '^(pc|return) 0x' > "$out/live"
cmp "$out/stack" "$out/live"
"${reader[@]}" --stack "$out/live" "$out/gauge.map"
```

Here GDB reads the stopped program's PC and two saved addresses. The
comparison should be silent. This particular frame layout applies to
the current x64 build after the prologue.

## Verification

Run `python3 -IB bootstrap/examples/stack-trace/verify.py` from the repository
root. It builds both targets in temporary directories and runs host binaries.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to an absolute path to a
QEMU user-mode emulator to run the other compiler, reader and program.
The verifier compares each target's images, maps and reader output across
CPUs. For each configured emulator it also checks a single-instruction
execution log for both call transfers, the subtraction and both return
destinations in order. Set both variables to check both execution logs.

The tests exercise three ways a plausible trace can go wrong.

* **Wrong image.** The full build prints the same answer but contains
  `above`. Using it with the smaller build's map exits 2 with empty stdout.
* **Stale map or source.** Moving the subtraction two columns right while
  removing two spaces around `-` produces identical executable bytes. The
  old map passes `--image` and reports column 7. The saved `--expect` value
  rejects that map and also catches a same-length edit to `above` alone.
* **Missing frames.** Substituting the synthetic `pc 0` for the middle
  row yields `mapped: false`, keeps both neighbors and exits 1. Omitting
  the row entirely yields just two matches and exits 0. An empty stack
  or a final `return 0` exits 2 without a partial report.
