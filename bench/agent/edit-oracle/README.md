# Replay clean Oil project edits

[BUILD-1](../../../docs/oil-0.3.md#4-make-the-first-edit-fast) freezes two
locked applications and their edits before work on reuse. The
[release report](v0.2.0.json) records 34 clean snapshots. On Linux x64,
28 built and ran, six failed compilation and two of the 28 runnable
applications deliberately failed a test. There are no timing samples.

## Run from the repository root

Use Linux x64, Python 3.11+, Bash, Git, GNU coreutils and executable scratch
storage. The collector reads local Git objects at the v0.2.0 commit
`7f8c078f3cdfca4fc3184e1ba5fbecab2998840d`. A shallow checkout without
this tree cannot replay it. It verifies the [release seed](../../../docs/releases/v0.2.0.md)
size and SHA-256 before running it. The driver, packager, suite and map
reader also come from this commit. Project checks, builds and tests use
`--must-use --strict-borrows` with no cache.

```sh
dir=bench/agent/edit-oracle
"$dir/verify.sh"
work=$(mktemp -d)
python3 -B "$dir/oracle.py" --collect "$work/clean"
cmp "$dir/v0.2.0.json" "$work/clean/report.json"
python3 -B "$dir/oracle.py" --verify "$work/clean"
```

The [tests](test_oracle.py) replay the frozen report and exercise a stale
lock, a map from an identical executable with different source positions,
an unexpected image after rejection and damaged evidence. Collection
requires a new directory and writes `report.json` last. Verification
rebuilds in a fresh directory. Pass a report file to compare its exact bytes
or a collection directory to compare the file inventory and every file's
contents. The latter includes source maps, executables and raw reports.

## Take one edit

[fixtures.py](fixtures.py) creates ordinary projects without Git or Oil.
Each invocation prints the ordered relative source paths as a JSON array.
For example, prepare both sides of a transitive edit with

```sh
work=$(mktemp -d)
python3 -B bench/agent/edit-oracle/fixtures.py large base "$work/before"
python3 -B bench/agent/edit-oracle/fixtures.py large constant "$work/after"
```

Both roots contain `Oil.pack`, `Oil.lock` and separate Oil files. Pass a
root to [oproject](../../../bootstrap/tools/oproject/). For direct compiler
comparisons, run **in that root**, using the paths as printed, in order.
Absolute paths would change the map and diagnostics.

The project sums ride fares and adds a departure hour. Each zone uses its
own binary tree of calls and private `charge` and `test_hidden` functions.
The fare branch shares a record and a constant across zones. The schedule
branch can change independently. The manifest lists packages in reverse
build order. Each package owns one source. Direct package and import
edges appear in the [opack graph](../../../bootstrap/tools/opack/).
A declaration can also refer to a transitive dependency. For example,
`test_network` calls `fare` without a direct import of `prices`.

| Base | Packages | Functions | Rides | Output |
| --- | ---: | ---: | ---: | ---: |
| small | 9 | 19 | 4 | 27 |
| large | 23 | 4,121 | 2,048 | 2102281 |

Each edit starts from `base` except `rollback`, which restores the exact
base bytes from `failed`. Treat rows as independent transitions.

| Edit | Change and expected observation |
| --- | --- |
| `body` | Add one to each charge in zone zero only. Other private helpers keep their original bodies. |
| `signature` | Give `issue` an extra argument and migrate the caller to pass two. |
| `constant` | Raise the shared fare from three to four. Only `rates.oil` and the lock change. |
| `effect` | Print 8 from `hour` and propagate `stdout` through `departure` and `display`. |
| `dependency` | Add the holiday package, dependency and import. Delay departure by two. |
| `rename` | Rename `issue` to `sell` and update its caller. The executable stays identical while the map changes. |
| `delete` | Remove the clock package, file and reference. Departure becomes zero. |
| `layout` | Insert a word before `Ticket.cost`. The unchanged reader must still return the cost. |
| `location` | Insert a UTF-8 comment. Keep test identities and image bytes while shifting a test and its map. |
| `test-rename`, `test-move` | Rename a test or move it across packages. Full tests pass but the base test guard reports a missing and an added identity. |
| `failed`, `bad-effect`, `bad-layout` | Leave a call, effect declaration or constructor stale. Check, build and test exit 2 with the same diagnostic. |
| `bad-test` | Invert the first assertion. The application prints the original answer. Tests exit 1 with E081, then report the second test passing. |
| `rollback` | Rebuild the original project after the stale call. Reproduce the image, output, map, checks and tests. |

## Use the evidence

```python
from importlib import import_module
from pathlib import Path
import json

f = import_module("bench.agent.edit-oracle.fixtures")
report = json.loads(Path("bench/agent/edit-oracle/v0.2.0.json").read_bytes())
for name in f.PROJECTS:
    for edit in f.EDITS:
        files, graph = f.project(name, edit)
        case = report["projects"][name][edit]
        assert case["parent"] == f.predecessor(edit)
        assert case["lockSha256"] == f.sha(files["Oil.lock"])
```

`files` maps relative paths to bytes. `graph` is the expected
`oil.pack.graph.v1` object. `f.materialize(name, edit, new_path)` takes a
`pathlib.Path` and returns the same ordered paths as the CLI.

The [collector](oracle.py) writes `oil.edit-oracle.v1`. Under
`projects[project][edit]` each row records the parent, all changed paths
including additions and deletions, lock and graph hashes, the complete
direct check, exit statuses and ordered test locations. The matching
`PROJECT/EDIT/` directory contains `project/`, `graph.json`, `check.json`,
`build.json` and `test.json`. Optional `guard.json` captures a separate
`--baseline` request against the clean base suite.

* A successful build adds `image`, `image.map` and `stdout`. The locked
  driver image must match the seed's mapped build byte for byte.
  [oaddr](../../../bootstrap/tools/oaddr/) checks the map against the image
  and ordered sources. Python independently computes the same snapshot
  digest. A closed-form sum over ride IDs checks the actual output and
  the program must exit zero. Stderr from any successful request or
  expected project rejection fails collection.
* Rejections record the exact code, text, path and local and combined byte
  coordinates. They have no image, map, snapshot or run. The base guard
  checks discovered file/name pairs even on rejection. Their coordinates
  come from source and there is no per-test `ok` value. When tests run,
  every row and outcome must match the suite, including private exclusion.

For BUILD-2, use the source bytes and ordered graph to derive declaration
dependencies. The changed path list describes inputs only. For BUILD-3,
compare clean and cached results with the **same** compiler, target, flags
and source paths. The frozen artifact hashes apply to this release seed.
For BUILD-4, seed each first-edit trial with its own parent and keep repeat
requests, failures and rollback separate. This corpus covers synthetic
Linux x64 projects. The future application, cache interruption and reader
concurrency need separate runs.
