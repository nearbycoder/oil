# Can a passing project check predict a clean verification?

At `d853660`, **all 84 cached requests matched their uncached partners**
across four traces of the [stock project](../../../bootstrap/examples/project/).
The fixed selection still passed six times when a clean verification failed.
The [observations](risk-d853660.json) are separate from the [timing study](README.md).

The verifier requires a successful locked build, the original test identities,
a passing full suite and the counter's documented output `Remaining stock: 12`
followed by LF. It rejected **14 of 24 transitions** after the four passing
starts. Four requests stopped at the compiler, eight failed tests, one lost
a test and one passed the full suite with the wrong output. Two test failures
also changed output.

| Predict success from | False passes | False rejections | Failing test results omitted |
|---|---:|---:|---:|
| `oproject check` alone | 10 | 0 | No tests requested |
| Check and the original two focused tests | 6 | 0 | 6 |
| Check and the current `odelta` selection | 3 | 0 | 1 |
| Same plan plus previously observed failures | 2 | 0 | 0 |

Each prediction covers the same 24 transitions, including one retry and
restorations. A false pass means a policy accepted a rejected snapshot.
An omission counts an individual failing test in the full suite that the
selection missed, even when another selected test failed. For example,
`private/both-branches` failed both `test_exact_stock` and `test_shortfall`.
The fixed selection caught the first and still rejected the change.

## Where the predictions went wrong

* **Imported constants.** Changing `PACK_SIZE` from 4 to 5 changed the
  caller's `REQUESTED` from 8 to 10. All selections caught the failed
  assertion. Moving the expectation from 12 to 10 made every test pass.
  Only the independent output check still failed. Raising the pack size
  to 11 violated the caller's upper bound of 20 on two consecutive checks.
* **Private edits and changing risk.** [ovis](../../../bootstrap/tools/ovis/)
  checked the exports on every private snapshot. Editing an unused helper
  reused the focused runner. Replacing subtraction with addition inside
  `short_by` broke only `test_shortfall`. The first plan caught it. The
  next edit changed `requested_units` from 8 to `4 + 4`. Comparing only
  those adjacent snapshots selected just `test_remaining`. Carrying the
  previously observed failure caught the still-broken shortfall. Swapping
  the private helper's same-typed parameters also escaped the fixed tests.
* **Test identity.** Renaming `test_remaining` to `test_inventory` gave
  the planner a passing new test. Both plan policies missed the removal.
  The old fixed name failed discovery and the full baseline reported the
  missing and added identities before execution.
* **Generic records.** Reordering `Pair<T>` silently changed a positional
  constructor's demand from 8 to 20. The remaining-stock assertion failed
  and the application printed zero. Labels repaired the call. An update
  worked until a Boolean replacement conflicted with its `Pair<u64>` base.
* **Typed options.** Changing `none` to `some(0)` bypassed the fallback
  quantity of 7. Only the unselected shortfall test failed. Returning
  `some(false)` in the `option<u64>` function stopped compilation.

## What ran

The [runner](risk.py) uses the [cumulative edits](risk_cases.py) and
[original oracle](oracle.py). Every snapshot gets a new directory and
an independently checked lock. A private cache survives within each trace.
Each snapshot pairs locked `check`, `build` and `test --only test_remaining
--only test_exact_stock` with and without `--cache-dir`. Exit codes and
parsed reports must agree after removing only the cache metadata. The
runner checks the compiler report against a direct seed check. It compares
successful executable bytes and runs the uncached executable. A rejected
check must leave no executable or successful cache entry.

Each command reported seven snapshot hits. The focused runner hit eight
times in 23 lookups. Four rejected checks and one discovery failure never
reached that lookup. The JSON stores hit flags and uses null for a skipped
lookup. Absolute tool paths affect cache keys, so the runner checks key
relationships during replay and saves stable lock and image digests.

[odelta](../../../bootstrap/tools/odelta/) compares each pair of adjacent
sources in resolved order. The imported trace kept `use receipt;`. The
others put the same order directly in `Oil.pack`. The planner requested
all tests with reason `imports` on five transitions and `unresolved` on
the four option transitions. Other plans can also reach all three tests
through callers. After a successful check the runner executes the planned
names with uncached `--only` requests. An empty plan skips tests. The
`carry` policy adds any failures it saw on its last run. Identical lists
share one execution. Neither selection reads the verifier's results.

The first real uncached full report in each trace supplies `--baseline`
on every subsequent full request. Test names, locations, failure codes,
baseline differences and compiler diagnostics must match the fixtures.
In the JSON, `selections` lists errors per policy, `rejected` explains the
verifier verdict, `wrong` names policies that predicted it incorrectly and
`missed` lists omitted failing tests. `plan.tests` gives the planned names,
with extra retained failures in `plan.carried` when needed.

## Reproduce

From the repository root, run the offline unit tests with Python 3.11+.
The second command replays the pinned observations on Linux x64 with Git,
Bash, awk, GNU coreutils and executable temporary storage. The third command
writes a new report to stdout.

```sh
python3 -B -m unittest bench.agent.incremental.test_replay bench.agent.incremental.test_risk
python3 -B -m bench.agent.incremental.risk
python3 -B -m bench.agent.incremental.risk --record > /tmp/oil-risk.json
```

Replay reads the seed and tools from local Git revision
`d853660b6bb704159203c63cb66b26ac021b787d`, checks the seed against its
manifest and requires the stock files to match the pinned project.
Use a trusted checkout with the listed inputs available. The experiment
executes locally compiled programs. It measures no timing. These deliberately
chosen edits on a single three-test application cannot estimate failure
rates on other projects or establish the safety of skipping verification.
