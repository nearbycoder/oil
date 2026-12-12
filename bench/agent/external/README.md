# Collect and import external first replies

[collect.py](collect.py) can invoke a trusted local runner once per prompt.
[run.py](run.py) accepts those files or an independently produced batch
for the [five-task suite](../tasks/). Import and scoring are separate
commands. The tests use controlled inputs only.
**No held-out model result is reported here.**

For new, unpublished tasks, use the [private packaging and validation
workflow](private.md). It gives an independent custodian a precollection
commitment and a separate draft directory. Its [data-only scoring
command](private.md#compare-independent-observations) compares independently
observed CLI runs with the committed cases. For several agents or repeated
runs, [freeze the whole study](private.md#compare-agents-across-runs)
before collection so failed or skipped runs stay in the denominator.
The commands below use the public suite unless stated otherwise.

## Freeze the run

Before collection, have a trusted operator choose the exact model, guide,
compiler, task order, limits and a unique run ID for each repetition. Use
the [trial controller](../trials/) from the repository root on Linux.

```sh
work=$(mktemp -d)
tool=bench/agent/external/run.py
python3 -IB bench/agent/trials/prepare.py "$work/prepared" \
    --model example-model-v1 --guide llms.txt --order-seed 42 \
    --max-output-tokens 2048 --seconds 90 > "$work/plan.json"
trial_hash=$(python3 -IB -c 'import json,sys; print(json.load(sys.stdin)["trialSha256"])' < "$work/plan.json")
```

Keep the printed trial hash, run ID and collection policy independently
of the returned files. Identical preparations can have the same trial
hash. Give the collector the prepared prompts and plan. In the planned
order, give each fresh, isolated model context **only its own prompt**.
Disable tools and access to the checkout, private cases, other tasks,
previous replies and scorer. Enforce budgets and capture the first raw
reply automatically, before checks, retries or edits. Archive the original
request and response logs, including errors, outside the scoring machine.

## Collect through a local executable

For an offline trial, provide an executable adapter configured for the
declared model and weights. The adapter reads one prompt from stdin,
performs one inference with fresh state and writes the exact first reply
to stdout. It must disable tools, history, retries and automatic source
extraction. Send diagnostic messages only to stderr. A local wrapper
can supply any required arguments to the model runtime.

The collection host needs the prepared trial and three Python scripts in
their relative locations, `external/collect.py`, `external/run.py` and
`trials/prepare.py`. Neither the compiler nor the private cases belong
there. Set `runner` to the executable path and run the following command
with the plan and ID chosen above.

```sh
python3 -IB bench/agent/external/collect.py "$work/prepared" "$work/collection" \
    --runner "$runner" --trial-sha256 "$trial_hash" --run-id run-001 > "$work/collected.json"
```

The collector validates **all** prompt bytes before launching anything.
It follows the frozen order, passing no arguments to the executable.
Each invocation gets a new empty temporary directory for its working
directory, `HOME` and `TMPDIR`. The only other environment variables are
`PATH=/usr/bin:/bin`, `LC_ALL=C.UTF-8`, `OIL_MODEL` and, when set in the
plan, `OIL_MAX_OUTPUT_TOKENS`. Use absolute paths for local dependencies.

* Prepare with a positive `--seconds` limit. At timeout the collector kills
  the process group and saves any partial reply as a timeout. It limits
  regular file writes to 4 MiB per file, including stdout and stderr.
  A stream reaching that cap fails the attempt.
* Runner exit 0 means answer, 3 means refusal and 4 means missing with
  empty stdout. Other exits, signals and launch failures count as errors.
  Empty or whitespace-only answers remain in the archive and fail scoring.
* The runner must enforce its token limit. It may write `usage.json` in
  its working directory with optional nonnegative integer fields
  `inputTokens` and `outputTokens`. Invalid usage or a reported overrun
  fails the attempt. Unmeasured counts stay absent. The controller measures
  elapsed wall time including runner startup.

The new directory contains importer-compatible `replies/`, raw stderr and
optional usage files in `logs/`, and `collection.json` with the runner
and collector hashes, per-task request IDs, timings, exit codes and
outcomes. Request IDs are local sequence IDs. Pin the adapter's interpreter,
dependencies, configuration and weights separately. The runner digest
covers only the supplied executable.

Collection exits 0 for five nonempty answers, 1 for a complete archive
with failures, and 2 for a setup or controller error. Import a complete
archive even when collection exits 1. Keep an interrupted archive for
audit and never replay its tasks under the same run ID. Existing output
directories are refused. Keep the printed `checksumsSha256` independently.
For an external collection, complete the [intake audit](#audit-an-external-collection)
before importing the exact same read-only files.

```sh
python3 -IB "$tool" import "$work/prepared" "$work/collection/replies" "$work/bundle" \
    --trial-sha256 "$trial_hash" --run-id run-001 > "$work/import.json"
```

**This collector does not sandbox the runner.** A fresh process and
environment still allow host file and network access. Use a trusted
adapter that launches isolated offline inference for each prompt and
waits for its descendants. Independently audit the runner and record
how state, model identity, sampling settings and limits were controlled.
Shared model services can carry state across process launches. A genuine
held-out study also needs independently sourced tasks and checks that
were unavailable during training and tuning. The public tasks here can
exercise that workflow but cannot establish lack of prior exposure.

## Audit an external collection

On a trusted checkout, run the [read-only audit](audit.py) on an archive
produced by the collector above. Keep the inputs stable. This command
never runs a model, compiler or submitted code. It reads hashes of known
local answers from pinned manifests. Keep this step separate from drafting.

```sh
python3 -IB bench/agent/external/audit.py "$work/prepared" "$work/collection" \
    "$work/review.json" --review-sha256 "$review_hash" > "$work/audit.json"
```

Obtain `review_hash` from the independent reviewer through a trusted
channel. A digest supplied alongside the returned archive cannot establish
its origin. The reviewer checks the original requests and environment
records, then supplies a JSON object with exactly these fields for a
public trial. [Private trials](private.md#transfer-and-intake) require
two additional claims.

| Field | Required evidence |
| --- | --- |
| `schema`, `origin` | `oil.external.review.v1` and `independent` |
| `reviewer`, `runId` | Reviewer identity and the preassigned run ID as nonblank, NUL-free UTF-8 text |
| `trialSha256`, `checksumsSha256` | Independently retained plan and collection digests |
| `runnerSha256`, `modelSnapshotSha256` | SHA-256 of the reviewed executable and the exact weights or immutable model revision manifest |
| `isolatedContexts`, `automaticFirstReplies`, `toolsDisabled` | Each must be JSON `true` following independent review |

The audit checks the frozen plan and collection hashes, checks the
preparer and collector against this checkout, and compares all five
ordered events with their metadata, raw replies and stream sizes.
Prepare with both time and output-token budgets. This audit requires
both token counts in `usage.json` for nonempty answers. Unmeasured runs
remain available to the ordinary importer. Each planned attempt needs
a record, even for a missing reply. Errors, refusals, missing or empty
replies and timeouts stay in the denominator.

Preserve the collector's UTC start time, exact event fields and integer
measurements. The audit checks exit codes, reasons, stream sizes and
usage against the recorded outcome, including on failures. A deadline
requires at least the planned duration in elapsed milliseconds. A killed
runner can leave a truncated usage file. Preserve it with the timeout
and omit token counts the collector could not read.

| Exit | Decision | Interpretation |
| --- | --- | --- |
| 0 | `reviewable` | Evidence and files agree. Retain the audit with the import receipt. |
| 1 | `quarantine` | A reply exactly matches an internal pilot answer, reference solution or public starter. Preserve the full batch for review. |
| 2 | `rejected` | Missing evidence, invalid files, inconsistent metrics or a version mismatch. The report includes a reason. |

Identical source may arise independently. A different digest cannot
exclude copying or prior exposure. The model identity and isolation
claims rely on the reviewer's records. Every decision carries
`heldOut: false` because suite v1 is public. Generic directory and JSONL
imports lack this collection evidence and do not receive audit status.

## Collection format

Return exactly one record for each of `batches`, `slug`, `parcel`, `stamp`
and `frames`. Record order in the export is immaterial. For UTF-8 JSONL,
write one object per line. This example shows one unanswered task with
placeholders for the two hashes that depend on preparation.

```json
{"runId":"run-001","requestId":"request-03","model":"example-model-v1","task":"slug","trialSha256":"<trial hash>","promptSha256":"<hash of delivered slug.txt>","status":"missing","reply":"","replySha256":"e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855","elapsedMs":null}
```

For a directory export, write exactly `TASK.json` and `TASK.raw` per task,
for example `slug.json` and `slug.raw`. The JSON object omits `reply`.
The raw file holds arbitrary bytes, including an empty file for no reply.
Use regular files only. The importer derives paths from the frozen task list.

* `runId` and `model` must match the planned run. Allocate a distinct
  nonempty `requestId` per attempt, including any that never returned.
* Use lowercase SHA-256 hex digests. Record `trialSha256` from the plan,
  `promptSha256` from the exact prompt bytes delivered, and `replySha256`
  from the exact reply bytes at collection. In JSONL these are the UTF-8
  bytes of the decoded `reply` string. Preserve line endings, Markdown
  fences, prose and trailing whitespace. Never extract or fix code.
* Use `status` of `answer`, `refusal`, `timeout`, `error` or `missing`.
  Save partial output even on failure. Only `missing` requires zero bytes.
  The importer classifies zero-byte and ASCII-whitespace-only answers as
  `empty`. The collector identifies refusals from the original response.
  The importer does no natural-language classification.
* Optional `elapsedMs`, `inputTokens` and `outputTokens` are nonnegative
  integers or null. Omitted measurements remain null. Duplicate JSON
  keys, unknown fields, mismatched identities, changed bytes, repeats
  and omitted attempts invalidate the batch.

## Import without execution

Use the trusted preparation and saved hash. Replace the JSONL path with
the directory path for a directory export.

```sh
python3 -IB "$tool" import "$work/prepared" "$work/replies.jsonl" "$work/bundle" \
    --trial-sha256 "$trial_hash" --run-id run-001 > "$work/import.json"
```

Import needs only this script, the sibling `trials/prepare.py` and
`trials/trial.py` scripts, the prepared trial and the local replies. It
validates the batch, calls `trial.py capture` in trial order and publishes
a new directory only when all five captures succeed. The preparation
must have no previous captures. Existing destinations are rejected.

The bundle includes the trial and prompts, standard receipts under
`first/TASK/` and an `external.json` manifest binding the trial, run,
request IDs, statuses, raw byte counts, reply hashes and receipt hashes.
Nonempty answers go unchanged into `solution.oil`. For every other outcome,
the receipt marks the answer missing and `reply.raw` retains its exact bytes.
Archive the printed `importSha256` independently before transfer.

## Score in isolation

Transfer the bundle to a **separate disposable offline sandbox without
secrets**. Use the trusted checkout, frozen evaluator and pinned compiler.
Set `import_hash` from the independently saved `importSha256` and adjust
the paths for the sandbox.

```sh
python3 -IB "$tool" score "$work/bundle" --import-sha256 "$import_hash" > "$work/report.json"
```

For another compiler pass the same `--seed PATH` to preparation and
scoring. Scoring also accepts `--emulator PROGRAM`. The scorer checks
the manifest, trial, prompts, receipts and raw bytes, then invokes
`trial.py score`. The [evaluator](../tasks/evaluate.py) rebuilds callers
in temporary directories and limits each check, build and execution to
five seconds and 1 MiB per output file. It executes native programs.
These limits provide no host isolation.

Exit 0 means all tasks passed. Exit 1 with a complete report means one
or more failed. Exit 2 indicates an invalid batch or controller error
with a diagnostic on stderr and no result. Preserve such runs for audit.
The JSON includes `external.attempts` and the full trial report under
`report`. Use `report.evaluation.totals.attempts` (five) as the denominator
for both `firstCheck` and `firstBehavior`. Empty replies, refusals,
collection timeouts, errors and missing replies fail both. A checked
draft that fails a build or case, including by timing out, counts toward
`firstCheck` and `falsePositives`.

The hashes detect inconsistencies against trusted records. An operator
who rewrites replies and their metadata before import can defeat these
checks. The files cannot establish first-attempt provenance, isolation,
budget compliance or lack of prior exposure. The suite and solutions
are public. Require independent evidence of these conditions and use
fresh hidden tasks for release decisions.

## Verify locally

Run `python3 -IB bench/agent/external/test_audit.py -v` to check synthetic
archives, incomplete evidence, mismatched events and fixture quarantine
without executing any submitted source.

Run `python3 -IB bench/agent/external/test_collect.py -v` for fake local
executables in a detached collector. These tests cover exact first replies,
clean working directories and environment, order, duplicate prevention,
changed prompts, launch failures, timeouts, invalid metrics and import.

Run `python3 -IB bench/agent/external/test.py -v` on Linux x64 or ARM64.
The tests compare both formats, exercise rejection and tamper checks,
force a build failure with a stub compiler, score a mixed synthetic
batch, and replay the suite's handwritten controls. On x64 the controls
also run with the ARM64 seed when `qemu-aarch64` is on `PATH`.
