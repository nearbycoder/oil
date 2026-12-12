# Darwin file I/O faults on Linux

Run from the repository root with Python 3. On Linux x64, install
`qemu-aarch64` on PATH or set `QEMU_AARCH64` to its absolute path.
Linux ARM64 executes the probe directly.

```sh
python3 -IB bootstrap/targets/macos/tests/faults/run.py
```

The default command uses [rebuild.sh](../../rebuild.sh) in a temporary
directory. To test an existing Linux cross-compiler instead, pass its
path as the only argument. The suite requires neither a Mac nor an SDK.

The [probe](probe.oil) uses the emitted ARM64 runtime. The shared
[test launcher](../../verify_shared.py) validates its signed Mach-O image
and runs the instructions inside a disposable Linux executable. A test
hook replaces each Darwin syscall instruction with a branch that logs the
call and consumes a scripted reply. Positive transfers move real bytes
through stdin and stdout. Opens, descriptor changes and closes are simulated.

Each case checks the exact call order, arguments, exit status and payload.
This catches missed retries, duplicate closes, zero-progress writes,
short transfers, EOF at and before capacity, overflow and a close failure
masking the original error. Keep the [native suite](../io/) for actual
filesystem permissions and Darwin syscall behavior.
