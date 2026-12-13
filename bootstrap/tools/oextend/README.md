# Try the Oil source extensions together

On Linux x64 or ARM64, the [oextend](oextend) command translates source,
checks the generated Oil with the matching checkout compiler and optionally
builds or runs it. These extensions are opt-in. The Linux development
seeds also support [collection loops](../../tests/native-iteration/visits.oil)
directly. This driver still expands them before the other transformations.
The build-time passes require Python 3.8+. The executable uses no Python
runtime.

From the repository root, run the [readings example](readings.oil).

```sh
d=bootstrap/tools/oextend
"$d/oextend" run "$d/readings.oil"
```

```text
Reading 41
No reading
Reading 43
Released 3 slots
```

The middle iteration returns an error through `try`. Its cleanup runs
before the next acquisition. Leaving out the cleanup would keep the slot
busy and lose the last reading.

## Inspect or cross-compile

```sh
set -eu
d=bootstrap/tools/oextend
out=$(mktemp -d)
"$d/oextend" check "$d/readings.oil"
"$d/oextend" lower "$d/readings.oil" -o "$out/src"
cat "$out/src/build.json"
"$d/oextend" build "$d/readings.oil" -o "$out/readings"
"$out/readings"
"$d/oextend" build "$d/readings.oil" -o "$out/arm" --target linux-arm64
```

All modes check with `--json --all --checked` before publication or
execution. Both build paths also compile with `--checked`. The final
`--target` option is available on `build` for either Linux CPU.
`run` runs a temporary host executable in the caller's directory. Use
trusted inputs. Any program effects are real.

Pass all source paths in compiler order. Each basename must be unique,
begin with an ASCII letter, digit or underscore, and contain only those
characters, dots and hyphens before the `.oil` extension. Inputs are
copied into one private directory. Only the explicitly supplied files
are available there. Keep the originals stable during copying.

1. [osyntax](../osyntax/) expands collection loops and interpolation.
   Interpolating into `print` writes output directly. To keep formatted
   text as a value, use the fallible `format` form with scratch space.
2. [ospace](../ospace/) assigns disjoint named byte and cell ranges
   across the listed files. Reserve raw library ranges explicitly.
3. [oenum](../oenum/) specializes generic enum declarations for concrete
   types. Generic function specialization has separate restrictions.
4. [oscope](../oscope/) expands `on_exit` for supported block exits
   and fallible bindings. Handlers return `unit`. A trap or killed
   process can bypass cleanup.

`lower` writes separate source files and a deterministic `build.json`
to a new directory. It records the ordered source and output hashes,
compiler hash, check flags and workspace layout. Layout offsets refer to
the input of the workspace pass, after syntax expansion. Native compiler
locations refer to the final generated files. Check for name conflicts
across files and review the generated source before integrating it.

## Find the error in the original source

Try a quoted integer in an interpolation expression on Linux x64 or
ARM64. The check should fail and print a JSON report.

```sh
work=$(mktemp -d)
cat > "$work/app.oil" <<'OIL'
fn main() -> unit needs { stdout } {
    for n in [1, 2] { print(f"sum {wrap_add(n, "41")}") }
}
OIL
bootstrap/tools/oextend/oextend check "$work/app.oil"
```

Read `diagnostics[0].source` for the call in the original file and
`diagnostics[0].detail.source` for the quoted argument. The proposed
`suggestion` replaces `"41"` with `41`. Compare the indicated file's
SHA-256 and the exact `expected` bytes before editing. Review the
change, then check and test the program again.

- A failed native check retains the `oil.check.v1` fields and exit status.
  Each diagnostic's outer `byte`, `combinedByte`, `line` and `column` still
  address generated Oil. A located pass failure keeps its stderr and adds
  an `oil.extend.error.v1` report on stdout. Its `code` names the pass and
  its outer location addresses the input to that pass.
- The nested `source` includes the original path, SHA-256, zero-based file
  byte offset, one-based line and byte column. Only LF starts another
  line. For generated instructions, `generatedBy` names the pass and the
  location points to the originating construct. For example, a missing
  stdout effect on a generated write points to the interpolated print.
  A cleanup call copied to a `try` error branch points to the handler
  at its `on_exit` registration.
- For a single invalid call the driver also checks with
  `--json --detail --checked` and includes argument and declaration
  locations when available. A contiguous copied span has an exclusive
  `endByte`. The driver replays the completed transformations on the
  frozen inputs and verifies the emitted bytes against each intermediate
  file. If the replay fails or no file location exists, use the original
  diagnostic. No source location is inferred from similar text.
- A single error can have a `suggestion` to double a literal closing brace
  or unquote a boolean or canonical unsigned integer argument that fits
  its parameter type. A proposal must pass all four transformations and
  the full `--json --all --checked` check on a private copy. The driver
  never applies the edit to your files, builds the candidate or runs it.
  A passing check cannot establish that the change is what you intended.

## Verification

Run [verify.sh](verify.sh) to test both single-file and split inputs,
determinism, refused outputs, source locations across all four passes,
checked edit suggestions and image equality with direct compilation.
Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to execute both targets.
