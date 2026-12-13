# PostgreSQL and MySQL over loopback HTTP

Both runs checked every byte of **62,976 timed responses** and 6,912
warmups from the [Oil notes service](../../../bootstrap/lib/web/async/).
Each request used a new HTTP connection. Oil reused local database
sessions. Single-client and mixed-workload throughput rose in both runs
on both engines. The eight-client PostgreSQL results varied. The mixed
workload's health checks took longer at the 95th percentile on both
engines.

## Results

Each cell shows the baseline and updated service, in that order.
Throughput is successful requests per second. Latency is the 95th
percentile in microseconds. Each number is the median of six trials.

| Engine | Workload | Requests/s, run 1 | Requests/s, run 2 | p95 µs, run 1 | p95 µs, run 2 |
|---|---|---:|---:|---:|---:|
| PostgreSQL | Single | 9,685 → 10,060 | 7,144 → 7,557 | 105 → 102 | 141 → 135 |
| PostgreSQL | Eight | 13,482 → 13,912 | 13,773 → 13,410 | 802 → 797 | 810 → 777 |
| PostgreSQL | Large | 10,385 → 10,445 | 10,356 → 10,565 | 990 → 1,056 | 998 → 1,038 |
| PostgreSQL | Mixed | 9,026 → 9,196 | 8,783 → 8,986 | 7,268 → 7,292 | 7,304 → 7,316 |
| PostgreSQL | Queued | 273 | 272 | 30,296 | 30,022 |
| MySQL | Single | 7,410 → 8,389 | 6,368 → 6,916 | 141 → 124 | 165 → 150 |
| MySQL | Eight | 10,892 → 11,847 | 9,526 → 9,885 | 933 → 900 | 1,099 → 1,095 |
| MySQL | Large | 8,482 → 8,808 | 6,873 → 7,149 | 1,222 → 1,155 | 1,477 → 1,463 |
| MySQL | Mixed | 8,173 → 8,973 | 6,960 → 7,562 | 6,534 → 6,406 | 6,727 → 6,595 |
| MySQL | Queued | 304 | 307 | 27,854 | 26,991 |

The **Queued** case runs only on the updated service. All eight clients
received the expected rows through two SQL connections. The baseline
rejects requests once both connections are busy.

The mixed workload includes 32 health probes per trial. Their p95
latency rose from 266 to 401 µs and from 303 to 425 µs on PostgreSQL.
On MySQL it rose from 271 to 274 µs and from 404 to 421 µs. PostgreSQL
also showed higher p99 latency on eight-client small reads, from 885
to 949 µs and from 887 to 1,086 µs. Large PostgreSQL reads followed
the same pattern, from 1,089 to 1,202 µs and from 1,071 to 1,226 µs.
MySQL p99 improved across the four comparable workloads in run 1.
In run 2 it rose on single-client, eight-client and large reads.

The host was shared. CPU frequency, other work and scheduling can affect
a short trial. For example, identical PostgreSQL baseline images produced
9,685 and 7,144 requests/s on the single-client case. Treat the numbers
as local observations. They do not establish an isolated driver speedup
or a production capacity limit.

## Workloads and measurements

| Workload | Clients | Session limit | Timed requests per trial | Requests |
|---|---:|---:|---:|---|
| Single | 1 | 1 | 256 | Read a 128-byte row from eight rotating keys |
| Eight | 8 | 8 | 512 | Same reads with eight clients |
| Large | 8 | 8 | 256 | Read a 4,096-byte row |
| Mixed | 8 | 8 | 256 | 208 small reads, 16 reads with a 6 ms SQL sleep and 32 HTTP health checks |
| Queued | 8 | 2 | 64 | Every read sleeps for 6 ms in SQL, with room for six waiting jobs |

Each trial launches a fresh service, sends 32 checked warmups and then
starts timing. A single Python process maintains up to the requested
number of outstanding connections, replacing each one after EOF. Each
latency starts before socket creation and ends at EOF. Throughput divides
the request count by elapsed time including response checks. The client
compares the entire HTTP response against the expected status line,
headers and body. No response is dropped or retried. Percentiles use
the nearest rank within each trial. The two services alternate which
runs first in each pair.

The client, service and database share logical CPU 11 on an AMD Ryzen
AI Max+ 395, Linux x64. Both runs used PostgreSQL 18.6 and Oracle MySQL
Community 8.4.13 with temporary Unix-socket-only clusters. The comparison
covers the service as a whole, including path matching, packet batching,
polling and response transfer. There is no TLS or HTTP keep-alive here.
The [component tests](../../../bootstrap/lib/web/async/verify.py)
exercise writes, failures, cancellation and transaction lifetimes
separately.

## Reproduce

The baseline service and the compiler for **both** builds come from Git
revision `ef0ffef565c5caf1e4721be7c9e7a8ed456e52ea`. The runner checks the
Linux x64 seed against that revision's `bootstrap/SHA256SUMS`. Its SHA-256
is `3c45b8a170fbe73586cb9d4ca3149a0aac1709f2f6a37ccdfc812a511fc0ec58`.
Each image passes `check --json --checked` and
`build --checked SOURCES -o NEW --target linux-x64`. The updated service
uses checkout sources. [Run 1](run-1.json) and [run 2](run-2.json)
retain source and image hashes, checks, workload digests, machine data,
launch order, elapsed times and every measured latency in request order.

From the repository root, use the [server variables](../../../bootstrap/lib/web/README.md#verification-and-targets)
and a Git checkout containing the reference revision. Choose a logical
CPU available to the process and a fresh result path.

```sh
python3 -IB bench/agent/sql-04/run.py --cpu 11 /tmp/oil-sql-new.json
python3 -IB bench/agent/sql-04/report.py --sources /tmp/oil-sql-new.json
```

To check the stored evidence without database servers, run
`python3 -IB bench/agent/sql-04/report.py`. The report prints
requests/s, p50, p95 and p99 latency in microseconds, with health p95 last
for mixed workloads. Add `--sources` to verify the reference compiler and
sources against Git and the measured checkout sources against local files.
