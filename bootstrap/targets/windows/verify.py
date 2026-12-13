"""Check Windows images, optionally run under Wine and prepare a Windows test bundle."""
import hashlib
import json
import os
import operator
import re
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE_LIMIT = 1024 * 1024
PORTABLE_04 = runpy.run_path(str(HERE / "verify04.py"))
TYPED_TESTS = HERE / "../../tests/typed"
CONST_TESTS = HERE / "../../tests/const"
ARRAY_TESTS = HERE / "../../tests/native-arrays"
ARRAY_WITH_TESTS = HERE / "../../tests/array-with"
FOLDING_TESTS = HERE / "../../tests/constant-folding"
SIGNED_TESTS = HERE / "../../tests/signed-native"
SIGNED_NARROW = HERE / "../../tests/signed-narrow"
FIELD_GUARDS = HERE / "../../tests/field-guards"
OPTION_TESTS = HERE / "../../tests/option"
RECORD_OPTIONS = HERE / "../../tests/record-options"
RECORD_TESTS = HERE / "../../tests/records"
GENERIC_RECORDS = HERE / "../../tests/generic-records"
GENERIC_OPTIONS = HERE / "../../tests/generic-options"
GENERIC_IMPORTS = GENERIC_RECORDS / "pass/imports"
GENERIC_OUTPUT = (GENERIC_IMPORTS / "main.out").read_bytes()
VARIANT_TESTS = HERE / "../../tests/variants"
MATCH_GUARDS = HERE / "../../tests/match-guards"
GUARD_TRACE = MATCH_GUARDS / "pass/order.oil"
WILDCARDS = HERE / "../../tests/wildcards"
WILDCARD_TRACE = WILDCARDS / "pass/order.oil"
PORTABLE = HERE / "../../tests/portable"
PORTABLE_RECORDS = PORTABLE / "records.oil"
PORTABLE_TESTS = runpy.run_path(str(PORTABLE / "verify.py"))
PORTABLE_OPTIONS = PORTABLE_TESTS["RECORD_OPTION_GOOD"]
ENUM_OUTPUT = b"42\n21\n18446744073709551615\noffline\n"
OPTION_OUTPUT = b"[]\n[group]\n[default]\nmissing\n"
PROTOCOL_OUTPUT = b"253\n0\n65527\n"
PRIVATE_OUTPUT = b"22\n42\n"

if not __debug__:
    raise SystemExit("Enable Python assertions when running the PE verifier")


def check_enum_dispatch(code):
    """Decode show() in enums.oil, independently of the generator's operation table."""
    # The tag follows two full payload words. Missing (2) and Timed (0)
    # branch past their own bindings and bodies. Rate (1) falls through.
    load = bytes.fromhex("488b8424")
    payload = load + struct.pack("<I", 120 + 320 * 8)
    tag = load + struct.pack("<I", 120 + 322 * 8)
    pc = code.index(tag) + len(tag)
    for index in (2, 0):
        assert code[pc:pc + 6] == bytes.fromhex("4883f8") + bytes([index, 15, 133])
        body = pc + 10
        assert code.startswith(payload, body)
        pc = body + struct.unpack_from("<i", code, body - 4)[0]
        assert body < pc < len(code) - 8 and code[pc - 5] == 0xE9
        # Each successful arm jumps straight to the helper epilogue.
        assert pc + struct.unpack_from("<i", code, pc - 4)[0] == len(code) - 8
    assert code.startswith(payload, pc)


def check_pe(blob, uses_args, uses_stdin=False, helpers=0, cells=False, output_page=False,
             extended=False, file_read=False, redirect=False, snapshots=False, enum_dispatch=False,
             redirect_input=False, file_info=False, value_words=8, capture=False):
    files = file_read or redirect or redirect_input or file_info
    zeroed = (131072 * uses_args + 33554432 * cells + 4112 * uses_stdin + 4096 * output_page
              + 65552 * files + 4096 * file_read + 8388616 * snapshots + 4194336 * capture)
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
    # Stack and heap reserve/commit sizes, loader flags and directory count.
    reserve = (4 if helpers > 512 else 2 if helpers > 256 else 1) << 20
    assert unpack("4Q2I", opt + 72) == (reserve, 4096, 1 << 20, 4096, 0, 16)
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
    assert word(opt + 16) == word(opt + 20) == sections[".text"][0]
    assert word(opt + 4) == sections[".rdata"][2] - sections[".text"][2]
    assert word(opt + 8) == len(blob) - sections[".rdata"][2]

    def entry(index):
        return unpack("II", opt + 112 + index * 8)

    for index in set(range(16)) - {1, 3, 5, 12}:
        assert entry(index) == (0, 0)

    imports, import_virtual_size, raw = sections[".idata"]
    import_size = sections[".pdata"][2] - raw
    assert import_virtual_size == import_size + zeroed

    def imp(rva, size):
        assert imports <= rva <= imports + import_size - size
        return raw + rva - imports

    dlls = {"KERNEL32.dll": ["GetStdHandle", "WriteFile", "ExitProcess"]}
    if uses_args:
        dlls["KERNEL32.dll"] += ["GetCommandLineW", "WideCharToMultiByte", "LocalFree"]
        dlls["SHELL32.dll"] = ["CommandLineToArgvW"]
    if uses_stdin or file_read:
        dlls["KERNEL32.dll"].append("ReadFile")
    if uses_stdin or file_read or redirect_input or file_info:
        dlls["KERNEL32.dll"].append("GetLastError")
    if files:
        dlls["KERNEL32.dll"] += ["MultiByteToWideChar", "CreateFileW", "CloseHandle"]
    if redirect or file_info:
        dlls["KERNEL32.dll"].append("GetFileType")
    if file_info:
        dlls["KERNEL32.dll"].append("GetFileInformationByHandle")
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
    readonly, ro_size, ro_raw = sections[".rdata"]
    recipes = readonly + ro_size - 16
    assert ro_size >= 16 and recipes % 4 == 0
    unwind, length, offset = sections[".pdata"]
    records = 12 * (2 + helpers)
    assert entry(3) == (unwind, records) and length == records
    current = code
    # An extended frame adds 128 tagged argument slots and an untagged
    # eight- or sixteen-word value area. The unwind operand spans two bytes.
    oil_frame = 120 + 192 * 9 + (128 * 9 + value_words * 8 if extended else 0)
    assert (helpers + 1) * (oil_frame + 8) + 65536 <= reserve
    for i, frame in enumerate([oil_frame] * (1 + helpers) + [72]):
        begin, end, info = unpack("III", offset + 12 * i)
        assert current == begin < end <= code + size
        assert info == recipes + (8 if frame == 72 else 0)
        recipe = unpack("8B", ro_raw + info - readonly)
        pc = start + begin - code
        stop = start + end - code
        if frame == oil_frame:
            assert blob[pc:pc + 7] == bytes.fromhex("4881ec") + struct.pack("<I", frame)
            assert recipe[:6] == (1, 7, 2, 0, 7, 1)
            assert unpack("H", ro_raw + info - readonly + 6) == (frame // 8,)
            if i:
                assert blob[stop - 8:stop] == bytes.fromhex("4881c4") + struct.pack("<I", frame) + b"\xc3"
                if enum_dispatch and i == 1:
                    check_enum_dispatch(blob[pc:stop])
            else:
                # movzx ecx, al; call [rip + disp32]; int3. Wine's Unix exit
                # status alone cannot distinguish a full DWORD from the low byte.
                assert blob[stop - 10:stop - 5] == bytes.fromhex("0fb6c8ff15")
                assert end - 1 + unpack("i", stop - 5)[0] == imports + 64 + 2 * 8
                assert blob[stop - 1] == 0xcc
        else:
            assert blob[pc:pc + 4] == bytes([0x48, 0x83, 0xEC, frame])
            assert recipe == (1, 4, 1, 0, 4, ((frame // 8 - 1) << 4) | 2, 0, 0)
            # Both WriteFile outcomes restore RSP. A short write must retry
            # from the store of NULL to the fifth Win64 argument at [rsp+32].
            writer = blob[pc:stop]
            assert writer.count(bytes.fromhex("4883c448c3")) == 2 + capture
            retry = writer.index(bytes.fromhex("294424380f87")) + 6
            target = retry + 4 + unpack("i", pc + retry)[0]
            assert 0 < target < retry
            assert writer[target:target + 9] == bytes.fromhex("48c744242000000000")
        current = end
    assert current == code + size
    reloc, length, offset = sections[".reloc"]
    assert entry(5) == (reloc, 12) and length == 12
    assert unpack("3I", offset) == (code, 12, 0)


def reject_damaged(blob, uses_args, uses_stdin, helpers, cells, output_page, extended,
                   file_read=False, redirect=False, snapshots=False, enum_dispatch=False,
                   redirect_input=False, file_info=False):
    """Exercise the independent checks on bad images without executing them."""
    def u32(pos):
        return struct.unpack_from("<I", blob, pos)[0]

    profile = (uses_args, uses_stdin, helpers, cells, output_page, extended,
               file_read, redirect, snapshots, enum_dispatch, redirect_input, file_info)
    files = file_read or redirect or redirect_input or file_info
    check_pe(blob, *profile)
    pe = u32(60)
    opt = pe + 24
    section = opt + 240
    dirs = opt + 112
    text = u32(section + 20)
    code = u32(section + 12)
    readonly = section + 40
    recipes = u32(readonly + 20) + u32(readonly + 8) - 16
    imports = u32(section + 2 * 40 + 20)
    unwind = u32(section + 3 * 40 + 20)
    main_end = text + u32(unwind + 4) - code
    writer = text + u32(unwind + 12 * (helpers + 1)) - code
    reloc = u32(section + 4 * 40 + 20)
    # Flip a known bit in each field, retaining the rest of the valid image.
    mutations = {
        "DOS signature": 0, "PE offset": 60, "PE signature": pe,
        "architecture": pe + 4, "timestamp": pe + 8, "magic": opt,
        "entry point": opt + 16, "file alignment": opt + 36, "image size": opt + 56,
        "stack reserve": opt + 72, "stack commit": opt + 80, "loader flags": opt + 104,
        "descriptor size": dirs + 12, "IAT directory": dirs + 96, "TLS directory": dirs + 72,
        "code RVA": section + 12, "raw section offset": section + 40 + 20,
        "writable code": section + 39, "prologue": text,
        "import DLL": imports + 256, "write symbol": imports + 322,
        "import lookup": imports + (800 if files else 160), "import address": imports + 64,
        "exit status mask": main_end - 10, "ExitProcess target": main_end - 5,
        "unwind address": unwind + 8, "allocation size": recipes + 6,
        "allocation high byte": recipes + 7,
        "writer allocation": recipes + 13, "function boundary": unwind + 4,
        "writer retry": blob.index(bytes.fromhex("294424380f87"), writer) + 6,
        "writer return": text + u32(section + 8) - 1,
        "relocation block": reloc + 4,
    }
    if helpers:
        mutations["helper return"] = writer - 1
    if enum_dispatch:
        test = blob.index(bytes.fromhex("4883f8020f85"), main_end, writer)
        mutations["enum tag"] = test + 3
        mutations["enum skip"] = test + 6
        mutations["enum exit"] = test + 10 + u32(test + 6) - 4
    if uses_args:
        shell_slot = (7 + (uses_stdin or file_read) + (uses_stdin or file_read or redirect_input or file_info)
                      + 3 * files + (redirect or file_info) + file_info)
        argv_thunk = imports + 64 + shell_slot * 8
        mutations.update({"shell DLL": imports + 272, "argv thunk": argv_thunk})
    if files:
        for symbol in (b"MultiByteToWideChar", b"CreateFileW", b"CloseHandle"):
            mutations[symbol.decode()] = blob.index(symbol, imports)
    if redirect or file_info:
        mutations["GetFileType"] = blob.index(b"GetFileType", imports)
    if file_info:
        mutations["GetFileInformationByHandle"] = blob.index(b"GetFileInformationByHandle", imports)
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


def range_guards():
    # Share the Linux integer oracle for both operand orders and both arms
    # of each comparison near zero, an interior interval and UINT64_MAX.
    tests = runpy.run_path(str(HERE / "../../tests/ranges/verify.py"))
    program, expected = tests["guards"]()
    return program.encode(), expected, 0


def difference_cases():
    example = (HERE / "differences.oil").read_bytes()
    yield example, b"18446744073709551615\n" * 6 + b"0\n" + b"7\n" * 4 + b"0\n" * 6

    # Each arm must prove the tight upper bound and, exactly when strict,
    # exclude zero. Exercise both slot orders at the local slot limit.
    body = "".join(f"let pad{i}=0;" for i in range(59)) + "let a=x;let b=y;"
    for (left, right), op in product(("ab", "ba"), ("<", "<=", ">", ">=")):
        high, low = (left, right) if op.startswith(">") else (right, left)
        strict = int(len(op) == 1)
        body += (f"print(if {left}{op}{right}{{let d:u8[{strict}..=254]={high} - {low};d}}"
                 f"else{{let d:u8[{1-strict}..=254]={low} - {high};d}});")
    program = (f"fn show(x:u8[1..=255],y:u8[1..=255])->unit needs{{stdout}}{{{body}}}"
               "fn main()->unit needs{stdout}{show(1,255);show(63,63);show(100,99)}")
    yield program.encode(), b"254\n" * 8 + b"0\n" * 8 + b"1\n" * 8


def difference_reference(source):
    # Older Linux checkers need explicit wrapping operations. The guarded
    # program must compile to exactly the same PE instructions.
    source = re.sub(rb"let d:u8\[[01]\.\.=254\]", b"let d", source)
    return re.sub(rb"([\w.]+) - ([\w.]+)", rb"wrap_sub(\1, \2)", source)


def difference_rejections():
    underflow = "possible underflow"
    for (left, right), op in product(("ab", "ba"), ("<", "<=", ">", ">=")):
        high, low = (left, right) if op.startswith(">") else (right, left)
        test = f"if {left}{op}{right}"
        for arms in (f"{{{low}@-{high}}}else{{0}}", f"{{0}}else{{{high}@-{low}}}"):
            yield f"fn f(a:u64,b:u64)->u64{{{test}{arms}}}", underflow
    for expr in (
        "if a>b{a@-c}else{0}", "if a>b{c@-b}else{0}",
        "if a!=b{a@-b}else{0}", "if a>b||a==0{a@-b}else{0}",
        "if wrap_add(a,1)>b{a@-b}else{0}", "if a>b{a@-wrap_add(b,2)}else{0}",
        "if a>b{(if c==0{0}else{a})@-b}else{0}",
        "if a>b{a@-if c==0{c}else{b}}else{0}",
        "if a>b{let d=a-b;d@-b}else{0}",
        "let d=if a>b{a-b}else{b-a};a@-b",
        "let d=if a>b{a-b}else{b-a};b@-a",
        "if a>b{let d=a-b;};a@-b",
        "while a>b{let d=a-b;break};a@-b",
    ):
        yield "fn f(a:u64,b:u64,c:u64)->u64{" + expr + "}", underflow
    for body in ("if a>b{let d=a-b;};let e=a@-b;",
                 "if a>b{}else{let d=b-a;};let e=b@-a;",
                 "while a>b{break};let e=a@-b;"):
        yield "fn f(a:u64,b:u64)->unit{" + body + "}", underflow
    yield ("enum E{A(u64),B(bool)}fn f(e:E,b:u64)->u64{match e{"
           "E.A(a) if a>b{a-b} E.A(c){c@-b} _{0}}}", underflow)
    yield "record P(a:u64,b:u64);fn f(p:P,q:P)->u64{if p.a>p.b{q.a@-p.b}else{0}}", underflow
    yield "fn f(a:u8[0..=2],b:u8[3..=5])->u64{if a>=b{a@-b}else{0}}", underflow
    yield "fn f(a:u64,b:u64)->u64{if a>=b{1@/(a-b)}else{0}}", "possible division by zero"
    yield "fn f(a:u64,b:u64)->u64{if a<b{0}else{1@/(a-b)}}", "possible division by zero"
    yield "fn f(a:u64,b:u64)->u64{if a>b{(a-b)@+1}else{0}}", "possible addition overflow"
    yield "fn f(a:i64,b:i64)->i64{if a>b{a@-b}else{0}}", "possible i64 overflow"


def signed_cases():
    tests = runpy.run_path(str(SIGNED_TESTS / "verify.py"))
    cases = []
    for name, program, output in tests["programs"]():
        if name == "flow":
            # Windows has no capture API. Send the same write and print
            # directly to stdout, retaining the shared expected bytes.
            program = "\n".join(line for line in program.splitlines() if "capture_" not in line)
        cases.append((program.encode(), output, 0))

    # Keep the original split cases and also exercise the full matrix
    # as one translation unit beyond the former 256 KiB source limit.
    source, output, rejected = tests["arithmetic"]()
    cases.append((source.encode(), output, 0))
    main = "fn main()->unit needs{stdout}{"
    helpers, body = source.split(main)
    functions = re.findall(r"^fn test\d+.*?^\}\n", helpers, re.M | re.S)
    calls = body.strip().splitlines()[:-1]
    assert "".join(functions) == helpers and len(functions) == len(calls)
    lines = output.splitlines(keepends=True)
    first = 0
    for start in range(0, len(calls), 128):
        group = "".join(functions[start:start+128])
        program = group + main + "\n".join(calls[start:start+128]) + "}"
        end = first + group.count("print(")
        cases.append((program.encode(), b"".join(lines[first:end]), 0))
        first = end
    assert first == len(lines)

    # Signed helpers and narrow unsigned fields share the staging area.
    # Check evaluation order, context at each argument and full-width joins.
    cases.append((b"""
        const TOP:u64=12;
        record Pair(tag:u8[0..=TOP],delta:i64[-8..=8]);
        fn trace(x:i64[-4..=4])->i64[-4..=4] needs{stdout}{print(x);x}
        fn choose(x:i64,b:bool)->i64{if b{x}else{-2}}
        fn main()->unit needs{stdout}{
            let p=Pair(delta:1-3,tag:TOP);
            let q=if p.delta>=-4{
                if 4>=p.delta{let scaled=2*p.delta;Pair(delta:scaled,..p)}else{p}
            }else{p};
            print(q.tag);print(q.delta);
            print(trace(-4)*9+trace(2));
            print(choose(-9223372036854775808,true));
            print(choose(9223372036854775807,false));
            let n:i64=fold i in range(3) with a=1{if a>0{a-1}else{a}};
            print(n)
        }
    """, b"12\n-4\n-4\n2\n-34\n-9223372036854775808\n-2\n0\n", 0))
    rejected.extend(tests["failures"]())
    for condition in ("(x<1)", "(x)<1", "x<(1)", "x-1<0"):
        rejected.append((f"fn f(x:i64[0..=9223372036854775807])->i64{{if {condition}{{x@+1}}else{{x}}}}",
                         tests["OVERFLOW"]))
    rejected.extend([
        ("const C:u64=0;fn f(x:i64[@C..=1])->i64{x}", "expected i64 decimal literal"),
        ("fn f(x:i64)->bool{(0)<x@}", "operator type mismatch"),
        ("fn f(x:i64)->i64{if x!=0{1@/x}else{0}}", tests["ZERO"]),
        ("fn f(x:i64)->i64{if x<0{x@/-1}else{x}}", tests["OVERFLOW"]),
    ])

    # Compare every narrow program with its equivalent explicit i64 ranges.
    # Include signed fields after embedded option tags in the PE slot layout.
    widths = runpy.run_path(str(SIGNED_NARROW / "verify.py"))
    programs = list(widths["programs"]())
    programs.append(("option-fields", """
        record Row(label:option<bytes>,delta:i8,active:option<bool>,value:i16,index:i32);
        fn lower(r:Row)->Row {
            if r.value > -32768 { Row(value:r.value-1,..r) } else { r }
        }
        fn main()->unit needs{stdout}{
            let r=lower(Row(some("low"),-128,some(true),-32767,-2147483648));
            match r.label { some(s){print(s)} none{print("-")} };
            match r.active { some(b){if b{print(r.delta)}} none{} };
            print(lower(r).value);print(r.index)
        }
    """, ["low", -128, -32768, -2147483648]))
    explicit = {}
    for _, program, values in programs:
        cases.append((program.encode(), b"".join(f"{n}\n".encode() for n in values), 0))
        explicit[program.encode()] = widths["explicit"](program).encode()
    rejected.extend(widths["failures"]())
    rejected.append(("record R(tag:option<bool>,n:i8);fn f(r:R)->R{R(n:@r.n-1,..r)}",
                     "field outside declared range"))
    return cases, rejected, explicit


def constant_cases(folder, runners, tests):
    # The protocol needs its sibling files. Build it intact in verify_rebuild.
    for path, expected in tests["programs"](folder):
        if path.parent == folder:
            yield path.read_bytes(), expected, 0
        else:
            assert path == CONST_TESTS.resolve() / "protocol/main.oil"
            assert expected == PROTOCOL_OUTPUT
    for arch, command in runners.items():
        work = folder / f"constants-{arch}"
        work.mkdir()
        tests["erasure"](command, "windows-x64", work)
    yield (work / "named.oil").read_bytes(), b"0\n12\n2\n6\n", 0

    # The two widget names share a hash bucket. Function signatures and
    # bodies see later files, and explicit fragments can split an initializer.
    entry = b"fn main()->unit needs{stdout}{print(f(K))}fn f(x:u8[K..=K])->u8[0..=K]{x}"
    values = b"const widget0018:u64=18;const widget0102:u64=102;const K:u64=widget0102-widget0018;"
    yield (entry, values), b"84\n", 0
    yield (b"const K:u64=100- // end fragment", b"16;" + entry), b"84\n", 0

    # Exercise the last constant frame inside an active value block.
    bound = b"(" * 511 + b"N+1" + b")" * 511
    yield (b"const N:u64[0..=255]=2*3;fn main()->unit needs{stdout,native}{"
           b"let n=match some(N){some(v){let x:u8[N..=" + bound + b"]=v;x}none{0}};"
           b"print(n);process_exit(N)}", b"6\n", 6)

    # Turn every decimal operand and range endpoint into a constant read.
    source = folder / "fields.oil"
    expected = runpy.run_path(str(FIELD_GUARDS / "verify.py"))["matrix"](source)
    program = source.read_bytes()
    names = sorted(set(re.findall(rb"\b\d+\b", program)))
    prefix = b"".join(b"const N" + n + b":u64=" + n + b";" for n in names)
    yield prefix + re.sub(rb"\b\d+\b", rb"N\g<0>", program), expected, 0
    scopes = FIELD_GUARDS / "pass/scopes.oil"
    yield scopes.read_bytes(), scopes.with_suffix(".out").read_bytes(), 0


def unsigned_proofs(tests):
    tests["self_test"]()
    # Inspect the complete source for PE features, but compile the original
    # files so the controls exercise imports as well as inline divisors.
    programs = [tests[name]() for name in ("singletons", "controls", "operands")]
    return {"\n".join(p.files.values()).encode(): p for p in programs}


def write_proof(folder, program):
    root = folder / f"{program.name}.oil"
    for name, text in program.files.items():
        path = root if name == "main" else folder / f"{name}.oil"
        path.write_bytes(text.encode())
    return root


def proof_rejections(tests, main):
    # Include every imported intermediate and the body checks for both
    # singleton and varying operands. Signed expressions have their own suite.
    for case in tests["failures"]():
        if case.imported:
            yield case.marked, case.message, "use invalid;" + main
        elif "i64" not in case.marked and case.message in (
                "possible addition overflow", "possible underflow", "possible multiplication overflow",
                "possible division by zero", "return outside declared range"):
            yield case.marked + main, case.message, None


def expected_diagnostic(path, before, message):
    line = before.count(b"\n") + 1
    column = len(before.rsplit(b"\n", 1)[-1]) + 1
    return f"{path}:{line}:{column}: {message} at byte {len(before)}\n".encode()


def constant_rejections(tests):
    for marked, reason, _ in tests["invalid"]():
        yield marked, reason
    for name in ("ok", "err", "some", "none", "if", "while", "for", "fold", "match", "let",
                 "try", "break", "continue", "defer", "and_then", "recover", "run"):
        yield f"const @{name}:u64=1;", "invalid constant name"
    for name in ("wrap_add", "packed_get", "file_info", "write_error", "env", "local_accept"):
        yield f"const @{name}:u64=1;", "duplicate constant"
    yield "const N:u64=@true();", "call in constant expression"
    yield "const N:u64=255;fn f()->u8[0..=@N+1]{0}", "integer bound exceeds type"
    yield "const N:u64=0;fn f()->u64[0..=1@%N]{0}", "possible division by zero"
    yield "const N:u64=1;fn f()->unit{match some(1){some(@N){}none{}}}", "shadowed binding"
    yield "const N:u64=1;fn f()->u64{fold i in range(1) with @N=0{i}}", "shadowed binding"
    yield "const N:u64=1;fn f()->u64[0..=@cell(0)]{0}", "call in constant expression"
    yield "const N:u64=1@&&0;", "expected unsigned constant operator"
    yield "const N:u64=" + "(" * 511 + "1+@(2)" + ")" * 511 + ";", "constant expression nesting limit"


def narrow_rejections():
    for width in (8, 16, 32):
        ty = f"u{width}"
        past = 1 << width
        yield f"fn f(x:{ty}[{past}..={past}])->unit{{}}", "integer bound exceeds type"
        yield f"fn f()->{ty}[0..={past}]{{0}}", "integer bound exceeds type"
        yield f"fn f()->unit{{let n:{ty}={past};}}", "binding outside declared range"
        yield f"fn f(x:{ty})->{ty}{{x+1}}", "return outside declared range"
        yield (f"fn f()->unit{{take({past})}}fn take(x:{ty})->unit{{}}",
               "argument outside declared range")
        yield f"record P(n:{ty});fn f(p:P)->P{{P(n:{past},..p)}}", "outside declared range"
        yield f"fn f()->result<{ty},bytes>{{ok(0)}}", "invalid result payload type"
        yield f"fn f()->result<bool,{ty}>{{err(0)}}", "invalid result payload type"
    yield "fn f(x:u16)->u8{x}", "return outside declared range"
    yield "fn f(x:u8)->u64{1/x}", "possible division by zero"
    yield "fn f(x:u32)->u64{x*x*2}", "possible multiplication overflow"
    yield "fn f(x:u64)->u8{if x<=256{x}else{0}}", "return outside declared range"
    yield "fn f()->unit{let x:u8=plain();}fn plain()->u64{1}", "binding outside declared range"


def abi_cases():
    # A wide signature can also require the extended frame without a
    # record declaration. The last argument must retain its typed tag.
    yield (b"fn fourth(a:u64,b:bool,c:u64,r:result<bool,bytes>)->result<bool,bytes>{r}"
           b'fn main()->unit needs{stdout}{match fourth(0,true,0,err("four")){'
           b"ok(v){print(0)}err(e){print(e)}}}", [], b"four\n", 0)

    # The two unwind recipes push .rdata across a file alignment boundary
    # and then a page boundary. Include the literal terminator in both cases.
    for length in (494, 4093):
        payload = b"x" * length
        yield b'fn main()->unit needs{stdout}{write("' + payload + b'")}', [], payload, 0

    # Declaring these effects alone must not require SHELL32 or an input page.
    yield (b'fn idle(x:u64)->u64 needs{args,stdin,native}{x}'
           b'fn main()->unit needs{args,stdin,native,stdout}{print(idle(42))}',
           [], b"42\n", 0)

    # Grow the stack well beyond its initial page at the 1 MiB reserve threshold.
    # Keep all three register parameters live across the nested call.
    chain = ["fn f0(x:u64,y:u64,z:u64)->u64{wrap_add(wrap_mul(x,y),z)}"]
    for i in range(1, 256):
        chain.append(f"fn f{i}(x:u64,y:u64,z:u64)->u64{{let n=f{i-1}(x,y,z);"
                     "wrap_add(n,wrap_add(wrap_mul(x,y),z))}")
    chain.append("fn main()->unit needs{stdout}{print(f255(2,3,5))}")
    yield "".join(chain).encode(), [], b"2816\n", 0

    # R9 carries the service context beside RCX/RDX/R8. A nested exit must
    # bypass both callers, while falling through returns to each one.
    program = (b'fn leaf(a:bytes,b:u64,c:u64)->unit needs{args,stdin,stdout,native}{'
               b'print(a);print(arg(b));if read_byte()==0{process_exit(c)}}'
               b'fn call()->unit needs{args,stdin,stdout,native}{'
               b'leaf(arg(1),0,18446744073709551615);print(1)}'
               b'fn main()->unit needs{args,stdin,stdout,native}{call();print(2);process_exit(256)}')
    yield program, ["one", "two"], b"two\none\n", 255, b"\0"
    yield program, ["one", "two"], b"two\none\n1\n2\n", 0, b"\1"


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


def host_cases():
    # Query-only and redirect-only images have no ReadFile import.
    yield (b'fn main()->unit needs{fs,native,stdout}{match file_info(".",4194288,false){'
           b'ok(n){print(cell(4194288)&61440)}err(e){print(e)}}}', b"16384\n", 0)
    yield (b'fn main()->unit needs{fs,native,stdout}{match redirect_input(""){'
           b'ok(n){print(n)}err(e){print(e)}}}', b"2\n", 0)
    # A failed copy must not touch a valid prefix. Successful writes
    # widen each byte, omit the terminator and preserve stable snapshots.
    yield (b"""
        fn report(r:result)->unit needs{stdout}{
            match r{ok(n){print(n)}err(e){write("E");print(e)}}
        }
        fn main()->unit needs{native,stdout}{
            let end=4194304;
            let huge=18446744073709551615;
            let sentinel=put_cell(4194303,huge);
            report(bytes_to_cells("ab",4194303,1));
            report(bytes_to_cells("a",4194303,2));
            report(bytes_to_cells("",end,0));
            report(bytes_to_cells("a",end,0));
            report(bytes_to_cells("",huge,0));
            report(bytes_to_cells("",1,huge));
            print(cell(4194303));
            report(bytes_to_cells("\xc3\xa9",4194301,3));
            print(cell(4194301));print(cell(4194302));print(cell(4194303));
            let saved=bytes_from_cells(4194301,2);
            report(bytes_to_cells(saved,4194302,2));
            print(bytes_from_cells(4194302,2))
        }
    """, b"E27\nE22\n0\nE27\nE22\nE22\n18446744073709551615\n2\n195\n169\n"
         b"18446744073709551615\n2\n\xc3\xa9\n", 0)
    yield (b'fn main()->unit needs{native,stdout}{match bytes_to_cells("' + b"z" * 70000 +
           b'",1930000,70000){ok(n){print(n);print(cell(1999999))}err(e){print(e)}}}',
           b"70000\n122\n", 0)
    # Standalone imports and a valid one-past-end zero-length snapshot.
    yield (b'fn main()->unit needs{fs,native,stdout}{match file_read("",4194304,1){'
           b'ok(n){print(n)}err(e){print(e)}}}', b"22\n", 0)
    yield (b'fn main()->unit needs{fs,native}{let x=redirect("",18446744073709551615);}',
           b"", 2)
    yield (b'fn main()->unit needs{native,stdout}{print(len(bytes_from_cells(4194304,0)))}',
           b"0\n", 0)
    for expression in (b"0,1", b"4194304,1", b"4194305,0", b"18446744073709551615,0",
                       b"0,18446744073709551615", b"wrap_sub(put_cell(0,256),256),1"):
        yield (b'fn main()->unit needs{native}{let x=bytes_from_cells(' + expression + b');}',
               b"", 2)
    # Fill the arena exactly, including two terminators, then exceed it by one.
    yield (b'fn main()->unit needs{native,stdout}{'
           b'for i in range(4194303){let v=put_cell(i,255);};'
           b'for j in range(2){print(len(bytes_from_cells(0,4194303)))};'
           b'let exhausted=bytes_from_cells(0,0);}', b"4194303\n4194303\n", 2)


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


def wide_result_cases():
    yield ((HERE / "wide-results.oil").read_bytes(),
           b"ok 18446744073709551615\nerr 18446744073709551615\nerr 9223372036854775808\n", 0)

    # Vary all three tags independently. Each nested call must preserve the
    # earlier arguments, including when a scalar occupies the middle register.
    source = """fn show(r:result)->unit needs{stdout}{
        match r {ok(n){write("ok ");print(n)} err(e){write("err ");print(e)}}
    }
    fn choose(a:result,b:u64,c:result)->result{if b==0{a}else{c}}
    fn visit(a:result,b:result,c:result)->result needs{stdout}{
        show(choose(a,0,c)); show(b); choose(a,18446744073709551615,c)
    }
    fn main()->unit needs{stdout}{"""
    expected = []
    for tags in product(("ok", "err"), repeat=3):
        args = []
        for tag, n in zip(tags, (0, 1 << 63, (1 << 64) - 1)):
            args.append(f"choose(err(17),1,{tag}({n}))")
            expected.append(f"{tag} {n}\n")
        source += f"show(visit({','.join(args)}));"
    yield (source + "}").encode(), "".join(expected).encode(), 0

    # At depth 64 the second argument uses the last tag byte in the frame.
    yield (b"fn second(a:result,b:result,c:result)->result{b}"
           b"fn main()->unit needs{stdout}{let a=ok(17);let b=err(18446744073709551615);"
           b"let x=" + b"(" * 63 + b"second(a,b,a)" + b")" * 63 +
           b";match x{ok(n){print(0)}err(e){print(e)}}}", b"18446744073709551615\n", 0)

    # A native result can occupy an argument slot between full-width values.
    # Preserve the earliest error, even if the last argument also fails.
    yield (b"""
        fn combine(a:result,b:result,c:result)->result{
            let x=try a; let y=try b; let z=try c;
            ok(x | y | z)
        }
        fn show(r:result)->unit needs{stdout}{
            match r{ok(n){print(n)}err(e){write("E");print(e)}}
        }
        fn main()->unit needs{native,stdout}{
            let s=packed_slice(0,1);
            let stored=packed_put_word(8,18446744073709551615);
            let full=packed_word(8);
            show(combine(ok(full),slice_put(s,0,255),slice_get(s,0)));
            show(combine(ok(full),slice_get(s,1),err(full)));
            show(combine(err(full),slice_get(s,0),ok(0)))
        }""", b"18446744073709551615\nE34\nE18446744073709551615\n", 0)

    # A known constructor retains its payload bounds through let, match
    # and try. The checked increments below reach exactly UINT64_MAX.
    yield (b"""
        fn last()->result{
            let x=try ok(18446744073709551613);
            let r:result=err(x+1);
            match r {ok(n){err(n)} err(e){ok(e+1)}}
        }
        fn main()->unit needs{stdout}{
            match last(){ok(n){print(n)}err(e){print(0)}};
            let empty=fold i in range(0) with r=err(9223372036854775808){ok(i)};
            match empty{ok(n){print(0)}err(e){print(e)}}
        }""", b"18446744073709551615\n9223372036854775808\n", 0)


def option_cases(folder, runners):
    yield (HERE / "options.oil").read_bytes(), OPTION_OUTPUT, 0
    for name in ("evaluation", "find", "mixed", "interleave"):
        src = OPTION_TESTS / "pass" / f"{name}.oil"
        yield src.read_bytes(), src.with_suffix(".out").read_bytes(), 0

    # Nested none arms introduce no local. They need distinct match
    # state so the inner exit never patches its parent's branch.
    yield (b"""enum Key { Use(u64), Skip(bool) }
        fn pick(a:option<u64>, b:option<u64>, k:Key)->u64{
            match a {
                none {match b {
                    none {match k {Key.Use(n) if n>0 {42/n} Key.Use(n){9} Key.Skip(ignored){0}}}
                    some(n){n}
                }}
                some(n){n}
            }
        }
        fn main()->unit needs{stdout}{
            print(pick(none,none,Key.Use(2)));
            print(pick(none,none,Key.Use(0)));
            print(pick(none,some(17),Key.Skip(true)));
            print(pick(some(8),some(1),Key.Use(2)))
        }""", b"21\n9\n17\n8\n", 0)

    # Statement frames outlive expression parsing. Neither the nested
    # statement nor the expression in it may overwrite an enclosing arm.
    yield (b"""fn main()->unit needs{stdout}{
        let a:option<u64>=none;
        match a {
            none {
                match a {
                    none {let b=match a {some(v){v} none{42}};print(b)}
                    some(i){print(i)}
                };
                print(11)
            }
            some(n){print(n)}
        };
        print(9)
    }""", b"42\n11\n9\n", 0)

    # Share the native 16-parameter, 64-slot program and verify that each
    # PE constructor and relay matches its ok(value) / err(0) equivalent.
    tests = runpy.run_path(str(OPTION_TESTS / "verify.py"))
    for arch, command in runners.items():
        tests["compare_tags"](command, folder, arch, "windows-x64")
    slots = folder / "slots.oil"
    expected = tests["slots"](slots)
    yield slots.read_bytes(), expected, 0

    # The last register temporary's tag must survive evaluation of none.
    yield (b"fn second(a:option<u64>,b:option<u64>,c:option<u64>)->option<u64>{b}"
           b"fn main()->unit needs{stdout}{let b=some(18446744073709551615);let x=" +
           b"(" * 63 + b"second(none,b,none)" + b")" * 63 +
           b";match x{none{print(0)}some(n){print(n)}}}", b"18446744073709551615\n", 0)

    # A wide argument separates the two staged tags. The enum match
    # returns an option, and parameter names remain usable as values.
    yield (b"""enum Choice { Left(bool), Right(bytes) }
        fn make(some:u64,none:u64)->option<u64>{some(wrap_add(some,none))}
        fn pick(left:option<u64>,key:Choice,right:option<u64>)->option<u64>{
            match key {
                Choice.Left(on){if on {left} else {none}}
                Choice.Right(name){right}
            }
        }
        fn show(x:option<u64>)->unit needs{stdout}{
            match x {some(n){print(n)} none{print("-")}}
        }
        fn main()->unit needs{stdout}{
            show(pick(make(40,2),Choice.Left(true),none));
            show(pick(none,Choice.Right("right"),some(0)));
            show(pick(some(7),Choice.Left(false),some(9)));
            show(pick(some(7),Choice.Right("right"),none))
        }""", b"42\n0\n-\n-\n", 0)


def option_result_limits(extra=False):
    # Eight parameters use 16 argument words. Each costs three local
    # slots, so thirteen copies and a scalar fill the remaining 40.
    pair = "result<option<u64>,u64>"
    args = ",".join(f"p{i}:{pair}" for i in range(8))
    copies = "let c0=p7;" + "".join(f"let c{i}=c{i-1};" for i in range(1, 13))
    keep = f"fn keep({args})->{pair}{{{copies}let n=0;if n==0{{c12}}else{{p0}}}}"
    # Nine nested calls stage 9 * 14 + 2 words. An extra scalar before
    # the outermost call pushes the innermost option tag past word 128.
    call = "keep(b,a,b,c,b,c,a," * 9 + ("x@" if extra else "x") + ")" * 9
    if extra:
        keep += f"fn take(n:u64,v:{pair})->{pair}{{v}}"
        call = f"take(0,{call})"
    return keep + f"""
        fn show(x:{pair})->unit needs{{stdout}}{{
            let a:{pair}=ok(some(42));
            let b:{pair}=ok(none);
            let c:{pair}=err(9);
            match {call} {{
                ok(position){{match position {{some(n){{print(n)}}none{{print("-")}}}}}}
                err(e){{print(e)}}
            }}
        }}
        fn main()->unit needs{{stdout}}{{
            show(ok(some(0)));show(ok(none));show(err(18446744073709551615))
        }}"""


def option_result_rejections():
    pair = "result<option<u64>,u64>"
    other = "result<option<bool>,u64>"
    for ty in ("u8", "u64[1..=2]", "i64", "slice", "unit", "option<bool>", "result", "[u64;1]", "R"):
        yield f"record R(x:u64);fn f()->result<option<@{ty}>,u64>{{err(0)}}", "invalid option payload type"
    for ty in ("bool", "bytes", "slice", "R", "E"):
        yield (f"record R(x:u64);enum E{{A(bool)}}fn f()->result<@option<bytes>,{ty}>{{ok(none)}}",
               "invalid result payload type")
    for ty in ("u8", "u64[1..=2]", "option<bool>", "result", "[u64;1]"):
        yield f"fn f()->result<option<u64>,@{ty}>{{ok(none)}}", "invalid result payload type"
    yield from [
        ("fn f()->result<u64,@option<bytes>>{ok(1)}", "invalid result payload type"),
        ("fn f<T>(x:T)->result<option<@T>,u64>{err(0)}", "invalid option payload type"),
        ("fn f<T>(x:T)->result<@option<bool>,T>{ok(none)}", "invalid result payload type"),
        (f"fn f(x:{pair})->unit{{g(@x)}}fn g<T>(x:result<T,u64>)->unit{{}}", "invalid type argument"),
        (f"fn f()->{pair}{{ok(@some(true))}}", "result payload type mismatch"),
        (f"fn f()->{pair}{{ok(@1)}}", "result payload type mismatch"),
        (f"fn f()->{pair}{{err(@some(0))}}", "result payload type mismatch"),
        (f"fn f()->{pair}{{err(@none)}}", "cannot infer option payload"),
        ("fn f()->unit{let r=ok(@none);}", "cannot infer option payload"),
        ("fn f()->unit{let r=ok(@some(1));}", "result requires a u64 payload"),
        (f"fn @f(x:{pair})->{other}{{x}}", "function return type mismatch"),
        (f"fn f(x:{pair})->unit{{let y:{other}=x@;}}", "binding type mismatch"),
        (f"fn f(x:{pair})->unit{{g(x@)}}fn g(y:{other})->unit{{}}", "result argument mismatch"),
        (f"fn f(x:{pair},y:{other})->unit{{let r=if true{{x}}else{{y}}@;}}", "branches have different types"),
        (f"fn f(x:{pair})->result<u64,bool>{{let v=@try x;ok(0)}}", "try error type mismatch"),
        (f"fn f(x:{pair})->result{{let v=try x;let y=@try v;ok(y)}}", "try expects result"),
        (f"fn f(x:{pair})->u64{{match x{{ok(v){{match v{{some(n){{1@/n}}none{{0}}}}}}err(e){{0}}}}}}",
         "possible division by zero"),
        ("fn f(" + ",".join(f"p{i}:{pair}" for i in range(8)) + ",n:u64)->unit@{}", "too many argument slots"),
        (option_result_limits().replace("if n==0", "let @extra=0;if n==0"), "too many local slots (limit 64)"),
        (option_result_limits(True), "argument temporary limit"),
    ]


def option_result_cases():
    # Use an ordinary concrete record as an independent reference on Linux.
    # A successful absence must survive the same paths as some(false) and
    # some(""), and only an outer error may skip the write in relay.
    for kind, value, display, expected in (
        ("u64", "18446744073709551615", "n", "18446744073709551615"),
        ("bool", "false", 'if n {"true"} else {"false"}', "false"),
        ("bytes", '""', "n", ""),
    ):
        def program(wrapped):
            option = f"option<{kind}>"
            record = f"record Box(item:{option});" if wrapped else ""
            pair = f"result<{'Box' if wrapped else option},u64>"
            item = "x.item" if wrapped else "x"

            def ok(expr):
                return f"ok(Box({expr}))" if wrapped else f"ok({expr})"

            return f"""{record}
                fn read(mode:u64)->{pair} needs{{stdout}}{{
                    write("read ");
                    if mode==2 {{err(9223372036854775808)}} else {{
                        {ok(f"if mode==0 {{some({value})}} else {{(none)}}")}
                    }}
                }}
                fn relay(input:{pair})->{pair} needs{{stdout}}{{
                    let copy:{pair}=if true {{input}} else {{{ok("none")}}};
                    let alias=copy;
                    let x=try alias;
                    write("pass ");
                    let saved:{option}={item};
                    match saved {{none{{{ok("none")}}} some(n){{{ok("some(n)")}}}}}
                }}
                fn show(r:{pair})->unit needs{{stdout}}{{
                    match r {{
                        err(e){{write("error ");print(e)}}
                        ok(x){{match {item} {{
                            some(n){{write("some[");write({display});print("]")}}
                            none{{print("none")}}
                        }}}}
                    }}
                }}
                fn first(a:{pair},b:{pair})->{pair}{{a}}
                fn main()->unit needs{{stdout}}{{
                    for i in range(3){{show(first(relay(read(i)),read(1)))}};
                    show(relay({ok("none")}))
                }}
            """.encode()

        output = (f"read pass read some[{expected}]\nread pass read none\n"
                  "read read error 9223372036854775808\npass none\n").encode()
        yield f"option-result-{kind}", program(False), program(True), output

    # The separator example needs an extended frame even though none of
    # its parameters are wide. The limits case fills the last argument word.
    for name, source, output in (
        ("option-results", (HERE / "option-results.oil").read_bytes(), b"4\n1\n0\n0\nerror 18446744073709551615\n"),
        ("option-result-limits", option_result_limits().encode(), b"0\n-\n18446744073709551615\n"),
    ):
        wrapped = re.sub(rb"result<option<u64>,\s*u64>", b"result<Box,u64>", source)
        wrapped = re.sub(rb"ok\((none|some\(\w+\))\)", rb"ok(Box(\1))", wrapped)
        wrapped = wrapped.replace(b"match position ", b"match position.item ")
        yield name, source, b"record Box(item:option<u64>);\n" + wrapped, output


def option_rejections(source):
    failures = OPTION_TESTS / "fail"
    for line in (failures / "expected.tsv").read_bytes().splitlines():
        name, message = line.split(b"\t")
        # The Windows subset stops at export before checking options.
        if name == b"export.oil":
            message = None
        yield failures / name.decode(), message

    for text, reason in [
        ("fn some(x:u64)->u64{x}", "duplicate function"),
        ("fn none()->u64{0}", "duplicate function"),
        ("enum E{V(option<bool>)}", "invalid variant payload type"),
        ("fn f()->option<u64>{some(none)}", "cannot infer option payload"),
        ("fn f()->unit{let x=if false{some(1)}else{none};}", "cannot infer option payload"),
        ("fn f()->unit{match some(0){some(n){}none{}none{}}}", "duplicate match arm"),
        *[(f"record R(x:u64);enum E{{V(bool)}}fn f()->unit needs{{stdout}}{{let x=some({arg});}}",
           "invalid option payload type")
          for arg in ("some(0)", "packed_slice(0,0)", "print(0)", "R(0)", "E.V(true)")],
        *[(f"fn f()->unit{{let x:option<u64>={expr};match x{{none{{}}some(n){{let bad=1/n;}}}}}}",
           "possible division by zero")
          for expr in ("if true{some(0)}else{some(1)}", "fold i in range(1) with y=some(1){none}")],
    ]:
        source.write_text(text + "fn main()->unit{}")
        yield source, reason.encode()


def nested_option_fields(extra, generic=False):
    # Eight calls save 15 words each. The final embedded tag occupies
    # word 128. Staging a one-word record first crosses the limit by one.
    last = b'Wide(none,some(false),some(""),some(18446744073709551615)).last'
    if extra:
        last = b"take(One(0)," + last + b")"
    wide = (b"record Wide<T>(a:option<T>,b:option<bool>,c:option<bytes>,last:option<T>);"
            if generic else b"record Wide(a:option<u64>,b:option<bool>,c:option<bytes>,last:option<u64>);")
    ty = b"Wide<u64>" if generic else b"Wide"
    return (b"record One(x:u64);" + wide +
            b"record Other(a:option<u64>,b:option<bool>,c:option<bytes>,d:u64);"
            b"fn keep(a:" + ty + b",b:Other,n:option<u64>)->option<u64>{n}"
            b"fn take(x:One,n:option<u64>)->option<u64>{n}"
            b"fn main()->unit needs{stdout}{let a:" + ty + b"=Wide(none,none,none,none);"
            b"let b=Other(none,none,none,7);let x=" + b"keep(a,b," * 8 + last + b")" * 8 +
            b';match x{none{print("-")}some(n){print(n)}}}')


def generic_cases(folder, explicit_sources):
    programs = {}
    for suite in (GENERIC_RECORDS, GENERIC_OPTIONS):
        for path in sorted((suite / "pass").glob("*.oil")):
            programs[f"{suite.name}-{path.stem}"] = path.read_bytes(), path.with_suffix(".out").read_bytes()
    # Forwarding a result alongside a record binds the helper's type variables
    # in either order. Exercise both the scalar and wide calling conventions.
    for path in (FIELD_GUARDS / "pass/reply.oil", HERE / "../../tests/generics/pass/folds.oil",
                 HERE / "../../tests/parametric/pass/constructors.oil",
                 HERE / "../../tests/parametric/pass/nominal.oil"):
        programs[f"generic-{path.stem}"] = path.read_bytes(), path.with_suffix(".out").read_bytes()
    for suite in (GENERIC_RECORDS, HERE / "../../tests/parametric"):
        path = folder / f"{suite.name}-matrix.oil"
        expected = runpy.run_path(str(suite / "verify.py"))["matrix"](path)
        programs[path.stem] = path.read_bytes(), expected
    matrix = runpy.run_path(str(GENERIC_OPTIONS / "verify.py"))["matrix"]
    generic, expected = matrix(True)
    concrete, control = matrix(False)
    assert expected == control
    programs["generic-options-matrix"] = generic.encode(), expected
    explicit_sources[generic.encode()] = concrete.encode()
    staged = nested_option_fields(False, True)
    programs["generic-staging"] = staged, b"18446744073709551615\n"
    explicit_sources[staged] = nested_option_fields(False)
    # Compare a shared generic body and a concrete helper byte for byte.
    for kind, args, expected in (("u64", "1,42", b"42\n"), ("bool", "false,true", b"yes\n")):
        def pair(decl, field, annotation):
            output = "copy(p).a" if kind == "u64" else 'if copy(p).a{"yes"}else{"no"}'
            return (f"record Pair{decl}(a:{field},b:{field});"
                    f"fn copy{decl}(p:Pair{decl})->Pair{decl}{{Pair(a:p.b,..p)}}"
                    f"fn main()->unit needs{{stdout}}{{let p:Pair{annotation}=Pair({args});print({output})}}").encode()
        source = pair("<T>", "T", f"<{kind}>")
        programs[f"generic-pair-{kind}"] = source, expected
        explicit_sources[source] = pair("", kind, "")
    return programs


def generic_rejections():
    # Deferred service and export syntax fail before type inference.
    yield from match_rejections(GENERIC_RECORDS, {
        "effect.oil": b"unknown function", "export.oil": b"fn", "opaque.oil": b"operator requires u64",
    })
    yield from match_rejections(HERE / "../../tests/parametric", {})
    for name, marked, reason, flags in runpy.run_path(str(GENERIC_OPTIONS / "errors.py"))["rejections"]():
        if not flags:  # --strict-borrows and --must-use are Linux-only modes here.
            yield marked.encode(), reason.encode(), reason.encode()
    for marked, reason in [
        ("record R<@A>(x:A);record A(n:u64);", "invalid type parameter"),
        ("record R<@Key>(x:Key);const Key:u64=0;", "invalid type parameter"),
        ("record R<@lower>(x:lower);", "invalid type parameter"),
        ("record Box<T>(x:T);fn f(x:Box<@i64>)->unit{}", "invalid type argument"),
        ("record Box<T>(x:T);fn f()->unit{let bad=Box(@some(1));}", "invalid type argument"),
        ("record Box<T>(x:option<T>);fn f(x:Box<bool>)->unit{let a=Box(..x);"
         "let b=Box(x:some(1),..@a);}", "record update base type mismatch"),
    ]:
        yield (marked + "fn main()->unit{}").encode(), reason.encode(), reason.encode()


def array_record_cases():
    """Expected outputs and physical record widths, independent of the compiler."""
    maximum = str(2**64 - 1)
    yield "route", (HERE / "route.oil").read_bytes(), (
        f"absent\n0\n{maximum}\ninvalid {maximum}\n43\nunchanged\n"
        f"rejected {maximum}\nmissing {maximum}\n").encode(), 7
    # Vary the starting offset of the embedded options. Reading a projected
    # array from a computed row overlaps its source for the shorter prefixes.
    for words in range(7, 17):
        count = min(4, (words - 1) // 2)
        prefix = words - 2 * count
        keys = ",".join(str(i + 1) for i in range(prefix))
        values = ",".join(["none", "some(0)"] + ["some(7)"] * (count - 2))
        body = f"""
            record Row<T>(keys:[u64;{prefix}],values:[option<T>;{count}]);
            fn copy(r:Row<u64>)->Row<u64>{{r}}
            fn change(r:Row<u64>)->Row<u64>{{
                Row(values:array_with(copy(r).values,{count}-1,some({maximum})),..copy(r))
            }}
            fn show(r:Row<u64>)->unit needs{{stdout}}{{
                for i in range({prefix}){{
                    match array_get(r.keys,i){{ok(k){{print(k)}}err(e){{print("bad key")}}}}
                }};
                for i in range({count}){{
                    match array_get(copy(r).values,i){{
                        ok(v){{match v{{none{{print("-")}}some(n){{print(n)}}}}}}
                        err(e){{print("bad value")}}
                    }}
                }}
            }}
        """
        main = f"let a=Row([{keys}],[{values}]);show(change(a));show(a);"
        row = [str(i + 1) for i in range(prefix)] + ["-", "0"] + ["7"] * (count - 2)
        lines = row[:-1] + [maximum] + row
        if words < 16:
            # The error travels from RAX to a padded record result and back.
            body += f"""
                fn widen(r:result)->result<Row<u64>,u64>{{
                    let n=try r;ok(Row([{keys}],[{values}]))
                }}
                fn narrow(r:result<Row<u64>,u64>)->result{{
                    let a=try r;ok(a.keys[{prefix}-1])
                }}
            """
            main += (f"match narrow(widen(err({maximum}))){{ok(k){{print(0)}}err(e){{print(e)}}}};"
                     "match narrow(widen(ok(0))){ok(k){print(k)}err(e){print(0)}}")
            lines += [maximum, str(prefix)]
        program = (body + f"fn main()->unit needs{{stdout}}{{{main}}}").encode()
        yield f"array-record-{words}", program, ("\n".join(lines) + "\n").encode(), words

    # Both result arms use the final nominal slot with different sets of
    # four concrete substitutions. All-none arrays require the arm's context.
    yield "array-record-types", record_table(255) + b"""
        record R<A,B,C,D>(a:[option<A>;1],b:[option<B>;1],c:[option<C>;1],d:[option<D>;1]);
        fn make(okay:bool)->result<R<u64,bool,u64,bytes>,R<bool,bytes,bytes,bool>>{
            if okay{ok(R([none],[some(false)],[some(0)],[some("")]))}
            else{err(R([none],[none],[some("error")],[some(true)]))}
        }
        fn show(r:result<R<u64,bool,u64,bytes>,R<bool,bytes,bytes,bool>>)->unit needs{stdout}{
            match r{
                ok(x){
                    match x.a[0]{none{print("none")}some(n){print(n)}};
                    match x.b[0]{some(b){if !b{print("false")}}none{}};
                    match x.c[0]{some(n){print(n)}none{}};
                    match x.d[0]{some(s){print(len(s))}none{}}
                }
                err(e){
                    match e.c[0]{some(s){print(s)}none{}};
                    match e.d[0]{some(b){if b{print("true")}}none{}}
                }
            }
        }
        fn main()->unit needs{stdout}{show(make(true));show(make(false))}
    """, b"none\nfalse\n0\n0\nerror\ntrue\n", 8
    yield "array-record-limits", b"""
        record Wide(a:[u64;8],b:[option<bool>;4]);
        fn fill(r:Wide)->Wide{let x=r;let y=x;let z=y;z}
        fn main()->unit needs{stdout}{
            let w=Wide(b:[none,none,none,some(true)],a:[1,2,3,4,5,6,7,8]);
            let y=Wide(a:[8,7,6,5,4,3,2,1],..fill(w));
            match y.b[3]{some(b){if b{print(y.a[0]);print(w.a[0])}}none{}}
        }
    """, b"8\n1\n", 16


def check_record_copy(image, words):
    # A full-width return copies adjacent 64-bit payload and tag words
    # from the value area to the same aligned offset in the caller.
    frame = 3064 if words <= 8 else 3128
    src = 120 + 320 * 8
    assert src % 8 == (frame + 8) % 16 == 0
    moves = b"".join(bytes.fromhex("488b8424") + struct.pack("<I", src + 8*i) +
                     bytes.fromhex("48898424") + struct.pack("<I", src + frame + 8 + 8*i)
                     for i in range(words))
    assert moves + bytes.fromhex("4881c4") + struct.pack("<I", frame) + b"\xc3" in image


def array_record_rejections():
    route = "record Route<T>(id:u64,stops:[option<T>;3]);"
    wide = "record W(a:[u64;8],b:[option<bool>;4]);"
    for marked, message in [
        ("record R(@next:R);", "recursive record layout"),
        ("record R<T>(a:T,@next:R<T>);", "recursive record layout"),
        ("record R(a:[u64;8],b:[option<bytes>;4],@c:bool);", "too many record words"),
        ("record R(a:[u64;8],b:[u64;7],@c:[u64;2]);", "too many record words"),
        ("record R<T>(a:[option<T>;@5]);", "option array length must be 1..4"),
        ("record R<T>(a:[@T;2]);", "array element type must be u64"),
        ("record R<T>(a:[option<T>;1],b:T);fn f(s:slice)->unit{let x=R([none],@s);}",
         "invalid option payload type"),
        (wide + "fn f(a:W,b:u64)->unit@{}", "too many argument slots"),
        (wide + "fn f(a:W)->unit{let b=a;let c=b;let d=c;let @e=1;}", "too many local slots (limit 64)"),
        (wide + "fn f(a:result<@W,u64>)->unit{}", "invalid result payload type"),
        (wide + "fn f(a:result<u64,@W>)->unit{}", "invalid result payload type"),
        ("record R<T>(x:T);fn f<T>(s:T)->result<@R<T>,u64>{err(0)}", "invalid result payload type"),
        ("record R<T>(x:T);fn f()->result<bool,@R<slice>>{ok(true)}", "invalid result payload type"),
        (route + "fn f(a:Route<@slice>)->unit{}", "invalid option payload type"),
        (route + "fn f()->unit{let a=@Route(1,[none,none,none]);}", "cannot infer option payload"),
        (route + "fn f()->unit{let a=Route(1,@[some(1)]);}", "record field type mismatch"),
        (route + "fn f()->unit{let a=Route(1,@[1,2,3]);}", "record field type mismatch"),
        (route + "fn f(a:Route<bool>)->unit{let b=Route(stops:[some(1),none,none],..@a);}",
         "record update base type mismatch"),
        (route + "fn f(a:Route<bool>)->unit{let b=a.stops[@3];}", "array index out of bounds"),
        (route + "fn f(a:Route<bool>)->unit{a.stops[1]@=none;}", "arrays are immutable"),
        (route + "fn f(a:Route<bool>)->result<Route<u64>,bool>{ok(@a)}", "result payload type mismatch"),
        (route + "fn f(a:result<bool,Route<u64>>)->result<bool,Route<bool>>{let b=@try a;ok(b)}",
         "try error type mismatch"),
        (route + "fn f(a:result<Route<u64>,bool>)->unit{}fn g(a:result<Route<bool>,bool>)->unit{f(a@)}",
         "result argument mismatch"),
    ]:
        yield marked + "fn main()->unit{}", message


def record_option_cases(tests):
    for name, expected in PORTABLE_OPTIONS.items():
        yield (PORTABLE / f"{name}.oil").read_bytes(), expected, 0
    for name in ("aliases", "effects", "guards", "nested", "updates"):
        path = RECORD_OPTIONS / f"pass/{name}.oil"
        yield path.read_bytes(), path.with_suffix(".out").read_bytes(), 0
    layouts = runpy.run_path(str(RECORD_OPTIONS / "layouts.py"))
    for options in (False, True):
        source, expected = layouts["matrix"](options)
        yield source.encode(), expected, 0
        yield tests["slots"](options).encode(), b"7\n", 0
    yield nested_option_fields(False), b"18446744073709551615\n", 0

    # try changes the success type while retaining the exact error.
    # Exercise both directions between scalar and nominal storage, plus
    # promotion of a two-word error to a seven-word result payload.
    yield (b"""
        record Note(text:option<bytes>);
        record Row(n:option<u64>,label:option<bytes>,active:option<bool>,id:u64);
        fn widen(r:result<u64,bytes>)->result<Row,bytes>{
            let n=try r;ok(Row(some(n),none,some(false),42))
        }
        fn narrow(r:result<Row,bytes>)->result<u64,bytes>{
            let row=try r;ok(match row.n{some(n){n}none{0}})
        }
        fn promote(r:result<bool,Note>)->result<Row,Note>{
            let flag=try r;ok(Row(none,none,some(flag),1))
        }
        fn main()->unit needs{stdout}{
            match narrow(widen(err("kept"))){ok(n){print(n)}err(e){print(e)}};
            match narrow(widen(ok(18446744073709551615))){ok(n){print(n)}err(e){print(e)}};
            match promote(err(Note(some("error")))){
                ok(r){print(r.id)}
                err(e){match e.text{none{print("-")}some(s){print(s)}}}
            }
        }""", b"kept\n18446744073709551615\nerror\n", 0)


def record_option_rejections(tests):
    for name, source, reason in [*tests["invalid_payloads"](True), *tests["type_errors"](True),
                                 *tests["field_errors"]()]:
        yield source.encode(), reason.encode(), b"duplicate field" if name == "duplicate" else reason.encode()
    for reason, source in PORTABLE_TESTS["record_option_rejections"]():
        yield (source + tests["MAIN"]).encode(), reason.encode(), reason.encode()
    yield from match_rejections(RECORD_OPTIONS, {
        "bare-bytes.oil": b"expected integer, bool or option field",
    })


def record_fixtures(group):
    # Import cases need their sibling files and run separately.
    for path in sorted((RECORD_TESTS / group).glob("*/*/main.oil")):
        if path.parent.parent.name != "imports":
            yield path


def record_table(count):
    return b"".join(f"record Tag{i}(v:u64);\n".encode() for i in range(count))


def nested_arrays(operation="literal", *, extra=False):
    # Eight suspended calls keep 120 words live. Use the last eight for
    # a literal, a read, or seven saved update words and one more operand.
    # The nested width-one update needs no staging even at word 128.
    if operation == "with":
        last = "[0,array_with(a,3,@array_with(one,0,7)[0])[7]][1]"
    elif operation == "get":
        last = "match array_get(a,@7){ok(x){x}err(e){0}}"
    elif operation == "set":
        last = "match array_set(b,6,@7){ok(x){x[6]}err(e){0}}"
    else:
        last = "[0,1,2,3,4,5,6,7@][7]"
    last = "[0," + last + "][1]" if extra else last.replace("@", "")
    one = "let one=[0];" if operation == "with" else ""
    return ("fn keep(a:[u64;8],b:[u64;7],v:u64)->u64{wrap_add(a[7],wrap_add(b[6],v))}"
            "fn main()->unit needs{stdout}{let a=[0,0,0,0,0,0,0,1];let b=[0,0,0,0,0,2,3];"
            + one + "print(" + "keep(a,b," * 8 + last + ")" * 8 + ")}")


def array_cases(tests):
    matrix, expected = tests["matrix"](False)
    full = (tests["FULL"] + "fn main()->unit needs{stdout}{print(full([8,8,8,8,8,8,8,8],"
            + tests["WIDE"] + ")[7])}")
    # Keep the shared window trace, calling increment directly on PE.
    window = (ARRAY_TESTS / "window.oil").read_text()
    window = (window.replace("apply([40, 41], increment)", "increment(apply([40, 41]))")
              .replace(", f: fn(u64) -> u64", "").replace("f(pair[1])", "pair[1]")
              .replace("The callback", "The helper"))
    return {
        "arrays": (matrix.encode(), expected),
        "array-limits": (full.encode(), b"7\n"),
        "window": (window.encode(), b"10\n20\n30\n20\n18446744073709551615\n0\n2\n0\n7\n42\n"),
        "array-staging": (nested_arrays().encode(), b"39\n"),
        # No nominal declaration or staged helper to request an extended frame.
        "array-literal": (b"fn main()->unit needs{stdout}{print([40,[1,42,][1],43][1])}", b"42\n"),
        # Use all nominal descriptors. Preserve tags and earlier elements
        # across nested calls that overwrite the shared return area.
        "array-tags": (record_table(256) + b"""
            fn pair(n:u64)->[u64;2]{[n,wrap_add(n,1)]}
            fn pick(a:[u64;2],o:option<u64>,b:[u64;2],r:result)->[u64;2]{
                let x=match o{some(n){n}none{a[0]}};
                [x,match r{ok(n){n}err(e){wrap_add(b[1],e)}}]
            }
            fn main()->unit needs{stdout}{
                let a=pick(pair(10),none,pair(20),err(1));
                let b=pick(a,some(30),pair(40),ok(50));
                print(a[0]);print(a[1]);print(b[0]);print(b[1])
            }""", b"10\n22\n30\n50\n"),
    }


def array_update_cases(folder, tests):
    cases = {}
    for path, output in tests["programs"](folder):
        text = path.read_text()
        if path.stem == "copy":
            # PE has no callbacks. Keep the local named array_with and
            # the full trace, calling increment directly in the replacement.
            text = text[:text.index("fn apply(")] + text[text.index("fn increment("):]
            text = text.replace("apply(increment, 6)", "increment(6)")
            text = text.replace(" Callback calls keep\n    // their declared meaning even in a program "
                                "using the array operation.", "")
        cases[f"array-with-{path.stem}"] = (text.encode(), output)
    cases["array-with-staging"] = (nested_arrays("with").encode(), b"33\n")
    return cases


def array_read_cases():
    # The same full-width value can be a success or an error. Include
    # indices whose low 32 bits, or whose scaled byte offsets, wrap to 0.
    maximum = 2**64 - 1
    body, lines = [], []
    for n in range(1, 9):
        values = [maximum - j for j in range(n)]
        body.append(f"let a{n}={values};for i in range({n+1}){{show(array_get(a{n},i))}};")
        lines.extend(f"ok {v}\n" for v in values)
        lines.append(f"err {n}\n")
        for i in (2**32, 2**61, 2**63, maximum):
            body.append(f"show(array_get(a{n},{i},));")
            lines.append(f"err {i}\n")
    matrix = ('''fn show(r:result<u64,u64>)->unit needs{stdout}{
        match r{err(e){write("err ");print(e)}ok(n){write("ok ");print(n)}}
    }
    fn main()->unit needs{stdout}{\n''' + "\n".join(body) + "}")
    return {
        "array-get": ((HERE / "array-get.oil").read_bytes(),
                      b"row 10 20 30 index 1 hit 20\n"
                      b"row 10 20 30 index 18446744073709551615 miss 18446744073709551615\n"
                      b"index 1 42\n20\n20\n"),
        "array-get-matrix": (matrix.encode(), "".join(lines).encode()),
        "array-get-staging": (nested_arrays("get").encode(), b"33\n"),
        "array-get-loop": (b"""fn main()->unit needs{stdout}{
            for i in range(4){
                let r=array_get(if i==0{continue;[0]}else{if i==3{break;[0]}else{[i]}},0);
                match r{ok(n){print(n)}err(e){print(e)}}
            }
        }""", b"1\n2\n"),
    }


def array_read_overrides():
    # Same name and signature as the builtin, but a miss returns ok(42).
    # The bare name is still a local. Test both orders and file visibility.
    helper = b"fn array_get(a:[u64;1],i:u64)->result{ok(wrap_add(a[0],i))}"
    main = b"""fn main()->unit needs{stdout}{
        let array_get=2;
        match array_get([40],array_get){ok(x){print(x)}err(e){print(e)}}
    }"""
    return {
        "array-get-forward": (main + helper, b"42\n"),
        "array-get-prior": (helper + main, b"42\n"),
        "array-get-private": (main + b"private " + helper, b"42\n"),
    }


def array_set_matrix():
    # Every hit must preserve the other elements. Repeat each update from
    # the same base and check that base again after both hits and misses.
    maximum = 2**64 - 1
    helpers, body, lines = [], [], []
    for n in range(1, 8):
        row = [maximum - j - 1 for j in range(n)]
        fields = "".join(f"print(a[{j}]);" for j in range(n))
        helpers.append(f'fn show{n}(r:result<[u64;{n}],u64>)->unit needs{{stdout}}{{'
                       f'match r{{ok(a){{write("ok ");{fields}}}err(e){{write("err ");print(e)}}}}}}')
        body.append(f"let a{n}={row};for i in range({n+1}){{show{n}(array_set(a{n},i,{maximum}))}};")
        for i in range(n):
            lines.append("ok " + "\n".join(map(str, row[:i] + [maximum] + row[i+1:])))
        lines.append(f"err {n}")
        for i in (2**32, 2**61, 2**63, maximum):
            body.append(f"show{n}(array_set(a{n},{i},0,));")
            lines.append(f"err {i}")
        body.append(f"show{n}(ok(a{n}));")
        lines.append("ok " + "\n".join(map(str, row)))
    source = "\n".join([*helpers, "fn main()->unit needs{stdout}{", *body, "}"])
    return source.encode(), ("\n".join(lines) + "\n").encode()


def array_set_limits():
    # Two result tags count toward the 64 local slots but not the 16
    # argument words. Five more copies and six scalar words fill the frame.
    return ("fn choose(a:result<[u64;7],u64>,x:u64,b:result<[u64;7],u64>,y:u64)"
            "->result<[u64;7],u64>{let c0=a;" +
            "".join(f"let c{i+1}=c{i};" for i in range(4)) +
            "let padding=[0,1,2,3,4,5];if x==y{c4}else{b}}")


def array_set_cases():
    limits = array_set_limits() + """
        fn show(r:result<[u64;7],u64>)->unit needs{stdout}{
            match r{ok(a){print(a[6])}err(e){print(e)}}
        }
        fn main()->unit needs{stdout}{
            let row=[1,2,3,4,5,6,7];
            for i in range(2){
                show(choose(array_set(row,6,42),i,array_set(row,18446744073709551615,0),0));
                show(choose(err(99),i,ok(row),0))
            }
        }"""
    return {
        "array-set": ((HERE / "array-set.oil").read_bytes(),
                      b"row 10 20 30 1 42 hit 42\n"
                      b"row 10 20 30 18446744073709551615 42 miss 18446744073709551615\n20\n20\n"),
        "array-set-matrix": array_set_matrix(),
        "array-set-limits": (limits.encode(), b"42\n99\n18446744073709551615\n7\n"),
        "array-set-staging": (nested_arrays("set").encode(), b"39\n"),
        # Propagate errors from scalar and single-word results into a
        # wider fold, then from that fold back into a one-element array.
        "array-set-try": (b"""
            fn fill(i:u64,j:u64)->result<[u64;1+2],u64>{
                let start:result<[u64;3],u64>=ok([0,0,0]);
                fold k in range(3) with state=start{
                    let a=try state;
                    let n=try array_get([42],i);
                    let b=try array_set([0],j,n);
                    array_set(a,k,b[0])
                }
            }
            fn last(r:result<[u64;3],u64>)->result<[u64;1],u64>{
                let a=try r;
                ok([a[2]])
            }
            fn show(r:result<[u64;1],u64>)->unit needs{stdout}{
                print(match r{err(e){e}ok(b){b[0]}})
            }
            fn main()->unit needs{stdout}{
                show(last(fill(0,0)));
                show(last(fill(9223372036854775808,0)));
                show(last(fill(0,18446744073709551615)))
            }""", b"42\n9223372036854775808\n18446744073709551615\n"),
    }


def array_set_overrides():
    helper = b"fn array_set(a:[u64;1],i:u64,x:u64)->result<[u64;1],u64>{ok([wrap_add(a[0],wrap_add(i,x))])}"
    main = b"""fn main()->unit needs{stdout}{
        let array_set=2;
        match array_set([10],array_set,30){ok(a){print(a[0])}err(e){print(e)}}
    }"""
    return {
        "array-set-forward": (main + helper, b"42\n"),
        "array-set-prior": (helper + main, b"42\n"),
        "array-set-private": (main + b"private " + helper, b"42\n"),
    }


def option_array_matrix(kind):
    # Check every fixed and dynamic slot. Make an edit flip the option
    # tag, then print *all* slots, including the untouched original alias.
    maximum = 2**64 - 1
    first, last, show = {
        "u64": ("0", str(maximum), "x"),
        "bool": ("false", "true", 'if x{"true"}else{"false"}'),
        "bytes": ('""', '"end"', "x"),
    }[kind]
    item = f"option<{kind}>"
    defs = [f'fn show(v:{item})->unit needs{{stdout}}{{match v{{'
            f'some(x){{write("<");write({show});print(">")}}none{{print("-")}}}}}}',
            f'fn read(r:result<{item},u64>)->unit needs{{stdout}}{{'
            'match r{ok(v){show(v)}err(i){write("miss ");print(i)}}}']
    calls, lines = [], []

    def literal(x):
        return f"some({x})" if x is not None else "none"

    def printed(x):
        return "<" + x.strip('"') + ">" if x is not None else "-"

    for n in range(1, 5):
        row = [first, None, last, None][:n]
        ty = f"[{item};1+{n}-1]"
        reads = "".join(f"show(a[({i}+4)%4]);" for i in range(n))
        defs.append(f"fn dump{n}(a:{ty})->unit needs{{stdout}}{{{reads}}}")
        if n <= 3:
            defs.append(f'fn changed{n}(r:result<{ty},u64>)->unit needs{{stdout}}{{'
                        f'match r{{ok(a){{dump{n}(a)}}err(i){{write("miss ");print(i)}}}}}}')
        body = ["let a=[" + ",".join(map(literal, row)) + ",];let alias=a;"]
        for i, old in enumerate(row):
            new = last if old is None else None
            body.append(f"dump{n}(array_with(a,({i}+4)%4,{literal(new)}));")
            lines.extend(map(printed, row[:i] + [new] + row[i+1:]))
        # Include indices whose low 32 bits or scaled byte offset are zero.
        for index in ("i", 2**32, 2**60, 2**63, maximum):
            if index == "i":
                body.append(f"for i in range({n+1}){{")
            body.append(f"read(array_get(a,{index},));")
            if n <= 3:
                body.append(f"changed{n}(array_set(a,{index},if {index}%2==0{{none}}else{{some({last})}},));")
            if index == "i":
                body.append("};")
            for i in range(n+1) if index == "i" else [index]:
                lines.append(printed(row[i]) if i < n else f"miss {i}")
                if n <= 3:
                    if i < n:
                        new = last if i % 2 else None
                        lines.extend(map(printed, row[:i] + [new] + row[i+1:]))
                    else:
                        lines.append(f"miss {i}")
        body.append(f"dump{n}(alias)")
        lines.extend(map(printed, row))
        defs.append(f"fn test{n}()->unit needs{{stdout}}{{" + "\n".join(body) + "}")
        calls.append(f"test{n}();")
    source = "\n".join([*defs, "fn main()->unit needs{stdout}{", *calls, "}"])
    return source.encode(), ("\n".join(lines) + "\n").encode()


def option_array_staging(operation, extra=False):
    # Eight pending calls use 120 words. The final tag, saved receiver
    # or index must fit exactly. One extra scalar forces word 129.
    last = {
        "literal": "number([some(0),none,none,some(7)@][3])",
        "with": "number(array_with(a,3,[some(7)@][0])[3])",
        "get": "match array_get(a,@3){ok(x){number(x)}err(e){0}}",
        "set": "[0,match array_set(b,2,@some(7)){ok(x){number(x[2])}err(e){0}}][1]",
    }[operation]
    last = "[0," + last + "][1]" if extra else last.replace("@", "")
    return ("fn number(x:option<u64>)->u64{match x{some(n){n}none{0}}}"
            "fn keep(a:[option<u64>;4],b:[option<u64>;3],n:u64,v:u64)->u64{"
            "wrap_add(number(a[0]),wrap_add(number(b[0]),v))}"
            "fn main()->unit needs{stdout}{let a=[some(1),none,none,some(7)];let b=[some(2),none,none];"
            "print(" + "keep(a,b,0," * 8 + last + ")" * 8 + ")}")


def option_array_limits():
    # Two six-word results plus a four-word array fill the argument area.
    # With two outer tags, six result copies and another array fill 64 slots.
    pair = "result<[option<bool>;3],u64>"
    return (f"fn choose(a:{pair},b:{pair},p:[option<bool>;2])->{pair}{{"
            + "let c0=match a{ok(v){b}err(e){b}};" + "".join(f"let c{i}=c{i-1};" for i in range(1, 6)) +
            "let last=p;c5}")


def option_array_cases():
    cases = {
        "option-arrays": ((HERE / "option-arrays.oil").read_bytes(),
                          b"ABCI<>\nABCI-\nABCI miss 3\nABCIABCV-<last><new>\n"
                          b"ABCIABCV miss 18446744073709551615\n"),
        "option-array-context": (b"""
            const N:u64=2*2;
            fn flags()->[option<bool>;N]{
                fold i in range(2) with a=[none,none,none,none]{
                    array_with(a,N-1,if i==0{none}else{some(false)})
                }
            }
            fn show(x:option<bool>)->unit needs{stdout}{
                match x{some(b){print(if b{1}else{0})}none{print("-")}}
            }
            fn pick(a:[option<bool>;2])->option<bool>{a[0]}
            fn read(r:result<option<bool>,u64>)->unit needs{stdout}{
                match r{ok(x){show(x)}err(i){print(i)}}
            }
            fn main()->unit needs{stdout}{
                let a:[option<bool>;2]=if true{[none,some(false)]}else{[none,none]};
                let b:result<[option<bool>;2],u64>=array_set([none,none],1,some(true));
                let c:result<[option<bool>;2],u64>=ok([none,none]);
                show(flags()[N-1]);show(pick([none,a[1]]));show([none][0]);
                show(array_with([none],0,none)[0]);
                read(array_get([none,some(true)],1));
                read(array_get(match b{ok(v){v}err(e){a}},1));
                read(array_get(match c{ok(v){v}err(e){a}},1));
                let none=some(false);let some=some(true);
                let d=[none,some];show(d[0]);show(d[1])
            }""", b"0\n-\n-\n-\n1\n1\n-\n0\n1\n"),
        "option-array-try": (b"""
            fn copy(i:u64,j:u64)->result<[option<u64>;3],u64>{
                let a=[some(0),none,some(42)];
                let v=try array_get(a,i);
                array_set(a,j,v)
            }
            fn number(i:u64,j:u64)->result{
                let row=try copy(i,j);
                let x=try array_get(row,1);
                ok(match x{some(n){n}none{77}})
            }
            fn main()->unit needs{stdout}{
                for i in range(4){
                    match number(i,1){ok(n){print(n)}err(e){print(e)}}
                };
                match number(2,18446744073709551615){ok(n){print(n)}err(e){print(e)}}
            }""", b"0\n77\n42\n3\n18446744073709551615\n"),
        "option-array-limits": ((option_array_limits() + """
            fn main()->unit needs{stdout}{
                let a=[some(true),none,some(false)];
                for i in range(4){
                    match choose(err(7),array_set(a,i,none),[none,none]){
                        ok(x){match x[2]{some(b){print(if b{1}else{0})}none{print("-")}}}
                        err(e){print(e)}
                    }
                }
            }""").encode(), b"0\n0\n-\n3\n"),
        "option-array-helpers": (b"""
            fn main()->unit needs{stdout}{
                let i=9;let array_get=1;
                let a=array_with([none],i,some(42));
                print(array_set(a,i,none));print(array_get(a,array_get))
            }
            private fn array_with(a:[option<u64>;1],i:u64,x:option<u64>)->[option<u64>;1]{[x]}
            fn array_set(a:[option<u64>;1],i:u64,x:option<u64>)->u64{array_get(a,i)}
            fn array_get(a:[option<u64>;1],i:u64)->u64{match a[0]{some(n){wrap_add(n,i)}none{0}}}
            """, b"51\n43\n"),
    }
    for kind in ("u64", "bool", "bytes"):
        cases[f"option-array-{kind}"] = option_array_matrix(kind)
    for op in ("literal", "with", "get", "set"):
        cases[f"option-array-stage-{op}"] = option_array_staging(op).encode(), b"31\n"
    return cases


def option_array_rejections():
    for kind, value, wrong in (("u64", "0", "false"), ("bool", "false", '""'), ("bytes", '""', "0")):
        item = f"option<{kind}>"
        row = f"[some({value}),none]"
        for n in ("0", "2+3", "18446744073709551615"):
            yield f"fn f(a:[{item};@{n}])->unit{{}}", "option array length must be 1..4"
        yield (f"fn f()->unit{{let a=[some({value}),none,none,none,@none];}}",
               "option array literal exceeds 4 elements")
        yield f"fn f(a:result<@[{item};4],u64>)->unit{{}}", "invalid result payload type"
        yield (f"fn f(a:[{item};4])->unit{{let r=array_set(@a,0,none);}}",
               "array_set result supports at most 3 option elements")
        for n in range(1, 5):
            prefix = f"fn f(a:[{item};{n}])->unit{{let x="
            yield prefix + f"a[@({n}-1)+1];}}", "array index out of bounds"
            yield prefix + f"array_with(a,@{n},none);}}", "array index out of bounds"
        for bad in (value, f"some({wrong})"):
            yield f"fn f()->unit{{let a=[some({value}),@{bad}];}}", "mixed array element types"
            for op in ("with", "set"):
                yield f"fn f()->unit{{let x=array_{op}({row},0,@{bad});}}", "array replacement type mismatch"
        for binding in (f"x:{kind}={row}[0]", f"x:[{item};1]=[some({wrong})]",
                        f"x:result<[{item};1],u64>=array_get({row},0)",
                        f"x:result<{item},u64>=array_set([some({value})],0,none)",
                        f"x:result<{item},u64>=array_get([some({wrong})],0)"):
            yield f"fn f()->unit{{let {binding}@;}}", "binding type mismatch"
    for payload in ("i64", "u8", "u64[0..=1]", "slice", "unit", "[u64;1]", "option<bool>", "result", "T"):
        yield f"fn f<T>(x:T,a:[option<@{payload}>;2])->unit{{}}", "invalid option payload type"
    for op in ("literal", "with", "get", "set"):
        yield option_array_staging(op, True), "argument temporary limit"
    yield from [
        ("fn f()->unit{let a=[@none,some(1)];}", "cannot infer option payload"),
        ("fn f()->unit{let a=[some(@some(1))];}", "invalid option payload type"),
        ("fn f()->unit{let a=[some(0),@none()];}", "none takes no payload"),
        ("fn f(a:option<@[option<bool>;1]>)->unit{}", "invalid option payload type"),
        ("fn f(a:result<u64,@[option<bool>;1]>)->unit{}", "invalid result payload type"),
        ("fn f(a:result<[option<bool>;1],@option<bool>>)->unit{}", "invalid result payload type"),
        ("fn f(a:result<@[option<bool>;1],bool>)->unit{}", "invalid result payload type"),
        ("fn f(a:[option<bool>;1])->unit{a[0]@=none;}", "arrays are immutable"),
        ("fn f(a:[option<u64>;1])->unit{let x=array_get(a,@a[0]);}", "array index must be u64"),
        ("fn f(a:[option<bool>;1])->unit{let x=array_set(a,@false,none);}", "array index must be u64"),
        ("fn f(a:[option<u64>;1])->unit{let i=0;let x=a[@i];}", "unknown constant"),
        ("fn f()->unit{let x=array_with([some(1)],1@/0,none);}", "possible division by zero"),
        ("fn f(a:[option<u64>;1@-2])->unit{}", "possible underflow"),
        ("fn f()->unit{let x=[some(1)][18446744073709551615@+1];}", "possible addition overflow"),
        ("fn f(a:[option<u64>;1])->unit{}fn g()->unit{@f([0,1])}", "array argument mismatch"),
        ("fn f(a:[option<bool>;1])->unit{}fn g()->unit{@f([some(0)])}", "array argument mismatch"),
        ("fn f<T>(x:T)->T{x}fn g()->unit{let a=f(@[some(0)]);}", "invalid type argument"),
        ("fn f()->result{let v=@try [some(1)][0];ok(1)}", "try expects result"),
        ("fn f()->u64{match [some(1)][0]{some(n){1@/n}none{0}}}", "possible division by zero"),
        ("fn f()->result{let v=try array_get([some(1)],0);ok(match v{some(n){n@-1}none{0}})}",
         "possible underflow"),
        ("fn f()->unit{for i in range(2){let a=array_with([some(0),none],0,if i==0{@break;none}else{none});}}",
         "loop control with pending operands"),
        ("fn f(a:[option<bool>;4],b:[option<bool>;4],x:u64)->unit@{}", "too many argument slots"),
        (option_array_limits().replace("let last=p;", "let last=p;let @extra=0;"), "too many local slots (limit 64)"),
    ]


def array_read_rejections():
    for arg in ("true", "-1", '"s"', "0", "ok(0)", "some(1)", "R(0)"):
        yield f"record R(x:u64);fn f()->result{{array_get(@{arg},0)}}", "expected an array"
    for arg in ("true", "-1", '"s"', "[0]", "ok(0)", "some(1)", "R(0)"):
        yield f"record R(x:u64);fn f()->result{{array_get([1],@{arg})}}", "array index must be u64"
    for args, message in [
        ("@)", "expected an array argument"),
        ("[1]@)", "expected array index argument"),
        ("[1],@)", "expected expression"),
        ("[1],0,@1)", "expected ) after array operation"),
        ("[1],@18446744073709551616)", "integer overflow"),
        ("[cell(0)@],9)", "workspace requires native"),
        ("[1],cell(0)@)", "workspace requires native"),
    ]:
        yield f"fn f()->result{{array_get({args}}}", message
    for key in ("break", "continue"):
        yield ("fn f()->unit{for i in range(2){let r=array_get([0],if i==0{@" +
               key + ";0}else{1});}}", "loop control with pending operands")
    yield from [
        ("fn f()->unit{array_get([1],0)@;}", "unused value"),
        ("fn @f()->u64{array_get([1],0)}", "function return type mismatch"),
        ("fn f()->unit{let x:result<bool,u64>=array_get([1],0)@;}", "binding type mismatch"),
        ("fn f()->result<u64,bool>{let n=@try array_get([1],0);ok(n)}", "try error type mismatch"),
        ("fn f(x:result<u64,bytes>)->result<u64,bytes>{x}fn g()->result<u64,bytes>{f(array_get([1],0)@)}",
         "result argument mismatch"),
        ("fn f()->u64{match array_get([1,0],1){ok(n){9@/n}err(e){0}}}", "possible division by zero"),
        ("fn f()->result{let n=try array_get([18446744073709551615],0);ok(n@+1)}", "possible addition overflow"),
    ]


def array_set_rejections():
    for arg in ("true", "-1", '"s"', "[0]", "ok(0)", "some(1)", "R(0)"):
        prefix = "record R(x:u64);fn f()->unit{let r=array_set("
        yield prefix + f"[1],@{arg},2);}}", "array index must be u64"
        yield prefix + f"[1],9,@{arg});}}", "array replacement type mismatch"
    for args, message in [
        ("@)", "expected an array argument"),
        ("@1,0,2)", "expected an array"),
        ("[1]@)", "expected array index argument"),
        ("[1],@,2)", "expected expression"),
        ("[1],0@)", "expected replacement element"),
        ("[1],0,@)", "expected expression"),
        ("[1],0,2,@3)", "expected ) after array operation"),
        ("@[0,1,2,3,4,5,6,7],0,9)", "array_set result supports at most 7 elements"),
        ("[1],9,cell(0)@)", "workspace requires native"),
    ]:
        yield f"fn f()->unit{{let r=array_set({args};}}", message
    for key in ("break", "continue"):
        transfer = "if i==0{@" + key + ";0}else{1}"
        for args in (transfer + ",2", "0," + transfer):
            yield ("fn f()->unit{for i in range(2){let r=array_set([0]," + args + ");}}",
                   "loop control with pending operands")
    yield from [
        ("fn f()->unit{array_set([1],0,2)@;}", "unused value"),
        ("fn f(r:result<u64,@[u64;1]>)->unit{}", "invalid result payload type"),
        ("fn f()->result<@[u64;1],bool>{err(true)}", "invalid result payload type"),
        ("fn f()->result<[@u8;1],u64>{err(0)}", "array element type must be u64"),
        ("fn f()->result<[u64;1],u64>{ok(@1)}", "result payload type mismatch"),
        ("fn f()->result<[u64;1],u64>{ok(@[1,2])}", "result payload type mismatch"),
        ("fn f()->result<[u64;1],u64>{err(@[1])}", "result payload type mismatch"),
        ("fn @f()->result{array_set([1],0,2)}", "function return type mismatch"),
        ("fn @f()->result<[u64;2],u64>{array_set([1],0,2)}", "function return type mismatch"),
        ("fn f()->unit{let r:result<[u64;1],u64>=array_set([1,2],0,9)@;}", "binding type mismatch"),
        ("fn f(r:result<[u64;1],u64>)->result<[u64;1],u64>{r}"
         "fn g()->result<[u64;1],u64>{f(array_set([1,2],0,3)@)}",
         "result argument mismatch"),
        ("fn f()->result<u64,bool>{let a=@try array_set([1],0,2);ok(a[0])}", "try error type mismatch"),
        ("fn f()->result{let a=try array_set([1],0,2);ok(a[@1])}", "array index out of bounds"),
        ("fn f()->u64{match array_set([1],0,0){ok(a){1@/a[0]}err(e){0}}}", "possible division by zero"),
        ("fn f(a:result<[u64;7],u64>,b:result<[u64;7],u64>,c:[u64;3])->unit@{}", "too many argument slots"),
        (array_set_limits().replace("if x==y", "let @extra=0;if x==y"), "too many local slots (limit 64)"),
    ]


def shared_array_rejections(tests):
    for marked, message, code in tests["invalid"]():
        # --must-use is a separate Linux mode. The PE checker also stops
        # earlier at unsupported exports.
        if code == "discarded-result":
            continue
        if message.startswith("export requires"):
            marked = "@" + marked.replace("@", "")
            message = "fn"
        elif message == "missing effect":
            marked = marked.replace("@cell(0)", "cell(0)@")
            message = "workspace requires native"
        elif message == "return type mismatch":
            message = "function return type mismatch"
        elif message == "invalid comparison":
            message = "unsupported comparison"
        elif message == "unused expression":
            marked = marked.replace(";@}", "@;}")
            message = "unused value"
        yield marked + tests["MAIN"], message


def array_rejections(tests, updates):
    yield from shared_array_rejections(tests)
    yield from shared_array_rejections(updates)
    for operation in ("literal", "with", "get", "set"):
        yield nested_arrays(operation, extra=True), "argument temporary limit"
    for marked, message in array_read_rejections():
        yield marked + tests["MAIN"], message
    for marked, message in array_set_rejections():
        yield marked + tests["MAIN"], message
    for marked, message in [
        ("record R(x:[u64;@0]);", "array length must be 1..8"),
        ("fn f(a:[u64;2])->u64{if a[0]>0{9@/a[0]}else{0}}", "possible division by zero"),
        ("fn f(a:[u64;2])->u64{if a[1]>a[0]{a[1]@-a[0]}else{0}}", "possible underflow"),
        ("fn f(a:[u64;2],b:[u64;1])->unit{}fn g()->unit{@f([1,2],[3,wrap_add(4,5),6])}",
         "array argument mismatch"),
    ]:
        yield marked + tests["MAIN"], message


def record_fold(padding):
    # Eight accumulator words, the range limit and the index need ten slots.
    locals_ = b"".join(f"let q{i}={i};".encode() for i in range(padding))
    return (b"record Block(a:u64,b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64);"
            b"fn main()->unit needs{stdout}{" + locals_ +
            b"print((fold i in range(7) with x=Block(1,2,3,4,5,6,7,8){"
            b"Block(x.b,x.c,x.d,x.e,x.f,x.g,x.h,x.a)}).a)}")


def nested_arguments(depth):
    # Each suspended call holds 15 words. At depth 8 the final result
    # payload and its tag occupy the last available argument slot.
    return (b"record Eight(a:u64,b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64);"
            b"record Seven(a:u64,b:u64,c:u64,d:u64,e:u64,f:u64,g:u64);"
            b"fn pass(x:Eight,y:Seven,r:result)->result{if x.h==y.g{r}else{ok(0)}}"
            b"fn last(y:Seven,r:result)->result{r}"
            b"fn main()->unit needs{stdout}{let x=Eight(1,2,3,4,5,6,7,8);"
            b"let y=Seven(2,3,4,5,6,7,8);let r=" + b"pass(x,y," * depth +
            b"last(y,err(18446744073709551615))" + b")" * depth +
            b";match r{ok(n){print(0)}err(e){print(e)}}}")


def record_cases():
    yield PORTABLE_RECORDS.read_bytes(), b"swapped 9 42\noriginal 42 9\n", 0
    for path in record_fixtures("positive"):
        yield path.read_bytes(), path.with_name("stdout").read_bytes(), 0
    yield record_fold(54), b"8\n", 0
    yield nested_arguments(8), b"18446744073709551615\n", 0

    # Reach both the last nominal type and the last parameter slot.
    params = b",".join(f"p{i}:Tag{i * 17}".encode() for i in range(16))
    args = b",".join(f"Tag{i * 17}({i})".encode() for i in range(16))
    yield (record_table(256) + b"fn pick(" + params + b")->Tag255{p15}"
           b"fn main()->unit needs{stdout}{print(pick(" + args + b").v)}", b"15\n", 0)

    # The signature precedes its record declaration in a later file. Keep
    # both a record and a typed error live across a nested record return.
    yield ((b"""
        fn pick(a:Header,r:result<bool,bytes>,b:Header,n:u64[1..=2],s:result)->Header needs{stdout}{
            let record=match r {
                ok(keep){if keep {a} else {b}}
                err(message){write(message); b}
            };
            match s {
                ok(scale){Header(wrap_add(wrap_add(record.size/record.channel,n),scale),2)}
                err(e){Header(e,1)}
            }
        }
        fn main()->unit needs{stdout}{
            let left=Header(120,3);
            let right=Header(255,15);
            print(pick(left,ok(true),right,2,ok(0)).size);
            print(pick(left,ok(false),right,1,ok(2)).size);
            print(pick(left,err("outer "),pick(right,err("inner "),left,2,ok(10)),1,ok(0)).size);
            print(pick(left,err("err "),right,1,err(18446744073709551615)).size)
        }""", b"record Header(size:u64,channel:u64[1..=15]);"),
        b"42\n20\ninner outer 27\nerr 18446744073709551615\n", 0)


def labeled_record_cases():
    # Give the Linux seed a positional equivalent with explicit evaluation
    # order. The inner projection must still run the discarded live field.
    prefix = b"""
        record Reading(value:u64,live:bool,divisor:u64[1..=4]);
        fn mark(n:u64)->u64 needs{stdout}{write(n);n}
        fn show(a:Reading,b:Reading)->unit needs{stdout}{
            write("=");
            if a.live {print(a.value/a.divisor)};
            if b.live {print(b.value/b.divisor)}
        }
        fn main()->unit needs{stdout}{
            let divisor=2;
    """
    yield (prefix + b"""
            show(Reading(9,true,3,), Reading(
                live:mark(1)==1,
                divisor // a label may share a local's name
                    : divisor,
                value:Reading(live:mark(2)==0,value:mark(84),divisor:4).value,
            ))
        }""", prefix + b"""
            let outer=mark(1)==1;
            let inner=mark(2)==0;
            let r=Reading(mark(84),inner,4);
            show(Reading(9,true,3,),Reading(r.value,outer,divisor))
        }""", b"1284=3\n42\n")

    # Exercise all eight map entries, a record return and a fold update.
    rotation = b"""
        record Row(a:u64,b:u64,c:u64,d:u64,e:u64,f:u64,g:u64,h:u64);
        fn rotate(r:Row)->Row{Row(%s)}
        fn main()->unit needs{stdout}{
            let row=fold i in range(3) with x=Row(1,2,3,4,5,6,7,8){rotate(x)};
            write(row.a);write(row.b);write(row.c);write(row.d);
            write(row.e);write(row.f);write(row.g);print(row.h)
        }"""
    yield (rotation % b"h:r.a,c:r.d,g:r.h,b:r.c,e:r.f,f:r.g,d:r.e,a:r.b",
           rotation % b"r.b,r.c,r.d,r.e,r.f,r.g,r.h,r.a", b"45678123\n")
    yield (rotation % b"h:r.a,a:r.h,..if r.a==1 {r} else {Row(..r,)}",
           rotation % b"r.h,r.b,r.c,r.d,r.e,r.f,r.g,r.a", b"82345671\n")

    # Trace nested updates and a fully overridden base, then copy the
    # original in the same expression frame to catch stale field slots.
    update = b"""
        record Reading(value:u64,live:bool,divisor:u64[1..=4]);
        fn main()->unit needs{stdout}{
            let p=Reading(84,false,2);
            %s
            if q.live {print(q.value/q.divisor)};
            %s
            let copy=%s;
            print(if copy.live {0} else {copy.value/copy.divisor})
        }
        fn mark(n:u64)->u64 needs{stdout}{write(n);n}
        fn base(n:u64,r:Reading)->Reading needs{stdout}{write(n);r}
    """
    yield (update % (b"""
               let q=Reading(live:mark(1)==1,
                   value:Reading(value:mark(8),..base(2,p)).value,
                   . // the dots are separate tokens
                   . Reading(divisor:4,..base(3,p)),);
           """, b"print(Reading(live:mark(4)==0,divisor:3,value:mark(9),..base(5,p)).value);",
           b"Reading(..p)"),
           update % (b"""
               let live=mark(1)==1;
               let value=mark(8);
               let inner=base(2,p);
               let outer=base(3,p);
               let q=Reading(value,live,4);
           """, b"let flag=mark(4)==0;let n=mark(9);let unused=base(5,p);print(n);", b"p"),
           b"18232\n4959\n42\n")


def record_rejections():
    messages = {
        "unknown-field": b"unknown field", "nominal-return": b"return type mismatch",
        "above-range": b"outside declared range", "below-range": b"outside declared range",
        "unproved-range": b"outside declared range", "projection-range": b"outside declared range",
    }
    for group in ("negative", "limits"):
        for path in record_fixtures(group):
            yield path.read_bytes(), messages.get(path.parent.name)
    yield record_table(257) + b"fn main()->unit{}", b"too many records"
    yield record_fold(55), None
    yield (b"record P(x:u64,y:u64);fn f(p:P,r:result,q:P,n:u64[1..=2])->P{p}"
           b"fn main()->unit{let p=P(1,2);let q=f(p,ok(0),p,3);}", b"argument outside declared range")
    for args, message in [
        (b"1,small:2,flag:true", b"mixed record arguments"),
        (b"wide:1,2,true", b"mixed record arguments"),
        (b"flag:true,flag:false,wide:1", b"duplicate field"),
        (b"wide:1,small:2,flag:true,wide:3", b"duplicate field"),
        (b"small:2,n:1,flag:true", b"unknown field"),
        (b"flag:false", b"missing field"),
        (b"wide:1,small:2,", b"missing field"),
        # These values would pass if checked by position.
        (b"flag:1,small:2,wide:true", b"record field type mismatch"),
        (b"small:0,wide:2,flag:true", b"field outside declared range"),
        (b"small:5,wide:2,flag:true", b"field outside declared range"),
        (b"small:n,wide:2,flag:true", b"field outside declared range"),
        (b"1,..p", b"mixed record arguments"),
        (b"wide:1,2,..p", b"mixed record arguments"),
        (b"wide:1,wide:2,..p", b"duplicate field"),
        (b"missing:1,..p", b"unknown field"),
        (b"flag:1,..p", b"record field type mismatch"),
        (b"small:0,..p", b"field outside declared range"),
        (b"small:n,..p", b"field outside declared range"),
        (b"..n", b"record update base type mismatch"),
        (b"flag:true,small:1,wide:0,..q", b"record update base type mismatch"),
        (b"..p,..p", b"record update base must be last"),
        (b"..p,wide:1", b"record update base must be last"),
        (b"flag:true,..p,2", b"record update base must be last"),
        (b"wide:1,..", b"expected identifier"),
        (b"..,p", b"expected identifier"),
        (b".p", None),
    ]:
        fields = b"(wide:u64,small:u64[1..=4],flag:bool);"
        yield (b"record P" + fields + b"record Q" + fields +
               b"fn f(n:u64,p:P,q:Q)->P{P(" + args + b")}fn main()->unit{}", message)
    for snippet, message in [
        (b"fn f(a:A)->unit{a.v=2;}", b"immutable"),
        (b"fn f()->A{A()}", None),
        (b"record B(x:slice);", None),
        (b"record B(x:result);", None),
        (b"fn f(a:A)->result{ok(a)}", None),
        (b"fn f(a:A)->u64{match a{ok(n){n}err(e){e}}}", None),
        (b"fn f(a:A)->A{let n=try ok(3);a}", b"block containing try must return result"),
        (b"fn f(a:A)->A{f(a)}", b"recursive call cycle"),
        (b"fn take(a:A)->A{a}fn f(a:A)->A{take(..a)}", b"expected identifier"),
        (b"fn f(a:A)->A{A(v:0,..f(a))}", b"recursive call cycle"),
        (b"fn f()->A{A(v:0,..g())}fn g()->A needs{stdout}{print(1);A(2)}", b"missing effect"),
    ]:
        yield b"record A(v:u64);" + snippet + b"fn main()->unit{}", message


def enum_cases():
    yield (HERE / "enums.oil").read_bytes(), ENUM_OUTPUT, 0
    for src in (VARIANT_TESTS / "pass/mixed.oil", VARIANT_TESTS / "pass/wide.oil",
                HERE / "../../tests/labeled/pass/events.oil"):
        yield src.read_bytes(), src.with_suffix(".out").read_bytes(), 0

    # Vary the number of arms, not just the active tag. An effectful subject
    # must run once and only one arm may print. Reuse each arm's binding.
    for count in range(1, 9):
        tags = range(count)
        variants = ",".join(f"V{i}(u64)" for i in tags)
        calls = "".join(f"show(E.V{i}({2**64 - 1 - i},));" for i in tags)
        arms = "".join(f'E.V{i}(n){{write({i});write(" ");n}}'
                       for i in [*tags[1::2], *tags[::2]])
        yield (f'enum E{{{variants},}}fn main()->unit needs{{stdout}}{{{calls}}}'
               f'fn show(e:E)->unit needs{{stdout}}{{print(match trace(e){{{arms}}})}}'
               'fn trace(e:E)->E needs{stdout}{write(">");e}').encode(), (
                   "".join(f">{i} {2**64 - 1 - i}\n" for i in tags).encode()), 0

    # The final nominal descriptor has room for its own width and tag.
    yield (record_table(255) + b"enum Item{Value(Tag254)}"
           b"fn main()->unit needs{stdout}{match Item.Value(Tag254(42)){"
           b"Item.Value(v){print(v.v)}}}", b"42\n", 0)

    # Resolve an enum from a later file. Keep results live on either side
    # of a wide argument. A try in a middle arm exits just that arm.
    yield ((b"""
        fn read(left:result, key:Key, right:result)->result {
            match key {
                Key.Other(text){ok(len(text))}
                Key.Range(r){let x=try right; ok(wrap_add(x, r.n/r.step))}
                Key.Raw(n){let x=try left; ok(wrap_add(n,x))}
            }
        }
        fn show(key:Key, r:result)->unit needs{stdout}{
            match read(err(9223372036854775808),key,r) {
                err(n){write("err ");print(n)} ok(n){print(n)}
            }
        }
        fn main()->unit needs{stdout}{
            let key=Key.Range(Span(40,2));
            show(key,ok(22));
            show(key,err(18446744073709551615));
            show(Key.Raw(7),ok(0));
            show(Key.Other("abc"),err(0))
        }""", b"record Span(n:u16,step:u8[1..=4]);enum Key{Raw(u64),Range(Span),Other(bytes)}"),
        b"42\nerr 18446744073709551615\nerr 9223372036854775808\n3\n", 0)

    # Each arm contributes to the numeric proof, including the middle one.
    yield (b"""enum E { A(bool), B(bool), C(bool) }
        fn divisor(e:E)->u8[1..=3] {
            match e { E.C(x){3} E.A(x){1} E.B(x){2} }
        }
        fn main()->unit needs{stdout}{
            let e=fold i in range(2) with acc=E.A(true) {
                match acc { E.A(x){E.B(!x)} E.B(x){E.C(!x)} E.C(x){E.A(x)} }
            };
            print(12/divisor(e))
        }""", b"4\n", 0)


def enum_rejections():
    failures = VARIANT_TESTS / "fail"
    for row in (failures / "expected.tsv").read_bytes().splitlines():
        name, message = row.split(b"\t")
        yield (failures / name.decode()).read_bytes(), message
    yield record_table(256) + b"enum Extra{X(u64)}fn main()->unit{}", b"too many records"
    for declaration, reason in [
        ("enum e{X(u64)}", "expected uppercase enum name"),
        ("enum E{}", "empty enum"),
        ("enum E{x(u64)}", "uppercase letter"),
        ("enum E{X(u64),X(bool)}", "duplicate variant"),
        ("enum E{" + ",".join(f"V{i}(u64)" for i in range(9)) + "}", "too many variants"),
        ("enum E{X(u64)}record E(n:u64);", "duplicate record or enum"),
        ("enum E{X(u64)}fn E()->unit{}", "duplicate function"),
        ("fn f()->unit{}enum E{X(bool)}", "enum must precede functions"),
        *[(f"enum E{{X({ty})}}", "invalid variant payload type")
          for ty in ("u8", "u16", "u32", "u64[0..=18446744073709551615]")],
    ]:
        yield (declaration + "fn main()->unit{}").encode(), reason.encode()
    declarations = b"enum E{A(u64),B(bool),C(bytes)}enum F{A(u64),B(bool),C(bytes)}"
    for snippet, reason in [
        ("fn f()->E{E(1)}", "expected qualified variant"),
        ("fn f()->E{E.No(1)}", "unknown variant"),
        ("fn f()->E{E.A(1,2)}", ")"),
        ("fn f()->E{E.B(0)}", "variant payload type mismatch"),
        ("fn f()->E{F.A(1)}", "function return type mismatch"),
        ("fn f(e:E)->u64{e.A}", "field access requires a record"),
        ("fn f(e:E)->unit{match e{E.B(x){} E.B(y){} E.A(n){}}}", "duplicate match arm"),
        ("fn f(e:E)->unit{match e{E.B(x){} E.C(t){}}}", "missing match arm"),
        ("fn f(e:E)->unit{match e{E.B(x){} F.A(n){} E.C(t){}}}", "wrong enum in match"),
        ("fn f(e:E)->unit{match e{E.A(x){} E.D(n){} E.C(t){}}}", "unknown variant"),
        ("fn f(e:E)->unit{match e{E.B(x){} E.A(n){} E.C(t){} E.A(y){}}}", "duplicate match arm"),
        ("fn f(e:E)->unit{match e{E.B(x){} E.A(n){print(n)} E.C(t){}}}", "missing stdout effect"),
        ("fn f(e:E)->u64{match e{E.A(n){n} E.B(x){x} E.C(t){0}}}", "different types"),
        ("fn f(e:E)->u64{1/match e{E.A(n){1} E.B(x){0} E.C(t){2}}}", "division by zero"),
        ("fn f(e:E)->u8{match e{E.A(n){1} E.B(x){256} E.C(t){2}}}", "return outside declared range"),
        ("fn f(e:E)->E{fold i in range(2) with v=e{F.A(i)}}", "fold type changed"),
        ("fn f()->E{E.A(match f(){E.A(n){n} E.B(x){1} E.C(t){2}})}", "recursive call cycle"),
    ]:
        yield declarations + snippet.encode() + b"fn main()->unit{}", reason.encode()
    for value in (b"0", b"61", b"n"):
        yield (b"record R(s:u8[1..=60]);enum E{Timed(R)}"
               b"fn f(r:R,n:u64)->E{E.Timed(R(s:" + value + b",..r))}fn main()->unit{}",
               b"field outside declared range")


def match_guard_cases(folder):
    for path in sorted((MATCH_GUARDS / "pass").glob("*.oil")):
        yield path.read_bytes(), path.with_suffix(".out").read_bytes(), 0
    # Keep all eight guard chains open at once, with only seven local
    # words left for a seven-field payload. The generator supplies the oracle.
    matrix = runpy.run_path(str(MATCH_GUARDS / "verify.py"))["interleaved"]
    generated = folder / "interleaved.oil"
    output = matrix(generated)
    yield generated.read_bytes(), output, 0

    # The nested subject overwrites the entire value area. Both the
    # successful body and a later guard must still see the original row.
    yield (b"""record Row(x:u64,y:u64);
        enum E { Pair(Row), Number(u64) }
        fn show(e:E)->unit needs{stdout}{
            match e {
                E.Pair(p) if match E.Number(p.x) {
                    E.Number(x) { x == 0 } E.Pair(other) { false }
                } { print(p.y) }
                E.Pair(q) if q.y == 2 { print(q.x) }
                E.Number(n) if n != 0 { print(84 / n) }
                E.Pair(row) { print(row.y) }
                E.Number(n) { print(n) }
            }
        }
        fn main()->unit needs{stdout}{
            show(E.Pair(Row(0,17))); show(E.Pair(Row(9,2)));
            show(E.Pair(Row(1,42))); show(E.Number(7)); show(E.Number(0))
        }""", b"17\n9\n42\n12\n0\n", 0)

    # A loop inside a pending argument may be left from its own guards.
    # Its exits must bypass the remaining arms and target the inner loop.
    yield (b"""enum Step { Visit(u64) }
        fn main()->unit needs{native,stdout}{
            for i in range(2) {
                let reset=put_cell(0,0);
                print(wrap_add(i,if true {
                    while cell(0) < 9 {
                        let n=cell(0);
                        let advanced=put_cell(0,wrap_add(n,1));
                        match Step.Visit(n) {
                            Step.Visit(x) if x < 2 { continue }
                            Step.Visit(x) if if x == 3 { break; false } else { true } { write(x) }
                            Step.Visit(x) { print(99) }
                        };
                        write(" ")
                    };
                    cell(0)
                } else { 0 }))
            }
        }""", b"2 4\n2 5\n", 0)

    # Reuse all eight entries at local slot 63 in successive statements.
    # More than eight arms are legal even when there is only one slot left.
    tags = range(8)
    variants = ",".join(f"V{i}(u64)" for i in tags)
    padding = "".join(f"let v{i}={i};" for i in range(63))
    arms = "".join(f"E.V{i}(n) if n=={i}{{print(n)}}" for i in tags)
    arms += "".join(f"E.V{i}(m){{print(wrap_add(m,{i}))}}" for i in reversed(tags))
    yield (f"enum E{{{variants}}} fn main()->unit needs{{stdout}}{{{padding}"
           f"match E.V7(7){{{arms}}};match E.V7(8){{{arms}}}}}").encode(), b"7\n15\n", 0


def match_rejections(suite, diagnostics):
    failures = suite / "fail"
    rows = (failures / "expected.tsv").read_text().splitlines()
    assert {row.split("\t")[0] for row in rows} == {p.name for p in failures.glob("*.oil")}
    for row in rows:
        name, message = row.split("\t")
        yield (failures / name).read_bytes(), message.encode(), diagnostics.get(name, message.encode())


def match_guard_rejections():
    # The PE checker names the missing capability or the kind of binding.
    yield from match_rejections(MATCH_GUARDS, {
        "body-effect.oil": b"missing stdout effect",
        "guard-effect.oil": b"workspace requires native",
        "shadow.oil": b"duplicate or shadowed local",
    })

    for body, message in [
        ("fn f(e:E,d:u64)->unit{match e{E.A(n) if d>0{let x=10/d;}E.A(n){}};let y=10/d;}",
         b"possible division by zero"),
        ("fn f(e:E)->bool{match e{E.A(n) if false && f(e){true} E.A(n){false}}}",
         b"recursive call cycle"),
        ("fn f(e:E)->unit{match e{E.A(n) if false{break} E.A(n){}}}", b"loop control outside loop"),
        ("fn f(e:E)->unit{while true{let x=fold i in range(1) with a=0{"
         "match e{E.A(n) if true{continue; n} E.A(n){0}}};}}", b"loop control cannot cross fold"),
        ("fn f(e:E)->unit{while true{let x=1+match e{E.A(n) if true{break; 0} E.A(n){0}};}}",
         b"loop control with pending operands"),
        ("fn f(e:E)->unit{while true{let x=take(1,match e{E.A(n) if true{break; 0} E.A(n){0}});}}"
         "fn take(x:u64,y:u64)->u64{y}", b"loop control with pending operands"),
    ]:
        yield b"enum E{A(u64)}" + body.encode() + b"fn main()->unit{}", message, message
    yield (b"fn main()->unit{match ok(1){ok(n) if n>0{} ok(n){} err(e){}}}",
           b"{", b"result arms cannot have guards")


def wildcard_cases(folder, full_scope):
    for path in sorted((WILDCARDS / "pass").glob("*.oil")):
        yield path.read_bytes(), path.with_suffix(".out").read_bytes(), 0
    # Exercise zero through eight pending guard chains, including the
    # last distinct tag, which has no outstanding tag mismatch.
    path = folder / "wildcard-widths.oil"
    expected = runpy.run_path(str(WILDCARDS / "verify.py"))["widths"](path)
    yield path.read_bytes(), expected, 0

    # All three matches start at the same local count. Keep the outer
    # exits live while parsing both statement and expression matches.
    yield (b"""const Limit:u64=2*3;
        enum E{A(u64),B(bool),C(bytes)}
        fn show(e:E,x:option<u64>)->unit needs{stdout}{
            match e {
                E.A(n) if n > Limit { print(n) }
                E.B(b) if b { print(1) }
                _ {
                    match e {
                        E.A(n) if n == Limit { print(42/n) }
                        _ {
                            let item:option<u64>=match e {
                                E.C(s) if len(s)>0 { some(len(s)) }
                                _ { x }
                            };
                            match item { none{print(0)} some(v){print(v)} }
                        }
                    };
                    write("+")
                }
            };
            print(9)
        }
        fn main()->unit needs{stdout}{
            show(E.A(7),none); show(E.A(6),none); show(E.A(0),some(4));
            show(E.B(false),none); show(E.B(true),none); show(E.C("abc"),none)
        }""", b"7\n9\n7\n+9\n4\n+9\n0\n+9\n1\n9\n3\n+9\n", 0)
    yield (b"enum E{A(u64),B(bool)}fn main()->unit needs{stdout}{" + full_scope +
           b"match E.A(0){_ {match E.B(false){_ {print(x63)}}}}}", b"63\n", 0)


def wildcard_rejections(full_scope):
    yield from match_rejections(WILDCARDS, {
        "effect.oil": b"missing stdout effect",
    })
    prefix = b"enum E{A(u64)}fn main()->unit{"
    for body, message in [
        (b"let r:result<u64,bytes>=ok(1);match r{_ {}}", b"wildcard arm requires enum"),
        (b"match some(1){none{}some(n){}_ {}}", b"wildcard arm requires enum"),
        (b"match E.A(1){_more {}}", b"wrong enum in match"),
    ]:
        yield prefix + body + b"}", message, message
    # A wildcard binds nothing, but named payloads and locals still need space.
    for body in (b"E.A(n) if true{} _ {}", b"_ {let extra=1;}"):
        yield (prefix + full_scope + b"match E.A(1){" + body + b"}}",
               b"too many local slots (limit 64)", b"too many local slots (limit 64)")


def typed_result_cases():
    yield ((HERE / "typed-results.oil").read_bytes(),
           b"on\noff\ninvalid flag\ntruncated frame\nmissing flag\nmissing length\n", 0)
    for name in ("full-width", "blocks", "decoder", "readings", "switches", "wide"):
        path = TYPED_TESTS / f"pass/{name}.oil"
        yield path.read_bytes(), path.with_suffix(".out").read_bytes(), 0
    path = OPTION_TESTS / "pass/parcel.oil"
    yield path.read_bytes(), path.with_suffix(".out").read_bytes(), 0

    # Exercise both tags of every pair through a forward call and try.
    # The same payload with different tags must remain distinguishable.
    payloads = {
        "u64": ("18446744073709551615", "v", "18446744073709551615"),
        "bool": ("false", "if v {1} else {0}", "0"),
        "bytes": ('"message"', "v", "message"),
        "slice": ("packed_slice(33554425,7)", "slice_len(v)", "7"),
    }
    calls, helpers, expected = [], [], []
    for i, (success, error) in enumerate(product(payloads, repeat=2)):
        pair = f"result<{success},{error}>"
        helpers.append(f"fn pass{i}(r:{pair})->{pair}{{let value=try r;ok(value)}}")
        arms = (f'err(v){{write("err ");print({payloads[error][1]})}}'
                f'ok(v){{write("ok ");print({payloads[success][1]})}}')
        for tag, ty in (("ok", success), ("err", error)):
            value, _, output = payloads[ty]
            calls.append(f"match pass{i}({tag}({value})){{{arms}}};")
            expected.append(f"{tag} {output}\n")
    program = "fn main()->unit needs{stdout}{" + "".join(calls) + "}" + "".join(helpers)
    yield program.encode(), "".join(expected).encode(), 0

    # The inner numeric match has no constructor context. Its arms inherit
    # the annotated pair, and the inferred fold body gets its type from start.
    yield (b"""
        fn scan(count:u64)->result<slice,bytes> needs{stdout}{
            let start:result<slice,bytes>=match ok(3) {
                err(n){err("unexpected")} ok(n){(ok(packed_slice(9,n)))}
            };
            let final=fold i in range(count) with state=start {
                let view=try state;
                write(i);
                if i==1 {err("stop")} else {ok(view)}
            };
            final
        }
        fn show(r:result<slice,bytes>)->unit needs{stdout}{
            match r {ok(view){print(slice_len(view))} err(reason){print(reason)}}
        }
        fn main()->unit needs{stdout}{
            show(scan(0));show(scan(1));show(scan(4));
            let flag:result<bool,bytes>=if false {ok(false)} else {(err("done"))};
            let next:result<slice,bytes>=fold i in range(1) with s=(ok(packed_slice(0,2))) {
                let active=try flag;
                if active {s} else {err("unexpected")}
            };
            show(next)
        }""", b"3\n03\n01stop\ndone\n", 0)

    # An err slice still aliases the original workspace.
    # Propagation from the match arm must not skip the surrounding helper.
    # Evaluate a nested third argument while the middle payload and tag are live.
    yield (b"""
        fn choose(first:bool,a:result<bool,slice>,b:result<bool,slice>)->result<bool,slice>{
            if first {a} else {b}
        }
        fn inspect(input:result<bool,slice>)->u64 needs{native}{
            let output:result<bytes,slice>=match ok(1){
                err(e){ok("unused")}
                ok(n){let flag=try input;ok(if flag {"on"} else {"off"})}
            };
            match output {
                err(view){match slice_get(view,0){ok(n){n}err(e){0}}}
                ok(text){len(text)}
            }
        }
        fn last()->result<u64,bool>{
            let input:result<u64,bool>=ok(18446744073709551614);
            let n=try input;
            ok(n+1)
        }
        fn main()->unit needs{stdout,native}{
            let view=packed_slice(33554431,1);
            let failure:result<bool,slice>=err(view);
            let stored=packed_set(33554431,255);
            print(inspect(choose(true,failure,choose(false,failure,ok(false)))));
            print(inspect(choose(true,ok(true),choose(true,err(view),ok(false)))));
            match last(){ok(n){print(n)}err(b){print(0)}}
        }""", b"255\n2\n18446744073709551615\n", 0)


def typed_rejections():
    # Share the Linux diagnostic contract for scalar and nominal payloads.
    folder = TYPED_TESTS / "fail"
    messages = dict(line.split("\t") for line in (folder / "expected.tsv").read_text().splitlines())
    for case in (
        "argument-payload", "argument", "binding", "branches", "err-payload", "fold",
        "legacy-payload", "match-branches", "match-duplicate", "match-missing", "nested",
        "ok-payload", "range", "return", "try-block", "try-inferred", "try-legacy",
        "try-multiple", "try-range", "try-success", "unit", "nominal-error", "slots", "try-nominal", "wide",
    ):
        name = case + ".oil"
        yield folder / name, messages[name].encode()


def try_cases(good, bad):
    good.append((b"""
        fn read_digits(limit:u64[0..=9])->result needs{stdout,stdin,native}{
            if limit>0 {let step=9/limit; print(step)};
            let start=try if limit==0 {err(22)} else {ok(limit)};
            while read_byte()!=256 {
                match ok(start){ok(n){write(n)}err(e){print(e)}}
            };
            if start==0 {write("zero")} else {write("=")};
            ok(start)
        }
        fn main()->unit needs{stdout,stdin,native}{
            match read_digits(0){ok(n){}err(e){print(e)}};
            match read_digits(3){ok(n){print(n)}err(e){}}
        }""", [], b"22\n3\n333=3\n", 0, b"abc"))
    # Mix forward calls, range proofs and observable effects. A failed try
    # bypasses only the remaining statements of its own value block.
    good.append(((b"""
        fn main()->unit needs{stdout}{
            show(convert(err(8),ok(2)));
            show(convert(ok(84),err(9)));
            show(convert(ok(84),ok(2)));
            show(convert(ok(84),ok(0)));
            let result_value=fold i in range(3) with state=ok(5) {
                write(i); let n=try state; mark();
                let v=try if i==1 {err(7)} else {ok(n)};
                write("!"); ok(v)
            };
            show(result_value)
        }""", b"""
        fn convert(value:result,scale:result)->result needs{stdout}{
            let n=try value;
            write("in "); print(n);
            let d=try scale;
            if n>9223372036854775807 {err(2)} else {
                if d>9223372036854775807 {err(2)} else {
                    if d>0 {mark(); ok(divide(n,d))} else {write("zero "); err(1)}
                }
            }
        }
        fn divide(n:u64[0..=9223372036854775807],d:u64[1..=9223372036854775807])
                ->u64[0..=9223372036854775807]{n/d}
        fn mark()->unit needs{stdout}{write("+")}
        fn show(r:result)->unit needs{stdout}{
            let shown=match r{ok(n){write("ok ");n}err(e){write("err ");e}};
            print(shown)
        }"""), [], b"err 8\nin 84\nerr 9\nin 84\n+ok 42\nin 84\nzero err 1\n0+!1+2err 7\n", 0))
    # The first marker must leave both bytes of the next pair unread.
    good.append(((HERE / "try.oil").read_bytes(), [], b"42\nmarker\n258\nmarker\n", 0,
                 b"\x00\x2a\xff\x01\x02\x00\xff\x01"))
    # Failures leave only the innermost arm. The enclosing match still
    # observes the original payload, including both ends of the u64 range.
    good.append((b"""
        fn recover_arm(r:result,first:bool)->u64 {
            let arm=if first {let x=try r; ok(x)} else {let x=try r; err(x)};
            match arm {ok(value){value} err(code){sat_add(code,1)}}
        }
        fn invert(r:result,step:result)->result {
            let arm=match r {
                ok(a){let x=try step; ok(x)}
                err(b){let x=try step; err(x)}
            };
            match arm {ok(value){err(value)} err(code){ok(code)}}
        }
        fn show(r:result)->unit needs{stdout}{
            match r {ok(value){print(value)} err(code){write("E");print(code)}}
        }
        fn main()->unit needs{stdout}{
            print(recover_arm(err(0),true));
            print(recover_arm(err(9223372036854775808),false));
            print(recover_arm(ok(18446744073709551615),true));
            show(invert(ok(0),err(18446744073709551615))); show(invert(err(0),err(42)));
            show(invert(ok(0),ok(43))); show(invert(err(0),ok(44)))
        }""", [], b"1\n9223372036854775809\n18446744073709551615\n18446744073709551615\n42\nE43\n44\n", 0))
    # The next iteration sees the error as its accumulator. It must still
    # execute the first store, but neither failed iteration reaches the last.
    good.append((b"""
        fn main()->unit needs{native,stdout}{
            let r=fold i in range(3) with state=ok(9223372036854775808) {
                let visit=put_cell(i,1);
                let n=try state;
                let step=try if i==1 {err(n | 9223372036854775807)} else {ok(n)};
                let keep=put_cell(i,2);
                ok(step)
            };
            match r {ok(value){print(value)} err(code){write("E");print(code)}};
            print(cell(0)); print(cell(1)); print(cell(2))
        }""", [], b"E18446744073709551615\n2\n1\n1\n", 0))
    bad.extend(helper + b"fn main()->unit{}" for helper in [
        b"fn f()->result{let x=try err(1);print(x);ok(x)}",
        b"fn f()->u64 needs{stdout}{write(1) 2}",
        b"fn f()->u64 needs{stdout}{print(1);}",
        b"fn f()->u64 needs{stdout}{let x=print(1);2}",
        b"fn f()->u64 needs{stdout}{if true{write(1);false;3}else{1}}",
        b"fn f()->result needs{stdout}{let x=try err(1);write(true);ok(x)}",
        b"fn f()->u64{while false{1};0}",
        b"fn f()->u64{if true{}else{1};0}",
        b"fn f()->result{if true{let x=try ok(1);};ok(1)}",
        b"fn f()->u64{while false{let y=1;};y}",
        b"fn f()->result{let x=try 1;ok(x)}",
        b"fn f()->result{let x:u64=try ok(1);ok(x)}",
        b"fn f()->unit{let x=try err(2);}",
        b"fn f()->u64{let x=try ok(1);x}",
        b"fn f()->result{let n=if true{let x=try ok(1);x}else{0};ok(n)}",
        b"fn f()->u64{match ok(0){ok(n){n}err(e){let x=try ok(e);x}}}",
        b"fn f()->u64{fold i in range(1) with n=0{let x=try err(0);x}}",
        b"fn f(x:result)->result{let x=try x;ok(x)}",
        b"fn f()->result{let r=if true{let x=try ok(1);ok(x)}else{err(2)};ok(x)}",
        b"fn f(r:result)->result{let x=try r;ok(x+1)}",
        # An early error bypasses the narrow final expression of the arm.
        b"fn f()->u64{let t=if true{let x=try err(18446744073709551615);ok(0)}else{ok(0)};"
        b"match t{ok(v){v}err(e){e+1}}}",
        b"fn f()->result{let x=try packed_read(0,1);ok(x)}",
        b"fn f()->result{let x=try err(0);let y=read_byte();ok(x)}",
    ])


def forward_cases():
    sources = tuple((HERE / name).read_bytes() for name in ("word-count.oil", "words.oil"))
    for parts in (sources, sources[::-1]):
        yield parts, ["", "one", " two\twords ", "café 東京 🏁"], b"0\n1\n2\n3\n", 0
    # Shared functions may span fragments. Each call sees its own file,
    # even when two calls in the same body use the same spelling.
    yield (
        b"private fn f()->u64{22} fn main()->unit needs{stdout}{print(f());",
        b"print(f())} private fn f()->u64{42}",
    ), [], PRIVATE_OUTPUT, 0
    # Separate the unterminated comment from main, skip braces in strings,
    # and resolve both repeated and nested calls across the file boundaries.
    yield (
        b'fn twice(n:u64)->u64{wrap_add(next(n),next(n))} // } {',
        b'',
        b'fn main()->unit needs{stdout,native}{write("}\\"//{");'
        b'print(twice(next(3)));finish(259)}',
        b'fn finish(code:u64)->unit needs{native}{process_exit(code)}'
        b'fn next(n:u64)->u64{wrap_add(n,1)}',
    ), [], b'}"//{10\n', 3
    # Preserve the 512-helper case and cross both stack reserve thresholds.
    for count in (256, 257, 512, 513, 1024):
        yield helper_chain(count), [], b"deep 15\n", 0


def helper_chain(count, cycle=False):
    # At 1,024 helpers every parameter row is full and every extended
    # frame is live. A back edge here also needs a late source-map entry.
    params = ",".join(f"p{i}:u64" for i in range(16))
    args = ",".join(f"p{i}" for i in range(16))
    values = ",".join(map(str, range(16)))
    chain = "".join(f"fn step{i}({params})->u64{{step{i+1}({args})}}" for i in range(count - 1))
    last = f"step0({args})" if cycle else "p15"
    return (f'fn main()->unit needs{{stdout}}{{write("deep ");print(step0({values}))}}'
            f"{chain}fn step{count-1}({params})->u64{{{last}}}").encode()


def private_sources(folder):
    # Keep the native entry point. Replace callbacks and generics with
    # direct calls to two private helpers with different signatures.
    root = folder / "private"
    root.mkdir()
    shutil.copyfile(HERE / "../../tests/private-functions/main.oil", root / "main.oil")
    (root / "left.oil").write_text("""fn private(private:u64)->u64{wrap_add(private,1)}
private fn adjust(x:u64)->u64{wrap_add(x,1)}
fn left(x:u64)->u64{adjust(x)}""")
    (root / "right.oil").write_text("""use left;
const FACTOR:u64=2;
fn right(x:u64)->u64{adjust(x,FACTOR)}
private fn adjust(x:u64,k:u64)->u64{wrap_mul(x,k)}""")


def private_rejections(folder):
    # Mark the offending token in its original file, including when a
    # shared function's call and header belong to different fragments.
    entry = "fn main()->unit{}"
    hidden = "private fn f()->unit{}"
    caller = "fn main()->unit{\r\n  @f()}"
    cases = [
        (("use left; use right;\nfn main()->unit{let x=@adjust(1);}",), "unknown function"),
        ((hidden, caller), "unknown function"),
        ((caller, hidden), "unknown function"),
        ((hidden + "fn main()->unit{", "@f()}"), "unknown function"),
        ((hidden, "fn @f()->unit{}", entry), "duplicate function"),
        (("fn f()->unit{}", "private fn @f()->unit{}", entry), "duplicate function"),
        ((hidden + "private fn @f()->unit{}", entry), "duplicate function"),
        (("private fn @main()->unit{}",), "private main"),
        (("const f:u64=0;", "private fn @f()->unit{}", entry), "duplicate constant"),
        (("record F(x:u64);", "private fn @F()->unit{}", entry), "duplicate function"),
        ((hidden, "private fn f()->unit{@f()}", entry), "recursive call cycle"),
        (("private", "fn @f()->unit{}", entry), "split private function"),
        (("private fn", "@f()->unit{}", entry), "split private function"),
        (("private fn @f()->unit needs{stdout}", "{print(1)}", entry), "split private function"),
        (("private fn @f()->unit{", "}", entry), "split private function"),
    ]
    for i, (parts, message) in enumerate(cases):
        paths = [f"private/bad{i}-{j}.oil" for j in range(len(parts))]
        for path, part in zip(paths, parts):
            (folder / path).write_text(part.replace("@", ""))
        expected, = (expected_diagnostic(path, part.split("@")[0].encode(), message)
                     for path, part in zip(paths, parts) if "@" in part)
        yield paths, message, expected


def verify_private(work, seed, runners, invoke, cross_build):
    private_sources(work)
    main, left, right = ("private/" + name + ".oil" for name in ("main", "left", "right"))
    private = cross_build("private", [main])
    check_pe(private, False, helpers=5)
    assert cross_build("private-imports", [right, main, left]) == private
    # Without imports the first call can precede every helper. Compare the
    # PE bytes against an equivalent program with unique shared names.
    explicit = []
    for path in (main, right, left):
        body = re.sub(r"^use .*;\n", "", (work / path).read_text(), flags=re.M)
        name = "direct_" + Path(path).name
        (work / name).write_text(body)
        explicit.append(name)
    direct = cross_build("private-direct", explicit)
    for i, paths in enumerate(([main], [right, main, left], explicit)):
        invoke([seed, "build", *paths, "-o", f"private-linux-{i}"])
        invoke([f"./private-linux-{i}"], output=PRIVATE_OUTPUT)
    for name in explicit[1:]:
        path = work / name
        body = path.read_text().replace("private fn ", "fn ")
        path.write_text(body.replace("adjust", path.stem + "_adjust"))
    assert cross_build("private-unique", explicit) == direct
    failures = list(private_rejections(work))
    for paths, message, expected in failures:
        native = invoke([seed, "check", *paths], 2)
        assert native.rsplit(b" ", 1)[0] == message.encode(), (paths, native)
        for command in runners.values():
            for args in (["check", *paths], ["build", *paths, "-o", "invalid.exe"]):
                error = invoke([*command, *args], 2)
                assert error == expected and not (work / "invalid.exe").exists(), (paths, error, expected)
    print(f"Checked private helpers with imports, explicit inputs and {len(failures)} rejections")
    return private


def check_success(work, sources, image):
    data = b"\n".join((work / name).read_bytes() for name in sources)
    return dict(schema="oil.check.v1", ok=True, status=0, count=len(re.findall(rb"^fn ", data, re.M)),
                sourceBytes=len(data), imageBytes=len(image), reused=0, diagnostics=[])


def check_failure(path, message, before=b"", base=0, errno=None):
    issue = dict(code="io" if errno else "check", message=message, file=path,
                 byte=len(before), combinedByte=base + len(before),
                 line=before.count(b"\n") + 1, column=len(before.rsplit(b"\n", 1)[-1]) + 1)
    if errno:
        issue["errno"] = errno
    return dict(schema="oil.check.v1", ok=False, status=2, diagnostics=[issue])


def verify_check_json(work, run, command, sources, compiler, windows=False):
    def report(paths, status=2):
        result = run([*command, "check", "--json", *paths], status)
        assert not result.stderr and result.stdout.endswith(b"\n") and result.stdout.count(b"\n") == 1, result
        body = json.loads(result.stdout.decode("utf-8"))
        assert body["status"] == status and body["ok"] is (status == 0), body
        return body

    assert report(sources, 0) == check_success(work, sources, compiler)
    assert report([]) == check_failure("", "usage: oil-pe check --json files...")
    assert report(["x"] * 2049) == check_failure("", "too many source files")
    prefix, empty = "prefix.oil", "blank.oil"
    (work / prefix).write_bytes(b"// no final newline")
    (work / empty).write_bytes(b"")
    base = (work / prefix).stat().st_size + 2
    folder = "check λ 🏁"
    (work / folder).mkdir(exist_ok=True)
    directory = folder + ("\\" if windows else "/")
    path = directory + "bad input.oil"
    paths = [prefix, empty, path]
    before = '// café\r\nfn main()->unit{let text="λ"; print'.encode()
    (work / folder / "bad input.oil").write_bytes(before + b"(0)}")
    assert report(paths) == check_failure(path, "missing stdout effect", before, base)
    plain = run([*command, "check", *paths], 2)
    assert not plain.stdout and plain.stderr == expected_diagnostic(path, before, "missing stdout effect"), plain
    before = b"const N:u64=2;\r\nfn main()->unit{let a:[u64;N]=[1,2];let n=a["
    (work / folder / "bad input.oil").write_bytes(before + b"N];}")
    assert report(paths) == check_failure(path, "array index out of bounds", before, base)
    (work / folder / "bad input.oil").write_bytes(before + b"N-1];}")
    run([*command, "build", *paths, "-o", "array.exe"])
    image = work / "array.exe"
    assert report(paths, 0) == check_success(work, [prefix, empty, folder + "/bad input.oil"], image.read_bytes())
    image.unlink()
    (work / folder / "bad input.oil").write_bytes(b" " * SOURCE_LIMIT)
    assert report(paths) == check_failure(path, "source read error", base=base, errno=27)

    # A dependency is located in discovery order even though it is checked first.
    root = directory + "root.oil"
    child = directory + "dep.oil"
    source = b"use dep; fn main()->unit{}"
    (work / folder / "root.oil").write_bytes(source)
    (work / folder / "dep.oil").write_bytes(b"//\n\0")
    assert report([root]) == check_failure(child, "NUL in source", b"//\n", len(source) + 1)
    (work / folder / "dep.oil").unlink()
    assert report([root]) == check_failure(child, "source read error", base=len(source) + 1, errno=2)

    # Invalid Win32 filenames still arrive via the command line. Expand
    # past the plain diagnostic's 5,000-byte buffer without truncating JSON.
    odd = 'missing "\\\t\r\n\x03 λ 🏁.oil'
    long_path = "\x03" * 900 + odd
    error = report([prefix, empty, long_path])
    errno = error["diagnostics"][0]["errno"]
    assert errno and error == check_failure(long_path, "source read error", base=base, errno=errno)
    if not windows:
        assert report([b"raw-\xff\xed\xa0\x80"]) == check_failure("raw-" + "\ufffd" * 4, "source read error", errno=2)
        # A real Unix filename can include every character escaped above.
        (work / odd).write_bytes(b"//\0")
        assert report([odd]) == check_failure(odd, "NUL in source", b"//")
        (work / odd).unlink()
    # The flag only has meaning immediately after check.
    (work / "--json").write_bytes(b"fn main()->unit{}")
    plain = run([*command, "check", prefix, "--json"])
    assert not plain.stdout and not plain.stderr, plain
    built = run([*command, "build", "--json", "-o", "flag.exe"])
    assert not built.stdout and not built.stderr and (work / "flag.exe").read_bytes().startswith(b"MZ"), built
    (work / "flag.exe").unlink()
    print(f"Checked oil-pe JSON and plain diagnostics with {Path(command[-1]).name}")


def run_wine(command, folder, env, data):
    # A Wine service can keep an inherited stderr pipe open after the
    # tested process exits. Retain its diagnostics in a private file and
    # exercise the original stdin/stdout pipes for every program.
    with tempfile.TemporaryFile(dir=folder) as errors:
        result = subprocess.run(command, cwd=folder, env=env, input=data,
                                stdout=subprocess.PIPE, stderr=errors, timeout=60)
        errors.seek(0)
        result.stderr = errors.read().removeprefix(b"ntsync: up and running.\n")
        return result


def verify_rebuild(folder, runners, host, wine, env, sources):
    """Use relative paths on both hosts, including non-ASCII paths under Wine."""
    work = folder / "rebuild"
    work.mkdir()
    words = ["word-count.oil", "words.oil"]
    for name in [*sources, *words, "host-io.oil", "narrow.oil", "enums.oil", "options.oil"]:
        shutil.copyfile(HERE / name, work / name)
    shutil.copyfile(GUARD_TRACE, work / "guards.oil")
    shutil.copyfile(WILDCARD_TRACE, work / "wildcards.oil")
    shutil.copyfile(SIGNED_TESTS / "temperature.oil", work / "temperature.oil")
    shutil.copyfile(SIGNED_NARROW / "samples.oil", work / "samples.oil")
    for name in PORTABLE_OPTIONS:
        shutil.copyfile(PORTABLE / f"{name}.oil", work / f"{name}.oil")
    shutil.copytree(CONST_TESTS / "protocol", work / "protocol")
    shutil.copytree(GENERIC_IMPORTS, work / "generic-imports")

    def run(command, status=0, data=b""):
        if command[0] == wine:
            result = run_wine(command, work, env, data)
        else:
            result = subprocess.run(command, cwd=work, env=env, input=data,
                                    capture_output=True, timeout=60)
        assert result.returncode == status, result
        return result

    def invoke(command, status=0, data=b"", output=b""):
        result = run(command, status, data)
        assert result.stdout == output, result
        return result.stderr

    def cross_build(name, paths):
        images = []
        for arch, command in runners.items():
            image = f"{name}-{arch}.exe"
            invoke([*command, "check", *paths])
            invoke([*command, "build", *paths, "-o", image])
            images.append((work / image).read_bytes())
            assert images[-1] == images[0], (name, arch)
        (work / (name + ".exe")).write_bytes(images[0])
        return images[0]

    compiler = cross_build("oil-pe", sources)
    for command in runners.values():
        verify_check_json(work, run, command, sources, compiler)
    # Compile the unmodified bootstrap source. This PE runs on Windows
    # and emits Linux ELF, independently of the PE generator's own rebuild.
    shutil.copyfile(HERE / "../../oil.oil", work / "oil.oil")
    linux_compiler = cross_build("oil-linux", ["oil.oil"])
    linux_helpers = len(re.findall(rb"^fn ", (work / "oil.oil").read_bytes(), re.M)) - 1
    # The checked-in seeds can predate syntax supported by oil.oil.
    bootstrap = HERE.parents[1] / "seeds" / ("oil-linux-" + host)
    for arch in ("x64", "arm64"):
        invoke([bootstrap, "build", "oil.oil", "-o", f"linux-{arch}.bin", "--target", f"linux-{arch}"])
    seed = work / f"linux-{host}.bin"
    count = cross_build("count", words)
    io = cross_build("host-io", ["host-io.oil"])
    narrow = cross_build("narrow", ["narrow.oil"])
    temperature = cross_build("temperature", ["temperature.oil"])
    samples = cross_build("samples", ["samples.oil"])
    enums = cross_build("enums", ["enums.oil"])
    guards = cross_build("guards", ["guards.oil"])
    wildcards = cross_build("wildcards", ["wildcards.oil"])
    options = cross_build("options", ["options.oil"])
    option_records = {name: cross_build(name, [f"{name}.oil"]) for name in PORTABLE_OPTIONS}
    shutil.copyfile(HERE / "routes.oil", work / "routes.oil")
    record_arrays = {}
    for name, program, output, record_words in array_record_cases():
        (work / f"{name}.oil").write_bytes(program)
        image = cross_build(name, [f"{name}.oil"])
        helpers = program.count(b"fn ") - 1
        if name == "route":
            helpers += (work / "routes.oil").read_bytes().count(b"fn ")
        check_pe(image, False, helpers=helpers, extended=True, value_words=16 if record_words > 8 else 8)
        if b"record Row<T>" in program:
            check_record_copy(image, record_words)
            explicit = program.replace(b"Row<T>", b"Row").replace(b"Row<u64>", b"Row")
            (work / f"{name}-plain.oil").write_bytes(explicit.replace(b"option<T>", b"option<u64>"))
            assert cross_build(name + "-plain", [f"{name}-plain.oil"]) == image
        record_arrays[name] = image, output
    print(f"Checked {len(record_arrays)} array record programs, widths 7..16 and concrete-equivalent PE bytes")
    root, units = "protocol/main.oil", "protocol/units.oil"
    protocol = cross_build("protocol", [root])
    check_pe(protocol, False, helpers=3, extended=True)
    for i, paths in enumerate(([root, units], [units, root])):
        assert cross_build(f"protocol-{i}", paths) == protocol
    invoke([seed, "build", root, "-o", "protocol-linux"])
    invoke(["./protocol-linux"], output=PROTOCOL_OUTPUT)
    private = verify_private(work, seed, runners, invoke, cross_build)
    imported = cross_build("generic-imports", ["generic-imports/main.oil"])
    invoke([seed, "build", "generic-imports/main.oil", "-o", "generic-linux"])
    invoke(["./generic-linux"], output=GENERIC_OUTPUT)
    # Exercise the full file and constant tables together, with every
    # dependency active at once. The final read must lower to one literal.
    (work / "chain").mkdir()
    for i in range(2048):
        prefix = f"use c{i-1};const C{i}:u64=C{i-1}+1;" if i else "const C0:u64=1;"
        entry = "fn main()->unit needs{stdout}{print(C2047)}" if i == 2047 else ""
        (work / f"chain/c{i}.oil").write_text(prefix + entry)
    chain = cross_build("chain", ["chain/c2047.oil"])
    (work / "literal.oil").write_text("fn main()->unit needs{stdout}{print(2048)}")
    assert cross_build("literal", ["literal.oil"]) == chain
    invoke([seed, "build", "chain/c2047.oil", "-o", "chain-linux"])
    invoke(["./chain-linux"], output=b"2048\n")
    for path in sorted((RECORD_TESTS / "positive/imports").glob("*/main.oil")):
        name = "records-" + path.parent.name
        cross_build(name, [path])
        invoke([seed, "build", path, "-o", name])
        invoke(["./" + name], output=path.with_name("stdout").read_bytes())
    helpers = sum(len(re.findall(rb"^fn ", (work / name).read_bytes(), re.M)) for name in sources) - 1
    host_features = dict(uses_args=True, cells=True, redirect=True, snapshots=True)
    damaged = reject_damaged(compiler, uses_stdin=False, helpers=helpers, extended=True,
                             output_page=False, file_read=True, file_info=True, **host_features)
    damaged += reject_damaged(linux_compiler, uses_stdin=True, helpers=linux_helpers, extended=True,
                              output_page=False, redirect_input=True, file_info=True, **host_features)
    damaged += reject_damaged(io, uses_stdin=True, helpers=4, extended=False, output_page=True,
                              file_read=True, redirect_input=True, file_info=True, **host_features)
    damaged += reject_damaged(enums, False, False, 1, False, False, True, enum_dispatch=True)
    check_pe(narrow, False, helpers=4, extended=True)
    check_pe(temperature, False, helpers=3, extended=True)
    check_pe(samples, False, helpers=3, extended=True)
    check_pe(count, True, helpers=2)
    print(f"Generated Windows x64 oil-pe.exe on {', '.join(runners)} "
          f"({len(compiler)} bytes, SHA-256 {hashlib.sha256(compiler).hexdigest()})")

    print(f"Generated oil-linux.exe from oil.oil on {', '.join(runners)} "
          f"({linux_helpers} helpers, {len(linux_compiler)} bytes, "
          f"SHA-256 {hashlib.sha256(linux_compiler).hexdigest()})")

    # Compare both runtimes on a multi-page binary transfer, including
    # helper redirects, prefetched stdin, stable strings and fault on stderr.
    pattern = bytes(range(256)) * 16 + b"\0"
    data, empty = "données 🏁.bin", "empty file"
    (work / data).write_bytes(pattern)
    (work / empty).touch()

    def host_io(command, platform):
        binary, log = f"{platform} copy.bin", f"{platform} text.log"
        error = invoke([*command, data, empty, binary, log], 2, b"ABC", b"ZB\nAB\n")
        assert error == b"AB 18446744073709551615\n", error
        assert (work / binary).read_bytes() == pattern
        assert (work / log).read_bytes() == b"42\n"

    invoke([seed, "build", "host-io.oil", "-o", "host-io"])
    host_io(["./host-io"], "linux")
    if not wine:
        PORTABLE_04["verify"](work, runners, run, None, check_pe)
        print("SKIP Windows self-rebuild (set WINE)")
        return damaged

    # Each rejection starts a fresh process. Keep the private server alive
    # across native and emulated checks so the next Wine command cannot
    # race normal idle shutdown on a loaded host. The final -w still waits
    # for this prefix alone, and every guest command runs exactly once.
    server = Path(shutil.which(wine)).with_name("wineserver")
    if server.is_file():
        Path(env["WINEPREFIX"]).mkdir(mode=0o700)
        subprocess.run([server, "-p10"], env=env, cwd=work, check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, timeout=30)

    # The first Wine invocation also initializes the temporary prefix.
    # Both rebuilds use only PE programs and the original source files.
    invoke([wine, "oil-pe.exe", "check", *sources])
    previous = "oil-pe.exe"
    for image in ("second stage.exe", "third stage.exe"):
        invoke([wine, previous, "build", *sources, "-o", image])
        assert (work / image).read_bytes() == compiler, image
        previous = image
    rebuilt = [wine, previous]
    verify_check_json(work, run, rebuilt, sources, compiler, windows=True)
    PORTABLE_04["verify"](work, runners, run, rebuilt, check_pe)
    invoke([*rebuilt, "build", "oil.oil", "-o", "rebuilt-linux.exe"])
    assert (work / "rebuilt-linux.exe").read_bytes() == linux_compiler
    cross = [wine, "rebuilt-linux.exe"]
    invoke(cross, data=(work / "oil.oil").read_bytes(), output=(work / "linux-x64.bin").read_bytes())
    for arch in ("x64", "arm64"):
        image = f"via-wine-{arch}"
        invoke([*cross, "build", "oil.oil", "-o", image, "--target", f"linux-{arch}"])
        assert (work / image).read_bytes() == (work / f"linux-{arch}.bin").read_bytes(), image
    # Real sibling imports exercise file_info and successful input changes.
    # Compare source maps as well as the output of the Linux code generator.
    for name, command in (("native", [seed]), ("pe", cross)):
        invoke([*command, "build", "--map", name + ".map", root, "-o", name + ".elf",
                "--target", "linux-x64"])
    for ext in ("map", "elf"):
        assert (work / ("native." + ext)).read_bytes() == (work / ("pe." + ext)).read_bytes()
    (work / "missing-import.oil").write_text("use absent; fn main()->unit{}")
    for path in ("absent.oil", "missing-import.oil"):
        args = ["check", "--json", path]
        expected = subprocess.run([seed, *args], cwd=work, capture_output=True, timeout=15)
        assert expected.returncode == 2 and b'"errno":2' in expected.stdout
        assert invoke([*cross, *args], 2, output=expected.stdout) == expected.stderr
    print("Wine-built PE compiler reproduced both Linux compilers, an imported ELF, map and diagnostics")
    program = "compter café.exe"
    invoke([*rebuilt, "build", *words, "-o", program])
    assert (work / program).read_bytes() == count
    invoke([wine, program, "two words", "", "café"], output=b"2\n0\n1\n")
    invoke([*rebuilt, "build", "host-io.oil", "-o", "io.exe"])
    assert (work / "io.exe").read_bytes() == io
    host_io([wine, "io.exe"], "windows")
    for name, expected in (("narrow", narrow), ("temperature", temperature), ("samples", samples),
                           ("enums", enums),
                           ("guards", guards), ("wildcards", wildcards), ("options", options),
                           *option_records.items()):
        image = f"rebuilt-{name}.exe"
        invoke([*rebuilt, "build", name + ".oil", "-o", image])
        assert (work / image).read_bytes() == expected
    invoke([wine, "rebuilt-temperature.exe"], output=b"-15\n5\n20\n-500\n500\n-9223372036854775807\n9223372036854775806\n")
    invoke([wine, "rebuilt-samples.exe"], output=b"-32768\n32767\n-1\n-2147483647\n2147483647\n7\n")
    invoke([wine, "rebuilt-enums.exe"], output=ENUM_OUTPUT)
    invoke([wine, "rebuilt-guards.exe"], output=GUARD_TRACE.with_suffix(".out").read_bytes())
    invoke([wine, "rebuilt-wildcards.exe"], output=WILDCARD_TRACE.with_suffix(".out").read_bytes())
    invoke([wine, "rebuilt-options.exe"], output=OPTION_OUTPUT)
    for name, output in PORTABLE_OPTIONS.items():
        invoke([wine, f"rebuilt-{name}.exe"], output=output)
    for name, (image, output) in record_arrays.items():
        invoke([*rebuilt, "build", name + ".oil", "-o", f"rebuilt-{name}.exe"])
        assert (work / f"rebuilt-{name}.exe").read_bytes() == image
        invoke([wine, f"rebuilt-{name}.exe"], output=output)
    for name, image, output in (("protocol", protocol, PROTOCOL_OUTPUT), ("private", private, PRIVATE_OUTPUT),
                                ("generic-imports", imported, GENERIC_OUTPUT)):
        invoke([*rebuilt, "build", fr"{name}\main.oil", "-o", f"rebuilt-{name}.exe"])
        assert (work / f"rebuilt-{name}.exe").read_bytes() == image
        invoke([wine, f"rebuilt-{name}.exe"], output=output)
    invoke([*rebuilt, "build", "chain/c2047.oil", "-o", "rebuilt-chain.exe"])
    assert (work / "rebuilt-chain.exe").read_bytes() == chain
    invoke([wine, "rebuilt-chain.exe"], output=b"2048\n")
    for path in sorted((RECORD_TESTS / "positive/imports").glob("*/main.oil")):
        invoke([wine, "records-" + path.parent.name + ".exe"], output=path.with_name("stdout").read_bytes())
    (work / "protocol/invalid.oil").write_text("// λ\nconst N:u64=2;\nconst Z:u64=N-3;")
    (work / "protocol/caller.oil").write_text("use invalid; fn main()->unit{}")
    for cmd in (["check", "protocol/caller.oil"], ["build", "protocol/caller.oil", "-o", "invalid.exe"]):
        assert invoke([*rebuilt, *cmd], 2) == b"protocol/invalid.oil:3:14: possible underflow at byte 34\n"
        assert not (work / "invalid.exe").exists()

    # Fail a different build onto an existing file, an existing alias,
    # a dangling link, and a device. No truncation, following or creation.
    (work / "alias").symlink_to(program)
    (work / "dangling").symlink_to("uncreated")
    for target in (program, "alias", "dangling", "NUL"):
        invoke([*rebuilt, "build", "host-io.oil", "-o", target], 2)
        assert (work / program).read_bytes() == count and not (work / "uncreated").exists()
    assert (work / "alias").is_symlink() and (work / "dangling").is_symlink()

    # Non-UTF-8 bytes are valid in an Oil string, but Win32 path conversion
    # must fail instead of silently opening a name with replacement characters.
    (work / "invalid-path.oil").write_bytes(
        b'fn main()->unit needs{native,fs,stdout}{let x=put_cell(0,255);'
        b'let path=bytes_from_cells(0,1);match file_read(path,0,1){'
        b'ok(n){print(n)}err(e){print(e)}};match file_info(path,0,false){'
        b'ok(n){print(n)}err(e){print(e)}};match redirect_input(path){'
        b'ok(n){print(n)}err(e){print(e)}};let y=redirect(path,1);print(3)}')
    invoke([*rebuilt, "build", "invalid-path.oil", "-o", "invalid-path.exe"])
    invoke([wine, "invalid-path.exe"], 2, output=b"22\n22\n22\n")
    assert not (work / "\ufffd").exists()

    # Match byte positions and stderr exactly, including later files,
    # the separator at the source limit, and missing inputs.
    part = "partie 🏁.oil"
    main = "entrée.oil"
    (work / main).write_bytes(b"fn main()->unit{} // no LF")
    reference = next(iter(runners.values()))
    for contents, reason in [(None, b"source read errno 2"),
                             (b"fn f()->unit{\r\n  print(0)}", b"missing stdout effect"),
                             (b"fn f(x:i64)->i64{\r\n  x%-1}", b"possible i64 overflow"),
                             (b"fn f(x:i8[\r\n  -129..=1])->i8{x}", b"integer bound exceeds type"),
                             (b"enum E{A(u64),B(bool)}\nfn f(e:E)->u64{match e{E.A(n){n}}}",
                              b"missing match arm"),
                             (b"enum E{A(u64)}\nfn f(e:E)->u64{match e{E.A(n) if n{1} E.A(n){0}}}",
                              b"expected bool"),
                             (b"enum E{A(u64)}\nfn f(e:E)->u64{match e{_ {1} E.A(n){n}}}",
                              b"wildcard arm must be last"),
                             (b"fn f()->option<bool>{\r\n  match some(7){none(n){none}some(x){some(true)}}}",
                              b"none takes no payload"),
                             (b"record R(n:u8);enum E{V(R)}\nfn f()->E{E.V(R(256))}",
                              b"field outside declared range"),
                             (b"record R(x:option<u64>,y:option<bool>);\nfn f(r:R)->R{R(x:r.y,..r)}",
                              b"record field type mismatch"),
                             (b"record R<T>(x:option<T>);\nfn f(r:R<bool>)->R<bool>{R(x:some(1),..r)}",
                              b"record update base type mismatch"),
                             (b"// \0", b"NUL in source"),
                             (b" " * SOURCE_LIMIT, b"source read errno 27")]:
        if contents is not None:
            (work / part).write_bytes(contents)
        paths = [main, part]
        expected = invoke([*reference, "check", *paths], 2)
        assert expected.startswith(part.encode()) and reason in expected, expected
        assert invoke([*rebuilt, "check", *paths], 2) == expected
        assert invoke([*rebuilt, "build", *paths, "-o", "invalid.exe"], 2) == expected
        assert not (work / "invalid.exe").exists()
    (work / main).write_bytes(b"fn main()->unit{}".ljust(SOURCE_LIMIT - 1))
    (work / part).write_bytes(b"")
    invoke([*rebuilt, "check", main, part])
    print("Two byte-identical Windows x64 self-rebuilds, signed and narrow integers, guarded enums, "
          "wildcards, options, generic records, constants, private helpers, word counter and host I/O passed under Wine")
    return damaged


def write_bundle(folder, cases, sources, proofs, proof_errors, programs, array_errors, generic_errors,
                 option_errors, option_array_errors, array_record_errors):
    """Replay the portable cases with just cmd.exe and Windows file comparison."""
    compare = PORTABLE_04["compare"]
    commands = [
        "@echo off",
        "setlocal EnableExtensions DisableDelayedExpansion",
        "set errorlevel=",
        'pushd "%~dp0" || exit /b 1',
        "mkdir actual || exit /b 1",
        *PORTABLE_04["bundle_comparator"](folder),
    ]
    for name in [*sources, "oil-pe.exe", "count.exe", "word-count.oil", "words.oil",
                 "temperature.oil", "samples.oil", "guards.oil", "wildcards.oil", "protocol.exe", "private.exe",
                 "oil.oil", "oil-linux.exe", "linux-x64.bin", "linux-arm64.bin"]:
        shutil.copyfile(folder.parent / "rebuild" / name, folder / name)
    shutil.copytree(CONST_TESTS / "protocol", folder / "protocol")
    shutil.copytree(GENERIC_IMPORTS, folder / "generic-imports")
    shutil.copyfile(folder.parent / "rebuild/generic-imports.exe", folder / "generic-imports.exe")
    (folder / "generic-imports.bin").write_bytes(GENERIC_OUTPUT)
    (folder / "protocol.bin").write_bytes(PROTOCOL_OUTPUT)
    private_sources(folder)
    (folder / "private.bin").write_bytes(PRIVATE_OUTPUT)
    (folder / "count.bin").write_bytes(b"2\n0\n1\n")
    inputs = " ".join(sources)
    commands.extend([
        "set test=oil-pe",
        fr".\oil-pe.exe check {inputs}",
        'if not "%errorlevel%"=="0" goto failed',
        fr".\oil-pe.exe build {inputs} -o actual\stage2.exe",
        'if not "%errorlevel%"=="0" goto failed',
        *compare("oil-pe.exe", r"actual\stage2.exe"),
        fr".\actual\stage2.exe build {inputs} -o actual\stage3.exe",
        'if not "%errorlevel%"=="0" goto failed',
        *compare("oil-pe.exe", r"actual\stage3.exe"),
    ])
    before = b"fn main()->unit {\r\n  print"
    (folder / "check-error.oil").write_bytes(before + b"(0)}")
    bad = r".\check-error.oil"
    for name, paths, expected in (
            ("success", inputs, check_success(folder, sources, (folder / "oil-pe.exe").read_bytes())),
            ("failure", bad, check_failure(bad, "missing stdout effect", before))):
        (folder / f"check-{name}.bin").write_bytes(json.dumps(expected, separators=(",", ":")).encode() + b"\n")
        commands.extend([
            f"set test=check --json {name}",
            fr".\actual\stage3.exe check --json {paths} >actual\output.bin 2>&1",
            f'if not "%errorlevel%"=="{expected["status"]}" goto failed',
            *compare(f"check-{name}.bin", r"actual\output.bin"),
        ])
    commands.extend([
        "set test=oil-linux",
        r".\actual\stage3.exe build oil.oil -o actual\oil-linux.exe",
        'if not "%errorlevel%"=="0" goto failed',
        *compare("oil-linux.exe", r"actual\oil-linux.exe"),
    ])
    for arch in ("x64", "arm64"):
        commands.extend([
            f"set test=linux-{arch}",
            fr".\actual\oil-linux.exe build oil.oil -o actual\linux-{arch}.bin --target linux-{arch}",
            'if not "%errorlevel%"=="0" goto failed',
            *compare(f"linux-{arch}.bin", fr"actual\linux-{arch}.bin"),
            fr"del actual\linux-{arch}.bin",
        ])
    commands.append(r"del actual\oil-linux.exe")
    PORTABLE_04["bundle"](folder, cases, programs, commands)
    for program in proofs:
        write_proof(folder, program)
    # The private array_with helper is visible only in its own module.
    shutil.copyfile(folder.parent / "owner.oil", folder / "owner.oil")
    shutil.copyfile(HERE / "routes.oil", folder / "routes.oil")
    for name, program, output, _ in array_record_cases():
        programs[name] = program, output
        cases.append((name, (folder.parent / f"rebuild/{name}.exe").read_bytes(), b"", output, 0))
    for name, (program, _) in programs.items():
        (folder / f"{name}.oil").write_bytes(program)
    for name in ("temperature", "samples", "enums", "guards", "wildcards", "options", "differences", *PORTABLE_OPTIONS,
                 *programs, *(p.name for p in proofs)):
        commands.extend([
            f"set test={name}",
            fr".\actual\stage3.exe build {name}.oil -o actual\{name}.exe",
            'if not "%errorlevel%"=="0" goto failed',
            *compare(f"{name}.exe", fr"actual\{name}.exe"),
            fr"del actual\{name}.exe",
        ])
    # Recheck failures on stage three. Compare the entire diagnostic
    # stream once, including offsets and file names for multi-file cases.
    errors = bytearray()
    standalone = [(marked, message) for marked, message, caller in proof_errors if not caller]
    failures = [(paths, error) for paths, _, error in private_rejections(folder)]
    private_count = len(failures)
    for i, (marked, message) in enumerate(standalone + array_errors + generic_errors + option_errors):
        name = f"invalid-{i}.oil"
        before, after = marked.encode().split(b"@")
        (folder / name).write_bytes(before + after)
        failures.append(([name], expected_diagnostic(name, before, message)))
    # Replay both diagnostic formats on stage three. Check the JSON byte
    # offsets against the same source markers as the plain build errors.
    reports = bytearray()
    for i, (marked, message) in enumerate(option_array_errors + array_record_errors):
        name = f"invalid-option-array-{i}.oil"
        before, after = marked.encode().split(b"@")
        (folder / name).write_bytes(before + after)
        failures.append(([name], expected_diagnostic(name, before, message)))
        reports.extend(json.dumps(check_failure(name, message, before), separators=(",", ":")).encode() + b"\n")
        commands.extend([
            f"set test=check --json {name}",
            fr".\actual\stage3.exe check --json {name} >>actual\reports.bin 2>&1",
            'if not "%errorlevel%"=="2" goto failed',
        ])
    (folder / "reports.bin").write_bytes(reports)
    # Wine's fc.exe can ignore CRLF changes even for .bin files.
    commands.extend([
        "set test=option array and array record JSON diagnostics",
        fr'for %%F in (actual\reports.bin) do if not "%%~zF"=="{len(reports)}" goto failed',
        *compare("reports.bin", r"actual\reports.bin"),
        r"del actual\reports.bin",
    ])
    for paths, expected in failures:
        errors.extend(expected)
        names = " ".join(paths)
        commands.extend([
            f"set test=reject {names}",
            fr".\actual\stage3.exe build {names} -o actual\invalid.exe >>actual\errors.bin 2>&1",
            'if not "%errorlevel%"=="2" goto failed',
            r"if exist actual\invalid.exe goto failed",
        ])
    (folder / "errors.bin").write_bytes(errors)
    commands.extend([
        "set test=private, unsigned, array, generic and option result diagnostics",
        fr'for %%F in (actual\errors.bin) do if not "%%~zF"=="{len(errors)}" goto failed',
        *compare("errors.bin", r"actual\errors.bin"),
        r"del actual\errors.bin",
        f"echo Checked {private_count} private, {len(standalone)} unsigned, "
        f"{len(array_errors)} array, {len(option_array_errors)} option array, "
        f"{len(array_record_errors)} array record, {len(generic_errors)} generic and "
        f"{len(option_errors)} option result rejections with stage three",
    ])
    for name in ("protocol", "private", "generic-imports"):
        commands.extend([
            f"set test={name}",
            fr".\actual\stage3.exe build {name}\main.oil -o actual\{name}.exe",
            'if not "%errorlevel%"=="0" goto failed',
            *compare(f"{name}.exe", fr"actual\{name}.exe"),
            fr".\actual\{name}.exe >actual\output.bin",
            'if not "%errorlevel%"=="0" goto failed',
            *compare(f"{name}.bin", r"actual\output.bin"),
            fr"del actual\{name}.exe",
        ])
    commands.extend([
        "set test=count",
        r".\actual\stage3.exe build word-count.oil words.oil -o actual\count.exe",
        'if not "%errorlevel%"=="0" goto failed',
        r".\actual\stage3.exe build records.oil -o actual\count.exe",
        'if not "%errorlevel%"=="2" goto failed',
        *compare("count.exe", r"actual\count.exe"),
        r'.\actual\count.exe "two words" "" three >actual\output.bin',
        'if not "%errorlevel%"=="0" goto failed',
        *compare("count.bin", r"actual\output.bin"),
        r"del actual\stage2.exe actual\stage3.exe actual\count.exe",
    ])
    for name, image, data, output, status in cases:
        # Keep quoting deterministic across cmd.exe versions and code pages.
        # Only this fixed ASCII input is part of the command source.
        args = ' "" "two words"' if name == "quoted-args" else ""
        (folder / (name + ".exe")).write_bytes(image)
        (folder / (name + ".in")).write_bytes(data)
        (folder / (name + ".bin")).write_bytes(output)
        # Preserve arbitrary input and output bytes through redirection.
        commands.extend([
            f"set test={name}",
            fr".\{name}.exe{args} <{name}.in >actual\output.bin",
            f'if not "%errorlevel%"=="{status}" goto failed',
            *compare(f"{name}.bin", r"actual\output.bin"),
        ])
    commands.extend([
        r"del actual\output.bin",
        "rmdir actual",
        "popd",
        f"echo Passed {len(cases)} Windows x64 cases",
        "exit /b 0",
        ":failed",
        r"echo Failed %test%. Check the exit status and files in actual.",
        "popd",
        "exit /b 1",
    ])
    (folder / "verify.cmd").write_bytes(("\r\n".join(commands) + "\r\n").encode("ascii"))
    for name in ("wide-results.oil", "typed-results.oil", "narrow.oil", "enums.oil", "options.oil", "differences.oil"):
        shutil.copyfile(HERE / name, folder / name)
    shutil.copyfile(PORTABLE_RECORDS, folder / "records.oil")
    for name in PORTABLE_OPTIONS:
        shutil.copyfile(PORTABLE / f"{name}.oil", folder / f"{name}.oil")
    shutil.copyfile(HERE / "args.oil", folder / "quoted-args.oil")


def run(folder, host, sources):
    runners = {host: [folder / ("pe-" + host)]}
    if host == "x64" and os.getenv("QEMU_AARCH64"):
        runners["arm64"] = [os.environ["QEMU_AARCH64"], folder / "pe-arm64"]
    wine = os.getenv("WINE") or shutil.which("wine")
    env = {**os.environ, "WINEPREFIX": str(folder / "wine"), "WINEDEBUG": "-all",
           "WINEDLLOVERRIDES": "winemenubuilder.exe=d"}
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    full_scope = b"".join(f"let x{i}={i};".encode() for i in range(64))
    narrow = (HERE / "narrow.oil").read_bytes()
    maximum = (1 << 32) - 1
    values = [255 + 65535 + maximum, 65535 + maximum, maximum // 7, maximum**2, 255]
    constants = runpy.run_path(str(CONST_TESTS / "verify.py"))
    folding = runpy.run_path(str(FOLDING_TESTS / "cases.py"))
    proofs = unsigned_proofs(folding)
    option_fields = runpy.run_path(str(RECORD_OPTIONS / "cases.py"))
    signed, signed_failures, explicit_sources = signed_cases()
    generic = generic_cases(folder, explicit_sources)
    array_tests = runpy.run_path(str(ARRAY_TESTS / "verify.py"))
    update_tests = runpy.run_path(str(ARRAY_WITH_TESTS / "verify.py"))
    checked_arrays = {**array_read_cases(), **array_set_cases()}
    arrays = array_cases(array_tests)
    arrays.update(array_update_cases(folder, update_tests))
    arrays.update(checked_arrays)
    arrays.update(array_read_overrides())
    arrays.update(array_set_overrides())
    option_arrays = option_array_cases()
    arrays.update(option_arrays)
    option_array_errors = [(marked if "fn main" in marked else marked + "fn main()->unit{}", message)
                           for marked, message in option_array_rejections()]
    array_errors = list(array_rejections(array_tests, update_tests))
    for kind in ("u64", "bool", "bytes"):
        program = option_arrays[f"option-array-{kind}"][0]
        literal = re.sub(rb"\((\d)\+4\)%4", rb"\1", program)
        explicit_sources[program] = re.sub(rb"1\+(\d)-1", rb"\1", literal)
    explicit_sources[arrays["arrays"][0]] = array_tests["matrix"](True)[0].encode()
    explicit_sources[arrays["array-with-computed"][0]] = arrays["array-with-literal"][0]
    # Exactly 300,000 literal bytes including the initial LF and both
    # terminators. The first print takes four operations, the conditional
    # takes three and each skipped print takes three. Its exit jumps to
    # operation 65,536, immediately past the last descriptor.
    full_image = (b'fn main()->unit needs{stdout}{print(len("' + b'x' * 299997 +
                  b'"));if !true{' + b'print(-1);' * 21843 + b'}}')
    assert len(full_image) < SOURCE_LIMIT
    fixed = [
        (full_image.ljust(SOURCE_LIMIT), b"299997\n", 0),
        range_guards(),
        # A range in a value block evaluates its limit once, scopes the
        # index, and routes break and continue to the innermost loop.
        (b"""
            fn count()->u64[5..=5] needs{stdout}{write("limit ");5}
            fn total()->u64 needs{stdout,native}{
                let arg=42;
                for i in range(count()){
                    let bounded:u64[0..=4]=i;
                    if i==1{continue};
                    if i==4{break};
                    let n=if i>0{
                        for j in range(3){
                            if j==1{continue};
                            write(j)
                        };
                        i
                    }else{0};
                    let v=put_cell(0,wrap_add(cell(0),n));
                };
                let i=arg;
                wrap_add(i,cell(0))
            }
            fn main()->unit needs{stdout,native}{
                print(total());
                let x=fold j in range(2) with a=0{
                    for k in range(2){if k==0{continue};write(j)};
                    wrap_add(a,1)
                };
                print(x)
            }
        """, b"limit 020247\n012\n", 0),
        *signed,
        *constant_cases(folder, runners, constants),
        *((source, "".join(f"{n}\n" for n in case.output).encode(), 0) for source, case in proofs.items()),
        (b"fn main()->unit needs{stdout}{let top=18446744073709551615;"
         b"print(wrap_add(top,1));print(wrap_sub(0,1));print(wrap_mul(top,2));"
         b"print(sat_add(top,1));print(sat_sub(0,1))}",
         b"0\n18446744073709551615\n18446744073709551614\n18446744073709551615\n0\n", 0),
        (narrow, b"".join(f"{n}\n".encode() for n in values), 0),
        ((HERE / "ranges.oil").read_bytes(), b"0\n25\n50\n75\n100\n100\n", 0),
        ((HERE / "../../tests/ranges/timing.oil").read_bytes(),
         b"1000\n10\n10\n25\n3000\n10\n100\n10\n20\n30\n", 0),
        *slice_cases(),
        *host_cases(),
        *wide_result_cases(),
        *typed_result_cases(),
        *option_cases(folder, runners),
        *record_option_cases(option_fields),
        *record_cases(),
        *enum_cases(),
        *match_guard_cases(folder),
        *wildcard_cases(folder, full_scope),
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
        ('fn main()->unit needs{stdout}{print("東京 🏁")} //'.encode().ljust(SOURCE_LIMIT),
         "東京 🏁\n".encode(), 0),
        (b'fn main()->unit needs{stdout}{' + b'write("abc");' * 500 + b'}',
         b'abc' * 500, 0),
    ]
    good = list(stream_cases()) + [(program, [], output, status) for program, output, status in fixed]
    good.extend(forward_cases())
    good.extend(abi_cases())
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
        (b'fn main()->unit needs{native}{let x=cell_i64(4194304);}', [], b"", 2),
        (b'fn main()->unit needs{native}{let x=put_cell_i64(18446744073709551615,-1);}', [], b"", 2),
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
        b'fn main()->unit needs{fs,fs}{}',
        b'fn f()->u64{for i in range(true){};0}fn main()->unit{}',
        b'fn f()->u64{for i in range(1){i};0}fn main()->unit{}',
        b'fn f()->u64{for i in range(3){};i}fn main()->unit{}',
        b'fn f()->u64{for i in range(2){let n=1/i;};0}fn main()->unit{}',
        b'fn f()->u64{for i in range(2){let n=fold j in range(1) with a=0{break;a};};0}'
        b'fn main()->unit{}',
        b'fn main()->unit{let n=is_arm64(1);}',
        b'fn main()->unit{let n=bytes_to_cells("x",0,1);}',
        b'fn main()->unit needs{native}{let n=bytes_to_cells(0,0,1);}',
        b'fn main()->unit needs{native}{let n=bytes_to_cells("x",true,1);}',
        b'fn main()->unit needs{native}{let n=bytes_to_cells("x",0,false);}',
        b'fn main()->unit needs{native}{let n=bytes_to_cells("x",0);}',
        b'fn main()->unit needs{native}{let n:u64=bytes_to_cells("x",0,1);}',
        b'fn main()->unit needs{native}{let n=redirect_input("x");}',
        b'fn main()->unit needs{fs}{let n=redirect_input("x");}',
        b'fn main()->unit needs{fs,native}{let n=redirect_input(0);}',
        b'fn main()->unit needs{fs,native}{let n=redirect_input("x",0);}',
        b'fn main()->unit needs{fs,native}{let n:u64=redirect_input("x");}',
        b'fn main()->unit needs{native}{let n=file_info("x",0,false);}',
        b'fn main()->unit needs{fs}{let n=file_info("x",0,false);}',
        b'fn main()->unit needs{fs,native}{let n=file_info(0,0,false);}',
        b'fn main()->unit needs{fs,native}{let n=file_info("x",false,true);}',
        b'fn main()->unit needs{fs,native}{let n=file_info("x",0,1);}',
        b'fn main()->unit needs{fs,native}{let n=file_info("x",0);}',
        b'fn main()->unit needs{fs,native}{let n:u64=file_info("x",0,false);}',
        b'fn main()->unit needs{native}{let x=file_read("x",0,1);}',
        b'fn main()->unit needs{fs}{let x=file_read("x",0,1);}',
        b'fn main()->unit needs{fs,native}{let x=file_read(1,0,1);}',
        b'fn main()->unit needs{fs,native}{let x=file_read("x",true,1);}',
        b'fn main()->unit needs{fs,native}{let x=file_read("x",0,false);}',
        b'fn main()->unit needs{fs,native}{let x=file_read("x",0);}',
        b'fn main()->unit needs{fs,native}{let x:u64=file_read("x",0,1);}',
        b'fn main()->unit needs{native}{let x=redirect("x",1);}',
        b'fn main()->unit needs{fs}{let x=redirect("x",1);}',
        b'fn main()->unit needs{native,fs}{let x=redirect("x",true);}',
        b'fn main()->unit needs{native,fs}{let x=redirect("x",1);print(0)}',
        b'fn f()->unit needs{native,fs}{}fn main()->unit needs{native}{f()}',
        b'fn main()->unit{let x=bytes_from_cells(0,0);}',
        b'fn main()->unit needs{native}{let x=bytes_from_cells(0,"");}',
        b'fn main()->unit needs{native}{let x=bytes_from_cells("x",0);}',
        b'fn main()->unit{let x=fault("x",1);}',
        b'fn main()->unit needs{native}{let x=fault(0,1);}',
        b'fn main()->unit needs{native}{let x=fault("x",1,2);}',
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
        b'fn main()->unit{let x=ok(18446744073709551616);}',
        b'fn main()->unit{let x=err(18446744073709551615+1);}',
        b'fn main()->unit{let x=ok("text");}',
        b'fn main()->unit{let x=err(true);}',
        b'fn main()->unit{let x=ok(err(1));}',
        b'fn main()->unit{let x:u64=ok(18446744073709551615);}',
        b'fn main()->unit{let x:result=18446744073709551615;}',
        b'fn main()->unit needs{stdout}{print(err(1))}',
        b'fn f(a:result,b:u64,c:result)->result{a}fn main()->unit{let x=f(ok(1),err(2),ok(3));}',
        b'fn f()->result{18446744073709551615}fn main()->unit{}',
        b'fn f()->u64{err(18446744073709551615)}fn main()->unit{}',
        b'fn main()->unit{let x=match true{ok(n){1}err(e){2}};}',
        b'fn main()->unit{let x=match ok(0){ok(n){1}err(e){false}};}',
        b'fn main()->unit{let x=match ok(0){ok(n){1}err(e){0}};let y=2/x;}',
        b'fn main()->unit{let x=match ok(0){ok(n){n}err(e){n}};}',
        b'fn main()->unit{match ok(1){ok(n){}}}',
        b'fn main()->unit{match err(1){err(e){}err(n){}}}',
        b'fn main()->unit{match ok(1){ok(n){}err(e){}};let x=e;}',
        b'fn main()->unit{match ok(0){ok(n){}err(e){print(e)}}}',
        b'fn main()->unit{let x=fold i in range(1) with r=ok(0){0};}',
        b'fn main()->unit{let x=match ok(18446744073709551615){ok(n){ok(n+1)}err(e){err(e)}};}',
        b'fn f(r:result)->u64{match r{ok(n){n}err(e){e+1}}}fn main()->unit{}',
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
        b'fn a()->u64{b()} fn b()->u64{a()} fn main()->unit{}',
        b'fn main()->unit{main()}',
        b'fn a()->u64{1}',  # no entry point
        b'fn main()->unit{} fn unused()->u64{false}',
        (b'fn main()->unit{f()}', b'fn f()->unit needs{stdout}{print(1)}'),
        (b'fn main()->unit{f(true)}', b'fn f(n:u64)->unit{}'),
        (b'fn main()->unit{f(1,2)}', b'fn f(n:u64)->unit{}'),
        (b'fn main()->unit{unknown()}', b'fn other()->unit{}'),
        (b'fn main()->unit{} fn f()->unit{}', b'fn f()->unit{}'),
        # Exported names collide on Linux. PE rejects export itself.
        (b'private fn f()->unit{}', b'export fn f()->unit{}', b'fn main()->unit{}'),
        (b'export fn f()->unit{}', b'private fn f()->unit{}', b'fn main()->unit{}'),
        (b'fn main()->unit needs{stdout}{print("first', b'second")}'),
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
        b"fn main()->unit{} fn main()->unit{}", b"fn main()->unit{}" + b" " * SOURCE_LIMIT,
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
    try_cases(good, bad)
    # Compare checked reads and updates with oarray's ordinary record helpers
    # and equality tests. The lowerer reserves the operation names.
    oarray = folder / "oarray"
    subprocess.run([HERE / "../../tools/oarray/build.sh", oarray], check=True, timeout=30)

    def lower_array(program):
        return subprocess.run([oarray], input=program, stdout=subprocess.PIPE, check=True, timeout=15).stdout

    native_equivalents = {program: lower_array(program) for program, _ in checked_arrays.values()}
    for name, (program, _) in option_arrays.items():
        # oarray reserves these names. Keep the calls and signatures
        # identical while giving the visible helpers ordinary names.
        reference = program.replace(b"array_", b"named_") if name == "option-array-helpers" else program
        native_equivalents[program] = lower_array(reference)
    option_results = {}
    for name, program, wrapped, output in option_result_cases():
        option_results[name] = program, output
        option_results[name + "-box"] = wrapped, output
        native_equivalents[program] = wrapped
    good.extend((program, [], output, 0) for program, output in option_results.values())
    for program, equivalent, output in labeled_record_cases():
        good.append((program, [], output, 0))
        native_equivalents[program] = equivalent
    for program, output in difference_cases():
        good.append((program, [], output, 0))
        native_equivalents[program] = explicit_sources[program] = difference_reference(program)
    good.extend((program, [], output, 0) for program, output in arrays.values())
    good.extend((program, [], output, 0) for program, output in generic.values())
    source = folder / "in file.oil"
    artifact = folder / "my program.exe"

    def write_sources(program):
        if program in proofs:
            return [write_proof(folder, proofs[program])], program
        parts = (program,) if isinstance(program, bytes) else program
        paths = [source] + [folder / f"part {i}.oil" for i in range(2, len(parts) + 1)]
        for path, part in zip(paths, parts):
            path.write_bytes(part)
        return paths, b"\n".join(parts)

    def compile_image(command, expected, paths=(source,)):
        result = subprocess.run([*command, "build", *paths, "-o", artifact],
                                capture_output=True, timeout=15)
        assert result.returncode == expected and not result.stdout, result
        return result.stderr

    def check_ranges():
        # Require a specific diagnostic, so a parser that rejects all range
        # syntax cannot pass the argument, return or binding checks.
        failures = [
            *narrow_rejections(),
            ("fn f(x:u64[4..=3])->unit{}", "empty integer range"),
            ("fn f()->u64[0..=18446744073709551616]{0}", "integer overflow"),
            ("fn f()->u64[x..=3]{1}", "expected integer bound"),
            ("fn f()->u64[0..=]{1}", "expected integer bound"),
            ("fn f()->u64[0..3]{1}", "expected ..="),
            ("fn f(x:u64)->u64[1..=9]{x}", "return outside declared range"),
            ("fn f(b:bool)->u64[1..=9]{if b{9}else{10}}", "return outside declared range"),
            ("fn f()->unit{let x:u64[1..=9]=0;}", "binding outside declared range"),
            ("fn f()->unit{let x:u64[0..=1]=if true{let y:u64[0..=9]=2;y}else{0};}",
             "binding outside declared range"),
            ("fn f(x:u64[2..=6])->unit{if 4>=x{let y:u64[2..=3]=x;}}",
             "binding outside declared range"),
            ("fn f(x:u64[2..=6])->unit{if x==4{}else{let y:u64[3..=6]=x;}}",
             "binding outside declared range"),
            ("fn plain()->u64{3} fn f()->unit{let x:u64[1..=4]=plain();}",
             "binding outside declared range"),
            ("fn f(x:u64[0..=9])->unit{while x>0{let y=1/x;};let z=1/x;}",
             "possible division by zero"),
            ("fn f(x:u64[0..=8])->u64{if x>0{let q=1/x;};1/x}", "possible division by zero"),
            ("fn f(x:u64)->u64{while x>0{let q=1/x;};1/x}", "possible division by zero"),
            ("fn f(x:u64[1..=18446744073709551615])->u64{x+1}", "possible addition overflow"),
            ("fn f(x:result)->u64[0..=9223372036854775807]{match x{ok(n){n}err(e){0}}}",
             "return outside declared range"),
            ("fn f(x:result)->result{let n=try x;let small:u64[0..=9223372036854775807]=n;ok(small)}",
             "binding outside declared range"),
            ("fn call()->u64{mix(1,true,3)} fn mix(a:u64[1..=1],b:bool,c:u64[4..=5])->u64{a+c}",
             "argument outside declared range"),
        ]
        take = "fn take(x:u64[2..=4])->u64[2..=4]{x}"
        for expr in ("take(1)", "take(5)", "take(take(2)+1)", "if x>=2{take(x)}else{0}",
                     "if x>=2{let n=if x<=4{take(x)}else{0};take(x)}else{0}"):
            failures.append((take + "fn f(x:u64)->u64{" + expr + "}", "argument outside declared range"))
        for snippet, message in failures:
            source.write_text(snippet + " fn main()->unit{}")
            for diagnostic in (check_source([seed], 2), reject_sources([source])):
                assert message.encode() in diagnostic, (snippet, diagnostic)
        return len(failures)

    def check_source(command, expected, paths=(source,)):
        result = subprocess.run([*command, "check", *paths], capture_output=True, timeout=15)
        assert result.returncode == expected and not result.stdout, result
        return result.stderr

    def reject_sources(paths):
        messages = [compile_image(command, 2, paths) for command in runners.values()]
        assert not artifact.exists() and len(set(messages)) == 1 and messages[0], messages
        assert all(check_source(cmd, 2, paths) == messages[0] for cmd in runners.values())
        return messages[0]

    def reject_constant(marked, message, caller=None):
        before, after = marked.encode().split(b"@")
        path = folder / "invalid.oil"
        path.write_bytes(before + after)
        root = path
        if caller:
            root = folder / "caller.oil"
            root.write_text(caller)
        base = root.stat().st_size + 1 if caller else 0
        expected = expected_diagnostic(path, before, message)
        native = check_source([seed], 2, [root])
        assert native == f"{message} {base + len(before)}\n".encode(), (marked[-150:], native)
        rejected = reject_sources([root])
        assert rejected == expected, (marked[-150:], rejected, expected)

    def check_marked_failure(marked, message):
        before, after = marked.encode().split(b"@")
        source.write_bytes(before + after)
        rejected = reject_sources([source])
        assert rejected == expected_diagnostic(source, before, message), (marked, rejected)
        for command in runners.values():
            report = subprocess.run([*command, "check", "--json", source], capture_output=True, timeout=15)
            assert report.returncode == 2 and not report.stderr, report
            assert json.loads(report.stdout) == check_failure(str(source), message, before), report

    damaged_host = verify_rebuild(folder, runners, host, wine, env, sources)
    seed = folder / "rebuild" / f"linux-{host}.bin"
    option_errors = [(marked if "fn main" in marked else marked + "fn main()->unit{}", message)
                     for marked, message in option_result_rejections()]
    array_record_errors = list(array_record_rejections())
    for marked, message in option_errors + option_array_errors + array_record_errors:
        check_marked_failure(marked, message)
    print(f"Checked {len(array_record_errors)} array record rejections in plain and JSON modes")
    for marked, message in array_errors:
        check_marked_failure(marked, message)
        # Only PE has a fixed 128-word area for staged arguments.
        native_status = 0 if message == "argument temporary limit" else 2
        native_path = source
        if native_status == 0 and ("array_get(" in marked or "array_set(" in marked):
            native_path = folder / "lowered.oil"
            native_path.write_bytes(lower_array(source.read_bytes()))
        check_source([seed], native_status, [*array_tests["FLAGS"], native_path])
    for expr in ["cell_i64(0)", "put_cell_i64(0,-1)"]:
        check_marked_failure("fn main()->unit{let unused=" + expr + "@;}", "workspace requires native")
    for slot in [0, 1]:
        check_marked_failure("fn main()->unit needs{native}{for x in slice(packed_slice(7,2)){"
                             f"let v=@put_cell_i64({slot},cell_i64(1));" + "}}", "write overlaps borrowed slice")
    # Some unsupported declarations and missing effects fail earlier in PE.
    earlier = {
        "expected unrestricted callback scalar": b"unknown type",
        "export requires scalar parameters": b": fn at byte 0",
        "export requires scalar return": b": fn at byte 0",
        "missing effect": b"missing stdout effect",
    }
    matched_signed = wider_signatures = 0
    for marked, message in signed_failures:
        source.write_text(marked.replace("@", "") + " fn main()->unit{}")
        at = marked.index("@")
        native = check_source([seed], 2)
        assert native == f"{message} {at}\n".encode(), (marked[-120:], native)
        # Linux has 8,192 indexed parameters and signature ranges each.
        # PE stores the type and interval in every parameter row.
        if message in ("too many indexed parameters (limit 8192)", "too many signature ranges"):
            wider_signatures += 1
            images = []
            for command in runners.values():
                assert not check_source(command, 0)
                assert not compile_image(command, 0)
                images.append(artifact.read_bytes())
                artifact.unlink()
                check_pe(images[-1], False, helpers=513, extended=True)
                assert images[-1] == images[0]
            continue
        rejected = reject_sources([source])
        if message in earlier:
            assert earlier[message] in rejected, (marked[-120:], rejected)
        else:
            assert message.encode() in rejected and rejected.endswith(f" at byte {at}\n".encode()), (
                marked[-120:], rejected)
            matched_signed += 1
    assert wider_signatures == 4
    print(f"Checked {len(signed_failures) - wider_signatures} signed rejections, {matched_signed} with matching reasons and "
          f"byte offsets on Linux, and {sum(len(out.splitlines()) for _, out, _ in signed)} expected lines")
    main = constants["MAIN"]
    proof_errors = list(proof_rejections(folding, main))
    for marked, message, caller in proof_errors:
        reject_constant(marked, message, caller)
    difference_errors = [(marked + main, message, None) for marked, message in difference_rejections()]
    for marked, message, _ in difference_errors:
        before, after = marked.encode().split(b"@")
        source.write_bytes(before + after)
        rejected = reject_sources([source])
        assert rejected == expected_diagnostic(source, before, message), (marked, rejected)
    for rejected_constants, (marked, message) in enumerate(constant_rejections(constants), 1):
        reject_constant(marked + main, message)
    reject_constant("// λ\nconst N:u64=2;\nconst Z:u64=N@-3;", "possible underflow", "use invalid;" + main)
    reject_constant("@const N:u64=1+", "missing constant terminator", "use invalid; 2;" + main)
    (folder / "values.oil").write_text("const i:u64=0;")
    reject_constant("use values; const @i:u64=3;" + main, "duplicate constant")
    reject_constant("use @caller; const i:u64=0;", "cyclic import", "use invalid;" + main)
    for root in (RECORD_TESTS / "negative/imports").glob("*/main.oil"):
        check_source([seed], 2, [root])
        reject_sources([root])
    for row in (FIELD_GUARDS / "fail/expected.tsv").read_text().splitlines():
        name, message = row.split("\t")
        path = FIELD_GUARDS / "fail" / name
        assert message.encode() in check_source([seed], 2, [path])
        if name == "shadow.oil":
            message = "duplicate or shadowed local"
        assert message.encode() in reject_sources([path]), name
    chain = helper_chain(1024)
    source.write_bytes(chain + b"fn extra()->unit{}")
    assert reject_sources([source]).endswith(f"helper limit at byte {len(chain) + 3}\n".encode())
    cycle = helper_chain(1024, cycle=True)
    source.write_bytes(cycle)
    at = cycle.rindex(b"step0(")
    assert reject_sources([source]).endswith(f"recursive call cycle at byte {at}\n".encode())
    print("Checked 1,024 nested helpers, 16,384 parameters, a deep cycle and helper 1,025")
    source.write_bytes(full_image.replace(b"!true", b"!!false"))
    assert b"too many operations" in reject_sources([source])
    source.write_bytes(full_image.replace(b'len("', b'len("x'))
    assert b"too many literal bytes" in reject_sources([source])
    rejected_ranges = check_ranges()
    source.write_bytes(nested_arguments(9))
    assert b"argument temporary limit" in reject_sources([source])
    rejected_records = 0
    for program, message in record_rejections():
        source.write_bytes(program)
        check_source([seed], 2)
        rejected = reject_sources([source])
        assert message is None or message in rejected, (program, rejected)
        rejected_records += 1
    rejected_enums = 0
    for program, message in enum_rejections():
        source.write_bytes(program)
        check_source([seed], 2)
        rejected = reject_sources([source])
        assert message in rejected, (program, rejected)
        rejected_enums += 1
    rejected_guards = 0
    for program, expected, message in match_guard_rejections():
        source.write_bytes(program)
        assert expected in check_source([seed], 2), program
        rejected = reject_sources([source])
        assert message in rejected, (program, rejected)
        rejected_guards += 1
    rejected_wildcards = matched_wildcards = 0
    for program, expected, message in wildcard_rejections(full_scope):
        source.write_bytes(program)
        linux = check_source([seed], 2)
        rejected = reject_sources([source])
        assert expected in linux and message in rejected, (program, linux, rejected)
        if expected == message:
            assert linux.split()[-1] == rejected.split()[-1], (program, linux, rejected)
            matched_wildcards += 1
        rejected_wildcards += 1
    rejected_pairs = 0
    for path, message in typed_rejections():
        rejected = reject_sources([path])
        for diagnostic in (check_source([seed], 2, [path]), rejected):
            assert message in diagnostic, (path, diagnostic)
        if message == b"try error type mismatch":
            offset = int(rejected.split(b" at byte ")[-1])
            assert path.read_bytes()[offset:].startswith(b"try "), rejected
        rejected_pairs += 1
    rejected_fields = matched_fields = 0
    for program, expected, message in record_option_rejections(option_fields):
        source.write_bytes(program)
        linux = check_source([seed], 2)
        rejected = reject_sources([source])
        assert expected in linux and message in rejected, (program, linux, rejected)
        if expected == message:
            assert linux.split()[-1] == rejected.split()[-1], (program, linux, rejected)
            matched_fields += 1
        rejected_fields += 1
    generic_errors = []
    for marked, expected, message in generic_rejections():
        program = marked.replace(b"@", b"")
        source.write_bytes(program)
        native = check_source([seed], 2)
        rejected = reject_sources([source])
        assert expected in native and message in rejected, (marked, native, rejected)
        if message in (b"unknown binding", b"unknown function", b"fn", b":"):
            continue  # Syntax outside the PE target.
        at = int(native.split()[-1])
        if b"@" in marked:
            assert marked.index(b"@") == at, (marked, native)
        before = program[:at]
        reason = "function return type mismatch" if message == b"return type mismatch" else message.decode()
        assert rejected == expected_diagnostic(source, before, reason), (marked, rejected)
        for command in runners.values():
            report = subprocess.run([*command, "check", "--json", source], capture_output=True, timeout=15)
            assert report.returncode == 2 and not report.stderr, report
            assert json.loads(report.stdout) == check_failure(str(source), reason, before), report
        generic_errors.append(((before + b"@" + program[at:]).decode(), reason))
    for instantiated in (False, True):
        source.write_bytes(nested_option_fields(True, instantiated))
        check_source([seed], 0)
        assert b"argument temporary limit" in reject_sources([source])
    # Existing scalar results use a dedicated tag byte and only one PE
    # local slot. The native compiler charges two slots for these values.
    results = "".join(f"let r{i}=ok({i});" for i in range(64))
    source.write_text("fn main()->unit{" + results + "}")
    for command in runners.values():
        assert not check_source(command, 0)
    source.write_text("fn main()->unit{" + results + "let overflow=0;}")
    assert b"too many local slots" in reject_sources([source])
    rejected_options = matched_options = 0
    for path, message in option_rejections(source):
        linux = check_source([seed], 2, [path])
        rejected = reject_sources([path])
        rejected_options += 1
        if message is not None:
            assert message in linux and message in rejected, (path, linux, rejected)
            assert int(linux.split()[-1]) == int(rejected.split(b" at byte ")[-1]), (path, linux, rejected)
            matched_options += 1
    for program, expected in guards():
        source.write_text(program)
        for command in runners.values():
            check_source(command, expected)
        result = subprocess.run([seed, "check", source], capture_output=True, timeout=15)
        assert (result.returncode == 0) == (expected == 0), (program, result)
    damaged = {}
    suite = folder / "suite"
    examples = {(HERE / (name + ".oil")).read_bytes(): name
                for name in ("wide-results", "typed-results", "narrow", "enums", "options", "differences")}
    examples[PORTABLE_RECORDS.read_bytes()] = "records"
    examples.update({(PORTABLE / f"{name}.oil").read_bytes(): name for name in PORTABLE_OPTIONS})
    examples[(SIGNED_TESTS / "temperature.oil").read_bytes()] = "temperature"
    examples[(SIGNED_NARROW / "samples.oil").read_bytes()] = "samples"
    examples[GUARD_TRACE.read_bytes()] = "guards"
    examples[WILDCARD_TRACE.read_bytes()] = "wildcards"
    examples.update({source: case.name for source, case in proofs.items()})
    array_names = {program: name for name, (program, _) in arrays.items()}
    examples.update(array_names)
    examples.update({program: name for name, (program, _) in generic.items()})
    examples.update({program: name for name, (program, _) in option_results.items()})
    arg_example = (HERE / "args.oil").read_bytes()
    cases = []
    for index, (program, args, output, status, *streams) in enumerate(good):
        data = streams[0] if streams else b""
        paths, program = write_sources(program)
        native = folder / f"linux-{index}"
        native_paths = paths
        if program in native_equivalents:
            reference = folder / "equivalent.oil"
            reference.write_bytes(native_equivalents[program])
            native_paths = [reference]
            if array_names.get(program) in option_arrays:
                assert not check_source([seed], 0, [*array_tests["FLAGS"], reference])
        subprocess.run([seed, "build", *native_paths, "-o", native], check=True, timeout=15)
        actual = subprocess.run([native, *args], input=data, capture_output=True, timeout=15)
        assert (actual.returncode, actual.stdout) == (status, output), (index, actual)
        images = []
        for command in runners.values():
            assert not check_source(command, 0, paths)
            assert not compile_image(command, 0, paths)
            images.append(artifact.read_bytes())
            if program.startswith(full_image):
                assert len(images[-1]) > 3394304  # The old unpacked staging limit.
            uses_args = b"arg(" in program or b"argc(" in program
            reads = re.search(rb"(?:read_byte|read_cells|packed_read)\(", program)
            # Bound the search for cell operations even in a single large
            # literal. An unanchored word before "_cells" rescans its tail.
            storage = re.search(rb"(?:cell(?:_i64)?|packed_(?!slice)\w+|slice_get|slice_put|"
                                rb"(?:read|write|bytes_from|bytes_to)_cells|file_read|file_info)\(", program)
            parameters = re.findall(rb"\bfn\s+\w+\s*(?:<[^>]+>\s*)?\(([^()]*)\)", program)
            extended = ((program in array_names and b"[" in program)
                        or bool(re.search(rb"\bresult\s*<\s*option\s*<", program))
                        or bool(re.search(rb"\b(?:record|enum)\s+\w+\s*[(\{<]", program))
                        or any(params.count(b":") > 3 for params in parameters))
            helpers = program.count(b"fn ") - 1
            if array_names.get(program) == "array-with-private":
                helpers += (folder / "owner.oil").read_bytes().count(b"fn ")
            profile = (uses_args, bool(reads), helpers,
                       bool(storage), b"write_cells(" in program, extended, b"file_read(" in program,
                       b"redirect(" in program, b"bytes_from_cells(" in program, False,
                       b"redirect_input(" in program, b"file_info(" in program)
            check_pe(images[-1], *profile)
            if profile not in damaged:
                damaged[profile] = reject_damaged(images[-1], *profile)
            assert images[-1] == images[0]
            compile_image(command, 2, paths)
            assert artifact.read_bytes() == images[0]
            artifact.unlink()
            # Exact proofs and width annotations must preserve runtime operations.
            explicit = proofs[program].literal.encode() if program in proofs else explicit_sources.get(program)
            if examples.get(program) in ("narrow", "enums"):
                explicit = re.sub(rb"\bu(8|16|32)\b(?!\[)",
                                  lambda m: f"u64[0..={(1 << int(m[1])) - 1}]".encode(), program)
                explicit = re.sub(rb"\bu(8|16|32)\[", b"u64[", explicit)
            if explicit is not None:
                reference = folder / "explicit.oil"
                reference.write_bytes(explicit)
                assert not compile_image(command, 0, [reference])
                assert artifact.read_bytes() == images[0]
                artifact.unlink()
        artifact.write_bytes(images[0])
        quoted = program == arg_example and args == ["", "two words"]
        if suite.is_dir() and (not args or quoted):
            name = examples.get(program, f"case-{index:03d}")
            cases.append(("quoted-args" if quoted else name, images[0], data, output, status))
        if shutil.which("llvm-readobj"):
            parsed = subprocess.run(["llvm-readobj", "--coff-imports", "--unwind", artifact],
                                    check=True, capture_output=True, timeout=10)
            assert not parsed.stderr, parsed.stderr
            assert parsed.stdout.count(b"RuntimeFunction {") == profile[2] + 2
        if wine:
            result = run_wine([wine, artifact, *args], folder, env, data)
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
        paths, _ = write_sources(program)
        if len(paths) > 1:
            check_source([seed], 2, paths)
        reject_sources(paths)
    # The LF between files counts towards the byte budget, even for empty inputs.
    paths, _ = write_sources((b"fn main()->unit{}".ljust(SOURCE_LIMIT - 1), b""))
    for command in runners.values():
        assert not check_source(command, 0, paths)
    paths[1].write_bytes(b" ")
    assert b"part 2.oil: source read errno 27" in reject_sources(paths)
    # Reuse a short empty input so the path budget is independent of TMPDIR.
    source.write_bytes(b"fn main()->unit{}")
    paths = [source] + [os.devnull] * 2047
    for command in runners.values():
        assert not check_source(command, 0, paths)
    assert b"too many source files 2049" in reject_sources(paths + [os.devnull])
    # Use the final two file records for distinct private declarations.
    paths, _ = write_sources((b"fn main()->unit{}", b"private fn f()->unit{}", b"private fn f()->unit{}"))
    paths[1:1] = [os.devnull] * 2045
    for command in runners.values():
        assert not check_source(command, 0, paths)
    paths, _ = write_sources((b"fn a()->unit{b()} // no LF", b"",
                              b"fn b()->unit{\r\n  a()}\nfn main()->unit{}"))
    assert b"part 3.oil:2:3: recursive call cycle at byte 17" in reject_sources(paths)
    paths[-1].write_bytes(b"fn b()->unit{}\n// \0")
    assert b"part 3.oil:2:4: NUL in source at byte 18" in reject_sources(paths)
    paths[-1].unlink()
    assert b"part 3.oil: source read errno 2" in reject_sources(paths)
    source.write_bytes(b"fn main()->unit {\r\n  print(0)\r\n}")
    for command in runners.values():
        assert b"in file.oil:2:8: missing stdout effect at byte 26" in check_source(command, 2)
    source.unlink()
    for command in runners.values():
        assert b"in file.oil: source read errno 2" in check_source(command, 2)
    if suite.is_dir():
        assert {case[0] for case in cases} >= {
            "wide-results", "typed-results", "records", "quoted-args", "narrow", "temperature", "samples",
            "enums", "guards", "wildcards", "options", "differences", *PORTABLE_OPTIONS, *arrays, *generic, *option_results,
            *(p.name for p in proofs.values())}
        write_bundle(suite, cases, sources, proofs.values(), proof_errors + difference_errors,
                     {**arrays, **generic, **option_results}, array_errors, generic_errors, option_errors,
                     option_array_errors, array_record_errors)
        if wine:
            replay = subprocess.run([wine, "cmd", "/d", "/c", "verify.cmd"], cwd=suite,
                                    env=env, capture_output=True, timeout=300)
            message = f"Passed {len(cases)} Windows x64 cases".encode()
            assert replay.returncode == 0 and message in replay.stdout, replay
    if wine:
        server = Path(shutil.which(wine)).with_name("wineserver")
        if server.exists():
            subprocess.run([server, "-w"], env=env, check=True, timeout=30)
    print(f"Verified {len(good)} Windows x64 images and {len(bad)} rejections on {', '.join(runners)}")
    print(f"Checked all 36 array slots against records, 36 fixed updates, 36 checked reads, 28 checked "
          f"updates and 75 misses against oarray, {len(array_errors)} array diagnostics and the 128-word staging limit")
    print(f"Checked {len(option_arrays)} option array programs against oarray, 30 fixed updates, "
          f"30 checked reads, 18 checked updates, 105 misses and {len(option_array_errors)} rejections")
    print(f"Checked guarded differences, wrapping-equivalent PE bytes and {len(difference_errors)} rejections")
    print("Checked 468 exact unsigned returns, inline divisors, operand order and "
          f"{len(proof_errors)} rejections against Linux")
    print(f"Checked literal-equivalent PE bytes, named field guards, imports and {rejected_constants + 4} "
          "constant and import diagnostics against Linux")
    print(f"Checked {len(list(guards()))} guard variants, {rejected_ranges} range rejections, "
          f"{rejected_records} record, {rejected_enums} enum, {rejected_guards} match guard "
          f"and {rejected_pairs} typed result rejections "
          "against the Linux compiler")
    print(f"Checked {len(option_results) // 2} option result programs against concrete records, "
          f"the 16/64/128 word limits and {len(option_errors)} rejections")
    print(f"Checked {rejected_options} option rejections, including {matched_options} "
          "diagnostics with matching reasons and byte offsets on Linux")
    print(f"Checked 79 option field layouts and scalar controls, {rejected_fields} rejections "
          f"and {matched_fields} matching reasons and byte offsets on Linux")
    print(f"Checked 256 generic record substitutions, 81 concrete-equivalent option layouts, "
          f"imports and {len(generic_errors)} generic rejections at matching Linux byte offsets")
    print(f"Checked 216 wildcard dispatch cases and {rejected_wildcards} wildcard rejections, "
          f"including {matched_wildcards} matching reasons and byte offsets on Linux")
    print(f"Rejected {damaged_host + sum(damaged.values())} damaged PE images without execution")
    print("Windows x64 execution passed under Wine" if wine else "SKIP Wine execution (set WINE)")


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(), sys.argv[2], sys.argv[3:])
