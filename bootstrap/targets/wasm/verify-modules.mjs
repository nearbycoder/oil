import assert from "node:assert/strict";
import { existsSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const diagnostic = (where, reason, offset) =>
  new RegExp(`^input ${where}: ${reason} ${offset}\\n$`);

export function moduleTests(compile, reject, tmp) {
  const library = join(tmp, "support.oil");
  const empty = join(tmp, "empty.oil");
  const entry = join(tmp, "entry point.oil");
  const dest = join(tmp, "invalid.wasm");
  const helper = "fn tick_ms(hz:u64[1..=100])->u64[10..=1000]{1000/hz} // no final newline";
  const start = "export fn period(input:result)->result{\n    let hz=try input;\n";
  const probe = start + `    if hz == 0 { err(1) } else {
        if hz > 100 { err(2) } else { ok(tick_ms(hz)) }
    }
}`;
  const base = Buffer.byteLength(helper) + 3;
  writeFileSync(library, helper);
  writeFileSync(empty, "");
  const schema = join(tmp, "schema.oil");
  const decoder = join(tmp, "decoder.oil");
  const records = "record Header(channel:u64[1..=15], size:u64[0..=255]);";
  const decode = "fn decode(h:Header)->u64{h.size/h.channel}";
  const make = "export fn size()->u64{decode(Header(3,126))}";
  writeFileSync(schema, records);
  writeFileSync(decoder, decode);

  for (const [mode, limit] of [[[], 65536], [["--runtime"], 262144]]) {
    const flags = [...mode, "--locations"];
    const files = [library, empty, empty, entry];
    writeFileSync(entry, make + " // last line");
    for (const paths of [[entry, empty, schema, decoder], [schema, decoder, entry]]) {
      assert.equal(compile("", undefined, [...flags, ...paths]).api.size(), 42n);
    }
    // Within an input the type declarations still come first.
    reject(make + "\n" + records + decode, /record must precede functions/, mode);
    writeFileSync(entry, make.replace("3,126", "0,126"));
    const at = make.indexOf("3,126");
    reject("", diagnostic(`2:1:${at + 1}`, "argument outside declared range", records.length + 1 + at),
      [...flags, schema, entry, decoder, "-o", dest]);
    assert(!existsSync(dest));

    writeFileSync(entry, probe);
    const result = compile("", undefined, [...flags, ...files]);
    assert.deepEqual(Object.keys(result.api), ["period"]);
    for (const [input, answer] of [
      [0n, 3n], [2n, 2000n], [50n, 80n], [200n, 20n],
      [202n, 5n], [-2n, 5n], [-1n, -1n],
    ]) assert.equal(result.api.period(input), answer);
    const combined = compile(helper + "\n\n\n" + probe, undefined, mode);
    assert.deepEqual(result.bytes, combined.bytes);

    // Without both guards, the unwrapped payload is too wide. The forward
    // call must fail at the argument in the caller's file.
    const call = start + "    ok(tick_ms(";
    writeFileSync(entry, call + "hz))}");
    reject("", diagnostic("2:3:16", "argument outside declared range", call.length + 1),
      [...flags, empty, entry, library]);

    // Columns count bytes. The line number resets after each file, including
    // empty inputs, while the final offset includes every virtual newline.
    const line = '  let text="λ"; ';
    const prefix = "// é\r\nfn main()->unit{\n" + line;
    const offset = base + Buffer.byteLength(prefix);
    const column = Buffer.byteLength(line) + 1;
    writeFileSync(entry, prefix + "print(1)}");
    reject("", new RegExp(`^missing effect ${offset}\\n$`), [...mode, ...files]);
    reject("", diagnostic(`4:3:${column}`, "missing effect", offset),
      ["--locations", ...mode, ...files, empty, "-o", dest]);
    assert(!existsSync(dest));

    // NUL is an input error even at a read boundary. A virtual separator
    // inside an unterminated string belongs to the file that started it.
    reject("\n" + " ".repeat(4095) + "\0",
      diagnostic("1:2:4096", "zero byte in source", 4096), flags);
    const split = 'export fn text()->bytes{"open';
    writeFileSync(entry, split);
    reject("", diagnostic(`1:1:${split.length + 1}`, "invalid string byte", split.length),
      [...flags, entry, empty]);
    reject("", diagnostic("2:1:1", "cannot open source", helper.length),
      [...flags, library, entry + ".missing"]);

    // A separator and an excess input byte exhaust the budget differently.
    writeFileSync(entry, "fn main()->unit{}".padEnd(limit));
    reject("", diagnostic("2:1:1", "source too large", limit),
      [...flags, entry, empty]);
    reject("", diagnostic(`2:1:${limit}`, "source too large", limit),
      [...flags, empty, entry]);
  }
}
