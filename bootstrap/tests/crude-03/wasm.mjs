// Both Wasm modes take the identical stdin bytes via the exported workspace.
import {readFileSync} from "node:fs";
const output = [];
const {instance} = await WebAssembly.instantiate(readFileSync(process.argv[2]), {
  oil: {emit_byte: byte => output.push(byte)},
});
const {memory, main} = instance.exports;
const data = readFileSync(0);
const workspace = new DataView(memory.buffer, 131072);
new Uint8Array(memory.buffer, 131072, data.length).set(data);
workspace.setBigUint64(1700000 * 8, BigInt(data.length), true);
main();
process.stdout.write(Buffer.from(output));
