# Offline Pages layout check

This optional test uses Node 22 or newer, an existing local `playwright` module
and its cached headless Chromium. If the module lives outside the project, set
`NODE_PATH` to the directory containing `playwright`. No server is needed.

From the repository root, use the directory printed by the Pages build.

```sh
CARGO_NET_OFFLINE=true scripts/pages.sh
node tests/site-layout/check.mjs out/pages.XXXXXX
```

The runner opens a fresh offline context per case and fulfills requests from
the staged Pages directory. It rejects other origins and missing files. Each
case loads the URL once, then measures an actual reload with caching disabled.
Both 1440×900 desktop and 390×844 mobile emulation cover thirteen views.
At 320×640 the two app sections get an extra pass. The initial viewport
contains the title, description and primary action. All three sizes check
button contrast and touch target size, then scroll to every secondary
action and hit test the visible link.

* `/oil/` checks the hero heading, actions and measurement strip.
* `/oil/?example=cut#playground` checks the shot cut slider, keyboard edits,
  compiler output and touch targets for the native object guide.
* `/oil/?example=camera#playground` checks camera names with and without
  an embedded zero byte, plus the native export flag in the agent report.
* `/oil/?example=easing#playground` checks the on-demand binary32 library,
  shot time, camera position, formatting and editor diagnostic locations.
* `/oil/?example=surface#playground` checks the three material buttons, color
  swatch, record fields and rejection of roughness outside its declared range.
* `/oil/#relay` and `/oil/#crossing` check the app previews and setup actions.
* `/oil/#benchmarks` checks the default suite picker, headings and first row
  of the latest command comparison. The build includes these results in HTML.
* `/oil/?suite=pure#benchmarks` checks the first archive while its prerendered
  rows wait for `freestanding.json` and again after the controls become usable.
* `/oil/?suite=apple#benchmarks` checks the title and version controls.
  After measuring the reload, it exercises all eight charts, the download
  links, row counts and the filter for slower and inconclusive results.
* `/oil/?platform=macos#start`, `/oil/?platform=windows#start` and
  `/oil/?platform=reference#start` check
  the requested platform, pressed button and visible install commands.

Fonts, data (including the playground worker's Wasm) and images stay pending
until at least 600 ms after first contentful paint. At 320 px on the Relay
section the test delays the compiler download by an extra 4.5 seconds.
The playground must still run its example, format an edit and rerun it.
A cold worker allows 30 seconds for startup and each program has four
seconds for execution.
The test releases each group in order, checks completion and samples the
visible boxes after two animation frames. It reports the maximum change
in position or size from the pending frame. Missing requests, broken
loads, missing targets or changes over one CSS pixel fail the test.

The observer starts before page scripts on reload. It prints all shift entries
and fails on nonzero cumulative layout shift (CLS). CLS ignores recent input
and uses the largest session sum, with a one-second gap and five-second limit.
The measurement ends after the last group settles. Scrolling, link checks
and changes to the selected benchmark run happen after the measurement.
