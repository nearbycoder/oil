# Generic option fields on Linux

A record can use a type parameter solely as the payload of an option.
The constructor infers the parameter from a present value or from a typed
option, including a projection. An update keeps the base's type even when
it clears the only field.

```oil
record Box<T>(item: option<T>);

fn empty() -> Box<bool> { Box(none) }

fn main() -> unit needs { stdout } {
    let first = Box(some("ready"));
    let next = Box(item: none, ..first);
    let count: Box<u64> = Box(none);
    match next.item { some(s) { print(s) } none { print("empty") } };
    match first.item { some(s) { print(s) } none { print("empty") } }
}
```

This prints `empty` and then `ready`. The [box example](pass/box.oil)
also distinguishes absence from `false`, zero and empty bytes.

## Inference and limits

* A parameter used by an option must resolve to `u64`, `bool` or `bytes`.
  This restriction also applies to a plain field sharing the parameter.
  [Independent parameters](pass/updates.oil) can still carry a slice or
  a generic function's type variable.
* A return type, function parameter or local annotation such as `Box<bool>`
  supplies context for `Box(none)`. A field sharing the parameter can bind
  it before or after `none`. In an [option field expression](pass/inference.oil),
  an `if` or `match` arm yielding a typed option can resolve another arm's
  `none`. A fold starting at `none` needs its type before checking the body.
* An isolated `let x = Box(none);` has no payload type. Supply a record
  annotation. An unconstrained `Box<T>` parameter in a generic function,
  standalone `option<T>` annotations, nested options and generic records
  inside enum or result payloads remain unsupported.
* Each option uses the same payload and tag words as a
  [concrete option field](../record-options/). The limits remain eight
  words per record, 16 parameter words and 64 local slots.

## Verification

Run from the repository root with Python 3 and Bash. The default command
builds current compiler sources using the native seed and compares each
self-rebuild byte for byte. An optional directory selects staged
`oil-linux-x64` and `oil-linux-arm64` compilers instead.

```sh
bootstrap/tests/generic-options/verify.sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 bootstrap/tests/generic-options/verify.sh --both
```

On ARM64 set `QEMU_X86_64` for x64 execution. Each host builds both targets
and executes its own output. With both hosts the runner also compares
images across compilers. It checks exact stdout, compares ordinary builds
with `--must-use --strict-borrows`, and requires [invalid inputs](errors.py)
to leave no executable or map.

The [matrix](verify.py) uses the last nominal descriptor for all 81 ordered
substitutions of four optional parameters. The equivalent program with 81
concrete record declarations must generate identical executables. Each
call fills the 16 parameter words and its callee fills all 64 local slots.
