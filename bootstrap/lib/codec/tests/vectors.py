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
            v.valid(f"codec_base64_encode_fast(s,n,d,c,{url},true,26000000)", raw, text)
            v.valid(f"codec_base64_encode_fast(s,n,d,c,{url},false,26000000)", raw, text.rstrip(b"="))
    v.case("codec_base64_encode_fast(s,n,d,c,false,true,s)", b"abc", 3)
    v.case("codec_base64_encode_fast(s,n,d,c,false,true,33554368)", b"abc", 3)
    v.case("codec_base64_encode_fast(s,n,d,c,false,true,33554369)", b"abc", 1)


def base64_decode_vectors(v):
    import base64
    letters = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    for url, encode in (("true", base64.urlsafe_b64encode), ("false", base64.b64encode)):
        alphabet = letters + (b"-_" if url == "true" else b"+/")
        for pad in ("true", "false"):
            decode = f"codec_base64_decode(s,n,d,c,{url},{pad})"
            fast = f"codec_base64_decode_fast(s,n,d,c,{url},{pad},26000000)"
            for raw in samples():
                text = encode(raw)
                v.valid(fast, text if pad == "true" else text.rstrip(b"="), raw)
                v.valid(decode, text if pad == "true" else text.rstrip(b"="), raw)
            for i in range(256):
                if i not in alphabet:
                    v.case(decode, b"AAAAAA" + bytes([i]) + b"A", 4)
                    v.case(fast, b"A" * 510 + bytes([i]) + b"A", 4)
            # Check every nonzero unused tail pattern at both allowed widths.
            for size, mask in ((2, 15), (3, 3)):
                for i, x in enumerate(alphabet):
                    if i & mask:
                        text = b"A" * (size - 1) + bytes([x])
                        v.case(decode, text.ljust(4, b"=") if pad == "true" else text, 5)
                        v.case(fast, b"A" * 512 + (text.ljust(4, b"=") if pad == "true" else text), 5)
            for invalid in (b"A", b"AAAAA"):
                v.case(decode, invalid, 7)
            for invalid in (b"====", b"AA=A", b"A===", b"=AAA", b"AA==AAAA"):
                v.case(decode, invalid, 4)
            if pad == "true":
                for invalid in (b"QQ", b"QQ=", b"AAA", b"AA==="):
                    v.case(decode, invalid, 7)
            else:
                v.case(decode, b"QQ==", 4)
                v.case(decode, b"AAA=", 4)

    v.case("codec_base64_decode_fast(s,n,d,c,false,true,s)", b"AAAA", 3)
    v.case("codec_base64_decode_fast(s,n,d,c,false,true,33554176)", b"AAAA", 3)
    v.case("codec_base64_decode_fast(s,n,d,c,false,true,33554177)", b"AAAA", 1)


def base32_encode_vectors(v):
    import base64
    for mode, encode in (("true", base64.b32hexencode), ("false", base64.b32encode)):
        for raw in samples():
            text = encode(raw)
            v.valid(f"codec_base32_encode(s,n,d,c,{mode},true)", raw, text)
            v.valid(f"codec_base32_encode(s,n,d,c,{mode},false)", raw, text.rstrip(b"="))


def base32_decode_vectors(v):
    import base64
    for mode, encode in (("true", base64.b32hexencode), ("false", base64.b32encode)):
        alphabet = (b"0123456789ABCDEFGHIJKLMNOPQRSTUV" if mode == "true"
                    else b"ABCDEFGHIJKLMNOPQRSTUVWXYZ234567")
        for pad in ("true", "false"):
            decode = f"codec_base32_decode(s,n,d,c,{mode},{pad})"
            for raw in samples():
                text = encode(raw)
                v.valid(decode, text if pad == "true" else text.rstrip(b"="), raw)
            for i in range(256):
                if i not in alphabet:
                    v.case(decode, b"AAAAAA" + bytes([i]) + b"A", 4)
            for size, mask in ((2, 3), (4, 15), (5, 1), (7, 7)):
                for i, x in enumerate(alphabet):
                    if i & mask:
                        text = alphabet[:1] * (size - 1) + bytes([x])
                        v.case(decode, text.ljust(8, b"=") if pad == "true" else text, 5)
            for length in (1, 3, 6):
                v.case(decode, b"A" * length, 7)
                if pad == "true":
                    v.case(decode, (b"A" * length).ljust(8, b"="), 4)
            for bad in (b"========", b"A=AAAAAA", b"AA======AAAAAAAA"):
                v.case(decode, bad, 4)
            if pad == "true":
                for n in (2, 4, 5, 7):
                    v.case(decode, b"A" * n, 7)
            else:
                v.case(decode, b"AA======", 4)


def percent_vectors(v):
    from urllib.parse import quote_from_bytes
    for form in ("true", "false"):
        encode = f"codec_percent_encode(s,n,d,c,{form})"
        decode = f"codec_percent_decode(s,n,d,c,{form})"
        for raw in [*samples(), b"a b+%/&=*!~", "🌙".encode()]:
            text = quote_from_bytes(raw, safe="*" if form == "true" else "")
            if form == "true":
                text = text.replace("%20", "+").replace("~", "%7E")
            v.valid(encode, raw, text.encode())
            v.valid(decode, text.encode(), raw)
        v.valid(decode, b"%2b+%20", b"+  " if form == "true" else b"++ ")
        v.valid(decode, b"%2520", b"%20")
        for i in range(256):
            if i not in b"0123456789ABCDEFabcdef":
                v.case(decode, b"%20%" + bytes([i]) + b"0", 4)
                v.case(decode, b"%200%0" + bytes([i]), 4)
        for bad in (b"%", b"%A", b"ok%00%x"):
            v.case(decode, bad, 7)


def integer_samples():
    yield 0
    for bit in range(64):
        yield from ((1 << bit) - 1, 1 << bit, (1 << bit) + 1)
    yield (1 << 64) - 1
    rng = random.Random(0x7F)
    for _ in range(1024):
        yield rng.getrandbits(64)


def varint_vectors(v):
    decode = "varint_decode_test(s,n,d,c)"
    for value in integer_samples():
        raw = value.to_bytes(8, "little")
        encoded = bytearray()
        while value >= 128:
            encoded.append((value & 127) | 128)
            value >>= 7
        encoded.append(value)
        v.valid("varint_encode_test(s,n,d,c)", raw, encoded)
        v.valid(decode, encoded, raw)
        v.case(decode, encoded + b"\xff\xff", raw)
    for length in range(10):
        v.case(decode, b"\xff" * length, 7, 8)
        if length:
            v.case(decode, b"\x80" * length + b"\x00", 5, 8)
    for end in range(2, 256):
        v.case(decode, b"\x80" * 9 + bytes([end]), 6, 8)
    v.case(decode, b"\xff" * 10 + b"\x00", 6, 8)


def zigzag_vectors(v):
    for x in integer_samples():
        raw = x.to_bytes(8, "little")
        signed = int.from_bytes(raw, "little", signed=True)
        zigzag = (2 * abs(signed) - (signed < 0)).to_bytes(8, "little")
        v.valid("zigzag_test(s,n,d,c,false)", raw, zigzag)
        v.valid("zigzag_test(s,n,d,c,true)", zigzag, raw)


def checksum_samples():
    yield from samples()
    for n in (4095, 4096, 4097, 8192, 65535):
        yield b"\xff" * n
    yield b"123456789"


def adler_vectors(v):
    import zlib
    for raw in checksum_samples():
        digest = zlib.adler32(raw).to_bytes(4, "little")
        v.case("adler_test(s,n,d,c,false)", raw, digest)
        v.case("adler_test(s,n,d,c,true)", raw, digest)
    for seed in (65521, 65521 << 16, 1 << 32):
        v.case(f"codec_adler32(s,n,{seed})", b"", 4)
    v.case("codec_adler32(33554432,1,1)", b"", 1)


def crc32c(raw):
    # MSB-first division with bit-reversed input and output.
    crc = 0xFFFFFFFF
    for byte in raw:
        crc ^= int(f"{byte:08b}"[::-1], 2) << 24
        for _ in range(8):
            crc = ((crc << 1) ^ (0x1EDC6F41 if crc & 0x80000000 else 0)) & 0xFFFFFFFF
    return int(f"{crc ^ 0xFFFFFFFF:032b}"[::-1], 2)


def crc_vectors(v):
    import zlib
    assert crc32c(b"123456789") == 0xE3069283
    for raw in checksum_samples():
        for mode, reference in (("false", zlib.crc32), ("true", crc32c)):
            digest = reference(raw).to_bytes(4, "little")
            v.case(f"table_test(s,n,d,c,{mode})", raw, digest)
            for split in ("false", "true"):
                v.case(f"crc_test(s,n,d,c,{split},{mode})", raw, digest)
    for name in ("codec_crc32", "codec_crc32c"):
        v.case(f"{name}(s,n,4294967296)", b"", 4)
        v.case(f"{name}(33554432,1,0)", b"", 1)
        v.case(f"{name}_fast(s,n,0,33552392)", b"", 1)
        v.case(f"{name}_fast(s,n,0,33552383)", b"", 1)
        v.case(f"{name}_fast(256,256,0,256)", b"", 3)
        v.case(f"{name}_fast(s,n,4294967296,33552384)", b"", 4)


def wire_vectors(v):
    for big, order in (("true", "big"), ("false", "little")):
        op = f"wire_test(s,n,d,c,{big})"
        for width in range(1, 5):
            limit = 1 << (width * 8)
            rng = random.Random(width)
            for value in [0, 1, limit - 1, *(rng.randrange(limit) for _ in range(256))]:
                raw = bytes([width]) + value.to_bytes(8, "little")
                v.valid(op, raw, value.to_bytes(width, order))
            for value in (limit, 2**64 - 1):
                v.case(op, bytes([width]) + value.to_bytes(8, "little"), 6, width)
        for width in (0, 5):
            v.case(op, bytes([width]) + bytes(8), 1)
        v.case(f"codec_u32_read(33554431,2,{big})", b"", 1)
        v.case(f"codec_u32_write(0,33554431,2,{big})", b"", 1)


def zlib_vectors(v):
    from examples import stored
    for raw in samples():
        v.valid("codec_zlib_store(s,n,d,c)", raw, stored(raw))
    v.case("codec_zlib_store(0,1,0,20)", b"", 3)
    v.case("codec_zlib_store(0,0,33554432,1)", b"", 1)


def int_vectors(v):
    rng = random.Random(0x1A7)
    for order in ("big", "little"):
        for signed in (False, True):
            flags = f"{str(order == 'big').lower()},{str(signed).lower()}"
            put = f"int_write_test(s,n,d,c,{flags})"
            get = f"int_read_test(s,n,d,c,{flags})"
            for width in range(1, 9):
                limit = 1 << (8 * width - signed)
                lo = -limit if signed else 0
                values = [lo, lo + 1, 0, 1, limit - 2, limit - 1]
                if signed:
                    values.extend([-1, -2])
                values.extend(rng.randrange(lo, limit) for _ in range(64))
                for x in values:
                    raw = x.to_bytes(8, "little", signed=signed)
                    wire = x.to_bytes(width, order, signed=signed)
                    v.valid(put, bytes([width]) + raw, wire)
                    v.valid(get, wire, raw)
                if width < 8:
                    for x in (lo - 1, limit):
                        raw = (x % (1 << 64)).to_bytes(8, "little")
                        v.case(put, bytes([width]) + raw, 6, width)
            for width in (0, 9):
                v.case(get, bytes(width), 1, 8)
                v.case(put, bytes([width]) + bytes(8), 1, 9)


def sleb(value):
    encoded = bytearray()
    while not -64 <= value <= 63:
        encoded.append((value & 127) | 128)
        value >>= 7
    encoded.append(value & 127)
    return bytes(encoded)


def sleb_vectors(v):
    read = "sleb_read_test(s,n,d,c)"
    assert sleb(-624485) == b"\x9b\xf1\x59"
    values = [x if x < 1 << 63 else x - (1 << 64) for x in integer_samples()]
    for bits in range(6, 63, 7):
        values.extend(-(1 << bits) + i for i in range(-2, 3))
    for x in [*values, -624485]:
        raw = x.to_bytes(8, "little", signed=True)
        encoded = sleb(x)
        v.valid("codec_sleb_write(packed_word(s),d,c)", raw, encoded)
        v.valid(read, encoded, raw)
        v.case(read, encoded + b"\x80\x80", raw)
    for width in range(10):
        v.case(read, b"\x80" * width, 7, 8)
        if width:
            v.case(read, b"\x80" * width + b"\x00", 5, 8)
            v.case(read, b"\xff" * width + b"\x7f", 5, 8)
    for last in range(256):
        if last not in (0, 127):
            v.case(read, b"\x80" * 9 + bytes([last]), 6, 8)


def base85_vectors(v):
    import base64
    encode = "codec_base85_encode(s,n,d,c)"
    decode = "codec_base85_decode(s,n,d,c)"
    alphabet = b"0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz!#$%&()*+-;<=>?@^_`{|}~"
    for raw in [*samples(), *(b"\xff" * n for n in range(1, 10)), *(bytes([x]) for x in range(256))]:
        text = base64.b85encode(raw)
        v.valid(encode, raw, text)
        v.valid(decode, text, raw)
    for c in range(256):
        if c not in alphabet:
            for index in range(5):
                v.case(decode, b"00000" + b"0" * index + bytes([c]) + b"0" * (4 - index), 4)
    for first in alphabet:
        for second in alphabet:
            text = bytes([first, second])
            try:
                raw = base64.b85decode(text)
            except ValueError:
                v.case(decode, text, 6)
            else:
                v.case(decode, text, raw if base64.b85encode(raw) == text else 5)
    for tail in (b"001", b"0001"):
        v.case(decode, b"00000" + tail, 5)
    for invalid in (b"~~~~~", b"|NsC1", b"~~~~", b"~~~"):
        v.case(decode, b"00000" + invalid, 6)
    for text in (b"0", b"000000"):
        v.case(decode, text, 7)


def qp_vectors(v):
    import quopri
    encode = "codec_qp_encode(s,n,d,c)"
    decode = "codec_qp_decode(s,n,d,c)"
    for raw in [*samples(), *(b"A" * n + b"=\r\n" for n in range(70, 80)),
                b"x" * 152, b"\0" * 150, b" \t= \r\n_\xff"]:
        # Form independent binary escapes, then split at whole tokens.
        lines = [bytearray()]
        for x in raw:
            token = bytes([x]) if 33 <= x <= 126 and x != 61 else f"={x:02X}".encode()
            if len(lines[-1]) + len(token) > 75:
                lines.append(bytearray())
            lines[-1].extend(token)
        text = b"=\r\n".join(lines)
        assert quopri.decodestring(text) == raw
        v.valid(encode, raw, text)
        v.valid(decode, text, raw)
    for raw in [b"From me \t", b"\r\nabc\r\ndef\r\n", b"x" * 76, b"abc\0\x80" * 100]:
        text = quopri.encodestring(raw, quotetabs=True).replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        v.valid(decode, text, raw)
    for text in [b"=\r\n", b"=\r\n=\r\n", b"=3d=20=09=0d=0A", b"a \t_b\r\n",
                 b"A" * 76 + b"\r\n", b"a" * 75 + b"=\r\nb", b"B" * 73 + b"=FF"]:
        v.valid(decode, text, quopri.decodestring(text))
    for text in (b"=", b"=\r", b"text=F", b"\r", b"abc\r"):
        v.case(decode, text, 7)
    for text in (b" \r\n", b"\n", b"\r\n\n", b"\rX", b"=\nX", b"=\rQ", b"=f=", b"=Q3",
                 b"  ", b"ok\t", b"\t\r\n", b"\r\na\nb", b"X" * 77, b"B" * 74 + b"=FF",
                 b"a" * 76 + b"=\r\n", b"=20=\r\n=GG"):
        v.case(decode, text, 4)
    for i in range(256):
        if i not in (9, 13) and not 32 <= i <= 126:
            v.case(decode, b"ok" + bytes([i]) + b".", 4)


def crockford_vectors(v):
    import base64
    alphabet = b"0123456789ABCDEFGHJKMNPQRSTVWXYZ*~$=U"
    translate = bytes.maketrans(b"ABCDEFGHIJKLMNOPQRSTUVWXYZ234567", alphabet[:32])
    for check in ("true", "false"):
        put = f"codec_crockford_write(packed_word(s),d,c,{check})"
        get = f"crockford_read_test(s,n,d,c,{check})"
        for x in [*range(74), *integer_samples()]:
            raw = x.to_bytes(8, "little")
            # Align the right edge of the number with an RFC 4648 digit.
            digits = base64.b32encode(x.to_bytes(10, "big")).translate(translate).lstrip(b"0") or b"0"
            if check == "true":
                digits += bytes([alphabet[x % 37]])
                v.case(get, digits[:-1] + bytes([alphabet[(x + 1) % 37]]), 4, 8)
            v.valid(put, raw, digits)
            v.valid(get, digits, raw)
            aliases = digits.replace(b"0", b"O").replace(b"1", b"L").lower()
            v.case(get, b"-00--" + aliases[:1] + b"-" + aliases[1:] + b"-", raw)
        for text in (b"", b"-", b"-----"):
            v.case(get, text, 7, 8)
        for text in (b"G000000000000", b"10000000000000"):
            v.case(get, text + (b"0" if check == "true" else b""), 6, 8)
        for x in range(256):
            if x not in alphabet[:32] + alphabet[:32].lower() + b"iIlLoO-":
                v.case(get, b"0" + bytes([x]) + b"00", 4, 8)
    read_checked = "crockford_read_test(s,n,d,c,true)"
    v.case(read_checked, b"0", 7, 8)
    v.case(read_checked, b"---I--i-", (1).to_bytes(8, "little"))
    v.case(read_checked, b"O-O", bytes(8))


def uuid_vectors(v):
    import uuid
    rng = random.Random(0x771D)
    records = [uuid.UUID(int=0), uuid.UUID(int=(1 << 128) - 1),
               uuid.UUID("00112233-4455-6677-8899-aabbccddeeff"),
               *(uuid.UUID(int=rng.getrandbits(128)) for _ in range(128))]
    for guid in ("true", "false"):
        for compact in ("true", "false"):
            encode = f"codec_uuid_encode(s,n,d,c,{guid},{compact})"
            decode = f"codec_uuid_decode(s,n,d,c,{guid},{compact})"
            for record in records:
                binary = record.bytes_le if guid == "true" else record.bytes
                text = (record.hex if compact == "true" else str(record)).encode()
                v.valid(encode, binary, text)
                v.valid(decode, text, binary)
                v.case(decode, text.upper(), binary)
                v.case(decode, text[:16] + text[16:].upper(), binary)
            for i, byte in enumerate(text):
                bad = b"a" if byte == ord("-") else b"-"
                v.case(decode, text[:i] + bad + text[i + 1:], 4)
                v.case(decode, text[:i], 7, 16)
            for invalid in (b" ", b"G", b"\0", b"\x80"):
                v.case(decode, text[:-1] + invalid, 4)
            v.case(decode, text + b"\n", 4)
            v.case(encode, binary[:-1], 7, 36)
            v.case(encode, binary + b"\0", 4, 36)
