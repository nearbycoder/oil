// One worker per stage, terminated by the page even on a trap or timeout.
import { compile } from "./host.mjs?v=ef0ffef565c5";

function execute(bytes, input) {
  const program = new WebAssembly.Module(bytes);
  for (const { module, name, kind } of WebAssembly.Module.imports(program)) {
    if (module !== "oil" || name !== "emit_byte" || kind !== "function")
      throw new Error("Unexpected WebAssembly import");
  }
  const stdout = new Uint8Array(16384);
  let count = 0;
  function emit_byte(byte) {
    if (count === stdout.length) throw new RangeError("Output exceeded 16 KiB.");
    stdout[count++] = byte;
  }
  const { memory, main } = new WebAssembly.Instance(program, { oil: { emit_byte } }).exports;
  if (typeof main !== "function" || main.length)
    throw new Error("To run this module, add fn main() -> unit with no arguments.");

  // Oil --runtime puts workspace cells after two pages and pixels after
  // 32 MiB of cells. Never write the input into the literal or string arena.
  const cells = 131072;
  const pixels = cells + 32 * 1024 * 1024;
  const size = memory?.buffer.byteLength ?? 0;
  if (size >= pixels && input !== undefined)
    new DataView(memory.buffer, cells).setBigUint64(0, BigInt(input), true);
  main();
  const frame = size >= pixels + 64 * 1024 * 1024
    ? new Uint8ClampedArray(memory.buffer, pixels, 128 * 96 * 4).slice()
    : undefined;
  return { stdout: stdout.slice(0, count), frame };
}

globalThis.onmessage = ({ data }) => {
  try {
    if (data.compiler) {
      const bytes = compile(data.compiler, new TextEncoder().encode(data.source));
      postMessage({ bytes }, [bytes.buffer]);
    } else {
      postMessage(execute(data.bytes, data.input));
    }
  } catch (error) {
    const offset = error.offset;
    const message = Number.isInteger(offset)
      ? error.message.replace(/ \d+$/, "")
      : error.message;
    postMessage({ error: message, offset });
  }
};
