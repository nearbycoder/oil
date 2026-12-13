import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { compile as rebuild } from "../../examples/wasm-compiler/host.mjs";
import { execute, failure } from "./fixtures.mjs";

const runtime = [["--runtime"]];

function shared(compile, reject, compiler, tmp) {
  const { programs, rejected } = JSON.parse(readFileSync(join(tmp, "interpolation.json")));
  for (const [name, { path, output }] of Object.entries(programs)) {
    let source = readFileSync(path, "utf8");
    let expected = output;
    // Wasm does not expose a general stdout capture or borrow statement.
    if (name === "tickets") {
      source = source.slice(0, source.indexOf("    match capture_begin")) +
        source.slice(source.lastIndexOf("    show(format"));
      expected = output.replace("ok2\nerror 16\n", "");
    }
    if (name === "scope") {
      source = source.slice(0, source.indexOf("    borrow ")) + "}";
      expected = output.replace("123\n", "");
    }
    execute(compile, compiler, source, expected, name === "messages" ? undefined : runtime);
  }
  for (const { path, message, offset } of rejected) {
    const source = readFileSync(path);
    failure(reject, compiler, tmp, source, message, offset, source.includes("format(") ? runtime : undefined);
  }
}

// No emit_byte import is necessary when all output is local to format.
// Validate the entire destination in u64 before touching its first cell.
function snapshot(compile, reject, compiler) {
  const source = `
    fn main()->unit needs{native,stdout}{
      let r=format(cell(0),cell(1),f"µ{18446744073709551615} {-9223372036854775808}");
      match r{
        ok(v){let n=put_cell(2,len(v));}
        err(e){let code=put_cell(2,e);}
      };
      let left=put_cell(3,bytes_remaining());
    }`;
  reject(source, /requires --runtime/);
  const { api, bytes } = compile(source, undefined, runtime[0]);
  assert.deepEqual(bytes, Buffer.from(rebuild(compiler, Buffer.from(source))));
  const cells = new BigUint64Array(api.memory.buffer, 131072, 4194304);
  const text = Buffer.from("µ18446744073709551615 -9223372036854775808");
  const n = BigInt(text.length);
  const end = 4194304n;
  const max = (1n << 64n) - 1n;
  for (const [start, size, code] of [
    [end, 1n, 22n], [max, n, 22n], [end - n, max, 22n],
    [end - n, n - 1n, 27n], [end - n, n + 1n, 22n], [end - n, n, n],
  ]) {
    cells.fill(999n, cells.length - text.length);
    cells.set([start, size]);
    api.main();
    assert.equal(cells[2], code);
    const ok = code === n;
    assert.equal(cells[3], ok ? 8388608n - n - 1n : 8388608n);
    assert.deepEqual([...cells.slice(-text.length)], ok ? Array.from(text, BigInt) : Array(text.length).fill(999n));
  }
}

export function interpolationTests(compile, reject, compiler, tmp) {
  shared(compile, reject, compiler, tmp);
  snapshot(compile, reject, compiler);
  execute(compile, compiler, `
    fn main()->unit needs{native,stdout}{
      let f=42;
      print(f"{{{f}}} {format(123)}",);
      print(f"{ // } f"ignored {bad()}"
        match some(5) {some(n){n} none{0}} }");
      for i,x in [0,17,42] {write(f"[{i},{x}]")}
    }
    fn format(n:u64)->u64 needs{native,stdout}{
      match format(1,10,f"{n}",){ok(s){len(s)}err(e){0}}
    }`, "{42} 3\n5\n[0,0][1,17][2,42]", runtime);

  const prefix = 'fn main()->unit needs{stdout}{write(f"';
  execute(compile, compiler, prefix + "{{".repeat(65536) + '")}', "{".repeat(65536), runtime);
  reject(prefix + "{{".repeat(65536) + 'x")}', /literal pool too large/, runtime[0]);
  for (const [body, message, flags] of [
    ['print(f"π@{  }")', "expected an interpolation expression"],
    ['for b in packed_slice(10,1){print(f"{@packed_set(10,b)}")}', "write overlaps borrowed slice"],
    ['for b in packed_slice(15,1){let r=@format(1,1,f"x");}', "write overlaps borrowed slice", runtime],
    ['let r=format(1,2,f"{@try true}");', "try expects result", runtime],
  ]) {
    const marked = 'fn main()->unit needs{stdout,native}{' + body + '}';
    failure(reject, compiler, tmp, marked.replace("@", ""), message,
      Buffer.byteLength(marked.split("@")[0]), flags);
  }
}
