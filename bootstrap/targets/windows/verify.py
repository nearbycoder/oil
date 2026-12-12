"""Offline structural checks. Optionally execute generated images in a temporary Wine prefix."""
import os
import operator
import re
import shutil
import struct
import subprocess
import sys
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent

if not __debug__:
    raise SystemExit("Enable Python assertions when running the PE verifier")


def check_pe(blob, uses_args, uses_stdin=False, helpers=0, cells=False, output_page=False):
    zeroed = 131072 * uses_args + 33554432 * cells + 4112 * uses_stdin + 4096 * output_page
    def unpack(code, offset):
        return struct.unpack_from("<" + code, blob, offset)

    def word(offset):
        return unpack("I", offset)[0]

    def zstr(offset):
        return blob[offset:blob.index(b"\0", offset)].decode("ascii")

    assert blob[:2] == b"MZ"
    pe = word(60)
    assert blob[pe:pe + 4] == b"PE\0\0"
    assert unpack("HHIIIHH", pe + 4) == (0x8664, 5, 0, 0, 0, 240, 0x22)
    opt = pe + 24
    assert unpack("H", opt) == (0x20B,)
    assert unpack("QII", opt + 24) == (0x140000000, 4096, 512)
    assert unpack("HH", opt + 68) == (3, 0x8160)
    assert word(opt + 108) == 16
    sections = {}
    file_pos, address = word(opt + 60), 4096
    assert file_pos % 512 == 0 and file_pos >= opt + 240 + 5 * 40
    for i, (name, flags) in enumerate([
        (".text", 0x60000020), (".rdata", 0x40000040), (".idata", 0xC0000040),
        (".pdata", 0x40000040), (".reloc", 0x42000040)
    ]):
        at = opt + 240 + i * 40
        assert zstr(at) == name and word(at + 36) == flags
        size, rva, raw_size, raw = unpack("IIII", at + 8)
        assert (raw, rva) == (file_pos, address)
        scratch = zeroed if name == ".idata" else 0
        assert raw_size % 512 == 0 and 0 < size - scratch <= raw_size
        assert not any(blob[raw + size:raw + raw_size])
        sections[name] = (rva, size, raw)
        file_pos += raw_size
        address += (size + 4095) & ~4095
    assert len(blob) == file_pos and word(opt + 56) == address
    assert word(opt + 12) == zeroed
    assert word(opt + 16) == sections[".text"][0]
    assert word(opt + 4) == sections[".rdata"][2] - sections[".text"][2]
    assert word(opt + 8) == len(blob) - sections[".rdata"][2]

    def entry(index):
        return unpack("II", opt + 112 + index * 8)

    imports, _, raw = sections[".idata"]
    import_size = sections[".pdata"][2] - raw

    def imp(rva, size):
        assert imports <= rva <= imports + import_size - size
        return raw + rva - imports

    dlls = {"KERNEL32.dll": ["GetStdHandle", "WriteFile", "ExitProcess"]}
    if uses_args:
        dlls["KERNEL32.dll"] += ["GetCommandLineW", "WideCharToMultiByte", "LocalFree"]
        dlls["SHELL32.dll"] = ["CommandLineToArgvW"]
    if uses_stdin:
        dlls["KERNEL32.dll"] += ["ReadFile", "GetLastError"]
    assert entry(1) == (imports, (len(dlls) + 1) * 20)
    expected_iat = imports + 64
    for j, (name, symbols) in enumerate(dlls.items()):
        ilt, stamp, chain, dll, iat = unpack("5I", raw + j * 20)
        assert stamp == chain == 0 and iat == expected_iat
        assert zstr(imp(dll, len(name) + 1)) == name
        for i, symbol in enumerate([*symbols, None]):
            lookup, = unpack("Q", imp(ilt + 8 * i, 8))
            assert unpack("Q", imp(iat + 8 * i, 8)) == (lookup,)
            if symbol:
                p = imp(lookup, len(symbol) + 3)
                assert unpack("H", p) == (0,) and zstr(p + 2) == symbol
            else:
                assert lookup == 0
        expected_iat += (len(symbols) + 1) * 8
    end = raw + len(dlls) * 20
    assert not any(blob[end:end + 20])
    assert entry(12) == (imports + 64, expected_iat - imports - 64)

    code, size, start = sections[".text"]
    unwind, length, offset = sections[".pdata"]
    records = 12 * (2 + helpers)
    assert entry(3) == (unwind, records) and length == records + 16
    current = code
    for i, frame in enumerate([1656] * (1 + helpers) + [72]):
        begin, end, info = unpack("III", offset + 12 * i)
        assert current == begin < end and info == unwind + records + (8 if frame == 72 else 0)
        pc = start + begin - code
        if frame == 1656:
            assert blob[pc:pc + 7] == bytes.fromhex("4881ec78060000")
            assert unpack("8B", offset + info - unwind) == (1, 7, 2, 0, 7, 1, 207, 0)
        else:
            assert blob[pc:pc + 4] == bytes([0x48, 0x83, 0xEC, frame])
            assert unpack("8B", offset + info - unwind) == (
                1, 4, 1, 0, 4, ((frame // 8 - 1) << 4) | 2, 0, 0)
        current = end
    assert current == code + size
    reloc, length, offset = sections[".reloc"]
    assert entry(5) == (reloc, 12) and length == 12
    assert unpack("3I", offset) == (code, 12, 0)


def reject_damaged(blob, uses_args, uses_stdin, helpers, cells, output_page):
    """Exercise the independent checks on bad images without executing them."""
    def u32(pos):
        return struct.unpack_from("<I", blob, pos)[0]

    profile = (uses_args, uses_stdin, helpers, cells, output_page)
    check_pe(blob, *profile)
    pe = u32(60)
    opt = pe + 24
    section = opt + 240
    dirs = opt + 112
    text = u32(section + 20)
    imports = u32(section + 2 * 40 + 20)
    unwind = u32(section + 3 * 40 + 20)
    reloc = u32(section + 4 * 40 + 20)
    # Flip a known bit in each field, retaining the rest of the valid image.
    mutations = {
        "DOS signature": 0, "PE offset": 60, "PE signature": pe,
        "architecture": pe + 4, "timestamp": pe + 8, "magic": opt,
        "entry point": opt + 16, "file alignment": opt + 36, "image size": opt + 56,
        "descriptor size": dirs + 12, "IAT directory": dirs + 96,
        "code RVA": section + 12, "raw section offset": section + 40 + 20,
        "writable code": section + 39, "prologue": text,
        "import DLL": imports + 256, "write symbol": imports + 322,
        "import lookup": imports + 160, "import address": imports + 64,
        "unwind address": unwind + 8, "allocation size": unwind + 12 * (helpers + 2) + 6,
        "relocation block": reloc + 4,
    }
    if uses_args:
        mutations.update({"shell DLL": imports + 272, "argv thunk": imports + 120})
    for label, offset in mutations.items():
        damaged = bytearray(blob)
        damaged[offset] ^= 0x80 if label == "writable code" else 1
        try:
            check_pe(damaged, *profile)
        except (AssertionError, ValueError, struct.error):
            continue
        raise AssertionError(f"accepted damaged {label}")
    for cut in (2, pe + 4, section + 39, imports + 16, len(blob) - 1):
        try:
            check_pe(blob[:cut], *profile)
        except (AssertionError, ValueError, struct.error):
            continue
        raise AssertionError(f"accepted truncated image of {cut} bytes")
    return len(mutations) + 5


def guards():
    # A valid guard must select the division arm for positive inputs only.
    # The six comparisons against zero partition u64 into zero and positive.
    relations = {"==": operator.eq, "!=": operator.ne, ">=": operator.ge,
                 ">": operator.gt, "<=": operator.le, "<": operator.lt}
    for (op, compare), rev, then, arith in product(relations.items(), [False, True],
                                                   [False, True], ["/", "%"]):
        guard = f"0{op}d" if rev else f"d{op}0"
        positive = compare(0, 1) if rev else compare(1, 0)
        accepted = compare(0, 0) != then and positive == then
        for expr in (f"12{arith}d", f"let step:u64=d;let n=12{arith}step;n"):
            a, b = (expr, "0") if then else ("0", expr)
            yield (f"fn safe(d:u64)->u64{{if {guard}{{{a}}}else{{{b}}}}} fn main()->unit{{}}",
                   0 if accepted else 2)


def stream_cases():
    # The final pair is the expected Linux/Wine exit status when stdout
    # points at /dev/full. Linux preserves ENOSPC. The Windows target maps the failure to EIO.
    yield (b'fn main()->unit needs{native,stdout}{match packed_write(0,100){'
           b'ok(n){process_exit(n)}err(e){process_exit(e)}}}', [], bytes(100), 100, b"", (28, 5))
    yield (b'fn main()->unit needs{native,stdout}{let n=write_cells(0,100);}',
           [], bytes(100), 0, b"", (2, 2))
    yield b'fn main()->unit needs{stdout}{print(42)}', [], b"42\n", 0, b"", (2, 2)
    for binary in (b"", bytes(range(256)) * 1025):
        yield (HERE / "block-copy.oil").read_bytes(), [], binary, 0, binary
    report = b'fn report(r:result)->unit needs{stdout}{match r{ok(n){print(n)}err(e){write("E");print(e)}}}'
    mixed = (report + b'fn take()->result needs{native,stdin}{packed_read(33554430,2)}'
             b'fn give()->result needs{native,stdout}{packed_write(33554430,2)}'
             b'fn main()->unit needs{native,stdin,stdout,args}{print(read_byte());'
             b'report(take());report(give());report(read_cells(4194300,3));'
             b'print(write_cells(4194300,3));print(read_byte());report(read_cells(0,1));'
             b'report(packed_read(0,1));print(arg(0))}')
    yield mixed, ["tail"], b"65\n2\nB\x002\n3\n\xffCZ0\n81\n0\n0\ntail\n", 0, b"AB\x00\xffCZQ"
    page = bytes(range(256)) * 16
    yield (report + b'fn main()->unit needs{native,stdin,stdout}{let sentinel=put_cell(4096,999);'
           b'report(read_cells(0,4096));print(write_cells(0,4096));print(cell(4096));'
           b'print(write_cells(4194304,0));print(read_byte())}',
           [], b"4096\n" + page + b"0\n999\n0\n256\n", 0, page)
    yield (report + b'fn main()->unit needs{native,stdin,stdout}{report(packed_read(3,65536));'
           b'report(packed_write(3,9));report(packed_write(33554432,0));print(read_byte())}',
           [], b"9\n" + page[:9] + b"9\n0\n256\n", 0, page[:9])
    yield (report + b'fn main()->unit needs{native,stdin,stdout}{let s=put_cell(9,987);'
           b'report(read_cells(8,3));print(cell(8));print(cell(9))}',
           [], b"1\n255\n987\n", 0, b"\xff")
    yield (report + b'fn main()->unit needs{native,stdin,stdout}{let huge=18446744073709551615;'
           b'report(packed_read(huge,1));report(packed_read(0,0));report(packed_read(0,huge));'
           b'report(read_cells(0,0));report(read_cells(0,4097));report(read_cells(4194303,2));'
           b'report(packed_write(huge,0));report(packed_write(33554432,1));print(read_byte())}',
           [], b"E22\n" * 8 + b"120\n", 0, b"x")
    yield (b'fn main()->unit needs{native,stdout}{let a=put_cell(0,511);'
           b'print(write_cells(0,2));print(cell(0))}', [], b"\xff\x000\n511\n", 0)
    for args in ("4194303,2", "0,4097", "18446744073709551615,0"):
        program = "fn main()->unit needs{native,stdout}{print(write_cells(" + args + "))}"
        yield program.encode(), [], b"", 2


def slice_cases():
    source = """fn region(start:u64,n:u64)->slice{packed_slice(start,n)}
    fn report(r:result)->unit needs{stdout}{
        match r{ok(n){print(n)}err(e){write("E");print(e)}}
    }
    fn probe(s:slice,i:u64,v:u64)->unit needs{native,stdout}{
        print(if slice_valid(s){1}else{0});print(slice_len(s));
        report(slice_get(s,i));report(slice_put(s,i,v));report(slice_get(s,i))
    }
    fn main()->unit needs{native,stdout}{"""
    full, size = (1 << 64) - 1, 1 << 25
    memory, output = {}, []
    for base, n in [(0, size), (size, 0), (size, 1), (size-1, 1),
                    (full, 1), (1, full), (33, 12), (32, 13)]:
        for offset, length in [(0, 0), (0, n), (1, n), (n, 0), (1, 1), (full, 2), (1, full)]:
            valid = base + n <= size and offset + length <= n
            for i, value in [(0, 255), (0, 256), (max(0, length-1), 19), (full, 0)]:
                source += f"probe(subslice(region({base},{n}),{offset},{length}),{i},{value});"
                output.extend([str(int(valid)), str(length if valid else 0)])
                if not valid or i >= length:
                    output.extend(["E34" if valid else "E22"] * 3)
                else:
                    address = base + offset + i
                    output.append(str(memory.get(address, 0)))
                    if value <= 255:
                        memory[address] = value
                    output.extend([str(value) if value <= 255 else "E34", str(memory[address])])
    yield (source + "}").encode(), ("\n".join(output) + "\n").encode(), 0
    # Observing and narrowing a slice alone does not reserve the workspace.
    yield (b'fn main()->unit needs{stdout}{let s=fold i in range(3) with view=packed_slice(0,5)'
           b'{subslice(view,1,wrap_sub(4,i))};print(slice_len(s)+1);'
           b'if slice_valid(packed_slice(33554432,0)){print(42)}}', b"3\n42\n", 0)
    yield (HERE / "../../slices.oil").read_bytes(), b"255\n255\nerror 34\n0\n", 0


def scan_cases():
    data = bytearray(b"A" * 80)
    data[10:20] = bytes([66, 65, 66, 66, 127, 128, 255, 0, 31, 32])
    data[66:68] = b"AB"
    source = "fn main()->unit needs{native,stdout}{"
    for i in range(0, len(data), 8):
        value = int.from_bytes(data[i:i+8], "little")
        source += f"let s{i}=packed_put_word({i},{value});"
    output = []
    for start, count in [(3, 64), (3, 0), (10, 7), (13, 5), (14, 5), (18, 2),
                         (33554432, 0), (33554367, 64)]:
        chunk = data[start:start+count+1].ljust(count+1, b"\x00")
        hits = [i for i in range(count) if chunk[i] == 65]
        pairs = [i for i in hits if chunk[i+1] == 66]
        either = [i for i in range(count) if chunk[i] in (31, 255)]
        special = [i for i in range(count) if chunk[i] in (67, 68) or not 32 <= chunk[i] < 128]
        for name, needle, expected in [
            ("find", 65, start + min(hits, default=count)),
            ("find2", 31 + 256 * 255, start + min(either, default=count)),
            ("find_special", 67 + 256 * 68, start + min(special, default=count)),
            ("find_pair", 65 + 256 * 66, start + min(pairs, default=count)),
            ("count", 65, len(hits)),
            ("mask", 65, sum(1 << i for i in hits)),
            ("pair_mask", 65 + 256 * 66, sum(1 << i for i in pairs)),
        ]:
            source += f"print(packed_{name}({start},{count},{needle}));"
            output.append(expected)
    source += "print(packed_count(80,33554352,0))}"
    output.append(33554352)
    yield source.encode(), "".join(f"{n}\n" for n in output).encode(), 0
    for expr in ["find(0,18446744073709551615,0)", "count(33554431,2,0)",
                 "find2(0,0,65536)", "find_special(0,1,65536)", "find_pair(33554431,1,0)",
                 "mask(0,65,0)", "mask(0,0,256)", "pair_mask(33554368,64,1)"]:
        yield f"fn main()->unit needs{{native}}{{let x=packed_{expr};}}".encode(), b"", 2


def packed_cases():
    full = 2**64 - 1
    # Python snapshots the RHS before assigning an overlapping byte range.
    data = bytearray(range(1, 33))
    source = "fn main()->unit needs{native,stdout}{"
    output = []
    for i in range(0, len(data), 8):
        value = int.from_bytes(data[i:i+8], "little")
        source += f"print(packed_put_word({i},{value}));print(cell({i//8}));"
        output += [value, value]
    for dest, start, n in [(4, 2, 22), (0, 6, 22), (8, 8, 2), (33554432, 33554432, 0)]:
        data[dest:dest+n] = data[start:start+n]
        source += f"print(packed_copy({dest},{start},{n}));"
        output.append(n)
        for offset in (0, 5, 15, 24):
            source += f"print(packed_word({offset}));"
            output.append(int.from_bytes(data[offset:offset+8], "little"))
    source += f"""print(put_cell(4194303,{full}));
        print(packed_set(33554431,0));print(packed_word(33554424));
        print(packed_get(33554430));print(packed_get(33554431));
        print(packed_copy(32,33554424,packed_set(100,8)));print(cell(4))}}"""
    output += [full, 0, 2**56-1, 255, 0, 8, 2**56-1]
    yield source.encode(), "".join(f"{n}\n" for n in output).encode(), 0
    for expr in ["packed_word(33554425)", "packed_put_word(33554425,1)",
                 f"packed_get({full})", "packed_set(0,256)", "packed_set(33554432,1)",
                 f"packed_copy(0,0,{full})", "packed_copy(0,33554431,2)",
                 f"packed_copy({full},0,1)"]:
        yield f"fn main()->unit needs{{native}}{{let x={expr};}}".encode(), b"", 2


def bit_counts():
    values = [0, (1 << 64) - 1, 0xFF0103FF00F0F0FF] + [1 << i for i in range(64)]
    source = """fn show(n:u64)->unit needs{stdout}{
        print(count_ones(n));print(leading_zeros(n));print(trailing_zeros(n))
    } fn main()->unit needs{stdout}{"""
    output = []
    for n in values:
        source += f"show({n});"
        output.extend([bin(n).count("1"), 64 - n.bit_length(),
                       (n & -n).bit_length() - 1 if n else 64])
    return (source + "}").encode(), "".join(f"{n}\n" for n in output).encode(), 0


def run(folder, host):
    runners = {host: [folder / ("pe-" + host)]}
    if host == "x64" and os.getenv("QEMU_AARCH64"):
        runners["arm64"] = [os.environ["QEMU_AARCH64"], folder / "pe-arm64"]
    wine = os.getenv("WINE") or shutil.which("wine")
    env = {**os.environ, "WINEPREFIX": str(folder / "wine"), "WINEDEBUG": "-all",
           "WINEDLLOVERRIDES": "winemenubuilder.exe=d"}
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    full_scope = b"".join(f"let x{i}={i};".encode() for i in range(64))
    fixed = [
        *slice_cases(),
        ((HERE / "../../result-fold.oil").read_bytes(),
         b"ok 0\nerr 9223372036854775807\nok 42\nerr 2\nerr 7\n", 0),
        ((HERE / "../../bounds.oil").read_bytes(),
         b"1\n2\n3\n0\n6\n4\n4\n18446744073709551615\n", 0),
        ((HERE / "../../divisors.oil").read_bytes(),
         b"aligned\n7\n0\n18446744073709551615\n1\n9\n10\n0\n", 0),
        ((HERE / "../../while.oil").read_bytes(), b"1\n2000000\n2000002\n0\n1\n2\n2\n", 0),
        (b'fn main()->unit needs{stdout}{let total=fold i in range(4) with sum=0{'
         b'let d=i+1;let status:result=if i%2==0{let q=12/d;ok(q)}else{let q=12/d;err(q)};'
         b'let delta=match status{ok(v){let amount:u64=v;amount}err(e){let amount=e+1;amount}};'
         b'wrap_add(sum,delta)};let d=if true{let n=2;n}else{let n=4;n};print(total);print(12/d)}',
         b"27\n6\n", 0),
        (b'fn main()->unit needs{stdout}{print(if true{' + full_scope + b'x63}else{' +
         full_scope + b'x0});let x63=1;print(x63)}', b"63\n1\n", 0),
        (b'fn main()->unit needs{native,stdout}{let r:result=ok(9223372036854775807);'
         b'match r{ok(n){match err(n){ok(x){process_exit(2)}err(x){print(x)}}}err(n){print(0)}};'
         b'let a=match r{ok(n){match err(0){ok(t){1}err(t){8}}}err(n){2}};'
         b'print(16/a);let z=match err(6){ok(q){put_cell(9,13)}err(q){put_cell(9,q)}};'
         b'print(z);print(cell(9))}', b"9223372036854775807\n2\n6\n6\n", 0),
        *scan_cases(),
        *packed_cases(),
        bit_counts(),
        (b'fn main()->unit needs{args,stdout}{let d=if argc()==0{4}else{5};'
         b'print((22/d)-4);print((3%d)-3);print((argc()/2)*2);'
         b'print(4294967297*4294967295);print(8/(1|(argc()&3)));'
         b'print(((argc()&7)^8)+18446744073709551600)}',
         b"1\n0\n0\n18446744073709551615\n8\n18446744073709551608\n", 0),
        ((HERE / "functions.oil").read_bytes(), b"expected --count or -c\n", 0),
        ((HERE / "hello.oil").read_bytes(), b"Oil on Windows 42\n", 7),
        (b"fn main()->unit {}", b"", 0),
        (b'fn main()->unit needs{native}{process_exit(511)}', b"", 255),
        (b'fn main()->unit needs{stdout}{// test\nwrite("");print("");'
         b'write(00009);print(18446744073709551615);print("A\\r\\n\\t\\\\\\"")}',
         b'\n918446744073709551615\nA\r\n\t\\"\n', 0),
        (b'fn main()->unit needs{stdout}{print("' + b'a' * 65537 + b'")}',
         b'a' * 65537 + b'\n', 0),
        ('fn main()->unit needs{stdout}{print("東京 🏁")} //'.encode().ljust(262144),
         "東京 🏁\n".encode(), 0),
        (b'fn main()->unit needs{stdout}{' + b'write("abc");' * 500 + b'}',
         b'abc' * 500, 0),
    ]
    good = list(stream_cases()) + [(program, [], output, status) for program, output, status in fixed]
    for args in [
        [], ["one"], ["", "two words"], ["café", "🏁"],
        ['say "hello"', "C:\\Oil files\\"], [str(n) for n in range(15)],
        ["x" * 8193, "🚀" * 800],
    ]:
        first, second = (args + ["", ""])[:2]
        output = f"count={len(args)}\nfirst={first}\nsecond={second}\n".encode()
        good.append(((HERE / "args.oil").read_bytes(), args, output, len(args)))
    for size in (0, 1, 2, 4):
        good.append((
            b'fn main()->unit needs{args,stdout}{let n=argc();let full=18446744073709551615;'
            b'if n>0{write(arg(0))}else{write("none")};'
            b'if n>=1 {write("a")};if n<=1{write("b")};if n<2{write("c")};'
            b'if n==1{write("d")};if n!=1{write("e")};if !(full<n) == true{write("f")}}',
            ["x"] * size, [b"nonebcef", b"xabcdf", b"xaef", b"xaef", b"xaef"][size], 0))
    good += [
        (b'fn main()->unit needs{stdout,stdin,native}{let n=fold i in range(3) with sum=0{'
         b'let b=if i==1{let v=read_byte();let ignored=read_byte();v}else{let v=read_byte();v};'
         b'wrap_add(sum,b)};print(n);print(read_byte())}', [], b"199\n69\n", 0, b"ABCDE"),
        (b'fn ticks(n:u64,d:u64)->u64{if d!=0{n/d}else{0}}'
         b'fn rem(n:u64,d:u64)->u64{if 0>=d{0}else{n%d}}'
         b'fn main()->unit needs{stdout,args}{let step=argc();'
         b'print(ticks(9,step));print(ticks(9,0));print(rem(9,step));print(rem(9,0));'
         b'if 0<step{if step>0{print(9%step)};print(9/step)};'
         b'if step==0{print(0)}else{print(12/step)}}',
         ["a","b"], b"4\n0\n1\n0\n1\n4\n6\n", 0),
        (b'fn main()->unit needs{stdout,args,native}{let step=argc();'
         b'while step>0{print(10/step);process_exit(0)}}',
         ["a","b"], b"5\n", 0),
        (b'fn take()->u64 needs{native,stdin}{read_byte()}'
         b'fn main()->unit needs{args,native,stdin,stdout}{let s=arg(0);'
         b'let first=put_cell(4194303,take());'
         b'let sum=fold i in range(12287) with total=0{wrap_add(total,read_byte())};'
         b'print(take());print(read_byte());print(take());print(sum);print(cell(4194303));print(s)}',
         ["ok"], b"255\n256\n256\n12287\n0\nok\n", 0, b"\0" + b"\1" * 12287 + b"\xff"),
        ((HERE / "checksum.oil").read_bytes(), ["hello"], b"11831194018420276491\n", 0),
        ((HERE / "checksum.oil").read_bytes(), [], b"14695981039346656037\n", 0),
        (b'fn main()->unit needs{stdout,stdin,native}{'
         b'let n=fold i in range(read_byte()) with total=read_byte(){'
         b'fold j in range(3) with v=total{wrap_add(v,wrap_add(wrap_mul(i,3),j))}};'
         b'let hit=fold j in range(10) with found=false{found || j==5};'
         b'if hit{print(n)};print(fold i in range(0) with x=42{read_byte()});print(read_byte())}',
         [], b"20\n42\n65\n", 0, b"\x02\x05A"),
        (b'fn choose(n:u64)->bytes{if n>0 {if n==1{"one"}else{"many"}}else{"none"}}'
         b'fn main()->unit needs{stdout,args,native,stdin}{let x=if argc()==0{4}else{7};'
         b'print(x+2);print(choose(argc()));print(choose(0));print(choose(5));'
         b'print(if false{read_byte()}else{3});print(read_byte())}',
         ["a"], b"9\none\nnone\nmany\n3\n65\n", 0, b"A"),
        ((HERE / "histogram.oil").read_bytes(), [], b"0 2\n32 1\n65 3\n255 1\n", 0, b"A\0AA \xff\0"),
        (b'fn main()->unit needs{native,args,stdout}{let a=arg(0);print(cell(4194303));'
         b'print(put_cell(0,18446744073709551615));print(put_cell(4194303,42));'
         b'print(cell(0));print(cell(4194303));print(a)}',
         ["kept"], b"0\n18446744073709551615\n42\n18446744073709551615\n42\nkept\n", 0),
        (b'fn main()->unit needs{native}{let x=cell(4194304);}', [], b"", 2),
        (b'fn main()->unit needs{native}{let x=put_cell(18446744073709551615,1);}', [], b"", 2),
        (b'fn echo(n:u64)->unit needs{args,stdout}{print(arg(n))}'
         b'fn repeat()->unit needs{args,stdout}{for i in range(argc()){echo(i)}}'
         b'fn read()->u64 needs{native,stdin}{read_byte()}'
         b'fn finish(status:u64)->unit needs{native}{process_exit(status)}'
         b'fn main()->unit needs{args,stdout,native,stdin}{repeat();finish(read())}',
         ["no", "yes"], b"no\nyes\n", 33, b"!"),
        (b'fn answer()->u64{42} fn identity(value:bytes)->bytes{value}'
         b'fn sum(a:u64,b:u64)->u64{wrap_add(a,b)}'
         b'fn mix(a:u64,b:u64,c:u64)->u64{let product=wrap_mul(a,b);sum(product,c)}'
         b'fn check_value(value:u64)->bool{value>5 && value<99}'
         b'fn main()->unit needs{stdout,args}{let x=mix(2,sum(3,4),mix(2,10,answer()));'
         b'if check_value(x){print(identity(arg(0)))};print(x)}',
         ["OK"], b"OK\n76\n", 0),
        (b'fn main()->unit needs{stdout,args}{let name=arg(0);print(len(name));'
         b'if equal(name,arg(2)){print("same")};if !equal(name,arg(1)){print("prefix")};'
         b'if equal("",arg(9)){print(42)};print(byte_or(name,1,999));'
         b'print(byte_or(name,18446744073709551615,byte_or("Z",0,256)));'
         b'print(byte_or("",0,18446744073709551615))}',
         ["é", "éx", "é"], b"2\nsame\nprefix\n42\n169\n90\n18446744073709551615\n", 0),
        (b'fn main()->unit needs{stdout,args}{for i in range(argc()){'
         b'write(i);print(arg(i))};for k in range(0){print(1)};'
         b'for k in range(2){for j in range(3){write(10*k+j)}}}',
         ["alpha", "", "last"], b"0alpha\n1\n2last\n012101112", 0),
        (b'fn main()->unit needs{native,stdin,stdout}{for i in range(read_byte()){'
         b'write(read_byte())}}', [], b"656667", 0, b"\x03ABC"),
        ((HERE / "echo.oil").read_bytes(), [], bytes(range(256)) * 17, 0, bytes(range(256)) * 17),
        ((HERE / "echo.oil").read_bytes(), [], b"", 0, b""),
        (b'fn main()->unit needs{stdin,native,stdout}{while false{print(42)};'
         b'while read_byte()!=256{print(5)};print(1)}', [], b"5\n5\n1\n", 0, b"xy"),
        (b'fn main()->unit needs{native,stdin,stdout}{print(read_byte());print(read_byte());'
         b'print(read_byte());print(read_byte());print(read_byte())}',
         [], b"0\n255\n66\n256\n256\n", 0, b"\x00\xffB"),
        (b'fn main()->unit needs{native,stdin,stdout,args}{if argc()>0 || read_byte()==0{'
         b'write(arg(0))};if false && read_byte()>0{print(0)};print(read_byte());print(read_byte())}',
         ["A"], b"A67\n256\n", 0, b"C"),
        (b'fn main()->unit needs{stdout,native}{let a=emit_byte(0);let b=emit_byte(511);'
         b'let c=emit_byte(321);print(a);print(b);print(c)}',
         [], b"\x00\xffA0\n0\n0\n", 0),
        (b'fn main()->unit needs{stdout,args}{let n=argc();'
         b'if n==1 || n>=2 && n<4{print(arg(n%2))};'
         b'if true || false && false{print(1)};if false && true || true{print(2)}}',
         ["yes", "no"], b"yes\n1\n2\n", 0),
        (b'fn main()->unit needs{stdout,native}{let ready=true;'
         b'if false {process_exit(1)} else {let x=7;if ready{print(x)}else{process_exit(2)}};'
         b'if true {let x=42;write(x);process_exit(x)};write(0)}',
         [], b"7\n42", 42),
        (b'fn main()->unit needs{args,stdout}{let n=argc() & 255;'
         b'print((n+3)*8-1);print(1+2*3);print(15/4);print(n%2);print(2|3^7&1);'
         b'print(wrap_add(wrap_sub(0,1),n));print(wrap_mul(n,3));'
         b'print(sat_add(18446744073709551615,n));print(sat_sub(n,4));print(arg(n%2))}',
         ["yes", "no"], b"39\n7\n3\n0\n2\n1\n6\n18446744073709551615\n0\nyes\n", 0),
        (b'fn main()->unit needs{args,stdout,native}{let i:u64=1;let a:bytes=arg(0);'
         b'let b=arg(i);let n=argc();let c=a;print(b);write(c);print(n);process_exit(n)}',
         ["first", "second"], b"second\nfirst2\n", 2),
        (b'fn main()->unit needs{args,stdout}{print(arg(1));print(arg(0));print(arg(1))}',
         ["alpha", "🏁"], "🏁\nalpha\n🏁\n".encode(), 0),
        (b'fn main()->unit needs{args,stdout}{write(arg(18446744073709551615));'
         b'write(arg(32767));print(arg(1));write(arg(0));print(argc())}',
         ["a", "b"], b"b\na2\n", 0),
        (b'fn main()->unit needs{args,native}{process_exit(argc())}',
         ["item"] * 257, b"", 1),
    ]
    bad = [
        b'fn main()->unit needs{native}{let x=packed_read(0,1);}',
        b'fn main()->unit needs{stdin}{let x=read_cells(0,1);}',
        b'fn main()->unit needs{stdout}{let x=packed_write(0,1);}',
        b'fn main()->unit needs{native}{let x=write_cells(0,1);}',
        b'fn main()->unit needs{native,stdin}{let x=packed_read(0,false);}',
        b'fn main()->unit needs{native,stdin}{let x=read_cells(true,1);}',
        b'fn main()->unit needs{native,stdout}{let x:u64=packed_write(0,1);}',
        b'fn main()->unit needs{native,stdout}{let x:result=write_cells(0,1);}',
        b'fn main()->unit{let x=packed_slice(33554432,1);}',
        b'fn main()->unit{let x=packed_slice(18446744073709551615,2);}',
        b'fn main()->unit{let x=packed_slice(12,33554421);}',
        b'fn main()->unit{let x:slice=0;}',
        b'fn main()->unit{let x:u64=packed_slice(0,0);}',
        b'fn main()->unit{let x=subslice(0,0,0);}',
        b'fn main()->unit{let x=slice_get(packed_slice(0,0),0);}',
        b'fn main()->unit{let x=slice_put(packed_slice(0,0),0,0);}',
        b'fn main()->unit needs{native}{let x=slice_get(0,0);}',
        b'fn main()->unit needs{native}{let x=slice_put(packed_slice(0,0),0,false);}',
        b'fn main()->unit{let x=packed_slice(0,0);let y=x==x;}',
        b'fn main()->unit{let x=ok(packed_slice(0,0));}',
        b'fn main()->unit{let x=ok(9223372036854775808);}',
        b'fn main()->unit{let x=err(true);}',
        b'fn main()->unit{let x=ok(err(1));}',
        b'fn main()->unit{let x=match true{ok(n){1}err(e){2}};}',
        b'fn main()->unit{let x=match ok(0){ok(n){1}err(e){false}};}',
        b'fn main()->unit{let x=match ok(0){ok(n){1}err(e){0}};let y=2/x;}',
        b'fn main()->unit{let x=match ok(0){ok(n){n}err(e){n}};}',
        b'fn main()->unit{match ok(1){ok(n){}}}',
        b'fn main()->unit{match err(1){err(e){}ok(n){}}}',
        b'fn main()->unit{match ok(1){ok(n){}err(e){}};let x=e;}',
        b'fn main()->unit{match ok(0){ok(n){}err(e){print(e)}}}',
        b'fn main()->unit{let x=fold i in range(1) with r=ok(0){0};}',
        b'fn main()->unit{let x=match ok(1){ok(n){ok(n+1)}err(e){err(e)}};}',
        b'fn main()->unit{let x=ok(1)==ok(1);}',
        b'fn main()->unit{let x=packed_find(0,0,0);}',
        b'fn main()->unit needs{native}{let x=packed_count(0,true,0);}',
        b'fn main()->unit needs{native}{let x=packed_pair_mask(0,64,false);}',
        b'fn main()->unit{let x=packed_get(0);}',
        b'fn main()->unit needs{native}{let x=packed_put_word(1,true);}',
        b'fn main()->unit needs{native}{let x=packed_copy("x",1,2);}',
        b'fn main()->unit needs{native}{let x=packed_copy(1,2);}',
        b'fn main()->unit needs{native}{let x=packed_set(1,0,2);}',
        b'fn main()->unit{let x=count_ones(true);}',
        b'fn main()->unit{let x=trailing_zeros("1");}',
        b'fn main()->unit{let x=leading_zeros(1,2);}',
        b'fn main()->unit{let x=4294967297*4294967296;}',
        b'fn main()->unit{let x=1/(3^3);}',
        b'fn main()->unit{let x=1/(2%2);}',
        b'fn main()->unit needs{args}{let x=(argc()/2)*3;}',
        b'fn main()->unit needs{args}{let x=((argc()&7)|8)+18446744073709551601;}',
        b'fn f(d:u64)->u64{if d==0{42/d}else{0}} fn main()->unit{}',
        b'fn f(d:u64)->u64{if 0<d{0}else{42%d}} fn main()->unit{}',
        b'fn f(d:u64)->u64{if d>0 || true{42/d}else{0}} fn main()->unit{}',
        b'fn f(d:u64)->u64{if d!=1{42%d}else{0}} fn main()->unit{}',
        b'fn f(d:u64)->u64{if 0<=d{42/d}else{0}} fn main()->unit{}',
        b'fn f(d:u64)->u64{if d!=0{42/wrap_sub(d,d)}else{0}} fn main()->unit{}',
        b'fn main()->unit needs{args}{let d=argc();if d>0{};let n=42/d;}',
        b'fn main()->unit needs{args}{let d=argc();while d!=0{};let n=42/d;}',
        b'fn main()->unit needs{args}{let d=argc();let n=if d>0{42/d}else{0};let m=2%d;}',
        b'fn main()->unit{let x=if true{let y=1;y}else{y};}',
        b'fn main()->unit{let x=if true{1}else{let y=2;y};let z=y;}',
        b'fn main()->unit{let x=if true{let y=y;y}else{0};}',
        b'fn main()->unit{let x=if true{let y:bool=1;y}else{1};}',
        b'fn f()->unit{}fn main()->unit{let x=if true{let y=f();1}else{0};}',
        b'fn main()->unit{let x=if true{let y=1 y}else{0};}',
        b'fn main()->unit{let x=if true{let y=1;}else{0};}',
        b'fn main()->unit{let x=if true{1}else{let y=read_byte();y};}',
        b'fn main()->unit{let x=if true{let y=1;y}else{let y=0;y};let z=1/x;}',
        b'fn main()->unit{let x=if true{' + full_scope + b'let extra=0;extra}else{0};}',
        b'fn main()->unit{let x=match ok(1){ok(n){let n=2;n}err(e){e}};}',
        b'fn main()->unit{let x=match ok(1){ok(n){let y=n;y}err(e){y}};}',
        b'fn main()->unit{let x=fold i in range(1) with v=0{let y=i;y};let z=y;}',
        b'fn main()->unit{let x=fold i in range(1) with v=0{let y=v;y+1};}',
        b'fn main()->unit {let n=fold i in range(false) with v=1{v};}',
        b'fn main()->unit {let n=fold i in range(1) with v=1{true};}',
        b'fn main()->unit {let n=fold i in range(1) with i=0{i};}',
        b'fn main()->unit {let n=fold i in range(1) with v=""{v};}',
        b'fn main()->unit {let n=fold i in range(1) with v=0{v+1};}',
        b'fn main()->unit {let n=fold i in range(1) with v=0{v};let m=i;}',
        b'fn main()->unit {let n=fold i in range(1) with v=0{v};let m=v;}',
        b'fn main()->unit {let a=if 1 {0}else{1};}',
        b'fn main()->unit {let a=if true {0}else{false};}',
        b'fn main()->unit {let a=if false {0};}',
        b'fn main()->unit {let a=if true {1}else{0}; let b=3/a;}',
        b'fn main()->unit {let a=if true {18446744073709551615}else{0}; let b=a+1;}',
        b'fn main()->unit {let x=cell(0);}',
        b'fn main()->unit needs{native}{let x=put_cell(true,0);}',
        b'fn main()->unit needs{native}{let x=put_cell(0,"bad");}',
        b'fn say()->unit needs{stdout}{print(1)} fn main()->unit{say()}',
        b'fn say()->unit {print(1)} fn main()->unit needs{stdout}{say()}',
        b'fn a()->unit needs{args}{} fn b()->unit {a()} fn main()->unit {}',
        b'fn a()->unit {} fn main()->unit {let z=a();}',
        b'fn n()->u64 {1} fn main()->unit {n()}',
        b'fn a()->u64{true} fn main()->unit{}',
        b'fn a()->u64{a()} fn main()->unit{}',
        b'fn a()->u64{b()} fn b()->u64{1} fn main()->unit{}',
        b'fn a()->u64{0} fn a()->u64{1} fn main()->unit{}',
        b'fn a(x:u64,x:u64)->u64{x} fn main()->unit{}',
        b'fn a(x:u64)->u64{x} fn main()->unit{let y=a(false);}',
        b'fn a(x:u64)->u64{x} fn main()->unit{let y=a(1,2);}',
        b'fn a(x:u64)->u64{x} fn main()->unit{let y=a();}',
        b'fn a(x:u64)->u64{x+1} fn main()->unit{}',
        b'fn len()->u64{0} fn main()->unit{}',
        b'fn main()->unit {let n=len(0);}',
        b'fn main()->unit {let x=equal(true,0);}',
        b'fn main()->unit {let x=byte_or("x",false,0);}',
        b'fn main()->unit {let x=byte_or("x",1,"");}',
        b'fn main()->unit {let x=byte_or("x",0);}',
        b'fn main()->unit {for i in range(false){}}',
        b'fn main()->unit {for i in range(3){};let x=i;}',
        b'fn main()->unit {let i=1;for i in range(2){}}',
        b'fn main()->unit {for i in range(2){let x=i-1;}}',
        b'fn main()->unit {while 1 {}}',
        b'fn main()->unit {while false {let x=1;};let y=x;}',
        b'fn main()->unit {while false {print(1)}}',
        b'fn main()->unit needs{stdin}{let n=read_byte();}',
        b'fn main()->unit needs{native}{let n=read_byte();}',
        b'fn main()->unit needs{stdin,native}{let n=read_byte(2);}',
        b'fn main()->unit needs{stdout}{let v=emit_byte(1);}',
        b'fn main()->unit needs{native}{let v=emit_byte(1);}',
        b'fn main()->unit needs{native,stdout}{let v=emit_byte(true);}',
        b'fn main()->unit {if false && 123{}}',
        b'fn main()->unit {if true || argc()>0{}}',
        b'fn main()->unit {if 1 || false{}}',
        b'fn main()->unit {if 1==true{}}',
        b'fn main()->unit {if false>=true{}}',
        b'fn main()->unit {if "a"=="b"{}}',
        b'fn main()->unit {if !0{}}',
        b'fn main()->unit {if 1 {}}',
        b'fn main()->unit {if false {print(1)}}',
        b'fn main()->unit {if true {let x=0;};let n=x;}',
        b'fn main()->unit {let x=1;if true{let x=2;}}',
        b'fn main()->unit {if true {}else}',
        b'fn main()->unit {' + b'if true{'*65 + b'}'*66,
        b'fn main()->unit {let x=1/0;}',
        b'fn main()->unit needs{args} {let x=4%argc();}',
        b'fn main()->unit {let x=1+18446744073709551615;}',
        b'fn main()->unit {let x=0-1;}',
        b'fn main()->unit {let x=4294967296*4294967296;}',
        b'fn main()->unit {let x=wrap_add(2,false);}',
        b'fn main()->unit {let x=23&"foo";}',
        b'fn main()->unit {let x=' + b'(' * 65 + b'1' + b')' * 65 + b';}',
        b"fn main()->unit {let x:u64=true;}",
        b"fn main()->unit {let x=0;let x=1;}",
        b"fn main()->unit {let x=unknown;}",
        b"fn main()->unit {let x=x;}",
        b"fn main()->unit {let x=1}",
        b"fn main()->unit {let true=1;}",
        b"fn main()->unit needs{stdout}{print(false)}",
        b"fn main()->unit needs{native}{process_exit(true)}",
        b"fn main()->unit needs{args}{let x=arg(false);}",
        b"", b"fn main()->bool{true}", b"fn main()->unit{print(0)}",
        b"fn main()->unit needs{stdout,stdout}{}", b"fn main()->unit{process_exit(1)}",
        b"fn main()->unit needs{native}{process_exit(1);process_exit(2)}",
        b"fn main()->unit needs{stdout}{write(18446744073709551616)}",
        b'fn main()->unit needs{stdout}{print("broken)}',
        b'fn main()->unit needs{stdout}{print("a\0b")}',
        b'fn main()->unit{}// nul \0 in comment',
        b'fn main()->unit needs{stdout}{print("\\q")}',
        b"fn main()->unit{} fn other()->unit{}", b"fn main()->unit{}" + b" " * 262144,
        b"fn main()->unit needs{stdout}{print(1)write(2)}",
        b"fn main()->unit needs{stdout}{print(1x)}",
        b"fn main()->unit needs{stdout}{print(arg(0))}",
        b"fn main()->unit needs{native}{process_exit(argc())}",
        b"fn main()->unit needs{stdout,args}{print(argc(0))}",
        b"fn main()->unit needs{stdout,args}{print(arg())}",
        b"fn main()->unit needs{stdout,args}{print(arg(18446744073709551616))}",
        b"fn main()->unit needs{stdout,args}{print(arg(-1))}",
        b"fn main()->unit needs{stdout,args}{" + b"print(arg(0));" * 16385 + b"}",
    ]
    source = folder / "in file.oil"
    artifact = folder / "my program.exe"

    def compile_image(command, expected):
        result = subprocess.run([*command, "build", source, "-o", artifact],
                                capture_output=True, timeout=15)
        assert result.returncode == expected and not result.stdout, result
        return result.stderr

    def check_source(command, expected):
        result = subprocess.run([*command, "check", source], capture_output=True, timeout=15)
        assert result.returncode == expected and not result.stdout, result
        return result.stderr

    seed = HERE.parents[1] / "seeds" / ("oil-linux-" + host)
    for program, expected in guards():
        source.write_text(program)
        for command in runners.values():
            check_source(command, expected)
        result = subprocess.run([seed, "check", source], capture_output=True, timeout=15)
        assert (result.returncode == 0) == (expected == 0), (program, result)
    damaged = {}
    for index, (program, args, output, status, *streams) in enumerate(good):
        data = streams[0] if streams else b""
        source.write_bytes(program)
        native = folder / f"linux-{index}"
        subprocess.run([seed, "build", source, "-o", native], check=True, timeout=15)
        actual = subprocess.run([native, *args], input=data, capture_output=True, timeout=15)
        assert (actual.returncode, actual.stdout) == (status, output), (index, actual)
        images = []
        for command in runners.values():
            assert not check_source(command, 0)
            assert not compile_image(command, 0)
            images.append(artifact.read_bytes())
            uses_args = b"arg(" in program or b"argc(" in program
            reads = re.search(rb"(?:read_byte|read_cells|packed_read)\(", program)
            storage = re.search(rb"(?:cell|packed_(?!slice)\w+|slice_get|slice_put|\w+_cells)\(", program)
            profile = (uses_args, bool(reads), program.count(b"fn ") - 1,
                       bool(storage), b"write_cells(" in program)
            check_pe(images[-1], *profile)
            if profile not in damaged:
                damaged[profile] = reject_damaged(images[-1], *profile)
            assert images[-1] == images[0]
            compile_image(command, 2)
            assert artifact.read_bytes() == images[0]
            artifact.unlink()
        artifact.write_bytes(images[0])
        if shutil.which("llvm-readobj"):
            subprocess.run(["llvm-readobj", "--coff-imports", "--unwind", artifact],
                           check=True, stdout=subprocess.DEVNULL, timeout=10)
        if wine:
            result = subprocess.run([wine, artifact, *args], env=env, input=data,
                                    capture_output=True, timeout=60)
            assert (result.returncode, result.stdout) == (status, output), (index, result)
        if len(streams) == 2 and Path("/dev/full").is_char_device():
            linux_error, windows_error = streams[1]
            with open("/dev/full", "wb", buffering=0) as sink:
                failed = subprocess.run([native], stdout=sink, timeout=15)
                assert failed.returncode == linux_error, failed
                if wine:
                    failed = subprocess.run([wine, artifact], env=env, stdout=sink,
                                            stderr=subprocess.PIPE, timeout=60)
                    assert failed.returncode == windows_error, failed
        artifact.unlink()
    for program in bad:
        source.write_bytes(program)
        messages = [compile_image(command, 2) for command in runners.values()]
        assert not artifact.exists() and len(set(messages)) == 1 and messages[0], messages
        assert all(check_source(cmd, 2) == messages[0] for cmd in runners.values())
    source.write_bytes(b"fn main()->unit {\r\n  print(0)\r\n}")
    for command in runners.values():
        assert b"in file.oil:2:8: missing stdout effect at byte 26" in check_source(command, 2)
    source.unlink()
    for command in runners.values():
        assert b"in file.oil: source read errno 2" in check_source(command, 2)
    if wine:
        server = Path(shutil.which(wine)).with_name("wineserver")
        if server.exists():
            subprocess.run([server, "-w"], env=env, check=True, timeout=30)
    print(f"Verified {len(good)} Windows x64 images and {len(bad)} rejections on {', '.join(runners)}")
    print(f"Checked {len(list(guards()))} guard variants against the Linux compiler")
    print(f"Rejected {sum(damaged.values())} damaged PE images without execution")
    print("Windows x64 execution passed under Wine" if wine else "SKIP Wine execution (set WINE)")


if __name__ == "__main__":
    run(Path(sys.argv[1]), sys.argv[2])
