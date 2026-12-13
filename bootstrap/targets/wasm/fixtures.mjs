import assert from "node:assert/strict";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { runInNewContext } from "node:vm";
import { compile as rebuild } from "../../examples/wasm-compiler/host.mjs";

const modes = [[], ["--runtime"]];

export function execute(compile, compiler, source, expected, flags = modes) {
  const image = Buffer.from(rebuild(compiler, Buffer.from(source)));
  for (const args of flags) {
    const output = [];
    const { api, bytes } = compile(source, b => output.push(b), args);
    assert.deepEqual(bytes, image);
    runInNewContext("main()", { main: api.main }, { timeout: 15000 });
    assert.equal(Buffer.from(output).toString(), expected);
  }
  return image;
}

// Preserve original byte positions in a second input and in the
// single-input compiler rebuilt in Wasm.
export function failure(reject, compiler, tmp, source, reason, offset, flags = modes) {
  const preamble = "// λ\n";
  const prefix = join(tmp, "before-fixture.oil");
  const path = join(tmp, "bad-fixture.oil");
  const dest = join(tmp, "bad-fixture.wasm");
  writeFileSync(prefix, preamble);
  writeFileSync(path, source);
  const before = Buffer.from(source).subarray(0, offset);
  const line = before.toString().split("\n").length;
  const column = offset - before.lastIndexOf(10);
  const total = Buffer.byteLength(preamble) + 1 + offset;
  for (const args of flags) {
    reject("", `input 2:${line}:${column}: ${reason} ${total}\n`,
      [...args, "--locations", prefix, path, "-o", dest]);
    assert(!existsSync(dest));
  }
  assert.throws(() => rebuild(compiler, Buffer.from(source)),
    e => e instanceof SyntaxError && e.message === `${reason} ${offset}` && e.offset === offset);
}
