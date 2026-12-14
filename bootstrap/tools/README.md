# Oil tools and freestanding commands

To edit a locked application, start with [ochange](ochange/).
On Apple silicon, [omac](omac/) builds freestanding programs and
[native Mac apps](../../docs/mac-apps.md). On Linux, [odriver](odriver/)
creates CLI, API and desktop projects.
For other tasks, choose a [developer tool](#developer-tools), build the
[five Linux commands](#search-files-and-process-data) or try the
[streaming pipeline](#seven-streaming-commands). Run commands from the
repository root with the [native compiler](../README.md) for your host.
Some tools also require Bash or Python. The [hosted commands](../../tools/README.md)
use the Rust toolchain.

## Developer tools

Run `bootstrap/tools/oilbox/oilbox list` to see which tools
[oilbox](oilbox/) can install privately on this host. Its Python driver
offers eight tools on Linux x64 and ARM64 and six on Apple silicon.
For tools outside that catalog, use the linked build instructions.

### Build an application on main

- [oil](oil/) wraps the Linux project driver, adds pinned local packages
  and builds a distributable archive. The [VS Code extension](../../editors/vscode/)
  offers diagnostics, completion and source navigation in locked projects.
- [oschema](oschema/) generates typed SQL accessors and migration plans for
  PostgreSQL and MySQL. [orepair](orepair/effects.md) traces a missing
  capability through callers and checks a reversible multi-file change.
- [odriver](odriver/) creates CLI, API and Crude desktop projects on Linux.
  Use `dev DIR --checked` to rebuild, test and restart on a passing edit.
- [oapi](oapi/) turns records and route descriptions into JSON codecs,
  an HTTP client, a route table and OpenAPI. Try the [notebook](../examples/notebook/).
- [oextend](oextend/) combines [interpolation and loops](osyntax/),
  [named workspace](ospace/), [generic enums](oenum/) and
  [block cleanup](oscope/) before checking the generated source.
- [ochange](ochange/#refactor-across-packages) checks renames and signature
  changes across packages. [ovariant](ovariant/) handles record fields
  and enum variants. [otest](otest/) selects affected tests between
  passing snapshots.

### Inspect source and compiler output

| Task | Where to start |
| --- | --- |
| Check a builtin or compiler limit | [profile](../agent/profile/) queries the embedded [Linux inventory](../agent/README.md). [odescribe](odescribe/) reads either Linux compiler image without executing it. |
| Find callers or dependencies | [oindex](oindex/) lists references. [ocontext](oagent/native-context.md) follows a name or cursor across files in compiler order. [osession](osession/) answers JSON queries on one snapshot. Restart after edits. |
| Check a changing buffer on Linux | [ocheck](ocheck/) accepts length-prefixed single-file programs up to 65,536 bytes. [olsp](olsp/) provides editor navigation and an optional companion checker. |
| Locate a cycle on Linux | Save an [ocycle](ocycle/) snapshot before [`check --json --detail`](../README.md#diagnostics-for-agents). Give `ocycle context` that snapshot, all files in load order and the trace on stdin. |
| Format a document | [ofmt](ofmt/) reads stdin. [oformat](oformat/) returns versioned LSP edits for one JSON request on Linux. |
| Map compact diagnostics back to source | Run [ofmt](ofmt/) with `--compact` for text and `--compact --json` for the token map. Give [ounmap](ounmap/) on Linux the original, compact copy, map and file-local `byte`. |
| Try experimental syntax on Linux | [oarray](oarray/) adds arrays of records and local constant indices. [oprotocol](oprotocol/) accepts `--specialize` to select instances at typed calls. Check and build the emitted Oil. |

### Review a change

| Task | Where to start |
| --- | --- |
| Review errors and early exits | [olint](olint/) flags likely mistakes. Add `--must-use` for swallowed errors. On Linux, [oguard](oguard/) shows exits that leave a result unread. |
| Investigate a write or stale handle | [oloan](oloan/) checks slice overlaps during a borrow. [oresource](oresource/) tracks arena, owned storage and region handles. Both are optional Linux analyses. |
| Review public interfaces | [odoc](odoc/) compares APIs. [oeffects](oeffects/) traces required capabilities to calls. On Linux, [ovis](ovis/) checks exports, direct imports and effect limits. [ointerface](ointerface/) checks a provider against a consumer's versioned contract before emitting separate source files. |
| Change labeled field literals | [ofield](ofield/) proposes one boolean or unsigned integer edit. [obatch](obatch/) checks several together with the compiler. It rejects `use` and runs no tests. |
| Repair quoted call arguments | [orepair](orepair/) proposes one edit from a detailed diagnostic. [ofix](ofix/) rechecks explicit files after each edit. Exit 1 can include a partial patch with errors remaining. |

### Work with a locked project

Try the [route change](ochange/#try-one-change), [two-package counter](../examples/project/)
or [binary decoder](../examples/frames/) on Linux x64, Linux ARM64 or
Apple silicon. Use trusted projects and policies. Planning a change runs
compiled tests on the host.

For a first query, run these commands with Python 3.8+, Bash and the
checkout seed. Keep the private directory outside the project.

```sh
set -eu
c=bootstrap/tools/ochange/ochange
project=bootstrap/tools/omigrate/route
export OCHANGE_DIR="$(mktemp -d)"
"$c" inspect "$project" > "$OCHANGE_DIR/start.json"
snapshot=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["snapshot"])' < "$OCHANGE_DIR/start.json")
"$c" page "$project" "$snapshot" source routes::velocity
```

The declaration reads the scheduled speed from `r.speed`. For its callers
change `source` to `refs`. Use `impact` for transitive users. Follow
`next` with `--cursor NEXT` until null. Inspect again after each edit.

| Task | Where to start |
| --- | --- |
| Plan, apply or reverse an edit | [ochange](ochange/) accepts exact function replacements and optional field migrations. Review `show PLAN_SHA256 diff` and `checks`. Validate and apply against the original snapshot. Roll back against the resulting snapshot. |
| Inspect the complete evidence | [otransaction](otransaction/) validates declaration edits on copies and returns both locks and a reverse request. [omigrate](omigrate/) handles optional fields, publication and interrupted write recovery. |
| Query symbols across packages | [ocontext03](ocontext03/) answers JSON lines on one checked snapshot. On Linux [oprojls](oprojls/) adds project diagnostics, draft navigation and mapped address lookup over LSP. |
| Run a project offline on Linux | The standalone [odriver](odriver/) checks, tests, builds, formats and documents vendored projects for its host CPU. Get a verified binary from the [driver manifest](https://nearbycoder.github.io/oil/drivers.json) or build it locally. |
| Resolve dependencies or build | [opack](opack/) verifies the lock and orders vendored sources and imports. [oproject](oproject/) checks, tests and builds separate files, preserving the scope of `private fn`. |
| Compare two builds | [oinvalidate](oinvalidate/) reports changed declarations, affected callers and tests. On Linux [obuild](obuild/) can reuse eligible machine code across edits. It always writes a new executable. |
| Plan a refactor | [oagent](oagent/) checks impact and proposes a rename or record labels. [orename](orename/) checks a saved plan for several typed renames. Both compare host images and run tests before publishing a diff. |
| Repair a broken build | [oheal](oheal/) diagnoses without running tests. Its repair command tests the candidate before publishing a patch. Follow the [mixer example](../examples/agent-cycle/) on Linux. |
| Select and run tests | [odelta](odelta/) compares two sets of files to prioritize tests. Give [`oproject test PROJECT --baseline FILE`](oproject/#tests) a passing full report to catch missing tests. |

Review patches against the original snapshot, including vendored files
and `Oil.lock`. If the bytes changed, repeat the query. Recheck and test
the complete program after applying a patch.

### Reproduce a failure

* Use [`oil model`](../models/) on Linux to generate schedules. Keep the
  replay token to run the same events against a fix.
* Build with `--map` and give [oaddr](oaddr/) the matching map and executable
  to resolve a [stack](../examples/stack-trace/) or inspect neighboring
  instructions. Apple silicon map generation requires a
  [compiler rebuilt with `--maps`](../targets/macos/README.md#optional-source-maps).

## Search files and process data

Build in Bash with a Linux seed for your machine. Each of these five
executables uses only Oil and system calls. On Linux ARM64 change the
compiler path to `bootstrap/seeds/oil-linux-arm64`. The five destination
paths must be new.

```bash
compiler=bootstrap/seeds/oil-linux-x64
mkdir -p out/freestanding
"$compiler" build bootstrap/lib/utf8/{codec,packed}.oil bootstrap/lib/utf8/unicode/{fold_data,classify,category}.oil bootstrap/tools/ogrep/{options,regex,search,decode,multiline,main,paths,entry}.oil -o out/freestanding/ogrep
"$compiler" build bootstrap/lib/time/{calendar,arithmetic,parse}.oil bootstrap/lib/utf8/codec.oil bootstrap/lib/utf8/unicode/{fold_data,classify}.oil bootstrap/tools/ofd/{options,filter,walk,main}.oil -o out/freestanding/ofd
"$compiler" build bootstrap/lib/time/calendar.oil bootstrap/tools/odu/{inodes,zone,walk}.oil -o out/freestanding/odu
"$compiler" build bootstrap/lib/ascii.oil bootstrap/lib/utf8/unicode/{category,classify,fold_data}.oil bootstrap/tools/oawk/number.oil bootstrap/tools/ojq/{scan,read,output,query,contracts,builtins,regex,stream,expression,main}.oil -o out/freestanding/ojq
"$compiler" build bootstrap/tools/oawk/{number,regex,records,engine,main}.oil -o out/freestanding/oawk
```

The commands above use shell brace expansion. Try them from the same directory.

```sh
out/freestanding/ogrep -F -n 'fn main' bootstrap/smoke.oil
out/freestanding/ofd -j 1 -H -I -t f -e oil '' bootstrap/lib
out/freestanding/odu -sbl bootstrap/lib
printf '%s\n' '{"user":{"name":"Ada"}}' | out/freestanding/ojq -r .user.name
printf '1,3\n2,4\n' | out/freestanding/oawk -F, '{ s += $2 } END { print s }'
```

| Command | Current scope |
|---|---|
| [ogrep](ogrep/README.md) | Directory traversal, literal and regex search, multiline matching, context and output selection |
| [ofd](ofd/README.md) | Directory traversal, ignore rules, glob, type, extension and path filters |
| [odu](odu/README.md) | Apparent and allocated sizes, links, thresholds and exclusions |
| [ojq](ojq/README.md) | JSON streams, projections, filter definitions, updates, sorting and formatting |
| [oawk](oawk/README.md) | Records, regexes, associative arrays, control flow and numeric reductions |

Each directory includes its own `verify.sh` and documents limitations.
For a cross-check on x64 set `QEMU_AARCH64` to the path of a user-mode
emulator. The [benchmark harness](../../bench/freestanding.py) rebuilds
the compiler, compares images and checks outputs against the same fixtures
as the [general hosted tools](../../tools/README.md) before timing.

The [x64](../../bench/results/standalone-x64.json) and
[emulated ARM64](../../bench/results/standalone-arm64.json) reports each
cover 735 selected cases. To check a new build against the installed native
commands, run `python3 bench/standalone_parity.py --gaps`. These tests check
stdout and exit status. Each tool guide describes remaining differences.

## Seven streaming commands

Run [the state log example](../examples/streams/run.sh) on Linux x64 or
ARM64. It builds all seven programs in a temporary directory, skips a
header and footer, extracts and normalizes state names, then collapses
adjacent duplicates. Returning to a previous state starts a new visit.

```sh
bootstrap/examples/streams/run.sh
bootstrap/examples/streams/run.sh --check
```

The first command prints five visits and the route
`READY>RUNNING>PAUSED>RUNNING>COMPLETE`. The second compares the report
with a fixed expected file and the same pipeline using GNU coreutils.
The example uses a simple separator with no CSV quoting. Use the
[CSV reader](../lib/csv/) when quoted fields are possible.

| Command | Use |
|---|---|
| [owc](owc/) | Count lines, words, bytes and display columns |
| [ohead](ohead/) | Take a prefix or omit a suffix by bytes or records |
| [otail](otail/) | Read a suffix or start at a given position |
| [ocut](ocut/) | Select field lists, byte ranges or UTF-8 characters |
| [ouniq](ouniq/) | Group, count and filter consecutive runs |
| [opaste](opaste/) | Merge parallel streams or join records with delimiters |
| [otr](otr/) | Translate, delete and squeeze bytes |

Each directory contains a `build.sh` that takes a new output path and
`linux-x64` or `linux-arm64`. For example, to keep one command on x64,

```sh
mkdir -p out
bootstrap/tools/ouniq/build.sh out/ouniq linux-x64
printf 'red\nred\nblue\n' | out/ouniq -c
```

The guides describe buffer limits and differences from GNU behavior.
