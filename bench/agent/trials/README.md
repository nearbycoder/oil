# Offline first-answer trials

Use this controller to collect one untested Oil response per task for the
[frozen suite](../tasks/). It makes no model or network calls. Its tests
use synthetic responses and give no evidence about model performance.

## Prepare a run

Run from the repository root on Linux with Python 3. Choose the actual
model identifier, budget, guide and order seed before collecting answers.
The numbers below illustrate one trial.

```sh
tools=bench/agent/trials
work=$(mktemp -d)
trial="$work/first"
python3 -IB "$tools/prepare.py" "$trial" --guide llms.txt --model example-runner-v1 \
    --order-seed 42 --max-output-tokens 2048 --seconds 90
```

The command creates a new directory with `trial.json` and five independent
UTF-8 files under `prompts/`. Each prompt contains the chosen guide,
instructions, one task, its caller and any required public modules and
starter. The controller reads an explicit list of public files and verifies
them against the pinned suite manifest. It needs no private fixtures or
evaluator during preparation or capture. Review any custom guide for
contamination. Keep the printed trial hash outside the trial directory.

The controller records the host Linux seed digest by default. To select
another compiler, supply the same `--seed PATH` when preparing and scoring.
Use a fresh directory for each repetition and condition. For paired runs,
the same order seed yields the same order across guides.

## Record answers

Follow the printed order. Give each fresh offline model context just its
single prompt, for example `"$trial/prompts/parcel.txt"`. Disable tools
and access to this checkout, the trial directory and prior responses.
Enforce time and token limits in the external runner. The controller
records configured budgets and optional measurements but cannot enforce
them or establish prior exposure.

Pipe the first raw response directly into capture. For a previously
saved raw response, use the following form.

```sh
python3 -IB "$tools/trial.py" capture "$trial" parcel < response.oil
```

Supply `--elapsed-ms N --input-tokens N --output-tokens N` if measured.
Missing measurements remain null. Preserve formatting mistakes and
Markdown fences. Capture saves the exact bytes under
`first/TASK/solution.oil` and refuses replacement. It prints a receipt
hash to archive with the trial hash. For an unanswered task, use
`capture "$trial" TASK --missing` to close it as a failed attempt.

## Score after all five captures

Transfer the trial to a separate disposable offline scoring environment
without secrets. The scorer runs native code. Only this step needs the
evaluator and private cases.

```sh
python3 -IB "$tools/trial.py" score "$trial" > "$work/report.json"
```

Scoring validates prompt, trial, answer and compiler digests and verifies
the evaluator used the same suite and response bytes. It emits a single
JSON report with trial settings, receipts, optional resource counts and
the evaluator's first-check, behavior and false-positive counts. Exit 1
with a complete report indicates failed tasks. A controller error goes
to stderr without a report. For cross-CPU scoring add `--emulator PROGRAM`.
Compare the hashes to the archived copies. Local files and receipts alone
cannot establish that the operator preserved the first answers.

Run `python3 -IB bench/agent/trials/test.py` to verify prompt isolation
in a public-only copy, deterministic ordering, duplicate prevention,
tamper detection, missing answers and scoring.
