"""Generate both sides of omac's small, versioned Apple silicon ABI.

No dynamic selector, address, object pointer or foreign storage in Oil.
Clang checks the SDK side against the exact prototypes used by the emitter.
"""
import json
import struct

PREFIX = "oil_mac_v1_"
# u = u64, b = bool, t = bytes, f = signed whole points (CGFloat),
# r = NSRect in d0..d3, p = read-only cell base, a = snapshot arena,
# v = unit. The pointer arguments are generated, never supplied by Oil.
# The scale accessor returns sixteenths to preserve fractional scale.
API = (
    ("run", "", "v"),  # dispatcher only, after Oil main has returned
    ("window", "tff", "v"),
    ("label", "utfb", "v"),
    ("button", "utt", "v"),
    ("text", "ut", "v"),
    ("clock", "uu", "v"),
    ("enable", "ub", "v"),
    ("focus", "u", "b"),
    ("place", "ur", "v"),
    ("frame", "u", "r"),
    ("scale", "", "f"),
    ("timer", "u", "v"),
    ("canvas", "ut", "v"),
    ("pixels", "uuuup", "b"),
    ("close", "", "v"),
    ("panel", "utff", "v"),
    ("status", "utff", "v"),
    ("attach", "uu", "v"),
    ("show", "ub", "v"),
    ("visible", "u", "b"),
    ("field", "ut", "v"),
    ("input_size", "u", "u"),
    ("input", "ua", "t"),
    ("slider", "utuuu", "v"),
    ("value", "u", "u"),
    ("set_value", "uu", "v"),
    ("keep_alive", "b", "v"),
)
CTYPES = dict(u="uint64_t", s="int64_t", b="bool", t="const char *",
              f="CGFloat", r="NSRect", p="const uint64_t *", a="uint64_t *", v="void")
DIGITS = dict(u="1", b="2", t="3", f="7", s="7")
RETURNS = dict(u=1, b=2, t=3, f=8, r=8, v=4)
OIL = dict(u="u64", b="bool", t="bytes", f="i64", r="i64", v="unit")
EVENTS = ("launch", "button", "timer", "resize", "active", "inactive", "quit", "canvas",
          "submit", "slider", "sleep", "wake")


def header():
    lines = ['#import <AppKit/AppKit.h>', '#include <stdbool.h>', '#include <stdint.h>',
             'extern void oil_mac_v1_event(uint64_t, uint64_t, int64_t, int64_t, uint64_t);']
    for name, inputs, output in API:
        params = ", ".join(CTYPES[c] for c in inputs) or "void"
        lines.append(f"extern {CTYPES[output]} {PREFIX}{name}({params});")
    return "\n".join(lines) + "\n"


def load_arguments(inputs):
    # Oil places the last word at [sp], with 16 bytes per slot. Darwin
    # allocates separate x and d register banks. NSRect is a homogeneous
    # floating-point aggregate. x18 belongs to the OS.
    flat = inputs.replace("r", "ffff")
    words = []
    x = d = 0
    count = len(flat.rstrip("pa"))
    for i, atom in enumerate(flat):
        if atom in "pa":
            if i != count:
                raise ValueError("the internal pointer must be last")
            if atom == "p":
                words.append(0xAA1803E0 + x)  # mov Xn, x24
            else:
                # The arena starts after 4,194,304 eight-byte cells. The
                # first word is the byte cursor used by bytes_from_cells.
                words.extend((0xD2A04000 + x, 0x8B000300 + x * 0x10001))
            x += 1
            continue
        target = 9 if atom == "f" else x
        words.append(0xF94003E0 + target + ((count - i - 1) << 11))  # ldr Xt,[sp,#imm]
        if atom == "f":
            words.append(0x9E620120 + d)  # scvtf Dn, x9
            d += 1
        else:
            x += 1
    if max(x, d) > 8 or count > 16:
        raise ValueError("AppKit signature exceeds register budget")
    return "".join(struct.pack("<I", v).hex() for v in words)


def result_code(output, lane):
    if output == "b":
        return "00004092"  # and x0,x0,#1 (only the low bit of bool is significant)
    if output in "fr":
        scale = "0510661e0008651e" if output == "f" else ""  # multiply backing scale by 16
        return scale + struct.pack("<I", 0x9E600000 + (lane << 5)).hex()  # fcvtns x0,Dn
    return ""


def imports():
    for i, (name, inputs, output) in enumerate(API):
        if name == "run":
            continue
        args = inputs.rstrip("pa").replace("r", "ffff")
        accessors = ("x", "y", "width", "height") if output == "r" else (
            "scale_16" if output == "f" else name,)
        for lane, accessor in enumerate(accessors):
            yield i + 3, "mac_" + accessor, args, output, load_arguments(inputs), result_code(output, lane)


def manifest():
    functions = [dict(name=name, parameters=[OIL[a] for a in args], returns=OIL[result],
                      effects=["native"]) for _, name, args, result, _, _ in imports()]
    return json.dumps(dict(schema="oil.mac.api.v1", target="macos-arm64", functions=functions,
                           callback=dict(name="mac_event", returns="unit", effects=["native"],
                                         parameters=["u64", "u64", "i64", "i64", "u64"]),
                           events={name: i for i, name in enumerate(EVENTS, 1)}),
                      separators=(",", ":"))


def compiler():
    lines = ["fn appkit_imports() -> unit needs { native, args, stdout } {"]
    for id_, name, args, output, load, convert in imports():
        signature = "".join(DIGITS[c] for c in args)
        lines.append(f'    object_import({id_}, "{name}", {signature or 0}, '
                     f'{len(signature)}, {RETURNS[output]}, "{load}", "{convert}");')
    lines.extend(["}", f"fn appkit_symbol_count() -> u64 {{ {len(API)} }}",
                  'fn appkit_symbol(i: u64) -> bytes {'])
    for i, (name, _, _) in enumerate(API[:-1]):
        lines.append(f'    if i == {i} {{ "_{PREFIX}{name}" }} else {{')
    lines.append(f'    "_{PREFIX}{API[-1][0]}"' + " }" * len(API))
    return "\n".join(lines) + "\n"
