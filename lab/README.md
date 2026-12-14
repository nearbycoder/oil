# Oil playground for WebAssembly

Open [the lab](https://nearbycoder.github.io/oil/lab/) to run the
[self-hosted Oil compiler](../../bootstrap/examples/wasm-compiler/) locally
in your browser. The [Rust editor](https://nearbycoder.github.io/oil/#playground)
uses a separate language profile.

- Start with [Hello, Oil](https://nearbycoder.github.io/oil/lab/?example=hello).
  Edit the source for an automatic check. Run with Ctrl+Enter or ⌘+Enter.
- [Quarter turn](https://nearbycoder.github.io/oil/lab/?example=turn) moves
  an orange point through negative and positive x coordinates. The mint
  point shows `(-y, x)` with positive y pointing down. The slider writes
  a signed word to cell 0 before each run. Try `cell_i64` and
  `put_cell_i64` in the editor or run the [small CLI example](../../bootstrap/tests/signed-native/coordinates.oil).
- [Stop readings](https://nearbycoder.github.io/oil/lab/?example=readings)
  uses generic enums, a collection loop and interpolated output. The source
  matches the [portable project](../../bootstrap/examples/readings/).
- [Fix a missing effect](https://nearbycoder.github.io/oil/lab/?example=effect).
  The compiler rejects this lesson intentionally. Jump to the call and add
  `needs { stdout }` after `unit`. Locations are one-based UTF-8 byte columns
  in the caller. The highlight uses the corresponding JavaScript indices.
- In [Contour map](https://nearbycoder.github.io/oil/lab/?example=contours)
  and [Packing calculator](https://nearbycoder.github.io/oil/lab/?example=packing),
  the slider writes cell 0 before calling `main` on a fresh instance.
  The map reads back 128 × 96 pixels in RGBA order.
- [Search the library](https://nearbycoder.github.io/oil/lab/#library).
  A bundled function belongs to a file included in a working lesson.
  The lesson can call other functions from that file. Open its source link
  to read the implementation or download the complete lesson to see all
  included declarations. The browser accepts a single source. Bundling
  combines namespaces, including file-private helpers.

The lab uses [Wasm runtime mode](../../bootstrap/targets/wasm/README.md)
with `--runtime`. The only program import is optional `oil.emit_byte`.
The page accepts at most 32 KiB of UTF-8 in the editor, plus fixed library
sources. It starts separate disposable workers for compilation and execution,
with host timeouts of three and two seconds respectively. The output callback
stops at 16 KiB and the page displays stdout as UTF-8. Edits cancel a
pending worker. Drafts survive example switches and expire on reload.
Browser scheduling can delay timeouts. The compiler uses a 32 MiB workspace
and programs that draw pixels also reserve 64 MiB for pixel memory.

## Build and verify

From the repository root, run `scripts/pages.sh`. Use the printed directory
for the optional browser test. As in the [layout test](../../tests/site-layout/),
install Playwright and its Chromium build locally or set `NODE_PATH` to an
existing installation.

```sh
node tests/lab.mjs out/pages.XXXXXX --browser
```

The Pages script builds a fresh `compiler.wasm`, stages it beside these files
and runs `node scripts/lab.mjs "$dir"` after writing `version.txt`. The generator
copies the compiler's own host, stages dependencies from `bootstrap/lib` and
indexes public functions outside tests and example programs. It also runs
the matching [builtin probes](../../bootstrap/agent/capabilities/) through
the staged compiler. “Wasm checked” records compilation of that call.
“Linux reference” means the lab has no verified browser example or probe
for the entry. Use the linked guides to check support on other targets.

`node tests/lab.mjs "$dir"` runs during the build. It uses the actual worker
modules with Node worker threads to check output, pixel changes, compilation
errors, byte locations, traps, timeouts, cancellation and search. The optional
Chromium pass loads only staged files and exercises desktop and mobile layouts.
To add a lesson, edit [examples.mjs](examples.mjs), list any library files in
compilation order, and add its expected output to [the tests](../../tests/lab.mjs).
