# Try the Oil source extensions together

On Linux x64 or ARM64, the [oextend](oextend) command translates source,
checks the generated Oil with the matching checkout compiler and optionally
builds or runs it. These extensions are opt-in. The native seeds, project
tools and browser compilers take ordinary Oil as input. The build-time
passes require Python 3. The executable uses no Python runtime.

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

Run [verify.sh](verify.sh) to test both single-file and split inputs,
determinism, refused outputs, error handling and image equality with
direct compilation. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64
to execute both targets.
