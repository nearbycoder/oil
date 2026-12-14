# Building a Mac app with omac

[Raw samples](apple-m6.json) from an Apple M6 on macOS 27.3, Apple
Command Line Tools, SDK 27.2 (26B118), Apple clang 21.0.0 and Python
3.9.6. [Oil source](https://github.com/nearbycoder/oil/commit/81fd199a47bacfc1f0299d2e4f506ea45b1c25fa)
used the v0.4.1 Apple silicon seed to build the native `macos-arm64`
driver with `--must-use --strict-borrows`. The resulting `omac` SHA-256
was `bc44316b9b9bae64bd208be59368839231a052f6ccc79a6a60a20c6008099687`.

The [two Focus starters](../../../docs/mac-apps.md) share a locked model.
**Window** uses the default AppKit controls. **Menu + Crude** adds a menu
bar countdown, popover, field, slider, floating panel and a Crude bitmap.
These are two small applications on one machine. The differences between
columns cannot isolate the cost of Crude or predict a larger app's timings.

## Checked release builds

The [collector](measure.py) called the installed driver directly with
`bundle Focus --release --checked --json`. All times below are milliseconds.
The first sample per variant used an empty private cache after a separate
`doctor`. The SDK and OS were already installed. Later builds used the
same cache with a fresh output path each time. The order of the variants
reversed on successive rounds.

| Stage | Window | Menu + Crude |
| --- | ---: | ---: |
| First command, elapsed | 587.021 | 587.729 |
| Median command, 15 repeats | 224.504 | 223.398 |
| Fastest to slowest repeat | 217.515–246.226 | 216.971–227.536 |
| Median inside build helper | 143.369 | 142.493 |
| SDK lookup | 2.482 | 2.497 |
| Compile and run model tests | 53.680 | 51.541 |
| Check UI | 4.334 | 4.777 |
| Compile Oil object | 4.134 | 4.439 |
| Prepare resources | 1.013 | 1.086 |
| Retrieve AppKit host | 1.973 | 1.937 |
| Link | 55.494 | 55.814 |
| Compile object + link, paired | 59.490 | 60.169 |
| Ad hoc signing and verification | 16.539 | 16.481 |
| Create and verify DMG, one separate sample | 9,918.521 | 9,671.262 |

Stage medians use the 15 repeats except where indicated. The paired value
adds compile and link within each trial before taking the median. It excludes
discovery and host compilation. The wall measurement includes process startup,
interpreter and imports, reporting and teardown. Independent driver output
and signature checks run after the clock stops. On the first builds, compiling
the Objective-C host took 223.249 and 222.195 ms and preparing the resources
took 123.083 and 122.373 ms, respectively. Repeated builds still tested,
checked, compiled, linked and signed each time. The separate disk image runs
took 10,184.919 and 9,936.463 ms end to end. There were no downloads,
Developer ID operations, Apple submissions, update checks or network waits.

## Hidden window samples

Three `profile Focus --press 2 --seconds 2 --json` runs per variant built
with the optimized host, `--checked` and ad hoc signing. The first profile
built its own instrumented host. Each ran with a graphical login session.
The medians below cover process creation to first hidden display, then two
short windows before and after `performClick:` on **Start**. The second
sample includes the click itself. CPU time is process user plus system
time divided by elapsed time for the percentage. Footprint is
`task_vm_info.phys_footprint` at the end of each interval.

| Median | Window | Menu + Crude |
| --- | ---: | ---: |
| Launch to hidden display, ms | 140.655 | 161.087 |
| Initial CPU time, ms | 15.434 | 18.838 |
| Initial CPU, % of one core | 0.766 | 0.942 |
| Initial physical footprint, bytes | 21,103,504 | 24,347,536 |
| After Start, CPU time, ms | 18.734 | 24.967 |
| After Start, CPU, % of one core | 0.930 | 1.243 |
| After Start, physical footprint, bytes | 21,349,288 | 24,789,904 |

Every initial interval had zero timer events and zero frame copies.
All six second intervals saw one timer callback. The Crude path allocated
one bitmap on launch and reused it for one new frame after Start. See
[the probe](../../../bootstrap/targets/macos/appkit/profile.m) and raw
records for resident and peak memory. These short runs include startup
work and omit visible composition. They cannot establish sustained CPU
use, battery life or display latency.

## Reproduce

On Linux or Apple silicon, run the offline audit at the repository root.
With an exact checkout supplied to `--rebuild`, the verifier also rebuilds
the Mac driver, regenerates both sets of locks and compares every Oil object
digest. The Linux version uses a Linux-hosted cross driver for that step.

```sh
dir=bench/agent/mac-app
python3 -IB "$dir/measure.py" verify "$dir/apple-m6.json" --rebuild .
python3 -IB "$dir/test.py"
```

If the driver changes, pass the recorded source checkout to `--rebuild`.
The raw pin and mutation tests guard the stored evidence. Replaying the
recording checks data consistency and output identity. It cannot reproduce
the original load or remeasure the elapsed times.

For a new run, use a trusted Apple silicon checkout with an active desktop
and Command Line Tools. Keep the installed driver, input revision and
output report together. Use a new file for each collection.

```sh
out=$(mktemp -d)
dir=bench/agent/mac-app
(cd bootstrap && shasum -a 256 -c SHA256SUMS)
bootstrap/tools/omac/build.sh "$out/omac"
python3 -IB "$dir/measure.py" collect "$out/run.json" \
  --driver "$out/omac" --revision "$(git rev-parse HEAD)"
python3 -IB "$dir/measure.py" verify "$out/run.json" --rebuild .
```
