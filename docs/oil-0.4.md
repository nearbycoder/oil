# Oil 0.4 acceptance plan

A developer should be able to install Oil, create a checked project, use
a database, ship a browser and desktop client, and deploy a service that
keeps both clients up to date. [Relay](../bootstrap/examples/relay/)
is the integration example. A change must survive a server restart and a
client reconnect. A stale edit must leave the committed board intact.

## Beta build

Start with the [beta notes](releases/v0.4.0-beta.md). Use the
revision in the download manifest to select the source, tests and hashes.
The [v0.3.0 release](releases/v0.3.0.md) stays available at its own tag.
The [alpha](releases/v0.4.0-alpha.md) introduced the new language features.
The [development snapshot](releases/v0.4.0-dev.md) records the starting point.

## Alpha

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

## Beta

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

## Release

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
