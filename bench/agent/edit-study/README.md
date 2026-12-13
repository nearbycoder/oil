# Oil 0.3 prospective edit study

**Frozen design and private fixtures. Collection is blocked.** This is the
[EVAL-1](../../../docs/oil-0.3.md) custodian package. No participant has
been enrolled, no agent attempts have been run and no effect has been
measured. EVAL-2 also requires AGENT-3, AGENT-4 and DIST-2.

A separate coding agent authored the changes, callers and controls without
working on either workflow. The package is outside Git in an owner-only
directory with read-only inputs. Processes under the same account can
still read it. The author cannot certify independent human review,
exclusive custody, lack of prior exposure or a timestamp preceding tool
development. Keep the custodian, workspace, transcripts and all material
derived from the package away from participating agents and implementers.
If exposure cannot be ruled out, retire the whole study before collection.

## Inspect the public freeze

Run from the repository root with CPython 3.9 or later. The reference
environment used CPython 3.14.8. No model, compiler or submission runs here.

```sh
python3 -IB bench/agent/edit-study/study.py verify
python3 -IB bench/agent/edit-study/test.py -v
```

[plan.json](plan.json) fixes the target, budgets, task counts and analysis.
[tasks.json](tasks.json) commits the instructions and starting projects,
hidden checks and expected streams, and reference controls separately.
[roster.json](roster.json) fixes the 384 slots in launch order. Each row
contains run ID, task ID, agent slot, trial number and workflow. The local
[study pin](study.sha256) is SHA-256 of the canonical object mapping
each filename in `PUBLIC` in [study.py](study.py) to its exact file SHA-256.
This includes these instructions and the [synthetic tests](test.py).
Canonical JSON uses Python `json.dumps` with sorted keys, separators
`(",", ":")`, ASCII escapes, UTF-8 encoding and no trailing newline.

Each private task has an independent random 32-byte salt. For each of
`delivery`, `oracle` and `control`, hash the concatenation of
`oil.edit.v1` in ASCII, one zero byte, the salt and the canonical array
`[task ID, directory name, manifest]`. The manifest maps relative POSIX
paths inside that directory to exact file digests. Only the custodian
can open these commitments. Retain the original bytes and salts.

The corpus contains 30 new common edits and two separate proposed-language
edits, each on a small locked two-package project. They share scaffolding,
so generalization to larger repositories and unrelated task families is
uncertain. No task from the [first-draft pilot](../pilot/) was selected.
Private verification checks for byte-identical files against the pinned
public suite and pilot answers. An independent reviewer must also check
semantic overlap, the provenance of each task and possible prior access.
The [earlier collector](../external/private.md) requires tool-free single
replies. This study depends on instrumented multi-step editing.

### Local controls

The verified v0.2.0 Linux x64 seed at the revision and hash in the plan
ran with `--must-use --strict-borrows`. All 32 starters passed locked
project tests. The 30 common reference changes passed unlocked and
relocked tests against their original baselines and both executable
checks below. The 0.2 compiler rejected the native forms of the two new
controls. Compatibility versions of those two passed the same checks.
In all 32 control runs a deliberate misimplementation still passed the
legacy executable and failed the independent caller. These are fixture
checks only. Native 0.3 verification is outstanding. Never substitute
the compatibility versions in collection or scoring.

## Before the first launch

1. Place the package with an independent custodian on isolated storage.
   Have a reviewer retain the study pin and commit with an independent
   timestamp, review custody and novelty, and verify all materials privately.
   Resolve any compromise or specification problem by issuing a separate
   prospective study. Do not replace tasks or alter this pin.
2. Have two independent operators each provision one fixed agent without
   seeing any task. Slot A makes at most one read per turn. Slot B may
   batch up to four independent reads. Both can make one mutation per
   turn, separately from reads. Require distinct immutable models, runners
   and configuration manifests. Freeze each agent's exact sampling, system
   instructions, tokenizer, tool adapters and per-slot random seeds before
   collection. Keep each configuration fixed across both workflows.
   Never select operators or settings using performance on these tasks.
3. Pin the v0.2.0 baseline in the plan and one exact integrated 0.3
   candidate. Keep host image, CPU allocation, shell-free file operations,
   isolated project access, target, flags and resource limits fixed.
   Supply each revision's own guide, compiler, project and agent tools.
   Baseline exposes released project, context, session and editor operations.
   Candidate additionally exposes the native driver, shared context and
   reversible typed edits. Bind the exact command allowlists, dependencies,
   help text, compiler and guide hashes in the two workflow manifests.
   Both use the same controller for reads, search, grouped file edits,
   lock refresh, check, build, test and submission. No unrestricted shell,
   checkout, network, hidden checks, reference, other tasks or trial history.
4. An independent observer must validate the private expectations, confirm
   both workflows support all common controls, check native new controls
   on 0.3, and repeat negative controls in isolated execution. Preserve
   baseline unsupported results in the new group. Pin the actual harness,
   isolation, resource controls and raw logging. Obtain authorization and
   separately timestamp the binding digest before any request. The reviewer,
   observer and two agent operators must have distinct identities.

A binding is one strict UTF-8 JSON object. The following fields are
exhaustive. All digest fields use lowercase SHA-256 hex. Identity labels
begin with a lowercase ASCII letter, followed by up to 63 lowercase ASCII
letters, digits, underscores or hyphens. Times use `YYYY-MM-DDTHH:MM:SSZ`.

| Field | Required value |
| --- | --- |
| `schema`, `studySha256`, `approvedUtc` | `oil.edit.binding.v1`, independently retained study pin, approval time |
| `reviewer`, `observer` | Independent identity labels |
| `reviewSha256`, `isolationSha256`, `harnessSha256` | Review, isolation manifest and observer harness manifest pins |
| `agents` | Keys `a` and `b`, each with `operator`, `modelSha256`, `runnerSha256`, `settingsSha256` |
| `conditions` | Keys `baseline` and `candidate`, each with full 40-hex `revision`, `seedSha256`, `workflowSha256` |
| `attest` | Each of `recordedBeforeCollection`, `noPilotReuse`, `exposureReviewed`, `withheld`, `independentConfigurations`, `controlsVerified`, `authorized` must be true |

Use a trusted read-only checkout and separately retained digests. The
following commands are for the custodian only. `package` names the private
directory containing the 32 task directories. Neither command launches work.

```sh
tool=bench/agent/edit-study/study.py
python3 -IB "$tool" verify --private "$package" --study-sha256 "$pin"
python3 -IB "$tool" bind --private "$package" --study-sha256 "$pin" \
  --binding "$binding" --binding-sha256 "$binding_pin"
```

## Collection and observation

Work through the roster exactly once in three waves. Within each wave
SHA-256 orders task and agent pairs, using the seed in the plan. Each pair
gets adjacent opposite workflows in fresh contexts. Every task has three
pairs leading with each workflow. Start with an empty history, work area
and cache for every slot, including repetitions. Deliver only that task's
`delivery/brief.txt` and `delivery/start` with its assigned workflow and
agent. Prevent state sharing, retained prompts, tuning and feedback across
slots. No best-of-three selection, additional retries or early stopping.

Start the clock at agent launch and stop at submission or termination.
Allow 900 seconds, 96,000 total tokens including at most 16,000 output,
80 individual tool operations and 12 attempted edit transactions.
Include repeated context, cached reads, tool responses, system instructions,
model reasoning and generated tokens once as measured by the pinned
provider accounting. Include all calls even on failure. Batch reads count
individually. Count a proposed atomic group of file writes or typed
migration as one edit even when rejected. A deterministic lock refresh
belongs to its source transaction. Log non-mutating validation separately.
Stop on exhaustion. Retain overages and partial measurements.

Automatically capture the first proposed source transaction with its
lock refresh before any resulting feedback, and the exact final submission.
Hash each snapshot using the canonical relative-path manifest above, scoped
to the submitted project. Keep raw proposals, diffs, tool traces, timing,
usage, statuses and immutable run receipts, including refusals, interruptions
and explanations for unstarted slots. Never give private feedback to the
agent. Keep all raw archives private.

On a separate disposable offline host, use each slot's assigned compiler
to observe the two snapshots after collection. Evaluate an identical
snapshot once per slot. Allow five seconds per stage and 1 MiB per
stream. Start from the committed project and verify edit scope, unchanged
tests, requested API and effect constraints, exact lock and a full
locked test run against the corresponding successful starter baseline.
Use the ordered library and consumer sources followed by the entry point.
For each of the original entry (`legacy`) and independent replacement
entry (`independent`, from `oracle/check.oil`), run
`check --json --all --must-use --strict-borrows`, then
`build --must-use --strict-borrows` with a fresh output and
`--target linux-x64` after the output path, then run without arguments
or input. Keep expectations outside the sandbox. Stop on failure, with
no repair. Use the first failed gate. Compare normal exits byte for byte
with committed expectations. Preserve the complete traces for review.

## Score the independently reviewed log

Supply one strict JSON object containing `schema` equal to
`oil.edit.evidence.v1`, `bindingSha256`, the same `reviewer`,
`reviewSha256` for the post-run review, `archiveSha256` for raw collection,
`observationsSha256` for the independent execution archive, `collectionStartUtc`
strictly after approval, `fullRosterAudited` true and `attempts` in roster
order. The reviewer must reconcile every receipt against both archives
and certify the slot, agent, task, time, usage and workflow assignments.

Each attempt has exactly the following fields.

| Field | Meaning |
| --- | --- |
| `run`, `logSha256` | Frozen run ID and distinct receipt digest including the ID, even for an unstarted slot |
| `status` | `submitted`, `failedPatch`, `refused`, `missing`, `error`, `timeout` or `limit` |
| `inputTokens`, `outputTokens`, `elapsedMs`, `edits`, `toolCalls` | Nonnegative integers below 2⁶³ or null for unavailable measurements. Zero requires measurement. |
| `first`, `final` | Independent snapshot observations, null if unavailable and always null for non-submissions |

An observation contains only `snapshotSha256`, `gate` and `outputs`. For a
failed `scope`, `lock`, `check`, `test`, `build`, `timeout` or `error` gate
use an empty output object. For `observed`, key outputs by the two entry
IDs with integer exit `status` from 0 through 255 and lowercase even-length
`stdoutHex` and `stderrHex`. Omitted observations or entry outputs fail
their endpoint. A missing disposition, duplicate field, changed pin or
invalid evidence rejects the report. Keep failed slots in the archive.

```sh
python3 -IB "$tool" score --private "$package" --study-sha256 "$pin" \
  --binding "$binding" --binding-sha256 "$binding_pin" \
  --evidence "$evidence" --evidence-sha256 "$evidence_pin"
```

Exit 0 means successful validation or scoring, regardless of performance.
Exit 2 rejects evidence. The scorer is data-only. Digests and attestations
cannot authenticate operators, establish timing or prove execution.
Keep this report private pending review. Publish only sanitized measures,
failures and uncertainty by opaque ID without raw prompts or outputs.

## Preregistered analysis

* The primary population is all 180 attempts per condition on common
  tasks. Report the 12 per condition on new syntax separately and
  descriptively. Show both agents, each task and trial one separately
  as well. A first pass requires both executable checks on the first
  snapshot. Verified completion applies the same standard to the final
  snapshot. Every non-submission or measured budget overrun fails both.
* Sum input and output tokens across **every** attempt, including failed
  attempts, and divide by verified final changes. Use exact fractions.
  Zero successes leave cost undefined. Show known partial totals and
  measurement coverage. Missing token counts leave the complete cost
  undefined. Retain time, tool and edit totals and all attempt outcomes.
* For common tasks report candidate minus baseline completion and candidate
  divided by baseline tokens per verified change. Resample 30 whole tasks
  with replacement 10,000 times using Python `Random(seed).choices` in
  ascending task order. Keep all twelve rows together per draw and recompute
  both statistics from pooled counts. Use sorted positions 251 and 9,750
  (one-based) for each paired 95% interval. An undefined cost draw makes
  its interval undefined. Do not discard such draws.
* Require the entire cost interval at or below 0.75 and the entire
  completion interval at or above zero. A cost interval wholly above 0.75
  or completion interval wholly below zero misses the target. Otherwise
  flag inconclusive. Any missing measurement or undefined cost interval
  also makes the comparison inconclusive. These intervals describe task
  variation for two fixed configurations. They do not estimate variation
  across future models or establish a release decision.
