import { readFileSync } from "node:fs";

const output = [];
const { instance } = await WebAssembly.instantiate(readFileSync(process.argv[2]), {
  oil: { emit_byte: (byte) => output.push(byte) },
});
instance.exports.main();
process.stdout.write(Buffer.from(output));
