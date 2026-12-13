# Migrate a humidity logger

The [locked logger](logger/) is a second technical edit for
[RC-3](../../../docs/oil-0.3.json), written after the
[transit change](../../examples/transit/). It exercises the existing
migration tools on a new application. The project, policy and oracle are
public regression fixtures. This replay measures neither model performance
nor success on private tasks.

## Reproduce the check

Use Linux x64, Python 3.8+, Git, Bash and the checkout's
[project tools](../../tools/oproject/) with executable temporary storage.
Run from the root of a trusted checkout. The verifier runs compiled code.
All edits take place on disposable copies.

```sh
python3 -IB bootstrap/tests/release-edit/verify.py
```

For a release rehearsal use an isolated [Pages stage](../../../scripts/pages.sh)
for this Git revision. The [offline install instructions](../install-03/)
also show how to stage only the downloads and manifests. Set
`QEMU_AARCH64` to an executable path to additionally run cross-built Linux
ARM64 commands under emulation. The migration tools and project tests run
on the x64 host in either case.

```sh
work=$(mktemp -d)
python3 -IB bootstrap/tests/release-edit/verify.py \
  --pages "$pages" --record "$work/edit.json"
python3 -c 'import json,sys; print(json.load(sys.stdin)["plan"]["diff"])' < "$work/edit.json"
```

The verifier checks the seed against `bootstrap/SHA256SUMS`. With `--pages`
it also checks the staged Oil manifest revision, target, size, SHA-256 and
byte equality of the staged x64 compiler with the checkout seed. It uses
that seed and checkout tools throughout. Offline installation of other
downloads is covered separately by [DIST-3](../install-03/).

`--record` requires a fresh path. The `oil.release-edit.v1` receipt includes
the Git revision, optional manifest digest, full plan with compiler hash
and flags, both lock texts, test identities, receipts for the forward
and reverse changes, arguments, output, image hashes and negative controls.

## What changes

The command resumes with a recorded peak of 80 and an alarm threshold of 70.
It prints the initial state and one line for each argument. Originally
the peak alone drives the alarm. The [policy](latest.json) adds
`latest: option<u64>` to `humidity::Monitor`, updates the alarm decision,
records observations in the consumer package and prints the latest value.

| Input | Migrated behavior |
| --- | --- |
| Restored monitor or `-` | Report `latest=- offline` and preserve the peak. A gap clears any previous live value. |
| 0 through 69 | Report the live value and `normal`, even after a high reading. |
| 70 through 100 | Report the live value and `alarm`. Every valid reading can raise the peak. |
| 101 through 999 | Return `SampleError.InvalidPercent(n)`. Print the rejected number and unchanged state, then continue. |
| Malformed token | Exit 2. The verifier checks `bad` and the preceding output. |

To inspect a shorter run, use the plan saved above on a fresh copy.

```sh
set -eu
cp -R bootstrap/tests/release-edit/logger "$work/app"
python3 -c 'import json,sys; json.dump(json.load(sys.stdin)["plan"], sys.stdout)' \
  < "$work/edit.json" > "$work/plan.json"
migrate=bootstrap/tools/omigrate/omigrate
"$migrate" apply "$work/app" < "$work/plan.json"
bootstrap/tools/oproject/oproject build "$work/app" --must-use --strict-borrows -o "$work/logger"
"$work/logger" 70 0 - 101
"$migrate" rollback "$work/app" < "$work/plan.json"
diff -ru bootstrap/tests/release-edit/logger "$work/app"
```

The migrated command prints

```text
peak=80 latest=- offline
peak=80 latest=70 alarm
peak=80 latest=0 normal
peak=80 latest=- offline
invalid=101 peak=80 latest=- offline
```

## What the verifier proves

1. Run all four locked tests with `--must-use --strict-borrows --timeout 5`
   and preserve their identities as the baseline. Plan with
   [omigrate](../../tools/omigrate/), compare the impact query to the
   transaction snapshot and tests, and check the ordered constructor
   forms. Compare live [otransaction](../../tools/otransaction/) descriptions,
   regenerated locks and native image digests with the plan.
2. Require planning and validation to leave the input unchanged. Reject
   a stale lock, a policy that rejects 100 and reapplication to a changed
   snapshot. Each refusal must exit 2 without changing the project.
3. Compare complete command output against a Python oracle independent of
   the edits and project tests. A separate migration using `>` instead of
   `>=` passes all four tests. The oracle catches its wrong answer at 70.
4. Roll back and compare paths, file bytes including `Oil.lock`, permission
   bits, rebuilt images and output. Apply the same saved plan to a second
   fresh copy. Require identical receipts, project contents, test identities,
   executable hashes and output. Roll back that copy and check its tree too.

The scope is one command and one optional-field migration across two
packages. No service, graphical interface or persistent file format
is exercised here.
