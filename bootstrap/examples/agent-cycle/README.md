# Repair a locked mixer preset

The mixer should start muted at level 42. Its [startup call](project/src/main.oil)
passes `"42"` and `"true"` to [volume_byte](project/vendor/volume.oil),
which expects a `u8` and a `bool`. The [lock](project/Oil.lock) deliberately
matches the broken source. A correct repair removes four quote characters
and updates one lock entry. The mute bit adds 128, so the program must
read back 170 from a one-byte packet.

## Run the cycle

From the repository root on Linux x64 or ARM64, use Bash, Python 3, Git
and the checked-in seeds. Choose an executable temporary filesystem.

```bash
set -euo pipefail
example=bootstrap/examples/agent-cycle
tmp=$(mktemp -d)
run="$tmp/cycle"
python3 -IB "$example/run.py" "$run" | tee "$tmp/result.json"
cmp "$example/expected.json" "$tmp/result.json"
```

Success exits 0 and prints exactly one LF-terminated JSON object.

```json
{"status":"accepted","drift":"snapshot","rollback":"E081","edits":["unquote.bool","unquote.u8"],"strict":["--must-use","--strict-borrows"],"publicNeeds":"pure","passed":3,"output":{"volumeByte":170}}
```

The directory argument must be new. Omit it for a disposable run. An
unexpected failure exits nonzero without printing an acceptance record.
With the directory above, inspect the patch and repeat the checks on the
accepted files.

```bash
cat "$run/repair.diff"
case "$(uname -m)" in
    x86_64) seed="$PWD/bootstrap/seeds/oil-linux-x64" ;;
    aarch64) seed="$PWD/bootstrap/seeds/oil-linux-arm64" ;;
esac
(
    cd "$run/accepted"
    sha256sum -c Oil.lock
    "$seed" check --must-use --strict-borrows --json vendor/volume.oil src/main.oil
)
"$run/ovis" check --public-needs pure "$run/accepted"
bootstrap/tools/oproject/oproject test "$run/accepted" --locked --timeout 5 \
    --baseline "$run/baseline.json"
"$run/mixer"
```

The last command prints `{"volumeByte":170}`. The checked-in project stays
broken so the same exercise can run again.

## Follow the evidence

[run.py](run.py) saves the original tool reports next to the candidate.
The following steps explain what to look for under `$run`.

1. **Diagnose.** [oheal](../../tools/oheal/) reports `repairable` in
   `diagnosis.json`. Follow `diagnosis.remaining.diagnostics[0]` to see
   `call.type` at the `muted` argument and the declaration in the audio
   package. Pass the **top-level** `snapshot` to `oheal repair` with `--snapshot`.
   It binds the toolchain as well as the locked input.
2. **Reject drift.** In a copy named `changed`, change `"42"` to `"43"`
   and regenerate its lock. The old snapshot now fails at stage
   `snapshot` in `drift.json`, even though the new lock is valid.
3. **Check rollback.** Diagnose that copy again. Repairing with its fresh
   token produces a compilable candidate that would yield 171. In
   `rollback.json`, `after.suite` shows two passes and `E081` at
   `test_startup`. Both rejected repairs exit 2, leave the changed input
   byte-for-byte intact and publish no patch.
4. **Review the original repair.** Give the original snapshot a budget of
   two edits. Compare the SHA-256 of `repair.diff` with `patchSha256`
   in `repair.json`. Replay the two `fix.patch` byte ranges in descending
   order. Run `git apply --check`, apply to a fresh copy and compare every
   file with the expected call change and an independently regenerated lock.
5. **Check the candidate.** The seed checks both files in dependency order
   with [`--must-use`](../../tests/must-use/) and
   [`--strict-borrows`](../../tests/exclusive/). In `preview`, `try`
   propagates a failed write before the read-only borrow begins.
   [ovis](../../tools/ovis/) checks the locked project with
   `--public-needs pure`. Only `volume_byte` is exported. The private
   functions can use `native` and `stdout`. See `strict.json` and
   `visibility.json`.
6. **Accept.** The original cannot compile, so `baseline.json` comes from
   the passing `after` report. [oproject](../../tools/oproject/) reruns
   all three locked tests on the applied patch with that baseline and a
   five-second suite timeout. The script compares membership and every
   result in `tests.json`, builds with both strict flags, runs the mixer
   and checks the exact output. Only then does it rename the reviewed
   copy to `accepted`.

## Verification and limits

Run `bootstrap/examples/agent-cycle/verify.sh`. Four more copies pass
the repair tests but fail acceptance when a write result is dropped, a
borrow starts before the write, the library export is hidden or the
native helper becomes public. Set `QEMU_AARCH64` on x64 or `QEMU_X86_64`
on ARM64 to the absolute path of a user-mode emulator to run both Linux
seeds, helpers, suites and applications. The verifier compares patches,
accepted trees and both target images across seeds.

Use trusted, stable trees. The example runs native code without a sandbox.
Its review is specific to this call and these files. The visibility check
covers exported signatures, and the borrow check tracks known slice
origins. Neither enforces runtime permissions.
