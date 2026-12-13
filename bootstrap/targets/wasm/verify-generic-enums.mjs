import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { basename, join } from "node:path";
import { compile as rebuild } from "../../examples/wasm-compiler/host.mjs";
import { execute, failure } from "./fixtures.mjs";

const modes = [[], ["--runtime"]];

function fixtures(compile, reject, compiler, tmp) {
  const { programs, rejected } = JSON.parse(readFileSync(join(tmp, "enums.json")));
  const images = {};
  for (const [name, { paths, output }] of Object.entries(programs)) {
    let source = readFileSync(paths[0], "utf8");
    // The native graph has a single callback. Keep its name collision
    // with a variant, calling the same function directly in Wasm.
    if (name === "graph") {
      source = source.replaceAll(", increment)", ")").replace(", op: fn(u64) -> u64", "")
        .replace("op(n)", "increment(n)");
    }
    if (name === "slices") source = source.replace("borrow live", "let live");
    if (name === "explicit") {
      // Give private functions distinct names only for the single-input
      // compiler. The two path-aware CLIs must keep both files separate.
      const [main, readings, types] = paths.map(path => readFileSync(path, "utf8"));
      source = [types, main, readings.replaceAll("local()", "remote()")].join("\n");
      const expected = execute(compile, compiler, source, output);
      for (const args of modes) {
        const data = [];
        const { api, bytes } = compile("", b => data.push(b), [...args, ...paths]);
        assert.deepEqual(bytes, expected);
        api.main();
        assert.equal(Buffer.from(data).toString(), output);
      }
      continue;
    }
    const large = Buffer.byteLength(source) > 65536;
    if (large) reject(source, "source too large 65536\n");
    images[name] = execute(compile, compiler, source, output, large ? [["--runtime"]] : modes);
    if (name.startsWith("concrete-")) {
      assert.deepEqual(images[name], images[name.replace("concrete-", "generic-")]);
    }
  }

  for (const { path, message, offset } of rejected) {
    const source = readFileSync(path);
    const name = basename(path);
    if (name === "bad-discard.oil") {
      // No --must-use mode in this compiler.
      const image = Buffer.from(rebuild(compiler, source));
      for (const args of modes) assert.deepEqual(compile(source, undefined, args).bytes, image);
      continue;
    }
    // Generic functions and explicit borrow syntax fail earlier. Keep
    // Wasm's existing diagnostic spelling for guard types and duplicates.
    const [reason, at] = ({
      "bad-abstract.oil": ["generic functions are unsupported", source.indexOf("fn f<") + 4],
      "bad-borrow.oil": [":", source.indexOf("view:slice")],
      "bad-infer-borrow.oil": [":", source.indexOf("v:slice")],
      "bad-overlap.oil": ["unknown binding", source.indexOf("borrow live")],
      "bad-guard.oil": ["expected bool condition", offset],
      "bad-duplicate-enum.oil": ["duplicate record", offset],
    })[name] ?? [message, offset];
    failure(reject, compiler, tmp, source, reason, at);
  }
}

export function genericEnumTests(compile, reject, compiler, tmp) {
  fixtures(compile, reject, compiler, tmp);
  execute(compile, compiler, `
    enum State { Off, On, Waiting, Stopped }
    enum Event<T> { Reading(T), Missing }
    fn show(s:State)->unit needs{stdout}{
      match s {
        State.Off if false { print("wrong") }
        State::On { print("on") }
        State.Off { print("off") }
        _ { print("idle") }
      }
    }
    fn main()->unit needs{stdout}{
      show(State::Off);show(State.On);show(State.Waiting);
      for i,n in [0,1,2] {
        let v=if i==0 {Event.Reading(n)} else {Event.Missing};
        match v {
          Event<u64>::Missing if n==1 {continue}
          Event.Missing {print("missing")}
          Event.Reading(x) {print(x)}
        }
      }
    }`, "off\non\nidle\n0\nmissing\n");
}
