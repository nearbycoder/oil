# Oil 0.4 release checks

A developer should be able to install Oil, create a checked project, use
a database, ship a browser and desktop client, and deploy a service that
keeps both clients up to date. [Relay](../bootstrap/examples/relay/)
is the integration example. A change must survive a server restart and a
client reconnect. A stale edit must leave the committed board intact.

## Release evidence

Start with the [0.4.2 notes and hashes](releases/v0.4.2.md) for the
[Mac app driver](mac-apps.md). The [Apple silicon run](platform-bootstrap.md#mac-apps-in-042)
covers native launch, the SDK link, AppKit events, disk packaging and
a disposable upgrade. Use the [0.4.1 notes](releases/v0.4.1.md) for
[signed workspace cells](../bootstrap/README.md#signed-workspace-cells).
The [0.4.0 notes](releases/v0.4.0.md) retain the original release hashes.
Use the revision from each download manifest to select the matching
source, tests and dependencies. The [development snapshot](releases/v0.4.0-dev.md),
[alpha](releases/v0.4.0-alpha.md) and [beta](releases/v0.4.0-beta.md)
describe earlier stages. The [v0.3.0 release](releases/v0.3.0.md)
remains available at its tag.

| Area | Checks | Scope |
| --- | --- | --- |
| Native language | [Generic enums](../bootstrap/tests/native-enums/), [interpolation](../bootstrap/tests/native-interpolation/), [iteration](../bootstrap/tests/native-iteration/), [block cleanup](../bootstrap/tests/native-cleanup/) | Typed successes, invalid programs, early exits and effects. Linux x64 and ARM64 self-rebuilds and cross-builds. |
| Portable programs | [Locked readings](../bootstrap/examples/readings/), [install replay](../bootstrap/tests/install-03/), [capability matrix](../bootstrap/agent/capabilities/) | Four compiler downloads, three project drivers, Windows built-in project commands and both Wasm modes. [Execution limits](platform-bootstrap.md) apply. |
| Store | [Snapshots and indexes](../bootstrap/lib/store/), [durable replacement](../bootstrap/tests/durable/) | Both file versions. Interruptions, rename and sync failures, restart and explicit reporting of uncertain durability. |
| Package and edit | [Offline registry](../bootstrap/tools/oil/), [locked logger](../bootstrap/tests/release-edit/), [project server](../bootstrap/tools/oprojls/), [VS Code](../editors/vscode/) | Transitive pins, installation rollback, edits and inverses, source lookup and debugging. |
| Service | [Relay](../bootstrap/examples/relay/), [HTTPS and WSS](../bootstrap/examples/relay/deploy/), [SQL sessions](../bootstrap/lib/web/async/) | Cross-client updates, team separation, conflicts, restart, cancellation and transactions with PostgreSQL and MySQL on Linux. |
| Crude | [Desktop edits](../bootstrap/examples/relay/desktop/), [gallery](../bootstrap/tests/gallery/), [baseline](../bootstrap/tests/crude-03/) | X11, clipboard, resizing, state trees, rendered frames, original transit replay. Crude's own suite covers Daybook. |
| Cost | [Build runs](../bench/agent/build-04/) and [SQL runs](../bench/agent/sql-04/) | Pinned inputs, workloads, launch costs, memory, latency and regressions. Measurements refer to the revisions in those reports. |

## Reproduce from Linux x64

Use a full clone with the older Git objects for the history tests.
Install the [build dependencies](../README.md#verify-a-checkout),
[install replay tools](../bootstrap/tests/install-03/#coverage-and-dependencies)
and [browser layout dependencies](../tests/site-layout/). Point
`CRUDE_ROOT` to a Crude checkout with its Git history, including the
[pinned desktop revision](../bootstrap/examples/relay/desktop/crude.rev).
Use a writable executable temporary directory.

Set `QEMU_AARCH64`, `QEMU_X86_64`, `WINE`, `CHROMIUM`, `PNG_MAGICK`
and `XVFB` to executable paths. Provide the matching wineserver next
to Wine. Set `XSERVER` for the [Crossing tests](../bootstrap/examples/transit/editor/),
`PLAYWRIGHT_MODULE` for the Chromium tests and `CADDY` for the
[paired TLS test](../bootstrap/examples/relay/deploy/#verify-locally).
For real local databases, set `OIL_TEST_POSTGRES` and `OIL_TEST_MYSQL`
as in the [web verifier](../bootstrap/lib/web/#verification-and-targets).
The optional tests report only the hosts and dependencies actually used.

```bash
set -euo pipefail
export OIL_VERIFY_HISTORY=1 OIL_VERIFY_RELEASE=1 OIL_RELAY_DOWNLOADS=1
export OIL_REQUIRE_GDB=1 CRUDE_GALLERY=1 RELAY_TEST_HEARTBEAT=1
work=$(mktemp -d)
scripts/verify.sh | tee "$work/verify.log"
pages=$(sed -n 's/^Built \(.*\/out\/pages\.[[:alnum:]]*\)$/\1/p' "$work/verify.log" | tail -1)
test -f "$pages/install.json"
node tests/site-layout/check.mjs "$pages"
node tests/lab.mjs "$pages" --browser
python3 -IB bootstrap/tests/install-03/verify.py "$pages" --record "$work/install.json"
python3 -IB bootstrap/tests/release-edit/verify.py --pages "$pages" --record "$work/edit.json"
python3 -IB bootstrap/tests/durable/verify.py --both --assembly
python3 -IB bootstrap/tests/route-cross/verify.py --require-all
bootstrap/tests/numeric-core/verify.sh --portable
bootstrap/lib/web/verify.sh --portable
```

Keep the staged directory until the published files match its revision,
byte counts and hashes. For a Crude update run its
[`tools/check-oil.sh`](https://github.com/nearbycoder/crude/blob/main/tools/check-oil.sh)
against the same Oil tag and verify the resulting gallery lock and Daybook
in the browser.

## Original acceptance plan

### Alpha

- Compile generic enums, interpolated output and scoped cleanup directly
  with the Linux compiler. Exercise successful runs, checked failures,
  early returns and effects. Compare compiler rebuilds across both CPUs.
- Check array and byte iteration on both Wasm modes and Windows. Document
  any target differences and replay project commands outside Linux.
- Improve the standalone Oil store with indexed lookups, independent read
  snapshots and an explicit durable commit path. Exercise interrupted
  writes, failed commits and reopening the previous file.
- Resolve and verify transitive packages offline. Detect changed inputs
  before installation and test local deployment and rollback.
- Exercise pooled SQL operations with real PostgreSQL and MySQL servers.
  Keep the embedded engine independent of both servers and SQLite.

### Beta

- Change a shared Relay board from each client. Check authenticated
  updates, disjoint teams, stale writes, pushed snapshots and recovery
  after disconnection. Test HTTPS and secure WebSockets with a documented
  TLS boundary and no public test endpoint.
- Exercise text entry, clipboard, resizing and accessible controls in
  Crude. Run a browser application with Oil compiled to Wasm. Verify
  matching Oil and Crude revisions together.
- Test completion, cross-file edits and debugging against a real locked
  project. Keep diagnostics bound to the source used to build the image.
- Measure end-to-end build time and resource use, including preparation.
  Report the compiler, target, workload, repetitions and any regressions.

### Release

1. Run the [integrated Linux checks](../scripts/verify.sh) and the
   [Crude compatibility checks](../bootstrap/tests/crude-03/). Check
   generated inventories, compiler rebuilds and verifier registration.
2. Stage the [website and downloads](../scripts/pages.sh). Replay offline
   installs, build from the staged commands and test the release edit.
   Record which binaries ran on hardware, under emulation or via adapters.
3. Publish the verified source and hashes, preserve previous tags, and
   compare the live downloads to the tested artifacts. Update the Crude
   compiler pin and verify its published example.

The [blind agent study](../bench/agent/edit-study/) remains deferred.
It needs independent custody, an isolated runner and two approved agent
configurations. Command timings and edit replays cannot establish an
improvement in agent efficiency.
