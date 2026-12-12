# Recursive call traces

Run `oil check --json --detail app.oil` with a compiler built from
[oil.oil](../../oil.oil). For example, save this program as `app.oil`.

```oil
fn main()->unit{start()}
fn start()->unit{again()}
fn again()->unit{start()}
```

The checker exits 2 with one `oil.check.v1` JSON line. Its diagnostic has
code `call.cycle` and message `recursive call cycle`. The primary span
selects `start` on line 3. The `cycle` array contains two edges in order,
`start` calling `again` and `again` calling `start`. The call from `main`
only leads into the cycle and is omitted.

Each edge has these fields. The diagnostic repeats the final edge's
fields so a client can highlight the closing call directly.

| Field | Meaning |
| --- | --- |
| `caller`, `callee` | Names of the source and target functions |
| `kind` | `call` for a direct call, `callback` for a named callback argument, or `defer`, `and_then`, `recover` for a handler |
| `file`, `byte`, `endByte` | File path and zero-based, half-open byte range of the referenced name |
| `combinedByte` | Zero-based start across explicit files followed by imports in discovery order, with one byte between files |
| `line`, `column` | One-based position in the file, counting UTF-8 bytes for columns |
| `declaration` | The same six location fields for the callee's name at its definition |

The trace follows the first cycle found during dependency ordering,
including dependencies in unused functions and unexecuted plans. Direct
recursion produces one edge. An overlapping cycle may have a shorter
path. The checker stops at the same closing reference as ordinary
`check --json`. Plain `check`, `build`, `check --json` and `check --json --all`
keep their previous diagnostics. Import cycles are separate errors.
A Linux `build --reachable` still checks cycles in unused functions
and rejects them before opening the executable or map.

## Verification

Run `bootstrap/tests/cycle-trace/verify.sh` on Linux with Python 3. It
builds temporary compilers. An optional directory argument selects staged
`oil-linux-x64` and `oil-linux-arm64` binaries. Set `QEMU_AARCH64` on x64
or `QEMU_X86_64` on ARM64 to exercise both compilers.

The [tests](verify.py) check every edge and declaration in a cycle that
fills the 4 MiB input, 1,048,576 token slots and 16,384 function slots
including builtins. Another cycle spans all 2,047 imports of an entry
file. Trace length has no separate cap, so the JSON line can be large.
Only a fatal detailed cycle reuses the ordering table and image buffer
for the trace and source positions.
