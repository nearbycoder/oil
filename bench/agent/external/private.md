# Prepare a prospective private evaluation

Use [private.py](private.py) when an independent custodian has fresh,
unpublished Oil tasks. This workflow prepares data, checks the commitment
and audits first replies. It ships no private tasks, runs no submitted code
and reports no model scores. The public five-task scorer cannot evaluate
these packages.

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

* `suiteId`, `runId` and `model` identify the study, repetition and model.
* `order` lists each task ID exactly once in the planned collection order.
* `seconds` and `maxOutputTokens` are positive integer limits per task.
* `runnerSha256`, `modelSnapshotSha256`, `seedSha256` and `scorerSha256`
  are lowercase SHA-256 digests of the adapter, immutable model manifest
  or weights, compiler and independent scoring program. Record all runtime
  dependencies, sampling settings and the scoring policy separately.
  Pin a self-contained scorer or a manifest covering its dependencies.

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
versions, exact prompt hashes and a commitment to all case files.
The case commitment hashes a domain prefix, a random 32-byte salt and
the canonical map of task IDs to exact case-file digests. Keep the salt
in `oracle/` with the cases to prevent guessing low-entropy outputs.
Repacking changes the commitment. Retain the original package read-only.
The verifier checks the data and hashes the supplied seed and scorer.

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

Return the complete collection, including failures. The [independent
review](README.md#audit-an-external-collection) also needs the Boolean
fields `commitmentRecordedBeforeCollection` and `casesWithheld`, both
confirmed by the reviewer. Obtain the review hash independently. On the
custodian's machine run

```sh
python3 -IB "$tool" audit "$package" "$collection" "$review" \
    --trial-sha256 "$pin" --review-sha256 "$review_hash" --seed "$seed" --scorer "$scorer"
```

The audit compares the independently retained pin, review, package,
collector logs and replies. It applies the same quarantine and rejection
rules as the public audit. Keep every attempted ID in the denominator.
Only a separate, isolated scoring environment should execute accepted
submissions with the pinned scorer and private cases. A digest alone
cannot establish the timestamp, originality, prior exposure, actual
model identity or environment isolation.

Run `python3 -IB bench/agent/external/test_private.py -v` to verify
packaging, detached draft loading, tamper detection and audit with
temporary placeholders. The tests replace process invocation with
missing replies and never run a model, compiler, scorer or submission.
