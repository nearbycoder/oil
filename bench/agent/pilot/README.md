# First-draft pilot

Five fresh Codex contexts using GPT-6.3 Astra each attempted one task from
the [frozen Oil suite](../tasks/). All five transcribed drafts passed the
first Linux x64 check and all 38 behavioral executions. No accepted draft
failed a case in this run.

| Saved draft | First check | Cases passed |
| --- | --- | ---: |
| [Parcel migration](first/parcel/solution.oil) | Passed | 4/4 |
| [Batch sizing](first/batches/solution.oil) | Passed | 9/9 |
| [Queue name repair](first/slug/solution.oil) | Passed | 12/12 |
| [Header write repair](first/stamp/solution.oil) | Passed | 7/7 |
| [Binary frame count](first/frames/solution.oil) | Passed | 6/6 |

## Collection and limitations

Each context started without parent history. It received one prepared
public prompt through a single permitted file read. That prompt contained
the guide, task and relevant public files. The contexts made no compiler
calls or repairs. The operator manually transcribed each final answer
using LF line endings and saved it with the [trial controller](../trials/).
Hashes identify the saved transcriptions. There is no independent capture
of the raw model messages.

**This was an internal pilot.** The contexts shared a filesystem with the
repository, including private fixtures and solutions. No sandbox enforced
separation, so this run cannot establish blindness or serve as an external
benchmark. The controller's `"tools": "none"` field describes the requested
drafting conditions. Actual prompt delivery required the one read above.

There was one attempt per task, with no control group. Time and token
budgets were unspecified. Elapsed time and token use were unmeasured.
The results describe only these five drafts and finite cases. They cannot
establish a general success rate, savings or an advantage over another
guide, model or language.

## Reproduce the score

Use Linux x64, Python 3 and a local Git checkout containing
[`cfef96e6bdd37c543a23e25c742086e4d684f006`](https://github.com/nearbycoder/oil/tree/cfef96e6bdd37c543a23e25c742086e4d684f006).
From the repository root run

```sh
python3 -IB bench/agent/pilot/replay.py
python3 -IB bench/agent/pilot/replay.py --arm64-emulator qemu-aarch64
```

The [verifier](replay.py) extracts the Linux x64 seed and `llms.txt`
from that commit with `git show` into temporary files. It regenerates
the prompts and compares the resulting manifest byte for byte with
[trial.json](trial.json). It then scores the [saved answers and receipts](first/)
and compares the complete result with [trial-report.json](trial-report.json).
Only prompt hashes and byte counts are archived. To replay the x64
compiler on ARM64, pass `--x64-emulator qemu-x86_64`.

The optional second command also extracts the ARM64 seed from the same
commit. Under QEMU it reproduced all 38 outcomes on the same saved drafts.
This cross-check adds no model attempts. Neither command calls a model.
