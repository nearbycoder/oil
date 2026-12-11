# Inspect a web service

Run these Bash pipelines from the repository root with ripgrep, GNU awk and jq.

```sh
examples/pipelines/run.sh
examples/pipelines/run.sh --check
```

The first pipeline selects `ERROR` records in [requests.log](fixtures/requests.log).
Each row contains the time, log level, route and elapsed milliseconds. After
filtering, awk's `NR` counts failed requests and `$4` supplies each duration.

The second pipeline uses `jq -r` to print enabled paths from
[routes.json](fixtures/routes.json) without JSON quotes. Searching for
`^/api/` keeps the two enabled API routes and excludes the health check.

With the Oil commands built in `out/bin`, run the same pipelines with
`ogrep`, `oawk` and `ojq`. Only the command names change.

```sh
examples/pipelines/run.sh --oil
examples/pipelines/run.sh --oil --check
```

`--check` compares stdout with [expected.txt](expected.txt), recorded from
the native commands. It is silent on success and exits nonzero if a command
fails or `diff` finds a difference.
