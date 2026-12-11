"""Batch independent reference vectors into a single process per target."""
import random
import struct


class Vectors:
    def __init__(self):
        self.methods = {}
        self.payload = bytearray()
        self.output = bytearray()
        self.count = 0

    def case(self, operation, raw, answer, cap=None):
        if isinstance(answer, int):
            error, result = answer, b""
        else:
            error, result = 0, answer
        if cap is None:
            cap = len(result) if not error else len(raw) + 1
        op = self.methods.setdefault(operation, len(self.methods))
        self.payload.extend(struct.pack("<HHBBH", len(raw), cap, op, error, len(result)))
        self.payload.extend(raw)
        self.output.extend(result)
        self.count += 1

    def valid(self, operation, raw, expected):
        self.case(operation, raw, expected)
        self.case(operation, raw, expected, len(expected) + 3)
        if expected:
            self.case(operation, raw, 2, len(expected) - 1)

    def build(self, folder):
        assert len(self.payload) < 8 * 1024**2 and len(self.output) <= 16 * 1024**2
        source = folder / "dispatch.oil"
        cases = "".join(f"if op == {i} {{ {expr} }} else {{\n" for expr, i in self.methods.items())
        source.write_text("fn dispatch(op:u64,s:u64,n:u64,d:u64,c:u64)->result needs{native}{\n"
                          + cases + "err(99)" + "}" * (1 + len(self.methods)))
        return source, [([], self.payload, self.output, 0, b"")]


def samples():
    yield from (b"", b"f", b"fo", b"foo", b"foob", b"fooba", b"foobar", bytes(range(256)))
    rng = random.Random(0xC0DEC)
    for n in [*range(1, 68), 127, 128, 255, 257, 1023, 4096, 4097]:
        yield rng.randbytes(n)


def hex_vectors(v):
    decode = "codec_hex_decode(s,n,d,c)"
    for raw in samples():
        text = raw.hex().encode()
        v.valid("codec_hex_encode(s,n,d,c,false)", raw, text)
        v.valid("codec_hex_encode(s,n,d,c,true)", raw, text.upper())
        v.valid(decode, text, raw)
        v.valid(decode, text.upper(), raw)
    for x in range(256):
        if x not in b"0123456789ABCDEFabcdef":
            v.case(decode, b"ff" + bytes([x]) + b"9", 4)
            v.case(decode, b"ff9" + bytes([x]), 4)
    v.case(decode, b"aB0d9f", bytes.fromhex("ab0d9f"))
    v.case(decode, b"00f", 7)


def base64_encode_vectors(v):
    import base64
    for url, encode in (("true", base64.urlsafe_b64encode), ("false", base64.b64encode)):
        for raw in samples():
            text = encode(raw)
            v.valid(f"codec_base64_encode(s,n,d,c,{url},true)", raw, text)
            v.valid(f"codec_base64_encode(s,n,d,c,{url},false)", raw, text.rstrip(b"="))
