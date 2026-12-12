# Private functions

[left.oil](left.oil) and [right.oil](right.oil) each pass their own
`private fn adjust` to the same shared callback receiver. Each callback
calls a local generic `pick`. [main.oil](main.oil) prints `22` and `42`.
The word `private` also works as a function, parameter and local name.

Run from the repository root with Bash and Python 3.

```sh
bootstrap/tests/private-functions/verify.sh
QEMU_AARCH64=/usr/bin/qemu-aarch64 bootstrap/tests/private-functions/verify.sh bootstrap/seeds
```

The optional directory selects staged compilers in place of `bootstrap/seeds`.
Set `QEMU_AARCH64` on Linux x64 or `QEMU_X86_64` on Linux ARM64 to run both.
The suite checks imports, explicit input order, ordinary and `--reachable`
builds, name collisions, split declarations, model callbacks and source
locations in `check --json --all`.
