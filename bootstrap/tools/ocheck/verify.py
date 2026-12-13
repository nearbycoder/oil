"""Compare framed checks with fresh invocations of the current compiler."""
from itertools import product
import json
import random
import select
import struct
import subprocess
import sys
import tempfile
from pathlib import Path


TINY = b"fn main()->unit{}"
GENERIC = b"record A<T>(x:T);fn main()->unit{let a:A<bool>=A(true);}"
GUARDED = (b"enum A{B(bool),N(u64)}fn main()->unit{let a:A=A.B(true);let x=match a{"
           b"A.B(b) if b {1} A.N(n) {n} A.B(b) {0}};}")
UNCOVERED = b"enum A{B(bool)}fn main()->unit{let x=match A.B(true){A.B(b) if b {1}};}"
FORWARD = b"fn main()->unit{foo()}fn foo()->unit{}"
PRIVATE = b"fn main()->unit{foo()}private fn foo()->unit{}"
BROKEN_PRIVATE = PRIVATE[:-1] + b"missing()}"
UNKNOWN = b"fn main()->unit{foo()}"
USER_RESET = b"fn restart_check()->unit{}fn main()->unit{restart_check()}"
UNKNOWN_RESET = b"fn main()->unit{restart_check()}"
TWO_ERRORS = b"fn f()->unit{let x=bad;}fn main()->unit{let y=wrong;}"
DEFERRED = b"fn act(x:u64,b:bool)->result{ok(x)}fn main()->unit{let a=defer(act,1);}"
CALLBACK = (b"fn main()->unit{let n=apply(half,8);}fn apply(f:fn(u64)->u64,n:u64)->u64{f(n)}"
            b"fn half(x:u64)->u64{x/2}")
OPTION = b"fn f()->option<u64>{some(5)}fn main()->unit{let x=match f(){some(n){n}none{0}};}"
LOCAL_OPTION = b"fn main()->unit{let x=some(3);let y=match x{some(n){9/n}none{0}};}"
SLICE = b"fn f(borrow s:slice)->u64{slice_len(s)}fn main()->unit{let n=f(packed_slice(0,1));}"
LOCAL_SLICE = b"fn main()->unit{let n=slice_len(packed_slice(33554432,0));}"
SIGNED_ARG = b"fn f(n:i64[-2..=3])->bool{n<1}fn main()->unit{let x=f(-2);}"
SIGNED_RETURN = b"fn f()->i64{-7}fn main()->unit{let x=f();}"
SIGNED_LOCAL = b"fn f()->bool{let x:i64=-4;x/2<0}fn main()->unit{let x=f();}"
ARRAY = (b"fn main()->unit{let v=last([1,2,3]);}"
         b"private fn last(a:[u64;3])->u64{a[3-1]}")
ARRAY_GET = b"fn main()->unit{let x=match array_get([4,5],1){ok(v){v}err(e){e}};}"
SET_TRACE = Path(__file__).resolve().parent / "tests/array-set.oil"
ARRAY_SET = SET_TRACE.read_bytes()
WIDE_SET = b"fn main()->unit{let r=array_set([0,1,2,3,4,5,6,7],0,9);}"
WIDE_RESULT = b"fn main()->unit{let r:result<[u64;8],u64>=err(8);}"
FIELD = b"record R(n:u64);fn f(r:R)->u64{if r.n>0{6/r.n}else{0}}fn main()->unit{let n=f(R(2));}"
VALID = [
    TINY,
    b"// no trailing LF\nfn main()->unit{}//",
    b"fn main()->unit needs{stdout}{print(7)}",
    b"fn main()->unit needs{native}{process_exit(2)}",
    b"fn main()->unit{let x=pixel_capacity();}",
    b"fn f(x:u8)->u16{x}fn main()->unit{let a=f(255);}",
    b"fn f(x:u64)->u64{x}fn main()->unit{let a=f(70000);}",
    GENERIC,
    GUARDED,
    b"enum A{B(bool)}fn main()->unit{let a:A=A.B(true);}",
    b"record A(n:u8);fn main()->unit{let a=A(1);}",
    b"enum A{B(bool)}fn main()->unit{let a=A.B(false);}",
    DEFERRED,
    CALLBACK,
    OPTION,
    LOCAL_OPTION,
    SLICE,
    LOCAL_SLICE,
    SIGNED_ARG,
    SIGNED_RETURN,
    SIGNED_LOCAL,
    ARRAY,
    ARRAY_GET,
    ARRAY_SET,
    FIELD,
    FORWARD,
    PRIVATE,
    USER_RESET,
    b'fn main()->unit{let a="' + b"a" * 64000 + b'";}',
    TINY.ljust(65536),
    (b"fn main()->unit{let x=f0();}" + b"".join(
        f"fn f{i}()->u64{{wrap_add(f{i+1}(),1)}}".encode() for i in range(256)
    ) + b"fn f256()->u64{1}"),
]
INVALID = [
    b"",
    UNKNOWN,
    BROKEN_PRIVATE,
    UNKNOWN_RESET,
    UNCOVERED,
    TWO_ERRORS,
    CALLBACK.replace(b"apply(half", b"apply(lost"),
    CALLBACK.replace(b"x/2", b"x/0"),
    LOCAL_OPTION.replace(b"some(3)", b"some(0)"),
    LOCAL_SLICE.replace(b"33554432,0", b"33554432,1"),
    SIGNED_ARG.replace(b"f(-2)", b"f(-3)"),
    SIGNED_LOCAL.replace(b"x/2", b"x/0"),
    ARRAY.replace(b"3-1", b"3-0"),
    ARRAY_GET.replace(b"],1)", b"],true)"),
    ARRAY_SET.replace(b"mark(42)", b"false"),
    WIDE_SET,
    WIDE_RESULT,
    FIELD.replace(b"r.n>0", b"r.n<1"),
    b"fn main()->unit{let a=A(1);}",
    b"fn f(x:u8)->u16{x}fn main()->unit{let a=f(256);}",
    b"fn main()->unit{let x=1/0;}",
    b"fn main()->unit{print(3)}",
    b"fn main()->unit{let x=missing;}",
    b"fn main()->unit{let x=18446744073709551616;}",
    b"fn main()->unit{foo()}fn foo()->unit{main()}",
    TINY * 2,
    b'fn main()->unit{let x="unterminated',
    b"\n" * 65530 + b"fn abc",
    b"\0" + b"x" * 65535,
    b'"' + b"x" * 65535,
]


def frame(data):
    return struct.pack("<I", len(data)) + data


def fnv32(data):
    h = 2166136261
    for byte in data:
        h = ((h ^ byte) * 16777619) & 0xffffffff
    return h


def execute(argv, data=b"", status=0):
    proc = subprocess.run(argv, input=data, capture_output=True, timeout=30)
    assert proc.returncode == status, (argv, proc.returncode, proc.stderr, proc.stdout[:300])
    return proc


def verify_embedding(folder, compiler, label, oracle):
    # A single input is still one file when the embedding process has
    # more arguments than the compiler's 2048-file visibility table.
    here = Path(__file__).resolve().parent
    prepare, shared, client = (folder / name for name in ("prepare", "shared.oil", "client"))
    execute([*compiler, "build", here / "prepare.oil", "-o", prepare])
    shared.write_bytes(execute([*compiler[:-1], prepare], (here / "../../oil.oil").read_bytes()).stdout)
    execute([*compiler, "build", shared, here / "single.oil", here / "oneshot.oil",
             here / "tests/embedded.oil", "-o", client])
    command = [*compiler[:-1], client, label] + ["arg"] * 2048
    passed = execute(command, PRIVATE)
    assert not passed.stdout and not passed.stderr
    failed = execute(command, BROKEN_PRIVATE, status=2)
    assert not failed.stderr and failed.stdout == oracle[BROKEN_PRIVATE], failed


def verify_array_set(folder, compiler, oracle):
    # The receiver and the payload annotation have independent limits.
    for source, message in [(WIDE_SET, "array_set result supports at most 7 elements"),
                            (WIDE_RESULT, "invalid result payload type")]:
        issue = json.loads(oracle[source])["diagnostics"][0]
        assert (issue["message"], issue["byte"]) == (message, source.index(b"[")), issue

    # ocheck only checks this frame. Run it with the same target compiler
    # to verify argument order, copies and the early exit on a miss.
    image = folder / "array-set"
    execute([*compiler, "build", "--must-use", "--strict-borrows", SET_TRACE, "-o", image])
    trace = execute([*compiler[:-1], image])
    assert not trace.stderr and trace.stdout == (
        b"10\n1\n42\n20\nok 10\n42\n20\n"
        b"10\n18446744073709551615\n42\nerr 18446744073709551615\n20\n"
    ), trace


def edit_cases(x64):
    # Each pair specifies the number of skipped bodies, or None for an
    # error. Keep calls, names and byte offsets fixed for the positive cases.
    left = b"fn left(x:u64)->u64{x/2}"
    side = b"fn side(x:u64)->u64{x/9}"
    main = b"fn main()->unit needs{stdout}{print(left(side(6)))}"
    base = left + side + main
    edited = base.replace(b"/2", b"/3")
    both = edited.replace(b"/9", b"%7")
    forward = main + left + side
    yield from [
        (base, 0), (edited, 2), (edited, 3), (base, 2), (both, 1),
        (both.replace(b"(6)", b"(7)"), 2),
        (side + left + main, 0), (forward, 0), (forward.replace(b"/9", b"/8"), 2),
        (forward, 2), (forward, 3),
        # New callee with the same signature, new builtin, new token
        # layout, and changed header trivia each invalidate the whole frame.
        (base, 0), (base.replace(b"left(side", b"side(side"), 0),
        (base, 0), (base.replace(b"print", b"write"), 0),
        (base.replace(b"x/2", b"123"), 0), (base, 0),
        (base.replace(b"fn left", b"fn\tleft"), 0),
        (base, 0), (base.replace(b"x/2", b"x/12"), 0),
    ]

    # Fail before and after a hit, then undo. Even an exact undo must
    # check from scratch. Two bad bodies test first-diagnostic ordering.
    yield base, 0
    for bad in [
        base.replace(b"/2", b"/0"), base.replace(b"/9", b"/0"),
        base.replace(b"/2", b"/0").replace(b"/9", b"/0"),
        base.replace(b"left(side", b"lost(side"), base.replace(b"side(6)", b"main(6)"),
        base.replace(b"print", b"pront"), base[:-1] + b"]", base[:-1] + b"\0",
    ]:
        yield from [(edited, 2), (bad, None), (base, 0)]
    yield from [(forward, 0), (forward.replace(b"/2", b"/0"), None), (forward, 0)]

    # DFS visits later first, but the fresh compiler sees the division
    # before the forward call. A failed attempt must retry before reporting.
    order = b"fn main()->unit{let a=6/2;let b=later();}fn later()->u64{8/2}"
    yield from [(order, 0), (order.replace(b"/2", b"/0"), None), (order, 0)]

    # f1338 and f1600 share the compiler's name bucket (3866).
    collision = (b"fn f1338()->u64{1}fn f1600()->u64{2}"
                 b"fn main()->unit{let x=f1338();}")
    yield from [(collision, 0), (collision.replace(b"=f1338", b"=f1600"), 0)]
    comment = b"fn f()->u64{ // } is trivia\n1}" + TINY
    yield from [(comment, 0), (comment.replace(b"trivia", b"hidden"), 1)]

    # The declarations are otherwise identical, including effect widths.
    caps = (b"fn stable()->u64{7}fn note()->unit needs{stdout}{}"
            b"fn main()->unit needs{stdout}{note()}")
    stderr = caps.replace(b"stdout", b"stderr")
    yield from [
        (caps, 0), (caps.replace(b"7", b"8"), 2), (stderr, 0), (caps, 0),
        (caps.replace(b"stdout", b"stderr", 1), None), (caps, 0),
        (caps.replace(b"stdout}{note", b"stderr}{note"), None), (caps, 0),
    ]

    # Rebuild the actual range tables on hits. Preserve the token tag
    # used by callers of a recognized arithmetic forwarding function.
    narrow = b"fn f(x:u8)->u16{x}fn main()->unit{let a=f(255);}"
    bounds = b"fn f(x:u64[1..=9])->u64[1..=9]{x}fn main()->unit{let a=9/f(8);}"
    wrapper = (b"fn calc(x:u64,y:u64)->u64{wrap_add(x,y)}"
               b"fn main()->unit{let a=calc(1,2);}")
    yield from [
        (narrow, 0), (narrow.replace(b"255", b"254"), 1),
        (narrow.replace(b"255", b"256"), None), (narrow, 0),
        (narrow.replace(b"u16", b"u32"), 0),
        (bounds, 0), (bounds.replace(b"f(8)", b"f(7)"), 1),
        (bounds.replace(b"=9", b"=8"), 0), (bounds.replace(b"=9", b"=7"), None),
        (wrapper, 0), (wrapper.replace(b"1,2", b"1,8"), 1),
        (wrapper.replace(b"wrap_add", b"wrap_mul"), 0),
    ]

    # A length-changing instruction before a string can change padding
    # even though the entire second declaration is byte-identical.
    text = b'fn val()->u64{1}fn text()->bytes{"a\\n"}fn main()->unit{let s=text();}'
    yield from [
        (text, 0), (text.replace(b"a\\n", b"b\\t"), 2),
        (text.replace(b"a\\n", b"b\\q"), None), (text, 0),
        (text.replace(b"{1}", b"{0}"), 1 if x64 else 2),
    ]

    # A generic record can be constructed and updated inside scalar bodies.
    const = b"const N:u64=2;fn f()->u64{9/N}fn main()->unit{let x=f();}"
    record = (b"record A<T>(x:T);fn f()->u64{3}fn main()->unit{"
              b"let a:A<u64>=A(1);let b=A(x: f(), ..a);}")
    for source, repeat in [(const, 0), (record, 2), (GENERIC, 1), (GUARDED, 0), (DEFERRED, 0)]:
        yield from [(source, 0), (source, repeat)]
    yield from [
        (const, 0), (const.replace(b"=2", b"=3"), 0),
        (const.replace(b"=2", b"=0"), None), (record, 0),
        (record.replace(b"{3}", b"{4}"), 1), (record.replace(b"f(),", b"true,"), None),
        (base, 0), (record, 0), (base, 0),
    ]

    # Header cells 124..127 belong to the callback checker. An indirect
    # call, an option or a view must not publish any cached rows,
    # even when the only non-scalar value is local to an ordinary main.
    for source, old, new in [
        (CALLBACK, b"x/2", b"x/4"), (OPTION, b"some(5)", b"some(6)"),
        (LOCAL_OPTION, b"some(3)", b"some(4)"), (SLICE, b"0,1", b"0,2"),
        (LOCAL_SLICE, b"33554432", b"33554431"), (FIELD, b"R(2)", b"R(4)"),
    ]:
        yield from [(base, 3), (source, 0), (source, 0),
                    (source.replace(old, new), 0), (base, 0)]
    yield from generic_prefix_edits()
    yield from generic_option_edits()
    yield from private_edits()
    yield from signed_edits()
    yield from array_edits(x64)
    yield from array_get_edits()
    yield from array_set_edits()
    yield from array_result_edits()
    yield from option_array_edits()
    yield from option_result_edits()
    # The final callback receiver leaves cell 124 set. A subsequent
    # diagnostic must not restart the previous frame as a pending retry.
    last_receiver = b"fn main()->unit{}fn apply(f:fn()->unit)->unit{f()}"
    yield from [(last_receiver, 0), (UNKNOWN, None), (last_receiver, 0),
                (CALLBACK, 0), (CALLBACK.replace(b"x/2", b"x/0"), None),
                (base, 0), (edited, 2), (both.replace(b"%7", b"%0"), None),
                (CALLBACK, 0), (base, 0)]

    # f1035 and f3576 share len's bucket (2828). Pop both after DFS
    # and after a hit. Deleting a name must leave only the builtin.
    chain = (b'fn f1035()->u64{f3576()}fn f3576()->u64{len("ab")}'
             b'fn main()->unit{let n=f1035();}')
    builtin = b'fn main()->unit{let n=len("ab");}'
    missing = chain[chain.index(b"fn f3576"):]
    yield from [
        (chain, 0), (chain, 3), (chain.replace(b"ab", b"cd"), 2),
        (builtin, 0), (builtin, 1), (chain, 0), (missing, None),
        (chain, 0), (builtin.replace(b'"ab"', b"1234"), None), (builtin, 0),
    ]

    # Match the exact kind, length and spelling even for local names.
    # Similar identifiers and the same bytes in strings stay eligible.
    local = b'fn main()->unit{let NAME="none some packed_slice";}'
    for name in [b"some", b"none", b"packed_slice"]:
        exact = local.replace(b"NAME", name)
        near = local.replace(b"NAME", name.upper())
        yield from [(near, 0), (near, 1), (exact, 0), (exact, 0), (near, 0)]

    # Ineligible repeats and equal-width edits must check every body,
    # including ones following a non-scalar signature. A stale descriptor,
    # field bound, callback edge or prior success must not hide the error.
    for good, old, bad in [
        (LOCAL_OPTION, b"some(3)", b"some(0)"),
        (LOCAL_SLICE, b"33554432,0", b"33554432,1"),
        (FIELD, b"r.n>0", b"r.n<1"),
        (GUARDED, b"if b", b"if 4"),
        (CALLBACK, b"x/2", b"x/0"),
        (const, b"=2", b"=0"),
        (OPTION + left, b"x/2", b"x/0"),
        (b"fn main()->unit needs{native}{let n=pixel_load(0);}" + left, b"x/2", b"x/0"),
    ]:
        yield from [(base, 0), (edited, 2), (good, 0), (good, 0),
                    (good.replace(old, bad), None), (good, 0)]

    # Cover the last input byte, long spans, and a middle-of-file edit
    # among many declarations. Check that counters reset on every frame.
    large = b"".join(f"fn f{i}()->u64{{{i}/2}}".encode() for i in range(1500)) + TINY
    large = large.rjust(65536)
    yield from [
        (large, 0), (large.replace(b"{750/2}", b"{750/3}"), 1500),
        (large.replace(b"{750/2}", b"{750/0}"), None), (large, 0), (large, 1501),
    ]

    yield from token_count_edits(x64)
    yield from multiple_resizes(x64)


def generic_prefix_edits():
    # The first declaration in source order need not be the first cached
    # row. Move later rows across edits with opposite deltas.
    pair = b"record Pair<L,R>(left:L,right:R);"
    box = b"record Box<T>(value:T);"
    main = b"fn main()->unit{let v=read(7);let x=Box(side(9));}"
    read = (b"private fn read(n:u64)->u64{let p:Pair<u64,bool>=Pair(n,true);"
            b"Pair(left:8/2,..p).left}")
    side = b"fn side(x:u64)->u64{x/3}"
    for body in (main + read + side, side + read + main):
        src = pair + box + body
        fixed = src.replace(b"8/2", b"8/4")
        first = fixed.replace(b"8/4", b"8/4+1")
        second = fixed.replace(b"x/3", b"x/3+1")
        yield from [
            (src, 0), (src, 3), (fixed, 2), (first, 2), (second, 1), (second, 3),
            (src.replace(b"x/3", b"x/3+1"), 2), (src, 2),
            (box + pair + body, 0), (src, 0), (src, 3),
        ]
        # The untouched constructor depends on parameter order. Check
        # failures in the prefix as well as in fixed and resized bodies.
        for bad in [src.replace(b"<L,R>", b"<R,L>"), src.replace(b":L,right:R", b":R,right:L"),
                    src.replace(b"right:R", b"left:R"), src.replace(b"Box<T>", b"Box<L>"),
                    src.replace(b"8/2", b"8/0"), second.replace(b"x/3", b"x/0")]:
            yield from [(bad, None), (src, 0), (src, 3)]

    # Even the 32-bit FNV-1a hashes of these equal-length prefixes match.
    # A changed field bound rejects an identical body after a cache hit.
    good = b"record Row<T>(value:T,scale:u8[1..=9]); //c31e96ec\n"
    bad = b"record Row<T>(value:T,scale:u8[3..=9]); //e0eff5b0\n"

    assert len(good) == len(bad) and fnv32(good) == fnv32(bad) == 0x1fc31dbe
    body = b"fn main()->unit{let a=read(7);}fn read(n:u64)->u64{let r=Row(n,2);r.value/r.scale}"
    src = good + body
    yield from [
        (src, 0), (src, 2), (bad + body, None), (src, 0),
        (src.replace(b"[1", b"[0"), None), (src, 0), (src.replace(b"[1", b"[2"), 0),
        (src, 0), (src.replace(b",2)", b",0)"), None), (src, 0),
    ]

    # Changes outside numeric runs invalidate all rows, even if another
    # edit could move them. Include leading, trailing and internal trivia.
    note = good + b'fn note()->bytes{"ab"}' + side.replace(b"x/3}", b"x/3 // end\n}") + TINY
    for other in [note.replace(b"c31e", b"c31f"), note.replace(b"record ", b"record\t"),
                  note.replace(b'"ab"', b'"cd"'), note.replace(b"end", b"END"),
                  note.replace(b"x/3", b"x/3+ // comment\n1"),
                  note.replace(b"fn side", b"fn\tside"), note.replace(b"//c", b"//cc")]:
        yield from [(note, 0), (note, 3), (other, 0)]

    # The two helpers share len's bucket. Change a call target, then remove
    # a helper after a hit. No stale bucket link may satisfy the call.
    chain = box + (b'fn f1035()->u64{f3576()}fn f3576()->u64{len("ab")/2}'
                   b'fn main()->unit{let n=Box(f1035());}')
    yield from [
        (chain, 0), (chain.replace(b"/2", b"/3"), 2), (chain, 2),
        (chain.replace(b"Box(f1035", b"Box(f3576"), 0), (chain, 0), (chain, 3),
        (box + chain[chain.index(b"fn f3576"):], None), (chain, 0),
    ]

    # Mixed prefixes, non-scalar signatures and local options stay cold.
    yield box + TINY, 0
    for cold in [b"record R(v:u64);" + side + TINY, b"enum E{V(u64)}" + side + TINY,
                 b"const N:u64=7;" + side + TINY, ARRAY, LOCAL_OPTION, LOCAL_SLICE,
                 b"fn id<T>(v:T)->T{v}" + TINY, b"fn get(b:Box<u64>)->u64{b.value}" + TINY]:
        yield from [(box + TINY, 1), (box + cold, 0), (box + cold, 0), (box + TINY, 0)]

    # The last generic descriptor is live. Exercise the first function
    # index at the frame limit and check recovery from descriptor overflow.
    pads = b"".join(f"record Pad{i}<T>(x:T);".encode() for i in range(255))
    parts = b"".join(f"fn f{i}()->u64{{{i}/2}}".encode() for i in range(500))
    full = (pads + box + parts + b"fn main()->unit{let n=Box(f250());}").rjust(65536)
    yield from [
        (full, 0), (full, 501), (full.replace(b"{250/2}", b"{250/3}"), 500),
        (pads + pair + box + TINY, None), (full, 0),
    ]


def generic_option_edits():
    # Keep the caller and its scalar neighbor identical across applications.
    # An exact option-field prefix can precede scalar functions. Introducing
    # or removing it must invalidate all rows.
    prefix = b"record Pair<L,R>(left:option<L>,right:option<R>);"
    crossed = b"record Pair<L,R>(left:option<R>,right:option<L>);"
    main = b"fn main()->unit{let v=pick(make());let n=stable(7);}"
    stable = b"fn stable(n:u64)->u64{n/2}"
    scalar = main + b"fn make()->u64{8/2}" + stable + b"private fn pick(x:u64)->u64{x}"
    edited = scalar.replace(b"8/2", b"8/3")
    yield from [(scalar, 0), (scalar, 4), (edited, 3),
                (prefix + edited, 0), (prefix + edited, 4), (prefix + scalar, 3),
                (scalar, 0), (edited, 3)]

    # Every substitution has the same word count. Swapping field payloads
    # can invalidate an unchanged projection. Changing only the producer
    # or consumer breaks the unchanged call in main.
    for left, right in product(("u64", "bool", "bytes"), repeat=2):
        pair = f"Pair<{left},{right}>"
        make = f"fn make()->{pair}{{Pair(none,none)}}".encode()
        pick = f"private fn pick(x:{pair})->option<{left}>{{x.left}}".encode()
        other = f"Pair<{right},{left}>".encode()
        producer = make.replace(pair.encode(), other)
        consumer = pick.replace(pair.encode(), other).replace(b"x.left", b"x.right")
        for forward in (False, True):
            parts = (make, stable, pick, main)
            body = b"".join(reversed(parts) if forward else parts)
            yield prefix + body, 0
            yield crossed + body, 0 if left == right else None
            if left != right:
                fixed = body.replace(b"x.left", b"x.right")
                yield from [
                    (crossed + fixed, 0), (prefix + fixed, None), (prefix + body, 0),
                    (prefix + body.replace(make, producer), None), (prefix + body, 0),
                    (prefix + body.replace(pick, consumer), None),
                    (prefix + fixed.replace(pair.encode(), other), 0),
                ]

    # Change one override, then an unrelated function. Even a successful
    # resize must leave no rows for the next program. Exercise the last
    # descriptor and reuse its name at the first slot after a reset.
    make = (b"fn make()->Pair<u64,bool>{let p:Pair<u64,bool>=Pair(none,none);"
            b"Pair(left:some(8/2),..p)}")
    pick = b"private fn pick(x:Pair<u64,bool>)->option<u64>{x.left}"
    record = prefix + main + make + stable + pick
    update = record.replace(b"8/2", b"8/3")
    grown = update.replace(b"n/2", b"n/2+1")
    pads = b"".join(f"record Pad{i}(x:bool);".encode() for i in range(255))
    yield from [(record, 0), (record, 0), (update, 0), (grown, 0), (grown, 0),
                (pads + grown, 0), (grown, 0), (pads + record, 0),
                (pads + b"record Extra(x:bool);" + record, None), (record, 0)]
    for bad in [
        record.replace(b"right:", b"left:"),
        record.replace(b"option<L>", b"option<option<L>>"),
        record.replace(b"option<L>", b"option<R>"),
        record.replace(b"<u64,bool>", b"<u64>", 1),
        record.replace(b"left:some", b"lost:some"),
        record.replace(b"8/2", b"8/0"),
        grown.replace(b"n/2", b"n/0"),
    ]:
        yield from [(edited, 0), (scalar, 3), (bad, None), (scalar, 0),
                    (scalar, 4), (record, 0), (bad, None), (record, 0)]

    # One changed digit in a sibling field can break either the division
    # in the callee or the constructor in the caller. Neither body changes.
    bounded = (b"record Row<T>(reading:option<T>,scale:u8[1..=9]);"
               b"fn main()->unit{let n=convert(Row(some(7),2));}"
               b"fn convert(x:Row<u64>)->u64{9/x.scale}")
    yield from [
        (bounded, 0), (bounded.replace(b"1..", b"0.."), None),
        (bounded.replace(b"1..", b"3.."), None), (bounded, 0),
        (bounded.replace(b"1..", b"2.."), 0), (scalar, 0), (scalar, 4),
    ]
    yield from reading_cache_edits()
    yield from [(scalar, 0), (edited, 3)]


def reading_cache_edits():
    # Replay the example as one frame in its documented build order.
    root = Path(__file__).resolve().parents[2]
    example = root / "examples/reading-cache"
    app = b"\n".join(path.read_bytes() for path in (
        example / "slots.oil", root / "lib/ascii.oil", root / "lib/parse_u64.oil",
        example / "main.oil"))
    # Restrict one slot at a time. The three typed getters and setters
    # are unchanged. Also check a valid declaration edit and an undo.
    wider = app.replace(b"0..=3", b"0..=4", 1)
    assert wider != app
    yield from [(app, 0), (app, 0), (wider, 0), (app, 0)]
    for key, kind in product("abcd", ("u64", "bool", "bytes")):
        bad = app.replace(f"{key}: option<T>".encode(), f"{key}: option<{kind}>".encode(), 1)
        yield from [(bad, None), (app, 0)]

    # Interrupt valid client edits with failures in the prefix, getters
    # and call sites. A failed edit must not restore the last good frame.
    client = app.replace(b"put_u64(old, first, x)", b"put_u64(old, first, some(5))", 1)
    assert client != app
    for old, new in [
        (b"d: option<T>", b"d: option<T>, extra: T"),
        (b"0..=3", b"0..=2"),
        (b"s.d", b"s.e"),
        (b"empty: Slots<u64>", b"empty: Slots<bool>"),
        (b"some(5)", b"some(false)"),
        (b"put_bytes(staged, last, y)", b"put_bytes(staged, last, some(8))"),
    ]:
        yield from [(client, 0), (client.replace(old, new, 1), None), (app, 0)]


def private_edits():
    # A modifier belongs to the header, even when a spelling change
    # preserves every following byte and the number of tokens.
    main = b"fn main()->unit{let v=left(right(6));}\n"
    left = b"private fn left(x:u64)->u64{x/2}\n"
    right = b"private fn right(x:u64)->u64{x/3}\n"
    for base in (left + right + main, main + left + right):
        grown = base.replace(b"x/2", b"x/2+1")
        shared = base.replace(b"private fn right", b"fn right")
        exported = base.replace(b"private fn right", b"export  fn right")
        yield from [
            (base, 0), (base, 3), (base.replace(b"x/3", b"x/4"), 2), (base, 2),
            (grown, 2), (grown.replace(b"right(6)", b"right(7)"), 2), (grown, 2),
            (grown.replace(b"/3", b"/0"), None), (grown, 0), (base, 2),
            (shared, 0), (shared, 3), (base, 0), (exported, 0), (exported, 3),
            (base, 0), (grown.replace(b"private fn right", b"export  fn right"), 0),
        ]
    base = main + left + right
    for bad in [
        main + left, main + left + b"private", main + left + b"private fn",
        b"private " + base, base + right, base + right.removeprefix(b"private "),
        base.replace(b"private fn right", b"export private fn right"),
        base.replace(b"right(6)", b"right(false)"),
        base.replace(b"right(6)", b"right(6,7)"),
        base.replace(b"x/3", b"left(x)").replace(b"x/2", b"right(x)"),
    ]:
        yield from [(base, 0), (base, 3), (bad, None)]
    # Contextual uses of private are ordinary names. Rebuild the signed
    # bounds of an unchanged helper for edits in its caller.
    names = (b"private fn private(private:i8[-3..=3])->i8{private/2}\n"
             b"fn main()->unit{let private=private(-3);}")
    yield from [
        (names, 0), (names, 2), (names.replace(b"(-3)", b"(-2)"), 1),
        (names.replace(b"(-3)", b"(-4)"), None), (names, 0),
        (names.replace(b"[-3", b"[-4"), 0), (names, 0),
    ]
    # A speculative DFS sees the helper's error first. A fresh check
    # must report the earlier source error in main, with its byte column.
    order = ('// 🌱\r\nfn main()->unit{let a=6/2;let b=later();}\r\n'
             'private fn later()->u64{8/2}').encode()
    yield from [(order, 0), (order, 2), (order.replace(b"/2", b"/0"), None), (order, 0)]
    # Neither private callbacks nor deferred handlers can publish a cache.
    cb = (b"fn main()->unit{let n=apply(half,8);}"
          b"private fn apply(f:fn(u64)->u64,n:u64)->u64{f(n)}"
          b"private fn half(x:u64)->u64{x/2}")
    task = (b"fn main()->unit{let a=defer(act,1);}"
            b"private fn act(x:u64,b:bool)->result{ok(x)}")
    for source, helper in [(cb, b"private fn half"), (task, b"private fn act")]:
        yield from [(base, 0), (base, 3), (source, 0), (source, 0),
                    (source.split(helper)[0], None), (source, 0)]


def signed_edits():
    for source, old, new in [
        (SIGNED_ARG, b"f(-2)", b"f(-1)"), (SIGNED_RETURN, b"-7", b"-8"),
        (SIGNED_LOCAL, b"x/2", b"x/3"),
    ]:
        yield from [(source, 0), (source, 2), (source.replace(old, new), 1)]
    yield from [(SIGNED_LOCAL.replace(b"x/2", b"x/0"), None), (SIGNED_LOCAL, 0)]

    # Exercise each implicit range at both endpoints. An unchanged callee
    # must supply the signed context for positive decimals and the result
    # bounds for the caller's annotated locals. A failed retry clears both.
    for width in (8, 16, 32, 64):
        ty = f"i{width}"
        half = 1 << (width - 1)
        base = (f"fn f(n:{ty})->{ty}{{n/2}}fn main()->unit{{"
                f"let a:{ty}=f({-half});let b:{ty}=f({half-1});}}").encode()
        negative = base.replace(b"n/2", b"n/-2")
        yield from [(base, 0), (base, 2), (negative, 1), (negative, 2),
                    (negative.replace(b"n/-2", b"n/-1"), None), (base, 0)]
        for edge, inside, outside in [(-half, -half + 1, -half - 1), (half - 1, half - 2, half)]:
            call = f"f({edge})".encode()
            yield from [(base.replace(call, f"f({inside})".encode()), 1),
                        (base.replace(call, f"f({outside})".encode()), None), (base, 0)]
        yield from [(base.replace(b"n/2", b"n+1"), None), (base, 0)]

    # A signed header is abandoned on the first forward call. The index
    # and range cursors advance at different rates in the retried headers.
    step = (b"fn step(x:i16[-9..=9])->i8{let q:i8=-6/2;"
            b"mix(x,true,255,-7,4,1)+1}")
    main = b"fn main()->unit{let n:i8=step(-9);}"
    mix = (b"fn mix(a:i64,b:bool,c:u8,d:i8[-7..=-1],e:i32,f:i16[1..=4])"
           b"->i8[-8..=8]{d+1}")
    base = step + main + mix
    grown = base.replace(b"-6/2", b"-6/2+1").replace(b"d+1", b"d+1-1")
    yield from [
        (base, 0), (base, 3), (grown, 1), (grown, 3),
        (grown.replace(b"255,-7", b"255,-6"), 2), (grown, 2), (base, 1),
        (base.replace(b"a:i64", b"a:i32"), 0), (base, 0),
        (base.replace(b"[-8..=8]", b"[-8..=7]"), 0), (base, 0),
    ]
    for bad in [
        base.replace(b"255", b"256"), base.replace(b"-7,4", b"-8,4"),
        base.replace(b"4,1)", b"4,0)"), base.replace(b"[-9", b"[-8"),
        base.replace(b"[-8..=8]", b""), base.replace(b"[-7..=-1]", b"[-7..=-8]"),
        base.replace(b"i16[1", b"i16[-32769"), base.replace(b"i16[1", b"i16[-"),
        base.replace(b"-6/2", b"-6/0").replace(b"d+1", b"d/0"),
        grown.replace(b"d+1-1", b"d+1-"), grown.replace(b"d+1-1", b"d//1-1"),
        grown[:-1], grown[:-1] + b"\0",
    ]:
        yield from [(base, 3), (bad, None), (base, 0)]

    # Unsupported digit-7 parameters and returns must stay cold,
    # even after a signed parameter in the same row.
    for declaration in [
        b"fn f<T>(x:i8,y:T)->i8{x}", b"fn f(x:i8,y:result<bool,u64>)->i8{x}",
        b"fn f(x:i8,y:option<u64>)->i8{x}", b"fn f(x:i8)->result{ok(1)}",
    ]:
        cold = declaration + TINY
        yield from [(base, 3), (cold, 0), (cold, 0), (base, 0)]

    # Fill both 8192-entry tables. Edit the final argument after skipping
    # all 512 callees, then independently exhaust each table on a full check.
    params = ",".join(f"{name}:i{(8, 16, 32)[i % 3]}" for i, name in enumerate("abcdefghijklmnop"))
    rows = b"".join(f"fn f{i}({params})->i64{{p}}".encode() for i in range(512))
    call = b"fn main()->unit{let n=f511(" + b"0," * 15 + b"-128);}"
    full = (rows + call).rjust(65536)
    yield from [(full, 0), (full, 513), (full.replace(b"-128", b"-127"), 512),
                (full.replace(b"-128", b"-129"), None), (full, 0)]
    for extra in [b"fn more(x:i64)->unit{}", b"fn more(x:[u64;1])->unit{}", b"fn more()->i8{0}"]:
        yield from [(full, 513), (rows + extra + call, None), (full, 0)]

    # Use the last indexed entry for an array result. Its tag adds a
    # seventeenth physical word, but the payload fits the argument limit.
    typed = rows[:rows.rindex(b"p:i")] + b"p:result<[u64;1],u64>)->i64{a}"
    caller = call.replace(b"-128", b"ok([8])")
    limit = (typed + caller).rjust(65536)
    yield from [(limit, 0), (limit, 513), (limit.replace(b"ok([8])", b"ok([9])"), 512),
                (limit.replace(b"ok([8])", b"ok(999)"), None), (limit, 0),
                (typed + b"fn more(x:result<[u64;1],u64>)->unit{}" + caller, None)]

    # Two option words consume one indexed entry. Move one signed
    # parameter to another function to keep entry 8192 occupied.
    typed = b"fn pad(x:i64)->unit{}" + rows[:rows.rindex(b"o:i")] + b"o:[option<bool>;1])->i64{a}"
    caller = (b"fn main()->unit{let r:result<option<bool>,u64>=err(1);match r{ok(v){let x=f511(-128,"
              + b"0," * 13 + b"[v]);}err(e){}}}")
    limit = (typed + caller).rjust(65536)
    yield from [(limit, 0), (limit, 514), (limit.replace(b"-128", b"-127"), 513),
                (limit.replace(b"-128", b"-129"), None), (limit, 0),
                (typed + b"fn more(x:[option<bool>;1])->unit{}" + caller, None)]


def array_edits(x64):
    # Replay the exact indexed parameter and return type for all 36 slots.
    # Even a single word must retain its array identity.
    for n in range(1, 9):
        values = ",".join(map(str, range(n)))
        base = (f"fn echo(a:[u64;{n}])->[u64;{n}]{{a}}"
                f"fn main()->unit{{let v=echo([{values},])[0];}}").encode()
        yield from [(base, 0), (base, 2)]
        for i in range(n):
            yield base.replace(b")[0]", f")[0+{i}]".encode()), 1
        yield from [(base.replace(b")[0]", f")[0+{n}]".encode()), None), (base, 0)]

    # Change the last element and the constant index in different bodies.
    # The signed argument between arrays and the trailing u8 consume range
    # pairs independently of indexed types and the extra argument words.
    make = b"private fn make(x:u64)->[u64;1+2]{[x,0,3]}"
    pick = b"fn pick(a:[u64;2],i:i8[-2..=2],b:[u64;3],k:u8)->u64{wrap_add(a[0],b[1])}"
    main = b"fn main()->unit{let n=pick([1,2],-2,make(7),255);}"
    for base in (make + pick + main, main + pick + make):
        last = base.replace(b",0,3]", b",0,3+4]")
        index = base.replace(b"b[1]", b"b[1+1]")
        both = last.replace(b"b[1]", b"b[1+1]")
        yield from [
            (base, 0), (base, 3), (last, 2), (index, 1), (index, 3), (both, 2),
            (both.replace(b"[1,2]", b"[1,2+3]"), 2), (both, 2), (base, 1),
            (base.replace(b"b[1]", b"b[2]").replace(b",0,3]", b",0,5]"), 1), (base, 1),
            (base.replace(b";1+2]", b";2+1]"), 0), (base, 0),
        ]
        for bad in [
            base.replace(b"-2,make", b"-3,make"), base.replace(b"255", b"256"),
            base.replace(b"b[1]", b"b[3]"), index.replace(b"1+1]", b"1+2]"),
            base.replace(b"b[1]", b"b[1/0]"), base.replace(b"b[1]", b"b[1-2]"),
            base.replace(b"b[1]", b"b[18446744073709551615+1]"),
            base.replace(b"b[1]", b"b[k]"), base.replace(b",0,3]", b",0,3/0]"),
            base.replace(b"[1,2]", b"[1]"), base.replace(b";2]", b";3]"),
            base.replace(b";1+2]", b";1+8]"), base.replace(b";1+2]", b";1/0]"),
        ]:
            yield from [(base, 3), (bad, None), (base, 0)]

    # Keep resized local lengths, range endpoints and structural edits
    # on the full path even if the new type or value is equivalent.
    local = b"fn f()->u64{let a:[u64;2]=[7,8];let x:u64[0..=9]=8;a[0]}" + TINY
    param = b"fn f(a:[u64;2])->u64{a[0]}" + TINY
    for before, after in [
        (local, local.replace(b";2]", b";2+0]")),
        (local, local.replace(b"=9]", b"=9+0]")),
        (local, local.replace(b"[0..", b"[0+0..")),
        (local, local.replace(b"[7,8]", b"[7,8,]")),
        (local, local.replace(b"a[0]", b"a[(0+1)]")),
        (param, param.replace(b";2]", b";3]")),
    ]:
        yield from [(before, 0), (before, 2), (after, 0)]
    named = b"const N:u64=2;fn f(a:[u64;N])->u64{a[N-1]}" + TINY
    yield from [(named, 0), (named, 0), (named.replace(b"=2", b"=3"), 0),
                (named.replace(b"N-1", b"N-0"), None), (named, 0)]
    for cold in [
        b"fn f(a:[u64;2],b:option<u64>)->u64{a[0]}" + TINY,
        b"fn f(a:[u64;2],b:fn()->u64)->u64{a[0]}" + TINY,
        b"fn f(a:[u64;2])->u64{let b=some(0);a[0]}" + TINY,
    ]:
        yield from [(cold, 0), (cold, 0)]

    # A changed projection can change the alignment of the next string.
    text = pick + b'fn text()->bytes{"pad"}' + TINY
    yield from [(text, 0), (text.replace(b"a[0]", b"a[1]"), 1 if x64 else 2)]
    # The first error in source order precedes the forward reference.
    order = b"fn main()->unit{let a=[1][0];let b=later([2]);}fn later(x:[u64;1])->u64{x[0]}"
    yield from [(order, 0), (order, 2), (order.replace(b"[0]", b"[0+1]"), None), (order, 0)]

    # Fill all 16 argument words and 64 live slots. Grow the caller to
    # exactly one full frame and reject each independent slot overflow.
    wide = (b"fn wide(a:[u64;8],b:[u64;8])->[u64;8]{" +
            b"".join(f"let c{i}=b;".encode() for i in range(6)) + b"c5}"
            b"fn main()->unit{let v=wide([0,1,2,3,4,5,6,7],[7,6,5,4,3,2,1,0])[7];}")
    padded = wide.rjust(65534)
    limit = padded.replace(b")[7]", b")[7-1]")
    yield from [(padded, 0), (limit, 1), (limit, 2), (padded, 1),
                (wide.replace(b";8])", b";8],x:u64)"), None), (padded, 0),
                (wide.replace(b"c5}", b"let extra=0;c5}"), None), (padded, 0)]


def array_get_edits():
    # A miss still produces a result. Reuse the reader for every caller
    # edit and recheck the reader itself when the index expression grows.
    for n in range(1, 9):
        values = ",".join(map(str, range(n)))
        base = (f"fn read(a:[u64;{n}],i:u64)->u64"
                "{match array_get(a,i/1){ok(v){v}err(e){e}}}"
                f"fn main()->unit{{let x=read([{values}],0);}}").encode()
        yield from [(base, 0), (base, 2)]
        for i in range(1, n + 1):
            yield base.replace(b"],0)", f"],{i})".encode()), 1
        large = base.replace(b"],0)", b"],0+18446744073709551615)")
        yield from [(large, 1), (large.replace(b"i/1", b"i/1%2"), 1),
                    (large.replace(b"i/1", b"i/1%0"), None), (base, 0)]

    # Resize both operands across forward calls. A cached header still
    # constrains each argument. Errors in either match arm must also retry.
    make = b"fn make(n:u8)->[u64;2]{[7,n]}"
    index = b"fn index(i:u8)->u64{i/2}"
    main = (b"fn main()->unit{let r=array_get(make(255),index(4),);"
            b"let x=match r{ok(v){v/3}err(e){e%5}};}")
    for base in (make + index + main, main + make + index):
        grown = base.replace(b"[7,n]", b"[7+1,n]").replace(b"i/2", b"i/2+1")
        yield from [(base, 0), (grown, 1), (grown, 3),
                    (grown.replace(b"255", b"254").replace(b"(4)", b"(2)"), 2),
                    (grown, 2), (base, 1)]
        for old, new in [
            (b"255", b"256"), (b"index(4)", b"index(4+252)"), (b"i/2", b"i/0"),
            (b"v/3", b"v/0"), (b"e%5", b"e%0"), (b"make(255)", b"index(4)"),
            (b"index(4)", b"make(5)"), (b"index(4)", b"-1"),
            (b",index(4),", b""), (b"index(4),", b"index(4),0"),
        ]:
            yield from [(base, 3), (base.replace(old, new), None), (base, 0)]

    # Fresh checking reaches the division before the first array_get.
    # Speculative dependency order encounters the index helper's error first.
    order = main.replace(b"let r=", b"let n=9/2;let r=") + make + index
    yield from [(order, 0), (order, 3), (order.replace(b"/2", b"/0"), None), (order, 0)]

    # These nine-byte names share array_get's bucket (949). Renaming only
    # the declaration switches a call between a constrained scalar helper
    # and the native result operation without moving a single token.
    helper = b"private fn array_get(a:[u64;2],i:u64[0..=1])->u64{arry02165(a,i)}"
    other = b"fn arry02165(a:[u64;2],i:u64)->u64{a[0]}"
    call = b"fn main()->unit{let x=array_get([4,5],1);}"
    for user in (other + helper + call, call + helper + other):
        native = user.replace(b"fn array_get", b"fn arry03562")
        matched = native.replace(call, ARRAY_GET)
        scalar = user.replace(b"let x=", b"let x:u64=")
        yield from [
            (user, 0), (user, 3), (user.replace(b"],1)", b"],0)"), 2),
            (user.replace(b"],1)", b"],2)"), None), (native, 0), (native, 3),
            (native.replace(b"],1)", b"],2)"), 2), (user, 0), (user, 3),
            (user.replace(b"=array_get", b"=arry03562"), None),
            (matched, 0), (matched, 3), (user.replace(call, ARRAY_GET), None),
            (scalar, 0), (scalar, 3), (native.replace(b"let x=", b"let x:u64="), None),
            (user, 0), (user, 3), (user.replace(b"a[0]", b"a[2]"), None),
            (user, 0), (user, 3), (user + helper, None),
        ]

    # Adding a function with the same return type can still turn a legal
    # miss into a range error. Removing it restores the native operation.
    miss = ARRAY_GET.replace(b"],1)", b"],2)")
    limited = b"fn array_get(a:[u64;2],i:u8[0..=1])->result{ok(a[0])}"
    yield from [(miss, 0), (miss, 1), (miss + limited, None),
                (ARRAY_GET + limited, 0), (ARRAY_GET + limited, 0),
                (miss + limited, None), (miss, 0), (miss, 1), (ARRAY_GET, 0)]

    # Scalar results crossing a signature and callbacks named array_get are
    # ineligible, even when all other signatures could be reused.
    for cold in [
        b"fn get()->result{array_get([1],0)}fn main()->unit{let r=get();}",
        b"fn take(r:result)->unit{}fn main()->unit{take(array_get([1],0))}",
        b"fn apply(array_get:fn(u64)->u64)->u64{array_get(0)}" + TINY,
    ]:
        yield from [(ARRAY_GET, 1), (cold, 0), (cold, 0), (cold.replace(b"0)", b"1)"), 0),
                    (ARRAY_GET, 0)]


def array_set_edits():
    # A local result keeps the exact array width, including a one-word
    # array. Change the caller through every hit, the first miss and MAX.
    for n in range(1, 8):
        values = ",".join(map(str, range(n)))
        base = (f"fn edit(a:[u64;{n}],i:u64,x:u64)->u64{{"
                f"let r:result<[u64;{n}],u64>=array_set(a,i,x);"
                f"match r{{ok(b){{b[{n-1}]}}err(e){{e}}}}}}"
                f"fn main()->unit{{let y=edit([{values}],0,9);}}").encode()
        yield from [(base, 0), (base, 2)]
        for i in range(1, n + 1):
            yield base.replace(b"],0,", f"],{i},".encode()), 1
        large = base.replace(b"],0,", b"],0+18446744073709551615,")
        wrong = large.replace(f";{n}],u64>".encode(), f";{n+1}],u64>".encode())
        yield from [(large, 1), (large, 2), (wrong, None), (base, 0),
                    (base.replace(f"b[{n-1}]".encode(), f"b[{n}]".encode()), None), (base, 0)]

    # A try inside a branch need not put a result in the signature.
    # Reuse the array return type when editing its caller and vice versa.
    local = (b"fn keep(a:[u64;2],i:u64)->[u64;2]{let r=if i>0{let b=try array_set(a,i,9);"
             b"array_set(b,0,a[1])}else{array_set(a,0,5)};match r{ok(b){b}err(e){a}}}"
             b"fn main()->unit{let y=keep([1,2],1)[0];}")
    grown = local.replace(b"i,9", b"i,9+1")
    yield from [(local, 0), (local, 2), (grown, 1), (grown.replace(b"],1)", b"],2)"), 1),
                (grown, 1), (grown.replace(b"a[1]", b"a[2]"), None), (local, 0)]
    for bad, good in [(WIDE_SET, WIDE_SET.replace(b",7]", b"]")),
                      (WIDE_RESULT, WIDE_RESULT.replace(b";8]", b";7]"))]:
        yield from [(good, 0), (good, 1), (bad, None), (good, 0)]

    # Resize each operand across forward calls. Even on a known miss the
    # replacement and both match arms must still be checked.
    main = (b"fn main()->unit{let n=9/2;let r=array_set(make(8/2),6/2,value(4/2),);"
            b"let y=match r{ok(b){b[1]}err(e){e%5}};}")
    make = b"fn make(n:u8)->[u64;2]{[7,n]}"
    value = b"fn value(n:u8)->u64{n/2}"
    base = main + make + value
    yield from [(base, 0), (base, 3)]
    for expr in [b"8/2", b"6/2", b"4/2"]:
        grown = base.replace(expr, expr + b"+1")
        yield from [(grown, 2), (grown, 3), (grown.replace(expr, expr + b"/0"), None), (base, 0)]
    # A speculative check visits value before main. Retry to recover the
    # earlier division in main, then progressively repair the three operands.
    yield from [(base, 3), (base.replace(b"/2", b"/0"), None), (base, 0)]
    broken = main.replace(b"/2", b"/0") + make + value
    for _ in range(3):
        broken = broken.replace(b"/0", b"/2", 1)
        yield from [(base, 3), (broken, None), (base, 0)]
    for old, new in [
        (b"make(8/2)", b"7"), (b"[7,n]", b"[true,n]"), (b"6/2", b"false"),
        (b"value(4/2)", b"-1"), (b"value(4/2)", b"cell(0)"), (b"4/2", b"256"),
        (b"value(4/2),", b""), (b"value(4/2),", b"value(4/2),0"), (b"e%5", b"e%0"),
    ]:
        yield from [(base, 3), (base.replace(old, new), None), (base, 0)]

    # A tag and seven payload words fill the result registers. The tag is
    # exempt from the 16 argument words but consumes a live slot. There
    # are 17 parameter words, seven from try and five eight-word locals.
    wide = (b"fn pass(r:result<[u64;7],u64>,a:[u64;8],i:u64)->result<[u64;7],u64>{"
            b"let b=try r;" + b"".join(f"let c{i}=a;".encode() for i in range(5)) +
            b"array_set(b,i,c4[7])}"
            b"fn main()->unit{let x=pass(array_set([0,1,2,3,4,5,6],6,7),[0,1,2,3,4,5,6,7],0);}")
    for source, changed, count in [(wide, wide.replace(b"c4[7]", b"c4[6]"), 2),
                                   (ARRAY_SET, ARRAY_SET.replace(b"mark(42)", b"mark(43)"), 5)]:
        yield from [(base, 3), (source, 0), (source, count), (changed, count - 1), (base, 0)]
    for bad in [
        wide.replace(b"i:u64)", b"i:u64,x:u64)"), wide.replace(b"let b=", b"let extra=0;let b="),
        wide.replace(b"5,6],6", b"5,6,7],6"), wide.replace(b"5,6],6", b"5],6"),
        wide.replace(b";7],u64>", b";8],u64>"), ARRAY_SET.replace(b"ok(b)\n", b"ok([1])\n"),
        ARRAY_SET.replace(b"ok(b)\n", b"ok(7)\n"),
        b"fn f()->result<u64,bool>{let b=try array_set([0],1,2);ok(b[0])}" + TINY,
        b"fn f(r:result<u64,[u64;1]>)->unit{}" + TINY,
        b"fn f(r:result<[u64;1],bool>)->unit{}" + TINY,
        b"fn f(r:option<[u64;1]>)->unit{}" + TINY,
    ]:
        yield from [(base, 3), (bad, None), (base, 0)]

    # All three names hash to bucket 3401. Switch a call between the native
    # result and a scalar helper without moving any token, in both orders.
    call = b"fn main()->unit{let r=array_set([4,5],2,8);}"
    helper = b"private fn array_set(a:[u64;2],i:u64,x:u8[0..=8])->u64{arry00277(a,i,x)}"
    other = b"fn arry00277(a:[u64;2],i:u64,x:u64)->u64{a[1]}"
    for user in (call + helper + other, other + helper + call):
        native = user.replace(b"fn array_set", b"fn arry03496")
        scalar = user.replace(b"let r=", b"let r:u64=")
        matched = native.replace(b"let r=", b"let r:result<[u64;2],u64>=")
        yield from [
            (user, 0), (user, 3), (native, 0), (native, 3),
            (native.replace(b",8)", b",9)"), 2), (user.replace(b",8)", b",9)"), None),
            (scalar, 0), (scalar, 3), (scalar.replace(b"fn array_set", b"fn arry03496"), None),
            (matched, 0), (matched, 3), (matched.replace(b"fn arry03496", b"fn array_set"), None),
            (user, 0), (user, 3), (user.replace(b"a[1]", b"a[2]"), None),
        ]
    limited = b"fn array_set(a:[u64;2],i:u8[0..=1],x:u64)->result<[u64;2],u64>{ok(a)}"
    callback = b"fn apply(array_set:fn(u64)->u64)->u64{array_set(0)}" + TINY
    yield from [(call, 0), (call, 1), (call + limited, None), (call, 0),
                (call.replace(b"],2,", b"],1,") + limited, 0), (call, 0), (call, 1),
                (callback, 0), (callback, 0), (call, 0)]


def array_result_edits():
    # Cross both update indices (all hits and the first miss) with every
    # constant projection. Each coordinate changes a different body. The
    # fourth body always supplies the same typed result to the next call.
    for n in range(1, 8):
        result = f"result<[u64;{n}],u64>"
        values = ",".join(map(str, range(n)))
        make = f"fn make(a:[u64;{n}],i:u64)->{result}{{array_set(a,i,8/2)}}"
        for forward in (False, True):
            previous = None
            for k, i, j in product(range(n), range(n + 1), range(n + 1)):
                edit = (f"private fn edit(r:{result},d:i8[-2..=2],x:u8[1..=9])->{result}"
                        f"{{let b=try r;array_set(b,{j},x)}}")
                pick = f"fn pick(r:{result})->u64{{match r{{ok(b){{b[{k}]}}err(e){{e/2}}}}}}"
                main = f"fn main()->unit{{let n=9/2;let v=pick(edit(make([{values}],{i}),-2,9));}}"
                parts = (make, edit, pick, main)
                source = "".join(reversed(parts) if forward else parts).encode()
                hits = 0 if previous is None else sum(a == b for a, b in zip(previous, parts))
                yield source, hits
                previous = parts

            # Move multiple declarations, then fail after replaying their
            # headers. In forward order a cold check sees main's error
            # before reaching make, even though reuse visits make first.
            grown = source.replace(b"8/2", b"8/2+1").replace(b"e/2", b"e/2+1")
            yield from [(source, 4), (grown, 2), (grown, 4), (source, 2)]
            for bad in [
                source.replace(b"-2,9", b"-3,9"), source.replace(b"-2,9", b"-2,0"),
                source.replace(b"/2", b"/0"), grown.replace(b"e/2", b"e/0"),
                source.replace(f"b[{n-1}]".encode(), f"b[{n}]".encode()),
                source.replace(b"try r", b"try false"),
                source.replace(b"8/2", b"false"),
            ]:
                yield from [(source, 4), (bad, None), (source, 0)]

    # Keep the caller byte-identical while changing just the producer,
    # just the consumer, or both. All headers retain their token positions.
    call = b"fn main()->unit{take(give())}"
    give = b"fn give()->result<[u64;1],u64>{err(1)}"
    take = b"fn take(r:result<[u64;1],u64>)->unit{}"
    base = call + take + give
    yield base, 0
    for n in range(2, 9):
        width = f";{n}]".encode()
        producer, consumer = give.replace(b";1]", width), take.replace(b";1]", width)
        yield from [(base, 3), (call + consumer + producer, 0 if n <= 7 else None), (base, 0)]
        for stale in [call + take + producer, call + consumer + give]:
            yield from [(base, 3), (stale, None), (base, 0)]

    # Swapping two widths preserves the arity, digit sequence and total
    # stack words. A changed header must still invalidate the caller.
    pair = (b"fn pair(a:result<[u64;1],u64>,b:result<[u64;2],u64>)->unit{}"
            b"fn main()->unit{pair(ok([4]),ok([5,6]))}")
    swapped = pair.replace(b";1]", b";2]", 1).replace(b";2],u64>)->", b";1],u64>)->")
    miss = pair.replace(b"ok([4])", b"err(42)")
    yield from [(base, 3), (pair, 0), (pair, 2), (swapped, None), (pair, 0),
                (miss, 0), (miss.replace(b"42", b"43"), 1), (base, 0)]

    # Digit 7 also covers other pairs and generic payloads. Even after
    # an eligible result, one unsupported type must keep every body cold.
    for declaration in [
        b"fn f(r:result<[u64;1],u64>,s:result)->unit{}",
        b"fn f(r:result<[u64;1],u64>,s:result<bool,u64>)->unit{}",
        b"fn f<T>(r:result<[u64;1],u64>,s:result<T,u64>)->unit{}",
        b"fn f(r:result<[u64;1],u64>)->result<bytes,u64>{err(1)}",
        b"fn f(r:result<[u64;1],u64>)->unit{let x=some(1);}",
    ]:
        cold = base + declaration
        yield from [(base, 3), (cold, 0), (cold, 0), (cold.replace(b"err(1)", b"err(2)"), 0),
                    (base, 0)]

    # All three names hash to bucket 3401. Only the private function
    # constrains the index, even though its result matches the builtin.
    main = b"fn main()->unit{let x=arry00277(array_set([4,5],1,9));}"
    helper = b"private fn array_set(a:[u64;2],i:u8[0..=1],x:u64)->result<[u64;2],u64>{ok(a)}"
    pick = b"fn arry00277(r:result<[u64;2],u64>)->u64{match r{ok(b){b[1]}err(e){e}}}"
    for shadow in (main + helper + pick, pick + helper + main):
        native = shadow.replace(b"fn array_set", b"fn arry03496")
        direct = native.replace(b"(array_set", b"(arry03496")
        yield from [
            (shadow, 0), (shadow, 3), (shadow.replace(b"],1,", b"],2,"), None),
            (native, 0), (native, 3), (native.replace(b"],1,", b"],2,"), 2),
            (direct.replace(b"],1,", b"],2,"), None), (direct, 0), (direct, 3),
            (native, 0), (native, 3), (shadow, 0), (shadow, 3),
            (shadow.replace(b"b[1]", b"b[2]"), None),
        ]


def option_array_edits():
    # Extract the element from a typed result so even the caller can be
    # checked without relaxing the some/none exclusions. Exercise every
    # fixed read and write position, moving two different bodies at once.
    for item, n, forward in product(("u64", "bool", "bytes"), range(1, 5), (False, True)):
        ty = f"[option<{item}>;{n}]"
        values = ",".join(["v"] * n)
        copy = (f"private fn copy(a:{ty},s:i8[-2..=2])->{ty}"
                "{let keep=a;array_with(a,0,keep[0])}")
        read = (f"fn read(a:{ty},i:u8)->u64{{let old:option<{item}>=a[0];"
                f"let got:result<option<{item}>,u64>=array_get(a,i);9/2}}")
        main = (f"fn main()->unit{{let x=8/2;let r:result<option<{item}>,u64>=err(7);"
                f"match r{{ok(v){{let a=[{values}];let b=copy(a,-2);let m=read(b,4);}}err(e){{}}}}}}")
        base = (main + read + copy if forward else copy + read + main).encode()
        yield from [(base, 0), (base, 3), (base.replace(b"read(b,4)", b"read(b,0)"), 2), (base, 2)]
        for i in range(n):
            moved = base.replace(b"a[0]", f"a[0+{i}]".encode()).replace(b"with(a,0,", f"with(a,0+{i},".encode())
            alias = base.replace(b"keep[0]", f"keep[0+{i}]".encode())
            yield from [(moved, 1), (moved, 3), (base, 1), (alias, 2), (base, 2)]
        # Changing the argument name requires a new snapshot, even if
        # the two arrays have the same type and all token positions match.
        original = base.replace(b"read(b,4)", b"read(a,4)")
        yield from [(original, 0), (original, 3), (base, 0)]
        for bad in [
            base.replace(b"a[0]", f"a[{n}]".encode()),
            base.replace(b"keep[0]", f"keep[0+{n}]".encode()),
            base.replace(b"with(a,0,", f"with(a,{n},".encode()),
            base.replace(b"copy(a,-2)", b"copy(a,-3)"),
            # Before the forward call main fails first, even if a warm
            # attempt encounters the invalid projection in copy first.
            base.replace(b"8/2", b"8/0").replace(b"keep[0]", b"keep[9]"),
        ]:
            yield from [(base, 3), (bad, None), (base, 0)]

    # A checked update fits three elements plus its result tag. Replay
    # both indexed parameters and the result across try and a forward call.
    for item, n in product(("u64", "bool", "bytes"), range(1, 4)):
        ty = f"[option<{item}>;{n}]"
        result = f"result<{ty},u64>"
        base = ("fn main()->unit{let r=pass(err(7),0);}"
                f"fn pass(r:{result},i:u64)->{result}{{let b=try r;change(b,i)}}"
                f"fn change(a:{ty},i:u64)->{result}{{array_set(a,i,a[0])}}").encode()
        yield from [(base, 0), (base, 3)]
        for i in range(n + 1):
            yield base.replace(b"err(7),0", f"err(7),{i}".encode()), 3 if i == 0 else 2
        yield from [(base, 2), (base.replace(b"a[0]", b"a[0+0]"), 2),
                    (base.replace(b"a[0]", b"a[0/0]"), None), (base, 0)]
        # A computed length on just one parameter or return must be cold
        # even if the compiler gives all four occurrences the same type.
        parts = base.split(ty.encode())
        for i in range(1, len(parts)):
            computed = (ty.encode().join(parts[:i]) + ty.replace("]", "+0]").encode()
                        + ty.encode().join(parts[i:]))
            yield from [(base, 3), (computed, 0), (computed, 0), (base, 0)]
        wide = base.replace(f";{n}]".encode(), b";4]")
        yield from [(base, 3), (wide, None), (base, 0)]

    # Equal-size argument slots do not identify an option's payload. Keep
    # both calls byte-identical while changing either end of the contract.
    call = b"fn main()->unit{take(give())}"
    give = b"fn give()->result<[option<bool>;2],u64>{err(8/2)}"
    take = b"fn take(r:result<[option<bool>;2],u64>)->unit{}"
    base = call + give + take
    yield base, 0
    for changed in [b"[option<u64>;2]", b"[option<bytes>;2]", b"[u64;4]", b"[option<bool>;3]"]:
        a = give.replace(b"[option<bool>;2]", changed)
        b = take.replace(b"[option<bool>;2]", changed)
        yield from [(base, 3), (call + a + b, 0), (call + a + b, 3), (base, 0)]
        for stale in [call + a + take, call + give + b]:
            yield from [(base, 3), (stale, None), (stale, None), (base, 0)]

    # The two declarations have identical token positions and FNV hashes.
    # The two callers share a compiler bucket. Neither collision can hide
    # an invalidated header, a different call or a removed declaration.
    good = b"fn take(a:[option<bool>;2])->unit //bec0a54c\n{}"
    bad = b"fn take(a:[option<bool>;3])->unit //63784130\n{}"
    assert len(good) == len(bad) and fnv32(good) == fnv32(bad) == 0xf47af836
    one = b"fn f1338(a:[option<bool>;2])->unit{take(a)}"
    two = b"fn f1600(a:[option<bool>;2])->unit{f1338(a)}"
    chain = TINY + two + one
    src = chain + good
    yield from [(src, 0), (src, 4), (chain + bad, None), (src, 0),
                (src.replace(b"{f1338(a)", b"{f1600(a)"), None), (src, 0),
                (src, 4), (TINY + two + good, None), (src, 0)]

    # Two four-element arrays fill the argument budget. Six more copies
    # fill all 64 slots. Keep the computed return and changed effect cold.
    wide = (b"fn wide(a:[option<u64>;4],b:[option<u64>;4])->[option<u64>;4] needs{stdout}{"
            + b"".join(f"let c{i}=b;".encode() for i in range(6))
            + b"array_with(c5,3,a[1])}" + TINY)
    computed = wide.replace(b";4] needs", b";2+2] needs")
    yield from [(wide, 0), (wide, 2), (wide.replace(b"a[1]", b"a[2]"), 1),
                (computed, 0), (computed, 0), (wide, 0), (wide.replace(b"stdout", b"stderr"), 0),
                (wide, 0)]
    for bad in [wide.replace(b";4])", b";4],n:u64)"), wide.replace(b"let c5", b"let n=0;let c5"),
                wide.replace(b";4]", b";5]"), wide.replace(b";4]", b";0]"),
                wide.replace(b"option<u64>", b"option<u8>"), wide.replace(b"array_with", b"array_set")]:
        yield from [(wide, 2), (bad, None), (wide, 0)]

    # Constants, generic prefixes, scalar options and constructors remain
    # ineligible even in a program with a supported array signature.
    named = b"const N:u64=2;fn f(a:[option<bool>;N])->unit{let x=a[1];}" + TINY
    yield from [(named, 0), (named, 0), (named.replace(b"=2", b"=3"), 0),
                (named.replace(b"=2", b"=1"), None), (src, 0)]
    for cold in [
        b"record Box<T>(v:T);" + src, src.replace(b";2]", b";(2)]"),
        src + b"fn f(a:[option<bool>;2])->option<bool>{a[1]}",
        src + b"fn f(a:[option<bool>;2])->result<option<bool>,u64>{array_get(a,0)}",
        src + b"fn f(a:[option<bool>;2],v:option<bool>)->unit{}",
        src.replace(TINY, b"fn main()->unit{take([none,some(true)])}"),
        src.replace(TINY, LOCAL_OPTION), src.replace(TINY, LOCAL_SLICE),
    ]:
        yield from [(src, 4), (cold, 0), (cold, 0), (src, 0)]


def option_result_edits():
    # Both results occupy three words. Change just one signature at a
    # time, without any some/none identifiers that would mask a cache hit.
    array = b"result<[u64;2],u64>"
    give = b"fn give()->" + array + b"{err(8/2)}"
    take = b"fn take(r:" + array + b")->unit{match r{ok(v){}err(e){}}}"
    main = b"fn main()->unit{let x=give();take(err(9))}"
    control = give + take + main
    yield control, 0
    payloads = [
        (b"result<option<u64>,u64>", b"1234", b"1235", b"x/2"),
        (b"result<option<bool>,u64>", b"true", b"false", b"if x{1}else{0}"),
        (b"result<option<bytes>,u64>", b'"ab"', b'"cd"', b"len(x)"),
    ]
    for result, value, changed, use in payloads:
        for cold in [give.replace(array, result) + take + main,
                     give + take.replace(array, result) + main]:
            yield from [(control, 3), (cold, 0), (cold, 0), (cold.replace(b"8/2", b"8/3"), 0),
                        (control, 0), (control, 3), (cold.replace(b"8/2", b"8/0"), None), (control, 0)]

        # An err-only local needs no option constructor. Keep the scalar
        # signatures, then introduce some or none and undo the edit.
        local = (b"fn read()->u64{let r:" + result + b"=err(8/2);match r{ok(v){1}err(e){e}}}"
                 b"fn main()->unit{let n=read();}")
        yield from [(local, 0), (local, 2), (local.replace(b"8/2", b"8/3"), 1),
                    (local.replace(b"8/2", b"8/0"), None), (local, 0)]
        for init in [b"ok(some(" + value + b"))", b"ok(none)"]:
            success = local.replace(b"err(8/2)", init)
            yield from [(local, 2), (success, 0), (success, 0), (local, 0)]

        # try extracts the whole option. Its type must agree with both
        # neighbors, even when the calls and the relay never change.
        make = b"private fn make()->" + result + b"{ok(some(" + value + b"))}"
        relay = b"fn relay(r:" + result + b")->" + result + b"{let item=try r;ok(item)}"
        read = (b"fn read(r:" + result + b")->u64{match r{ok(v){match v{some(x){" +
                use + b"}none{0}}}err(e){e/2}}}")
        call = b"fn main()->unit{let n=read(relay(make()));}"
        for forward in (False, True):
            parts = (make, relay, read, call)
            source = b"".join(reversed(parts) if forward else parts)
            absent = source.replace(b"some(" + value + b")", b"none")
            miss = absent.replace(b"ok(none)", b"err(18446744073709551615)")
            overflow = absent.replace(b"ok(none)", b"err(18446744073709551616)")
            yield from [(source, 0), (source, 0), (source.replace(value, changed), 0),
                        (absent, 0), (miss, 0), (overflow, None), (source, 0)]
            for other, wrong, _, consume in payloads:
                if result == other:
                    continue
                # All three original literals are four bytes. Replacing
                # just the literal leaves every subsequent offset intact.
                producer = make.replace(result, other).replace(value, wrong)
                consumer = read.replace(result, other).replace(use, consume)
                fixed = source.replace(result, other).replace(value, wrong).replace(use, consume)
                yield from [(source.replace(value, wrong), None), (source, 0),
                            (source.replace(make, producer), None), (source, 0),
                            (source.replace(read, consumer), None), (fixed, 0), (source, 0)]
            for bad in [
                source.replace(b"try r;", b"try r;let again=try item;"),
                source.replace(b"->" + result + b"{let item=try r;ok(item)}",
                               b"->result<u64,bool>{let item=try r;ok(0)}"),
                source.replace(b"ok(item)", b"ok(some(item))"),
                source.replace(b"e/2", b"e/0"),
                source.replace(b"fn make", b"fn lost"),
            ]:
                yield from [(bad, None), (source, 0)]
        yield control, 0

    # Follow both tags through a local. The unchanged division depends
    # on the exact payload bound in this frame.
    known = (b"fn main()->unit{let r:result<option<u64>,u64>=ok(some(7));"
             b"match r{ok(v){match v{some(n){let x=42/n;}none{}}}err(e){}}}")
    yield from [(known, 0), (known.replace(b"7", b"6"), 0),
                (known.replace(b"7", b"0"), None), (known, 0)]

    # The real lookup combines two try bindings, a generic row and all
    # three payloads. Edit the leaf of the forward call chain in isolation.
    lookup = (Path(__file__).resolve().parents[2] / "tests/result-options/lookup.oil").read_bytes()
    edited = lookup.replace(b'"sample"', b'"edited"')
    assert edited != lookup
    flag = edited.replace(b"fn label() -> bytes", b"fn label() -> bool").replace(b'"edited"', b"true")
    yield from [(lookup, 0), (lookup, 0), (edited, 0), (flag, None), (edited, 0)]
    for old, new in [
        (b"fn label() -> bytes needs { stdout }", b"fn label() -> bytes needs { stdout, args }"),
        (b"try lookup(i)", b"try enabled"),
        (b"some(len(value))", b"some(value)"),
        (b"option<bool>, u64", b"option<bool>, bool"),
        (b"option<bytes>", b"option<option<bytes>>"),
        (b"ok(some(false))", b'ok(some("bad"))'),
    ]:
        yield from [(edited.replace(old, new, 1), None), (edited, 0)]
    yield from [(control, 0), (control, 3)]


def token_count_edits(x64):
    """Change one arithmetic run. Count real skips and check every reply against the compiler."""
    main = b"fn main()->unit{let n=left(side(7));}"
    left = b"fn left(x:u64)->u64{x/2}"
    side = b"fn side(x:u64)->u64{x/9}"
    for base in (left + side + main, main + left + side):
        grown = base.replace(b"x/2", b"x/2+1")
        same_size = base.replace(b"x/2", b"x/2  ")
        yield from [
            (base, 0), (grown, 2), (grown, 3),
            (grown.replace(b"/9", b"/8"), 2), (grown, 2),
            (same_size, 2), (grown, 2), (base, 2),
            (base.replace(b"x/2", b"x"), 2), (base, 2),
            (base.replace(b"x/2", b"x/2+ // a } is trivia\n1"), 2),
            (base, 2), (base.replace(b"x/9", b"x/9+2"), 2),
            (base, 2), (base.replace(b"7", b"7+3"), 2), (base, 2),
            (base.replace(b"x/9", b"x/9/0"), None), (grown, 0),
            (base, 2), (base.replace(b"x/2", b"x/2+"), None), (base, 0),
        ]

    # Moving a descriptor's forwarding tag matters when a later edit
    # checks its caller. Gaining or losing the tag requires a full retry.
    wrapper = (b"fn calc(x:u64,y:u64)->u64{wrap_add(x,y)}"
               b"fn main()->unit{let a=calc(1,2);}")
    grown = left.replace(b"x/2", b"x/2+1") + wrapper
    yield from [
        (left + wrapper, 0), (grown, 2), (grown.replace(b"1,2", b"1,5"), 2),
        (grown, 2), (left + wrapper, 2), (left + wrapper.replace(b"1,2", b"1,5"), 2),
        (left + wrapper, 2), (left + wrapper.replace(b"(x,y)", b"(x,y)/2"), 0),
        (left + wrapper, 0), (left + wrapper, 3),
    ]

    # Shrinking or growing a prefix can change literal padding only on
    # x64. Relocated range descriptors still constrain edited callers.
    text = b'fn val()->u64{1}fn text()->bytes{"a\\n"}fn main()->unit{let s=text();}'
    bound = left + b"fn f(n:u64[1..=9])->u64{9/n}fn main()->unit{let x=f(8);}"
    moved = bound.replace(b"x/2", b"x/2+1")
    yield from [
        (text, 0), (text.replace(b"{1}", b"{0+4}"), 1 if x64 else 2),
        (text, 1 if x64 else 2), (text, 3),
        (bound, 0), (moved, 2), (moved.replace(b"f(8)", b"f(8+1)"), 2),
        (moved, 2), (moved.replace(b"f(8)", b"f(8+2)"), None), (moved, 0),
        (moved.replace(b"=9", b"=10"), 0), (bound, 0),
    ]

    # Headers, ranges, call edges, non-arithmetic syntax, a changed name
    # formed by appending a digit and mixed fixed-width edits stay cold.
    base = left + side + main
    local = left + b"fn main()->unit{let n:i64[1..=5]=2;}"
    names = b"fn pick(x:u64,x1:u64)->u64{x}fn main()->unit{let n=pick(1,2);}"
    prefix = b"const N:u64=9;" + base
    for before, after in [
        (base, base.replace(b"x/2", b"x/(2+1)")),
        (base, base.replace(b"x/2", b"side(x)/2")),
        (base, base.replace(b"x/2", b"x/2+1").replace(b"x/9", b"x/8")),
        (base, base.replace(b"x/2", b"x/2+1").replace(b"left(side", b"side(side")),
        (base, base.replace(b"x/2", b"x/2+1").replace(b"fn side", b"fn  side")),
        (base, base.replace(b"side(x:u64", b"side(x:u64[0..=9]")),
        (base, base.replace(b"unit{", b"unit needs{stdout}{")),
        (base, base.replace(b"let n=", b"let n=some(").replace(b"));", b")));")),
        (local, local.replace(b"[1", b"[-1")),
        (names, names.replace(b"{x}", b"{x1/2}")),
        (prefix, prefix.replace(b"x/2", b"x/2+1")),
    ]:
        yield from [(before, 0), (after, 0)]

    # A comment can hide more than the changed run. A failed attempt
    # must never leak an earlier success or disturb the next frame.
    commented = left + b"// move\n" + side + main
    stale = commented.replace(b"x/2}", b"x//2}")
    yield from [(commented, 0), (stale, None), (commented, 0)]
    order = b"fn main()->unit{let a=6/2;let b=later();}fn later()->u64{8/2}"
    bad = order.replace(b"6/2", b"6/2/0")
    yield from [(order, 0), (bad, None), (order, 0)]

    # Only one row changes each round. Repeatedly move row boundaries
    # through old edit sites and alternate positive and negative deltas.
    rng = random.Random(5134)
    parts = [f"fn f{i}()->u64{{{i}/2}}".encode() for i in range(17)]
    yield b"".join(parts) + TINY, 0
    for _ in range(64):
        i = rng.randrange(len(parts))
        parts[i] = (parts[i].replace(b"/2}", b"/2+1}") if parts[i].endswith(b"/2}")
                    else parts[i].replace(b"/2+1}", b"/2}"))
        yield b"".join(parts) + TINY, 17

    small = (left + side + main).rjust(65534)
    limit = small.replace(b"x/2", b"x/2+1")
    yield from [(small, 0), (limit, 2), (limit, 3), (small, 2), (small, 3)]


def multiple_resizes(x64):
    left = b"fn left(x:u64)->u64{x/2}"
    right = b"fn right(x:u64)->u64{x/9}"
    wrapper = b"fn calc(x:u64,y:u64)->u64{wrap_add(x,y)}"
    main = b"fn main()->unit{let n=calc(left(6),right(7));}"
    # A shifted arithmetic forwarding tag must survive a later edit
    # to its caller, even when both token and byte deltas cancel.
    for base in (left + wrapper + right + main, main + right + wrapper + left):
        first = base.replace(b"x/2", b"x/2+1")
        second = base.replace(b"x/9", b"x/9+2")
        both = first.replace(b"x/9", b"x/9+2")
        widths = base.replace(b"x/2", b"x/12").replace(b"x/9", b"x/99")
        yield from [
            (base, 0), (both, 2), (both, 4), (base, 2), (widths, 2), (widths, 4),
            (base, 2), (first, 3), (second, 2), (second, 4), (first, 2),
            (first.replace(b"left(6)", b"left(8)"), 3), (first, 3), (second, 2),
            (second.replace(b"x/9+2", b"x/999").replace(b"x/2", b"x/2+3"), 2),
            (base, 2), (both.replace(b"left(6)", b"left(6+2)"), 1),
            (base, 1), (both.replace(b"right(7)", b"right(7/0)"), None), (base, 0),
            (both.replace(b"x/9+2", b"x/9/0").replace(b"x/2+1", b"x/2/0"), None),
            (both, 0), (base, 2), (both.replace(b"wrap_add(x,y)", b"wrap_add(x,y)/2"), 0),
            (base, 0),
        ]

    # Two resized rows straddle a moved range descriptor. Do not suppress
    # a failure in the last edit or carry its speculative state into repair.
    bound = left + b"fn f(n:u64[1..=9])->u64{9/n}" + right + b"fn main()->unit{let n=f(8);}"
    grown = bound.replace(b"x/2", b"x/2+1").replace(b"x/9", b"x/9+1")
    yield from [(bound, 0), (grown, 2), (bound, 2),
                (grown.replace(b"f(8)", b"f(8+2)"), None), (grown, 0), (grown, 4)]

    # A changed length ahead of a string can require an extra check for
    # alignment. The second arithmetic edit follows the string.
    text = b'fn val()->u64{1}fn text()->bytes{"a\\n"}' + left + TINY
    changed = text.replace(b"{1}", b"{0+4}").replace(b"x/2", b"x/2+1")
    yield from [(text, 0), (changed, 1 if x64 else 2), (text, 1 if x64 else 2)]

    # Late mismatches must abandon every staged row, including changes
    # to a call target, a header, an identifier, or a second run in a body.
    base = left + wrapper + right + main
    both = base.replace(b"x/2", b"x/2+1").replace(b"x/9", b"x/9+2")
    for after in [
        both.replace(b"right(7)", b"left(7)"),
        both.replace(b"fn main", b"fn  main"),
        both.replace(b"fn main()->unit", b"fn main()->unit needs{stdout}"),
        both.replace(b"let n=", b"let n1="),
        both.replace(b"right(7)", b"right((7+1))"),
        both.replace(b"left(6)", b"left(6+1)").replace(b"right(7)", b"right(7+2)"),
        both.replace(b"right(x:u64", b"right(x:u64[1..=9]"),
        b"const N:u64=1;" + both,
    ]:
        yield from [(base, 0), (after, 0)]
    yield from [(base, 0), (both.replace(b"x/9+2}", b"x/9+2//}"), None), (base, 0)]

    local = left + right + b"fn main()->unit{let x:i64[1..=5]=2;}"
    resized = local.replace(b"x/2", b"x/2+1").replace(b"x/9", b"x/9+2")
    yield from [(local, 0), (resized.replace(b"[1", b"[-1"), 0), (resized, 0), (local, 1)]

    # Exercise repeated balanced edits, limits, and many simultaneous
    # changes in non-adjacent functions. The unchanged main always hits.
    parts = [f"fn f{i}()->u64{{{i}/2}}".encode() for i in range(1000)]
    small = b"".join(parts) + TINY
    padding = b" " * (65536 - len(small) - 1000)
    yield padding + small, 0
    for parity, hits in [(0, 501), (1, 1), (0, 1)]:
        data = b"".join(part.replace(b"/2}", b"/2+1}") if i % 2 == parity else part
                        for i, part in enumerate(parts))
        yield padding + data + TINY, hits
    yield padding + small, 501


def verify_edits(label, app, compiler):
    x64 = struct.unpack_from("<H", Path(app[-1]).read_bytes(), 18)[0] == 62  # ELF e_machine
    cases = list(edit_cases(x64))
    expected = {}
    for source, reused in cases:
        if source not in expected or reused is None:
            label.write_bytes(source)
            proc = execute([*compiler, "check", "--json", label], status=2 if reused is None else 0)
            assert not proc.stderr
            if reused is None:
                report = json.loads(proc.stdout)
                if report["ok"] is not False or len(report["diagnostics"]) != 1:
                    raise AssertionError(("missing fresh diagnostic", source[:150], proc.stdout))
            expected[source] = proc.stdout
        assert json.loads(expected[source])["ok"] == (reused is not None), source[:200]
    label.unlink()
    data = b"".join(frame(source) for source, _ in cases)
    for flags in [[], ["--stats"]]:
        proc = execute([*app, *flags, label], data)
        assert not proc.stderr
        for i, ((source, reused), line) in enumerate(zip(cases, proc.stdout.splitlines(True), strict=True)):
            want = expected[source]
            if flags and reused is not None:
                want = want.replace(b'"reused":0', f'"reused":{reused}'.encode())
            if line != want:
                raise AssertionError((i, source[:150], line, want))
    return len(cases)


def verify_checked(label, app, compiler):
    direct = b"fn main()->unit needs{native}{borrow v=packed_slice(14,1);let n=packed_set(cell(1),0);}"
    helper = (b"fn edit(p:u64)->u64 needs{native}{packed_set(p,0)}"
              + direct.replace(b"packed_set(cell(1),0)", b"edit(cell(1))"))
    cases = [
        (TINY, 0), (TINY, 0), (direct, 2), (direct.replace(b"cell(1)", b"15"), 0),
        (helper, 2), (helper.replace(b"cell(1)", b"15"), 0), (helper, 2),
        (direct.replace(b"cell(1)", b"14"), 2), (b"fn main()->unit{let lost=ok(1);}", 2),
        (UNKNOWN, 2), (TINY, 0), (TINY, 0),
    ]
    expected = b""
    for source, status in cases:
        label.write_bytes(source)
        if source in (direct, helper):
            execute([*compiler, "check", "--json", "--must-use", "--strict-borrows", label])
        expected += execute([*compiler, "check", "--json", "--checked", label], status=status).stdout
    label.unlink()
    stream = b"".join(frame(src) for src, _ in cases)
    for args in (["--checked"], ["--stats", "--checked"]):
        # Even duplicate successes must report zero reused bodies.
        assert execute([*app, *args, label], stream).stdout == expected
        assert execute([*app, *args], stream).stdout == expected.replace(
            json.dumps(str(label), ensure_ascii=False).encode(), b'"<stdin>"')
        assert execute([*app, *args, "--checked"], status=2).stderr.startswith(b"usage:")


def verify(folder, app, compiler):
    label = folder / 'unit "λ".oil'
    oracle = {}
    for source in VALID + INVALID:
        label.write_bytes(source)
        expected = source in VALID
        proc = execute([*compiler, "check", "--json", label], status=0 if expected else 2)
        assert not proc.stderr and json.loads(proc.stdout)["ok"] == expected, proc
        oracle[source] = proc.stdout
    label.unlink()

    verify_embedding(folder, compiler, label, oracle)
    verify_array_set(folder, compiler, oracle)
    verify_checked(label, app, compiler)

    # Exercise both successful resets and full restarts, including repeated
    # names with different parameter constraints, layouts and dependencies.
    rng = random.Random(5298)
    requests = []
    for _ in range(5):
        requests += rng.sample(VALID, len(VALID))
        requests += rng.sample(VALID + INVALID, len(oracle))
    # Exercise specific transitions even if the fixture lists change.
    # Reuse a generic record slot for an enum and recover from a pending
    # guard. A name declared in one frame must be unknown in the next.
    requests += [GENERIC, GUARDED, UNCOVERED, GUARDED, TWO_ERRORS, TINY] * 10
    requests += [FORWARD, PRIVATE, UNKNOWN, USER_RESET, UNKNOWN_RESET, TINY] * 100
    proc = execute([*app, label], b"".join(map(frame, requests)))
    assert not proc.stderr
    for i, (source, line) in enumerate(zip(requests, proc.stdout.splitlines(True), strict=True)):
        assert line == oracle[source], (i, source[:40], line, oracle[source])

    # A real sibling must never be loaded, even when the label is a path.
    (folder / "helper.oil").write_bytes(b"fn helper()->unit{}")
    blocked = [b"use helper;fn main()->unit{helper()}", b"model X{}"]
    proc = execute([*app, label], b"".join(map(frame, blocked + [TINY])))
    first, second, last = proc.stdout.splitlines(True)
    assert not proc.stderr and last == oracle[TINY]
    for line, feature in [(first, "imports"), (second, "models")]:
        issue = json.loads(line)["diagnostics"][0]
        assert issue["message"] == "ocheck does not support " + feature and issue["byte"] == 0

    # A rejected import or model between two eligible snapshots clears
    # the cache. The exact same document after the error must start cold.
    for source, expected in zip(blocked, (first, second), strict=True):
        data = b"".join(frame(s) for s in (TINY, TINY, source, TINY))
        replies = execute([*app, "--stats", label], data)
        hit = oracle[TINY].replace(b'"reused":0', b'"reused":1')
        assert not replies.stderr and replies.stdout == oracle[TINY] + hit + expected + oracle[TINY]

    # Wait for each response without closing stdin. Split headers and
    # bodies across writes to exercise a long-lived, interactive client.
    with subprocess.Popen(app, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as child:
        try:
            for source in [TINY, b"", FORWARD, UNKNOWN, TINY]:
                for byte in frame(source):
                    child.stdin.write(bytes([byte]))
                    child.stdin.flush()
                assert select.select([child.stdout], [], [], 10)[0]
                line = child.stdout.readline()
                assert line == oracle[source].replace(
                    json.dumps(str(label), ensure_ascii=False).encode(), b'"<stdin>"'
                ), line
            child.stdin.close()
            assert child.wait(timeout=10) == 0 and not child.stdout.read() and not child.stderr.read()
        finally:
            if child.poll() is None:
                child.kill()

    assert not execute(app).stdout
    # No label in statistics mode. A truncated frame after a hit must
    # never retry the preceding source or produce a JSON response.
    stats = [*app, "--stats"]
    warm = frame(TINY) * 2
    replies = oracle[TINY] + oracle[TINY].replace(b'"reused":0', b'"reused":1')
    proc = execute(stats, warm + frame(UNKNOWN))
    assert not proc.stderr and proc.stdout == replies + oracle[UNKNOWN].replace(
        json.dumps(str(label), ensure_ascii=False).encode(), b'"<stdin>"'
    )
    for suffix, error in [
        (b"\0", b"truncated request header 0"),
        (b"\0" * 3, b"truncated request header 0"),
        (frame(TINY)[:-1], f"truncated request body {len(TINY)-1}".encode()),
        (struct.pack("<I", 65537), b"request exceeds 65536 bytes 65537"),
        (b"\xff" * 4, b"request exceeds 65536 bytes 4294967295"),
    ]:
        proc = execute(app, frame(TINY) + suffix, status=2)
        assert proc.stdout == oracle[TINY] and proc.stderr == error + b"\n", proc
        proc = execute(stats, warm + suffix, status=2)
        assert proc.stdout == replies and proc.stderr == error + b"\n", proc
    assert execute([*app, "build", "x"], status=2).stderr.startswith(b"usage:")
    assert execute([*stats, "a", "b"], status=2).stderr.startswith(b"usage:")
    edits = verify_edits(label, app, compiler)
    print(f"{Path(app[-1]).name} passed {len(requests)} consecutive fresh comparisons, "
          f"{edits} edits in both modes and protocol checks")


if __name__ == "__main__":
    image, compiler, *runner = sys.argv[1:]
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp), [*runner, image], [*runner, compiler])
