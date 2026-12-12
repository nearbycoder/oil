# Carry test coverage through a repair and rename

Run from the repository root with Bash, Python 3, Git and an executable
temporary directory.

```sh
bootstrap/tests/agent-handoff/verify.sh
QEMU_AARCH64=/absolute/path/to/qemu-aarch64 bootstrap/tests/agent-handoff/verify.sh --both
```

On Linux ARM64 set `QEMU_X86_64` instead. The verifier runs the local
host and any configured Linux guest. `--both` requires both Linux hosts.
Temporary launchers run the guest seed, helpers and test runners under
QEMU. The two hosts must produce identical diffs and final suite reports.

The [verifier](verify.py) works on copies of the [stock counter](../../examples/project/).
It saves a passing three-test report with `--must-use --strict-borrows`,
adds a vendor test and breaks a call. [oheal](../../tools/oheal/) uses the
saved baseline for diagnosis and repair. Changing even the report's
whitespace invalidates the diagnosis. The passing `after` report now
protects all four tests.

On the applied repair, [oagent](../../tools/oagent/) selects two tests
for `receipt` and guards its rename to `issue_receipt`. Each patch is
checked by digest, applied to a fresh copy and compared with the expected
sources and regenerated lock. The verifier runs the two selected tests,
then the full [oproject](../../tools/oproject/) suite with the four-test
baseline and both compiler checks. It also checks the rebuilt program's
digest and output.

Two edits show why the full report matters. A false vendor assertion
passes the focused run but fails the full run with `E081`. A replacement
test keeps the count at four and passes against the original baseline.
The repaired baseline catches the missing name in both oproject and oheal.
Oagent guards its own before and after suites. It takes no external
baseline or strict flags, so the separate guarded run is essential.
