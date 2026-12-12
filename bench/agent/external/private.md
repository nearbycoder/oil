# Prepare a prospective private evaluation

Use [private.py](private.py) when an independent custodian has fresh,
unpublished Oil tasks. This workflow prepares data, audits first replies
and compares independently observed executions against committed cases.
It ships no private tasks or external results and runs no submitted code.
The public five-task scorer cannot evaluate these packages.

**A private result requires independent collection of fresh first replies.**
The custodian must retain the run IDs, commitments and original records
across repetitions. Synthetic tests and replays provide no model evidence.

## Custodian inputs

On a private machine outside the checkout, create one source directory
containing exactly these inputs. Keep it and the full package private.

| Path | Contents |
| --- | --- |
| `plan.json` | Frozen settings below |
| `guide.txt` | Shared UTF-8 Oil guide |
| `prompts/ID.txt` | One self-contained UTF-8 CLI task per ID |
| `cases/ID.json` | Private input and output cases for that task |

Use opaque IDs matching `[a-z][a-z0-9_-]{0,63}` for suites, runs, tasks
and cases. Reserve the public task IDs for public trials. Use a new run ID
for each repetition. Do not include symlinks. Have the custodian review the
guide and task text for leaked examples, answers or test data. The packager
adds a common instruction to return an untested, single-file program with
`main` and no imports, followed by the guide and task text.

The plan is a JSON object with exactly these keys.

* `suiteId`, `runId`, `observationRunId` and `model` identify the study,
  collection, independent execution run and model. Preassign distinct
  collection and observation IDs. Never reuse them across repetitions.
* `order` lists each task ID exactly once in the planned collection order.
* `seconds` and `maxOutputTokens` are positive integer limits per task.
* `runnerSha256`, `modelSnapshotSha256`, `seedSha256` and `scorerSha256`
  are lowercase SHA-256 digests of the adapter, immutable model manifest
  or weights, compiler and independent execution harness. The adapter
  and execution harness must have different digests. The `--scorer` path
  is the harness artifact or a manifest covering its dependencies.
  Include check, build and execution commands, timeouts, output limits,
  target and isolation policy in the pinned harness. Record sampling
  settings and the model runtime in the pinned model manifest.

Each case file is a JSON object with `task` equal to its ID and a nonempty
`cases` array. Each case has exactly six fields. Give it a unique `id`
within its task, an `args` array of NUL-free text arguments, `stdinHex`,
`stdoutHex`, `stderrHex` and integer exit `status` from 0 through 255.
Encode exact bytes as lowercase hexadecimal without spaces. Empty streams
use the empty string. The custodian must independently validate the
expected behavior and scoring rules before issuing the commitment.

## Commit before collection

Set `source_dir` and `package` to separate private paths. The output path
must be new. Use a trusted checkout and Python 3.

```sh
tool=bench/agent/external/private.py
python3 -IB "$tool" pack "$source_dir" "$package"
python3 -IB "$tool" verify "$package" --trial-sha256 "$pin" --seed "$seed" --scorer "$scorer"
```

Between commands, record the printed `trialSha256` as `pin` with an
independent time-stamped custodian **before collection begins**. The
digest covers the draft manifest including IDs, order, budgets, tool
versions, exact prompt hashes and a commitment to all case files. It
also pins the audit logic and [comparison policy](observations.py).
The controller imports the task IDs and digest function from
[the shared trial helper](../trials/prepare.py). The collection host
checks its exact bytes against `trialHelperSha256` before collecting.
Keep this checkout for replay. Changes to those files invalidate the pin.
The case commitment hashes a domain prefix, a random 32-byte salt and
the canonical map of task IDs to exact case-file digests. Keep the salt
in `oracle/` with the cases to prevent guessing low-entropy outputs.
Repacking changes the commitment. Retain the original package read-only.
The verifier checks the data and hashes the supplied seed and scorer.
The draft records `guideBytes` and `guideSha256` so both hosts can verify
the common instructions and exact guide in every prompt, even when the
guide includes a task heading. Replay older packages with their original
pinned checkout. Never update a commitment after collection.

## Transfer and intake

Transfer **only `draft/`** to the collection host with the pinned digest,
trusted adapter and [collector dependencies](README.md#collect-through-a-local-executable)
plus `external/private.py`. Disable access to the oracle, checkout, other
prompts, previous replies, tools and network for each model context.
The controller supplies only one prompt per process. Process separation
alone cannot enforce those conditions.

```sh
python3 -IB bench/agent/external/collect.py "$draft" "$collection" --private \
    --runner "$runner" --trial-sha256 "$pin" --run-id "$run_id"
```

Return the complete collection, including failures. Supply exactly the
[independent review fields](README.md#audit-an-external-collection) plus
`commitmentRecordedBeforeCollection` and `casesWithheld`, both confirmed
by the reviewer as JSON `true`. Obtain the review hash independently.
On the custodian's machine run

```sh
python3 -IB "$tool" audit "$package" "$collection" "$review" \
    --trial-sha256 "$pin" --review-sha256 "$review_hash" --seed "$seed" --scorer "$scorer"
```

The audit compares the independently retained pin, review, package,
collector logs and replies. It applies the same quarantine and rejection
rules as the public audit. An absent attempt record invalidates the
archive. A recorded missing reply or timeout counts as a failed attempt.
Only a separate, isolated environment should execute submissions with
the pinned harness and private case inputs. A digest alone cannot establish
the timestamp, originality, prior exposure, actual model identity or
environment isolation.

## Compare independent observations

The [observer export](observer.md) supplies audited reply bytes, case
inputs and pins to an independent operator. It contains private data.
Keep the export with the study evidence.

An independent operator supplies the execution harness, isolated machine,
observation log and a separately retained SHA-256 of that log. The harness
must use the original reply bytes and pinned compiler for one check and,
on success, one build. For successful builds, launch a fresh process per
case. Keep expected outputs, other submissions and secrets inaccessible
to submitted code. Record failures without retries. The comparison command
only reads files. It cannot verify that those executions happened, enforce
the harness limits or authenticate the operator.

The log is one UTF-8 JSON object. Include exactly `schema` set to
`oil.private.observations.v1`, `tasks` as an array and these identity fields.

| Source | Exact fields |
| --- | --- |
| Frozen manifest | `suiteId`, `runId`, `observationRunId`, `seedSha256`, `scorerSha256` |
| Precollection receipt and audited archive | `trialSha256`, `reviewSha256`, `checksumsSha256` |

Each observed task has exactly five fields.

* `task` identifies the planned task and `replySha256` binds the complete
  raw reply from `collection/replies/ID.raw`. Only nonempty answers can
  have observations.
* `check` and `build` each take `ok`, `error` or `timeout`. After a failed
  check, `build` must instead be `skipped`.
* `cases` is an array. Leave it empty unless the build passed. Each case
  contains `id`, `args` and `stdinHex` copied exactly from the assigned
  inputs, plus `outcome`, `status`, `stdoutHex` and `stderrHex`. For
  `outcome` of `exit`, supply an integer exit status from 0 through 255.
  Use `timeout` or `error` with null status for interrupted executions,
  including signals. Preserve captured streams as lowercase hexadecimal.

Use the trusted observation hash even if the supplied log is empty of
task rows. Keep a missing file distinct from a log that records no runs.

```sh
python3 -IB "$tool" score "$package" "$collection" "$review" "$observations" \
    --trial-sha256 "$pin" --review-sha256 "$review_hash" \
    --observations-sha256 "$observations_hash" --seed "$seed" --scorer "$scorer"
```

The command repeats verification and audit before comparison. Duplicate
JSON keys, repeated or unknown IDs, altered inputs, mismatched identities
or hashes, malformed rows and impossible stage sequences invalidate the
log. Omitted task or case rows count as failures. A timeout fails even
if the captured bytes match. Task and case order in the log do not
affect scoring. Keep reports private.

An exact match to a known starter, reference or pilot reply quarantines
the entire collection. A log tied to a different review, collection or
trial is rejected. Rechecking the same pinned evidence reproduces the
same report. The scorer keeps no history and cannot detect reused run IDs
across separately supplied packages or authenticate rewritten records.

* `attempts` counts every planned task. `firstCheck` counts successful
  checks. `firstBehavior` additionally requires a successful build and
  exact exit status, stdout and stderr for every committed case. An
  expected nonzero exit can pass. `falsePositives` counts checked answers
  that fail this second criterion.
* Missing replies, refusals, empty answers, collection failures and absent
  task observations fail both criteria. `totalCases` includes every
  committed case, even for tasks without builds. Missing cases fail.
  `caseFailures` counts mismatched fields separately, so one case may
  contribute more than one reason.
* Exit 0 means all passed. Exit 1 with `scored: true` means a complete
  report with failures. Exit 1 with `scored: false` means quarantine.
  Exit 2 indicates rejected evidence. No totals are emitted for an
  unscored batch.

Run `python3 -IB bench/agent/external/test_private.py -v` to verify
packaging, detached draft loading, tamper detection and audit with
temporary placeholders. The tests replace process invocation with
missing replies and never run a model, compiler, scorer or submission.
Run `python3 -IB bench/agent/external/test_observations.py -v` to check
deterministic comparison, full denominators, interrupted executions,
stale reviews and replay quarantine. Run
`python3 -IB bench/agent/external/test_audit.py -v` for synthetic archives
with recomputed checksums and inconsistent events or usage.

## Compare agents across runs

Read [elapsed time and token counts](costs.md) alongside task outcomes.
A missing measurement and a measured zero have different meanings.

Use [study.py](study.py) on the custodian's machine to freeze all planned
runs together **before the first collection**. Keep the packages, evidence
and reports private. This command reads data only.

1. Make a separate [package](#commit-before-collection) for every planned
   run under `$packages/AGENT/RUN/`. Include at least two agent IDs. Use
   the same ID rules as for tasks. Each run directory must match its
   `runId`. Collection and observation IDs must be unique across the study.
2. Keep each agent's model, snapshot and runner fixed across repetitions.
   Use the same suite ID, guide, prompt bytes per task, exact case files,
   budgets, compiler and harness across agents. Task order can vary.
   The verifier compares case files locally because each package has its
   own salt. An agent ID labels a condition and does not prove that models
   or operators are distinct.
3. Freeze the roster and retain the printed `studySha256` independently.
   It binds the agent assignments, all trial pins and the study script.
   Keep this checkout and the original packages read-only.

```sh
study=bench/agent/external/study.py
python3 -IB "$study" freeze "$packages" --seed "$seed" --scorer "$scorer"
```

Collect and review each run as [above](#transfer-and-intake). Have an
independent reviewer supply `$evidence/index.json` and separately retain
the SHA-256 of its exact bytes as `index_pin`. Use one UTF-8 JSON object
with exactly these fields. Angle brackets below mark placeholders.

```json
{
  "schema": "oil.private.evidence.v1",
  "studySha256": "<precollection study pin>",
  "reviewer": "<reviewer identity>",
  "runs": {
    "run-a": {
      "trialSha256": "<run-a trial pin>",
      "status": "collected",
      "reviewSha256": "<run-a review pin>",
      "observationsSha256": "<run-a observation pin>"
    },
    "run-b": {
      "trialSha256": "<run-b trial pin>",
      "status": "partial",
      "reason": "collector-interrupted"
    }
  }
}
```

Include every frozen run exactly once. For each `collected` run supply
only `$evidence/RUN/collection/`, `review.json` and `observations.json`
under its run directory. Include complete archives even when **all**
attempts failed. The scorer repeats the original audit and observation
comparison. Missing observation rows fail their tasks or cases. Each
verified task can earn credit only within its own run.

When a run has no usable archive or observation log, record `failed`,
`refused`, `skipped` or `partial` with a reason code in the task ID format.
Keep its original records separately for audit. Omit its evidence directory.
Every planned task and case in that run counts as failed. The reviewer
must substantiate these dispositions and retain the underlying records.
The index alone cannot authenticate them or establish when the roster
was frozen.

```sh
python3 -IB "$study" score "$packages" "$evidence" --seed "$seed" --scorer "$scorer" \
    --study-sha256 "$study_pin" --index-sha256 "$index_pin"
```

Read `runResults`, `agentTotals` and `totals` together. Totals sum across
all planned repetitions, so an agent with more runs contributes more
attempts. A run passes only if every task passes behavior in that run.
Exit 0 means all runs passed. Exit 1 with `scored: true` retains failures.
A known fixture match quarantines the study (exit 1, `scored: false`).
Missing runs, unexpected files, mismatched evidence and invalid records
are rejected (exit 2). Neither decision publishes scores.

Run `python3 -IB bench/agent/external/test_study.py -v` for synthetic
multi-agent checks. The tests replace inference with local placeholders.
