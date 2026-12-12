# Pure callback parameters

A function can call a named parameter with a fixed signature. Pass the bare
name of a pure Oil function, or forward a callback parameter with the same
signature. See [apply.oil](apply.oil) for composition and [mixed.oil](mixed.oil)
for callbacks alongside a type variable, a typed result and a narrow integer.

```oil
fn apply(f: fn(u64) -> u64, x: u64) -> u64 { f(x) }
fn increment(x: u64) -> u64 { wrap_add(x, 1) }

fn main() -> unit needs { stdout } {
    print(apply(increment, 41))
}
```

The compiler checks the target before emitting its PC-relative address.
Each callback uses one ordinary argument slot. A call checks the argument
types and count, evaluates operands left to right, then loads the target
from the saved frame and calls it with the ordinary stack convention.
Each receiver has a single body shared by all its callers.

## Prototype limits

- A signature accepts zero to sixteen `u64`, `bool`, `bytes` or ordinary
  `slice` arguments. The return type can also be `unit`. Callback positions
  use the same 8,192-entry parameter table as nominal types and generics.
  The receiver's usual argument, local and nesting limits still apply.
- Targets must be concrete user functions with no required effects and
  unrestricted parameters. Wrap a builtin or intrinsic in a pure Oil function
  to pass it as a callback. Signatures exclude borrowed slices, products,
  type variables and nested callbacks. A narrower integer return can widen to `u64`.
  Calls through the parameter assume the full declared range. The receiver
  and expressions evaluating its operands retain their own effect checks.
- [Strict borrowing](../exclusive/) treats ordinary slice arguments as
  mutable parameters. When an indirect call returns a slice, the caller
  conservatively tracks every slice argument as a possible source.
- Function types appear only as parameters of unexported functions. Use a
  callback by calling it or forwarding it directly. There are no closures,
  conditional target expressions, local aliases, stored or returned
  callbacks, integer conversions or deferred callback handlers.
- Forward references participate in cycle detection. To prevent indirect
  re-entry, a named target cannot itself depend on a callback-taking
  function, even through a helper or an unused deferred handler. This
  conservative rule also excludes some acyclic compositions. Compose by
  passing several callbacks to a receiver instead.

## Verification

From the repository root on Linux x64 or ARM64, run

```sh
python3 -IB bootstrap/tests/callbacks/verify.py
QEMU_AARCH64=/usr/bin/qemu-aarch64 python3 -IB bootstrap/tests/callbacks/verify.py
```

By default the runner builds temporary Linux compiler stages from
[oil.oil](../../oil.oil) with the host seed. To test existing stages, pass
a directory containing `oil-linux-x64` and `oil-linux-arm64`. Both targets
are always built. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64` on ARM64 to
execute both architectures and compare both compilers' images per target.

The suite checks exact diagnostics and verifies that rejected builds leave
no output. It exercises multi-file ordering, shadowed names, a target over
1 MiB away, sixteen-argument calls, multiword parameters, deferred recovery
and [two callback calls per iteration](stack.oil) in a million-iteration fold.
