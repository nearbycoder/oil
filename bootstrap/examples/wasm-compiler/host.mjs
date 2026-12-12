// Works with WebAssembly.Module and Uint8Array in either a browser or Node.
export function compile(compiler, source) {
  if (!(source instanceof Uint8Array)) throw new TypeError("Expected source bytes");
  if (source.length > 262144) throw new RangeError("source too large 262144");

  // Only the compiled module is reusable. Every build needs zeroed scratch.
  const { memory, main } = new WebAssembly.Instance(compiler).exports;
  const cells = new DataView(memory.buffer, 131072);
  const word = (i) => Number(cells.getBigUint64(8 * i, true));
  function copy(start, count) {
    const result = new Uint8Array(count);
    for (let i = 0; i < count; i++) result[i] = cells.getUint8(8 * (start + i));
    return result;
  }

  cells.setBigUint64(0, BigInt(source.length), true);
  for (let i = 0; i < source.length; i++) cells.setUint8(8 * (10000 + i), source[i]);
  try {
    main();
  } catch (error) {
    const size = word(102);
    if (!(error instanceof WebAssembly.RuntimeError) || !size || size > 256) throw error;
    const message = new TextDecoder().decode(copy(128, size));
    const offset = word(103);
    const failure = new SyntaxError(`${message} ${offset}`, { cause: error });
    failure.offset = offset;
    throw failure;
  }
  const size = word(101);
  if (!size || size > 1000000) throw new Error("Invalid compiler output length");
  const bytes = copy(2000000, size);
  if (!WebAssembly.validate(bytes)) throw new Error("Invalid compiler output");
  return bytes;
}
