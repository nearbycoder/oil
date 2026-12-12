# Generic option fields and workspace loans on Apple silicon

From the repository root, run the focused verifier with Python 3.

```sh
python3 -IB bootstrap/tests/darwin-spans/verify.py
```

On Linux x64, set `QEMU_AARCH64` if `qemu-aarch64` is outside PATH.
Linux ARM64 runs the adapter directly. The verifier rebuilds both compilers
in temporary storage and runs the Mach-O compiler and its programs through
the [Linux adapter](../../targets/macos/verify_shared.py). It compares
reports with Linux, allowing for target-specific token slots and image
sizes. Each successful build must match its reported size.

On Apple silicon the same command rebuilds and runs the native compiler.
For a standalone replay, copy just [verify.py](verify.py) and the executable
`oil-macos` from a trusted [rebuild](../../targets/macos/rebuild.sh) to
one directory on the Mac. Run this command there.

```sh
python3 -IB verify.py ./oil-macos
```

The Mac checks signatures with `codesign` and uses the same fixed output
and diagnostic expectations. Each rejection checks the file, UTF-8 byte
offset, combined offset, line and byte column. The build must exit 2
with the expected stderr, empty stdout and no executable. Each overlap
also runs without `--strict-borrows` to show the changed bytes through
the live loan.
