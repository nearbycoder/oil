import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

// Compile the actual standard library, including every private helper.
export function libraryTests(compile, run, runners, nativeOutput) {
  const files = ["ascii", "parse", "hex"].map(
    (name) => `../../lib/${name}.oil`,
  );
  const source = files.map((file) => readFileSync(file, "utf8")).join("\n");
  const { api, bytes } = compile(source);
  for (const runner of runners)
    assert.deepEqual(run(runner, "", files).stdout, bytes);
  const data = new Uint8Array(api.memory.buffer, 0, 65536);
  const text = (s, offset = 0) => {
    const encoded = new TextEncoder().encode(s);
    data.set(encoded, offset);
    return (BigInt(encoded.length) << 32n) | BigInt(offset);
  };
  const tag = (r) => BigInt.asUintN(64, r);
  const max = (1n << 63n) - 1n;
  const nativeCalls = [
    api.ascii_is_digit(53n),
    api.ascii_hex_value(66n),
    api.ascii_equal_ignore_case(text("Oil"), text("oIL", 16)),
    tag(api.parse_decimal(text("9223372036854775807"))),
    tag(api.parse_hex(text("8000000000000000"))),
    api.hex_byte(-1n, 15n),
  ];
  assert.equal(
    nativeCalls.join("\n") + "\n",
    readFileSync(nativeOutput, "utf8"),
  );
  for (let n = 0; n <= 256; n++) {
    const ch = String.fromCodePoint(n);
    for (const [name, re] of [
      ["digit", /[0-9]/],
      ["upper", /[A-Z]/],
      ["lower", /[a-z]/],
      ["alpha", /[A-Za-z]/],
      ["alnum", /[A-Za-z0-9]/],
      ["hex_digit", /[A-Fa-f0-9]/],
      ["space", /[ \t-\r]/],
    ])
      assert.equal(api["ascii_is_" + name](BigInt(n)), Number(re.test(ch)));
    const lower = n >= 65 && n <= 90 ? n + 32 : n;
    assert.equal(api.ascii_to_lower(BigInt(n)), BigInt(lower));
    assert.equal(api.ascii_byte_equal_ignore_case(BigInt(n), BigInt(lower)), 1);
  }
  for (const [a, b, expected] of [
    ["Oil", "oIl", 1],
    ["Oil", "oils", 0],
    ["", "", 1],
    ["Oil油", "oIL油", 1],
    ["É", "é", 0],
    ["o\0x", "O\0y", 0],
  ])
    assert.equal(api.ascii_equal_ignore_case(text(a), text(b, 128)), expected);
  assert.equal(
    api.ascii_equal_ignore_case(
      text("A".repeat(32768)),
      text("a".repeat(32768), 32768),
    ),
    1,
  );
  for (const n of [
    0n,
    1n,
    max - 1n,
    max,
    max + 1n,
    ...Array.from({ length: 256 }, (_, i) =>
      BigInt.asUintN(64, BigInt(i) * 11400714819323198485n),
    ),
  ]) {
    const hex = n.toString(16);
    const encoded = n > max ? 7n : n << 1n;
    assert.equal(tag(api.parse_decimal(text(n.toString()))), encoded);
    assert.equal(tag(api.parse_hex(text(hex.toUpperCase()))), encoded);
    assert.equal(api.hex_len(n), BigInt(hex.length));
    assert.equal(api.hex_byte(n, -1n), 0n);
    assert.equal(api.hex_byte(n, BigInt(hex.length)), 0n);
    for (let i = 0; i < hex.length; i++)
      assert.equal(api.hex_byte(n, BigInt(i)), BigInt(hex.charCodeAt(i)));
  }
  assert.equal(api.parse_decimal(text("")), 3n);
  assert.equal(api.parse_decimal(text("-5")), 5n);
  assert.equal(api.parse_hex(text("0x4")), 5n);
  assert.equal(api.parse_decimal(text("0".repeat(65534) + "21")), 42n);
}
