# Bootstrap verification coverage

Run from a Linux checkout with Python 3.11+ and its standard library.

```sh
python3 -IB bootstrap/tests/coverage-audit/test_audit.py
python3 -IB bootstrap/tests/coverage-audit/verify.py
python3 -IB bootstrap/tests/coverage-audit/verify.py --verbose
```

The audit reads the working tree, including new untracked suites. It never
sources scripts, imports the suites, runs a seed, queries a CI service or
reads emulator settings. It ignores its own directory. The fixture tests
create temporary trees here. Use `--root PATH` to check another tree.

A gap exits 1. The checker reports missing GitHub Actions configuration
separately so it can run in a checkout that has no workflows. Add
`--require-ci` to fail on absence too. When workflows exist, both the
local driver and the union of eligible CI steps must cover the inventory.
A CI step running `scripts/verify.sh` inherits its checks. A CI-only
invocation cannot repair a missing local invocation.

## What the output means

* **default** means a command or selected helper call is present on the
  Linux path. Use `--verbose` to see the calling file and shell line.
  Counts include wrappers, their child checks and individual build
  comparisons. They do not count assertions or prove a successful run.
* **conditional** requires the specified route to remain in the driver.
  This includes Relay HTTPS and WSS with `CADDY`, the Crude checks,
  PNG interoperability, the guest regex
  suite and Darwin fault injection. The Mac tools `--stage` command runs
  when building a bundle. Staging does not execute the Mac binaries.
* **manual** identifies the separate counter oracle, live GDB capture and
  locked Mac project staging and replay. **external** identifies native
  platform and remote entry points. Exact paths in [verify.py](verify.py)
  keep new files in those directories visible.
* **opt-in flag absent** in verbose output identifies selected additional
  modes outside the usual invocation. Check their prerequisites before
  enabling them. The audit requires `--exact` to reach both the shell
  wrapper and Python runner for obligations, loan intervals,
  [ownership probes](../ownership-probes/), [helper chains](../helper-chains/)
  and [capture boundaries](../capture-edge/). Otherwise the runner could
  report an accepted mutation and still exit successfully.

Linux target verification can build and inspect an image while skipping
execution. Nothing here establishes that QEMU, Wine, a debugger, another
checkout or native hardware was available.

## Scope and maintenance

Discovery covers `verify`, `test` and `check` scripts, including names
with a hyphen or underscore suffix, shell and Python runners, standalone
scripts in `bootstrap/tests/`, Python command-line oracles in test
directories, Wasm preparations and selected additional checks. It skips
timing studies and the agent-cycle example's application driver. Individual
Oil inputs, arbitrary helpers, benchmark suites and new kinds of steps
need separate review. Add unusual entry points to `EXTRA` or extend
discovery, and add a failing fixture for any new syntax.

[The shell reader](shell.py) recognizes literal lists, quoted loop
variables, line continuations, local directory changes, called functions,
simple wrappers and selected interpreter options. It tracks guards and
requires matching build and compare commands for both Linux seeds. The
audit also checks particular Python calls and named Wasm imports followed
by top-level calls. Comments, copies, syntax checks, here-document data
and imports alone give no credit.

[The workflow reader](workflows.py) accepts block-style GitHub Actions
jobs with a literal Ubuntu runner, unfiltered push or pull request events
and ordinary Bash or sh `run` steps, including literal multi-line blocks.
It excludes manual triggers, guarded jobs or steps and allowed failures.
It does not resolve matrices, reusable workflows, dependencies, expression
values, YAML aliases or other CI providers.

These readers implement the repository's conventions. They cannot decide
general control flow, interpret generated shell or prove that an
invocation performs useful work. Rewriting a guard, using computed paths
or moving checks into an unfamiliar wrapper can require a matching change
to this audit. Keep the fixture tests and the full verification run.
