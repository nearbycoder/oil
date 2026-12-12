# Generic records across bootstrap targets

Run from the repository root on Linux x64 or ARM64 with Python 3.9+.
For full execution on x64, install Node, QEMU and Wine or supply their
paths as shown below. On ARM64 use `QEMU_X86_64` for Linux x64.

```sh
python3 -IB bootstrap/tests/generic-cross/verify.py
QEMU_AARCH64=/usr/bin/qemu-aarch64 WINE=/usr/bin/wine \
    python3 -IB bootstrap/tests/generic-cross/verify.py --require-all
```

Use `--only linux`, `--only macos`, `--only wasm` or `--only pe` for
one compiler family. **Use `--require-all` to gate integration.** It
requires every selected target to run every generic program and control.
The default run reports missing runners as **built only** and reports
each valid generic program rejected by PE or Wasm as a coverage gap.
It still tests every supported program. A missing generic feature on
Linux or Darwin, a failing control, a compiler crash, a wrong image,
a failed execution or a diagnostic mismatch always fails the run.

The runner builds compilers from the checkout in temporary storage.
Linux runs each CPU's compiler and ELF outputs when possible. Darwin
runs the rebuilt Mach-O compiler and programs through the
[Linux ARM64 adapter](../../targets/macos/verify_shared.py). Without
the other CPU's emulator the runner uses cross-compilation where needed.
[Node](../portable/run.mjs) runs standalone and runtime Wasm. The
[PE verifier](../../targets/windows/verify.py) checks Windows x64 images
and Wine runs them in a temporary prefix. The adapter and Wine provide
local execution coverage. Native macOS and Windows runs remain separate.

## What the suite checks

Every [generated concrete control](cases.py) must compile. Each generic
program must produce the same image bytes as its control on that target.
Both executions must exit zero with the independently expected stdout
and empty program stderr.

* [Scalar pairs](scalar.oil) exchange two words and preserve the original.
  A second declaration has identical fields and a distinct nominal type.
* [A single optional field](box.oil) gets its type from a present value,
  a projection, a branch, a return, a parameter, a binding or an update.
  Empty bytes print as `[]` and absence prints as `-`.
* [A shared parameter](mixed.oil) links an option and a plain field in
  either order. The `TFB` trace checks the two overrides and the base
  each run once in written order, even when replacing both fields.
* The [matrix](cases.py) instantiates one eight-word record with all nine
  ordered pairs of `u64`, `bool` and `bytes` option payloads. The control
  uses nine concrete declarations. Each merge fills 16 argument words,
  copies projected options and preserves the two scalar neighbors.
  Output covers every field of the result and both original arguments.

The 13 invalid substitutions each change a passing generic source.
They cover nominal identity, parameter order, repeated parameters,
incomplete inference, invalid option payloads, bindings and update bases.
Only targets that compile the corresponding generic program get credit
for a rejection. Each failed build must exit 2, leave no image, emit no
stdout and give the expected message and byte location. Linux, Darwin and
PE must agree with their JSON checks. In [cases.py](cases.py), `@` marks
the diagnostic and `~` marks the Wasm location when it points to the
offending argument instead of the call.
