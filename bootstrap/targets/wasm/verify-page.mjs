import assert from "node:assert/strict";
import { existsSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { createContext, runInContext } from "node:vm";

// Drive the actual inline adapter with an in-memory canvas and clock.
export function pageTests(tmp, run) {
  const wasm = join(tmp, "drip.wasm");
  const path = join(tmp, "drip.html");
  const page = readFileSync(path, "utf8");
  assert.equal(statSync(path).mode & 0o111, 0);
  assert(!page.includes("@MODULE@"));
  assert(page.includes(readFileSync(wasm).toString("hex")));
  const pack = [join(tmp, "pack")];
  run(pack, "", [wasm, "drip.template.html", path], 2);
  assert.equal(readFileSync(path, "utf8"), page);
  const out = join(tmp, "invalid.html");
  const file = join(tmp, "template");
  for (const invalid of [
    "",
    "@MODULE@ @MODULE@",
    "@MODULE@" + "a".repeat(65529),
  ]) {
    writeFileSync(file, invalid);
    run(pack, "", [wasm, file, out], 2);
    assert(!existsSync(out));
  }
  run(pack, "", ["drip.oil", "drip.template.html", out], 2);
  assert(!existsSync(out));
  const buttons = {};
  for (const id of ["score", "lives", "play", "reset", "left", "right"]) {
    buttons[id] = {
      classList: {
        toggle(_, value) {
          buttons[id].held = value;
        },
      },
      setPointerCapture() {},
    };
  }
  const status = {
    replaceChildren() {
      this.message = "";
    },
    append(n) {
      this.message = n.textContent;
    },
  };
  let next,
    frames = 0;
  const events = {};
  const context = createContext({
    WebAssembly,
    ImageData: class {
      constructor(data, w, h) {
        assert.equal(data.length, w * h * 4);
        this.data = data;
      }
    },
    document: {
      getElementById(id) {
        return buttons[id];
      },
      createElement() {
        return {};
      },
      querySelector(selector) {
        if (selector === ".status") return status;
        assert.equal(selector, "canvas");
        return {
          getContext() {
            return {
              putImageData(image) {
                assert.equal(image.data[3], 255);
                frames++;
              },
            };
          },
        };
      },
    },
    window: {
      addEventListener(name, fn) {
        events[name] = fn;
      },
    },
    requestAnimationFrame(fn) {
      next = fn;
    },
  });
  runInContext(page.match(/<script>([\s\S]+?)<\/script>/)[1], context);
  const x = () => runInContext("view.getBigUint64(16,true)", context);
  assert.equal(frames, 1);
  assert.equal(x(), 64n);
  assert.equal(buttons.lives.textContent, "3");
  const key = (type, key) =>
    events[type]({ type, key, code: key, target: {}, preventDefault() {} });
  buttons.play.onclick();
  key("keydown", "ArrowLeft");
  next(0);
  assert(buttons.left.held);
  assert.equal(x(), 61n);
  key("keyup", "ArrowLeft");
  buttons.right.onpointerdown({ pointerId: 5 });
  next(34);
  assert.equal(x(), 64n);
  buttons.right.onlostpointercapture();
  assert(!buttons.right.held);
  events.blur();
  assert.equal(status.message, "Paused");
  next(5000);
  assert.equal(frames, 3);
  key("keydown", "Space");
  assert.equal(status.message, "");
  for (let i = 0; i < 120; i++) next(5100 + (i * 1000) / 60);
  assert.equal(frames, 63);
  assert.equal(buttons.score.textContent, "1");
  for (let i = 0; i < 400; i++) next(7200 + i * 34);
  assert.equal(status.message, "Round over");
  assert.equal(buttons.lives.textContent, "0");
  buttons.play.onclick();
  assert.equal(buttons.lives.textContent, "3");
  assert.equal(buttons.score.textContent, "0");
  buttons.left.onclick({ detail: 0 });
  assert.equal(x(), 61n);
  buttons.reset.onclick();
  assert.equal(x(), 64n);
}
