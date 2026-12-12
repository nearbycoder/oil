# Oil first-draft suite v1

This is an evaluation kit for future blind runs. **No held-out model
performance has been measured.** The self-test uses handwritten solutions
and deliberately faulty edits. The entire kit is visible in the repository.
Anyone with access to this checkout can see the answers.

| Public task | Change | Private executions |
| --- | --- | ---: |
| [batches](public/batches/TASK.md) | Write a ceiling division function for full-width job sizes | 9 |
| [slug](public/slug/TASK.md) | Repair a queue name validator | 12 |
| [parcel](public/parcel/TASK.md) | Migrate record construction across two layouts | 4 |
| [stamp](public/stamp/TASK.md) | Prevent partial header writes and preserve error priority | 7 |
| [frames](public/frames/TASK.md) | Count length-prefixed binary frames and diagnose truncation | 6 |

## Verify the evaluator

Run from the repository root on Linux x64 or ARM64 with Python 3.
The optional second command exercises the ARM64 seed under QEMU on x64.

```sh
tool=bench/agent/tasks/evaluate.py
python3 -IB "$tool" --self-test
python3 -IB "$tool" --self-test --seed bootstrap/seeds/oil-linux-arm64 --emulator qemu-aarch64
```

All five [reference solutions](private/answers/) must pass all 38 executions.
One mutation per task must pass the checker and fail behavior. The self-test
also requires rejection of malformed source and termination of a loop.
[SHA256SUMS](SHA256SUMS) pins the evaluator, prompts, callers, starters,
answers and test inputs. The runner checks the manifest before every mode.
Archive its hash and use a new suite version for any changes.

## Run a blind trial

1. Before collecting drafts, fix the compiler and guide digests, model
   versions, tool access, time and token budgets, number of repetitions
   and task order randomization. Save those settings with the trial.
2. Stage the prompts in a new directory. Each subdirectory is one complete
   task. Give a fresh agent access only to that subdirectory plus the
   selected guide and permitted tools. Keep this checkout, other tasks,
   private inputs and evaluator reports inaccessible. Use separate isolated
   environments for drafting and scoring. Exposure to published tests or
   solutions invalidates a blind trial.
3. Have the trial controller save the first untested `solution.oil` for each
   task in `first/TASK/solution.oil` before allowing any compiler calls.
   For example, use `first/batches/solution.oil`. Keep repairs separate.
   The scorer cannot establish when a submitted file was written.
4. Score the five first drafts together. Repeat with fresh contexts and the
   same budgets for each condition. Archive failed attempts too.

```sh
trial=$(mktemp -d)
python3 -IB "$tool" --export "$trial/public"
# After collecting the first drafts in "$trial/first" as above
python3 -IB "$tool" "$trial/first" > "$trial/scores.json"
```

Score untrusted code in a disposable offline sandbox without secrets. The
runner rebuilds public callers from its own files, copies only each submitted
solution and uses temporary directories. Each check, build and test process
has a five-second limit and a 1 MiB per-file output limit. These limits do
not isolate native programs from the host.

## Score a trial

The JSON report records suite, compiler and draft hashes. Divide both
`firstCheck` and `firstBehavior` by five attempts. Missing submissions fail
both. The first counts successful `check --json main.oil` calls. The second
requires that same draft to check, build and pass every applicable case.
`falsePositives` counts accepted drafts that fail this second criterion,
including timeouts. Divide by `firstCheck` for the fraction of accepted
drafts that failed verification. Leave that fraction undefined if none
checked. The command exits 1 if any task fails.

[Private cases](private/cases.json) specify arguments, hexadecimal stdin,
exact stdout, stderr and exit status. Omitted arguments and streams are
empty and the default status is zero. The parcel cases run again with the
[second schema](private/schema.oil). Testing stops at the first failure
per task. The cases check observable outcomes and cannot prove general
correctness or compliance with every source-level instruction.
