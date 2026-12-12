# Import diamonds and source locations

The [eight-file program](diamond/main.oil) prints `2`, `42` and `40` on
separate lines. Each layer shares its dependencies with the other branch.
Repeated names in the table are repeated `use` directives.

| Source | Imports in source order |
| --- | --- |
| [main](diamond/main.oil) | lower, upper, lower |
| [lower](diamond/lower.oil) | sample, inspect |
| [upper](diamond/upper.oil) | inspect, sample, inspect |
| [sample](diamond/sample.oil) | reading, window |
| [inspect](diamond/inspect.oil) | window, reading |
| [reading](diamond/reading.oil) | limits |
| [window](diamond/window.oil) | limits |
| [limits](diamond/limits.oil) | none |

`Reading.value` has type `u8[LOW..=HIGH]`. The `value` parameter of `sample`
and the return of `inspect` use `LIMIT`, calculated as `LOW + (HIGH - LOW)`.
The compiler must establish that both intervals agree across all files.
Changing only `LOW` from 2 to 3 in a temporary copy changes the output to
`3`, `63` and `60`.

## Verification

Run from the repository root on Linux with Bash and Python 3.

```sh
bootstrap/tests/module-graph/verify.sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 bootstrap/tests/module-graph/verify.sh bootstrap/seeds
```

By default the script builds compiler stages from [oil.oil](../../oil.oil).
An optional directory argument selects existing `oil-linux-x64` and
`oil-linux-arm64` compilers. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64`
on ARM64 to run both. Each compiler builds both Linux targets. The script
runs each host's native output and compares executable bytes per target.

The tests cover three behaviors.

* **Shared dependencies.** The compiler visits each imported path once.
  An identical explicit input can satisfy an import in either order.
  Repeating an import-only root on the command line contributes that
  fragment twice to the byte and token counts. It still yields a single
  copy of the imported declarations. Each build must match a flat program
  in the expected dependency-first order.
* **Diagnostic coordinates.** Explicit inputs come first in the combined
  source, followed by dependencies in discovery order. Each separator adds
  one byte. The suite checks the file, byte, combined byte, line and column
  for bad arguments, record fields and constants. It uses CRLF and a
  multibyte tag before a bad argument. Detailed type errors must also point
  to the correct argument span and parameter declaration. Rejected builds
  must leave both the executable and the source map absent.
* **Explicit fragments.** Without imports, twelve command-line inputs split
  constants, a record, an enum, function signatures and a call. Their check
  report and executable must match the same bytes joined with newlines.

See the [sibling import tests](../imports/) for path resolution, cycles
and delimiter checks.
