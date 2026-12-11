export async function createEngine(bytes) {
  const { instance } = await WebAssembly.instantiate(bytes);
  const { memory, prepare, execute, output_len } = instance.exports;
  const encode = new TextEncoder(),
    decode = new TextDecoder();
  return (request) => {
    const data = encode.encode(JSON.stringify(request));
    const input = prepare(data.length);
    if (!input) throw new Error("Source request exceeds 128 KiB.");
    new Uint8Array(memory.buffer, input, data.length).set(data);
    const output = execute();
    return JSON.parse(
      decode.decode(new Uint8Array(memory.buffer, output, output_len())),
    );
  };
}
