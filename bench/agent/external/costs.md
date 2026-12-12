# Read costs in a private study

Keep these reports local with the [frozen study and evidence](private.md#compare-agents-across-runs).
The [audit](audit.py) returns `measurements` keyed by task ID. Each row
contains the collector's `elapsedMs` (wall time including runner startup)
and the runner's `inputTokens` and `outputTokens`. Zero is a measurement.
A missing count is JSON `null`. Every collected attempt still requires
integer elapsed time, and a nonempty answer requires both token counts.
The audit checks the event, reply metadata and usage file before reporting
these values. It cannot independently verify the runner's tokenizer or
measure billing, compilation or case execution costs.

[Study scoring](study.py) keeps those rows in `runResults[run].measurements`.
For a failed, refused, skipped or partial run without usable evidence,
each planned task has three nulls. Read costs beside the corresponding
behavior counts.

| Scope | Measurements and ratios | Counts |
| --- | --- | --- |
| One run | `runResults[run].costs` | `runResults[run].totals` |
| All repetitions of one agent | `agentCosts[agent]` | `agentTotals[agent]` |
| All planned runs | `costs` | `totals` |

Each of the three metrics has its own coverage. `measuredAttempts` plus
`missingAttempts` equals `attempts`. `observedTotal` sums every measured
attempt, including refusals, timeouts, failed checks and answers with
missing observations. It is null if nothing was measured.

| `status` | Meaning of `perSuccess` |
| --- | --- |
| `incomplete` | Null. At least one planned attempt lacks this metric. Any observed sum is partial. |
| `noSuccesses` | Null. Coverage is complete and no task passed behavior. |
| `complete` | Exact fraction with `numerator` equal to `observedTotal` and `denominator` equal to `firstBehavior`. |

For example, if one task passes behavior in 7 ms and a refusal takes
5 ms without token counts, the elapsed cost is 12 ms per success.
Both token ratios are null. Larger scopes pool attempts and successes
before division. Only scored studies emit costs.

Both scripts are pinned by the private workflow. Replay older evidence
with its original checkout and commitments.
