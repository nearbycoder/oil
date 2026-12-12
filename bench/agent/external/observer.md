# Send private inputs to an independent execution observer

Use [observer.py](observer.py) on the custodian's machine after
[private collection and independent review](private.md#transfer-and-intake).
It repeats the full private audit and writes one deterministic JSON object
to stdout. It reads the original files in place. It never runs a model,
compiler, harness or submission. No model results are included here.

## Export one reviewed run

Use the trusted checkout, stable read-only evidence, the precollection
trial pin and the independently retained review hash. Supply the pinned
compiler and execution harness artifacts for hashing. Run from the
repository root on Linux. Keep the new directory outside the evidence.

```sh
(
  set -eu
  umask 077
  out=$(mktemp -d)
  python3 -IB bench/agent/external/observer.py "$package" "$collection" "$review" \
      --trial-sha256 "$pin" --review-sha256 "$review_hash" \
      --seed "$seed" --scorer "$scorer" > "$out/inputs.json"
  sha256sum "$out/inputs.json"
)
```

* Exit 0 means the export succeeded. Transfer only `inputs.json` to the
  trusted observer. Supply its SHA-256 through an independent channel.
* Exit 1 quarantines the entire archive for a known fixture match.
  Exit 2 rejects invalid evidence. Both leave stdout empty. Discard the
  redirected file on any failure. For private diagnostics, use
  [the audit command](private.md#transfer-and-intake) on the custodian host.

## Read the handoff

Verify the file digest before use. The UTF-8 JSON object has `schema`
equal to `oil.private.observer.v1`, the eight identity fields below and
a `tasks` array. Check the assigned run IDs and independently provisioned
compiler and harness against the pins. Preserve all eight fields unchanged
in the observation log.

| Source | Fields |
| --- | --- |
| Committed plan | `suiteId`, `runId`, `observationRunId`, `seedSha256`, `scorerSha256` |
| Audited evidence | `trialSha256`, `reviewSha256`, `checksumsSha256` |

Each task has `task`, `replySha256`, `replyHex` and `cases`. Only nonempty
answers appear, in collection order. Each case has exactly `id`, `args`
and `stdinHex`, in the original case order. Treat arguments as individual
UTF-8 strings, including empty strings. This Python snippet recovers the
exact bytes from a task `row` and one of its `case` entries.

```python
from hashlib import sha256

source = bytes.fromhex(row["replyHex"])
if sha256(source).hexdigest() != row["replySha256"]:
    raise ValueError("reply digest mismatch")
stdin_bytes = bytes.fromhex(case["stdinHex"])
```

Preserve the raw source, including invalid UTF-8, fences and whitespace.
Keep this file private. It excludes expected exits and streams, prompts,
guide, salt, review contents, runner logs and collection metadata beyond
the required identities and pins. The tool cannot redact secrets echoed
in a reply or embedded in an ID, argument or input stream. Use opaque IDs
and keep secrets out of those inputs. Submitted code must never have
access to the handoff, other tasks or the custodian's files.

## Return measurements for scoring

Follow the pinned isolation and execution policy and the
[observation contract](private.md#compare-independent-observations).
Use `oil.private.observations.v1` for the returned schema. Keep `task`
and `replySha256`, drop `replyHex` and record `check` and `build`. Supply
an empty case array unless the build passed. For each observed case copy
the three input fields and add measured `outcome`, `status`, `stdoutHex`
and `stderrHex`. Return the log and its independently retained SHA-256.
Even an export with zero answers needs a log with all eight fields and
`tasks: []`.

The custodian runs [private.py score](private.md#compare-independent-observations)
on the original evidence and pinned log. The full committed plan determines
the denominators, including failed collections and missing observations.
The export cannot authenticate execution, prove isolation or detect reuse
of run IDs across independent archives. Retain the original records.

Run `python3 -IB bench/agent/external/test_observer.py -v` for offline
tests with temporary fixtures and synthetic measurements only.
