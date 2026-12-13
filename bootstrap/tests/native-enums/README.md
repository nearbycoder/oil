# Native generic enums

The Linux and Apple silicon compilers check generic enum declarations,
constructors and patterns directly in the original files. This example
uses a return type to select `Reading<u64>` even when the sensor is offline.

```oil
enum Reading<T> { Value(T), Fault(bytes), Missing }

fn read(online: bool) -> Reading<u64> {
    if online { Reading.Value(42) } else { Reading.Missing }
}

fn main() -> unit needs { stdout } {
    match read(true) {
        Reading.Value(n) if n > 0 { print(n) }
        Reading.Missing { print("offline") }
        _ { print("no positive reading") }
    }
}
```

[The complete sensor example](../../tools/oenum/example.oil) also infers
`Reading<bool>` from a constructor. On Linux x64, run from the repository
root after verifying the seed against [SHA256SUMS](../../SHA256SUMS).

```sh
(
  set -eu
  oil=bootstrap/seeds/oil-linux-x64
  source=bootstrap/tools/oenum/example.oil
  out=$(mktemp -d)
  trap 'rm -rf "$out"' EXIT
  "$oil" check --json --all --checked "$source"
  "$oil" build --checked "$source" -o "$out/sensor" --target linux-x64
  "$out/sensor"
)
```

The output is

```text
42
offline
no data
ready
```

## Choosing an instance

- Declare one to four distinct uppercase type parameters. Each must
  appear as the entire payload of at least one variant. Each enum has
  one to eight uppercase variants. A variant can have a fixed payload,
  a parameter, or no payload. Omit parentheses on a payload-free tag
  in the declaration, constructor and pattern, including ordinary enums.
- Use `u64`, `bool`, `bytes`, `slice` or a declared nongeneric record as
  an argument. A fixed record payload must precede the enum declaration.
  Nested enums, generic records, type variables as arguments and borrowed
  slice payloads are unsupported.
- Give every argument in annotations. A function return, local type,
  call parameter, typed `ok` or `err`, fold accumulator or earlier branch
  can determine the instance. Without this context, `Reading.Value(true)`
  infers `Reading<bool>` from its one payload. A fixed payload or an empty
  variant leaves `T` unknown. Write `Reading<bytes>.Missing` or
  `let r: Reading<bytes> = Reading.Missing;`.
- A [two-parameter choice](pass/imports/readings.oil) can swap its
  arguments across a match. Write `Choice<Step, bytes>.Left(Step(6))`
  when the surrounding expression supplies no type. Patterns get their
  types from the subject. An explicit pattern must name that exact
  instance. Both `.` and `::` qualify variants. Guards can repeat a tag
  until an unconditional arm or final wildcard covers it.

## Layout and checks

A declaration and each distinct ordered instance use one slot apiece
in the shared table of 256 records and enums. Repeated references to the
same instance reuse its slot. There are no generated source identifiers.

A tag uses one word and reserves space for the widest payload, with a
minimum of one payload word even for an enum of empty tags. A record can
use up to seven payload words, or six inside a result. [The layout
example](pass/layout.oil) passes two eight-word values and uses `try`
with different success and error instances. [The slice example](pass/slices.oil)
keeps a four-byte borrow live through a write to the first disjoint byte.

Run `bootstrap/tests/native-enums/verify.sh [SEEDS_DIRECTORY]`. The
default directory is `bootstrap/seeds`. On Linux, set `QEMU_AARCH64`
or `QEMU_X86_64` to run the other compiler and its executables as well.
Use `--both` to require both Linux hosts. On Apple silicon the verifier
uses the native macOS compiler.

[The verifier](verify.py) runs `--checked` on the examples and compares
all 256 ordered scalar substitutions with concrete enums, split across
two programs to stay within the table limit. It compares image bytes
per target, executes each host's programs and checks source positions
and exit status for [invalid programs](cases.py). It also verifies
`check --json --detail` argument spans and type names.
