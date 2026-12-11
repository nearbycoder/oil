# Inspect a web service

Run these [Bash pipelines](run.sh) from the repository root with ripgrep,
GNU awk, jq, fd and GNU coreutils. The optional check also uses `diff`.

```sh
examples/pipelines/run.sh
examples/pipelines/run.sh --check
```

## How the pipelines work

1. **Total failed request time.** The first pipeline selects `ERROR` records in
   [requests.log](fixtures/requests.log).
   Each row contains the time, log level, route and elapsed milliseconds. After
   filtering, awk's `NR` counts failed requests and `$4` supplies each duration.
2. **List enabled API routes.** `jq -r` prints enabled paths from
   [routes.json](fixtures/routes.json) without JSON quotes. Searching for
   `^/api/` keeps the two enabled API routes and excludes the health check.
3. **Rank current and archived logs by size.** `fd -0` sends NUL-delimited
   filenames to `du --files0-from=-`, keeping the space in `requests 1.log`.
   Only regular log files contribute. `du --bytes` reports their exact lengths
   independently of filesystem allocation. `sort -nr` puts the largest first
   regardless of discovery order.

## Run with Oil

With the Oil commands built in `out/bin`, run the same pipelines with
`ogrep`, `oawk`, `ojq`, `ofd` and `odu`. All arguments stay the same and
both modes use the system `sort`.

```sh
examples/pipelines/run.sh --oil
examples/pipelines/run.sh --oil --check
```

`--check` compares stdout with [expected.txt](expected.txt), recorded from
the native commands. It is silent on success and exits nonzero if a command
fails or `diff` finds a difference.
