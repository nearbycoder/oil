#!/usr/bin/env python3
"""Run identical Oil fixtures against independent, fixed byte and diagnostic expectations."""

import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
GOOD = {
    "numbers": b"18446744073709551615\n0\n6148914691236517205\n0\n0\n1\n2\n3\n2\n1\n0\n",
    "flow": b"read step ok 42\nread err 41\n",
    "wide": (b"ok 9223372036854775808\nerr 9223372036854775808\n"
             b"ok 18446744073709551615\nerr 18446744073709551615\n"),
    "records": b"swapped 9 42\noriginal 42 9\n",
    "typed": b"41\n42\nmissing flag\nempty\n",
    "band": b"outside\ninside\ninside\noutside\nmissing reading\n",
    "labeled": b"14\n23\n23\n14\n14\n",
    "updates": (b"22 14 base visible 14 22\nvisible 7 11\n"
                b"visible 3 4\n18 15 base hidden 5 6\n42 base 6\n"),
    "narrow": b"16711425\n4311678720\n16843009\n65535\n",
}
BAD = {
    "division by zero": "fn f(x:u64)->u64{7/x}",
    "addition overflow": "fn f(x:u64)->u64{x+1}",
    "argument outside declared range": "fn f()->u64{g(7)} fn g(x:u64[0..=6])->u64{x}",
    "try expects result": "fn f()->result{let x=try 42;ok(x)}",
    "binding type mismatch": "fn f()->unit{let x:u64=false;}",
    "recursive call cycle": "fn f()->u64{g()} fn g()->u64{f()}",
    "effect": "fn f()->unit{print(42)}",
    "unknown field": "record A(v:u64);fn f(a:A)->u64{a.other}",
    "outside declared range": "record A(v:u64[1..=4]);fn f()->A{A(0)}",
    "duplicate": "record A(x:u64,y:u64);fn f()->A{A(x:1,x:2)}",
    "missing": "record A(x:u64,y:u64);fn f()->A{A(y:1)}",
    "unknown": "record A(x:u64,y:u64);fn f()->A{A(z:1,y:2)}",
    "record update base type mismatch":
        "record A(x:u64);record B(x:u64);fn f(b:B)->A{A(x:1,..b)}",
    "record update base must be last": "record A(x:u64);fn f(a:A)->A{A(..a,x:1)}",
    "mixed record arguments": "record A(x:u64,y:u64);fn f(a:A)->A{A(1,..a)}",
    "return type mismatch": "record A(v:bool);record B(v:bool);fn f()->A{B(true)}",
    "result payload type mismatch": "fn f()->result<bool,bytes>{ok(1)}",
    "result argument mismatch":
        "fn accept(x:result<bool,u64>)->unit{}"
        "fn f()->unit{let x:result<bool,bytes>=ok(true);accept(x)}",
    "try error type mismatch":
        "fn f(x:result<slice,bytes>)->result<u64,bool>{let s=try x;ok(slice_len(s))}",
}
NARROW_BAD = [
    ("binding outside declared range", "fn f()->unit{let x:u8=256;}"),
    ("argument outside declared range", "fn f()->u16{g(65536)}fn g(x:u16)->u16{x}"),
    ("return outside declared range", "fn f(x:u32)->u32{x+1}"),
    ("outside declared range", "record A(x:u8[1..=255]);fn f(a:A)->A{A(x:0,..a)}"),
    ("integer bound exceeds type", "fn f()->u8[0..=256]{0}"),
    ("integer bound exceeds type", "fn f(x:u16[65536..=65535])->u64{x}"),
    ("integer bound exceeds type", "record A(x:u32[0..=4294967296]);"),
    ("empty integer range", "fn f(x:u8[8..=7])->u64{x}"),
    ("invalid result payload type", "fn f()->result<u8,u64>{ok(0)}"),
    ("invalid result payload type", "fn f()->result<u64,u32>{err(0)}"),
]
# These checks share the self-hosted compiler's generic and borrow rules.
SEED_GOOD = {
    "packet": b"255 42\ntruncated at 1\nbad kind 42\n",
    "generics": b"ready\n18446744073709551615\n3\n",
    "readings": b"0\naccepted\nskip 1\n2\naccepted\n2\naccepted\nend\n",
}
SEED_BAD = {
    "result payload type mismatch":
        "fn leak(borrow data:slice)->result<slice,bytes>{ok(subslice(data,0,1))}",
    "cannot write through borrowed slice":
        "fn change(borrow data:slice)->result<u64,bytes> needs{native}{"
        "let alias=subslice(data,0,1);let stored=slice_put(alias,0,1);ok(1)}",
    "try error type mismatch":
        "fn load(borrow data:slice)->result<u64,bytes> needs{native}{"
        "let n=try slice_get(data,0);ok(n)}",
    "type argument mismatch":
        "fn first<T>(a:T,b:T)->T{a}fn f()->u64{first(1,false)}",
    "invalid type argument":
        "fn identity<T>(x:T)->T{x}fn f(borrow data:slice)->slice{identity(data)}",
    "unused type parameter": "fn first<T,U>(a:T)->T{a}",
    "loop control outside loop": "fn stop()->unit{break}",
    "cannot infer result payload":
        "fn relay<T,E>(r:result<T,E>)->result<T,E>{r}"
        "fn leak<A,B>(x:A,y:B)->result<A,B>{relay(ok(x))}",
    "recovery handler input type mismatch":
        "record A(n:u64);record B(n:u64);"
        "fn start(n:u64,s:bool)->result<u64,A>{err(A(n))}"
        "fn retry(b:B,s:bool)->result<u64,A>{ok(b.n)}"
        "fn plan()->unit{let p=recover(defer(start,1),retry);}",
}


def cases(label, wide=True, narrow=True):
    seed = label.startswith(("linux-", "macos-"))
    programs = {name: expected for name, expected in GOOD.items()
                if (wide or name != "wide") and (narrow or name != "narrow")}
    # A diagnostic can be expected by multiple independent cases.
    failures = list(BAD.items())
    if narrow:
        failures.extend(NARROW_BAD)
    if seed:
        programs.update(SEED_GOOD)
        failures.extend(SEED_BAD.items())
        if narrow:
            failures.append(("invalid variant payload type", "enum Event{Value(u16)}"))
    return programs, failures


def exercise(tmp, label, builder, runner, *, wide=True, narrow=True, env=None, suffix=()):
    folder = tmp / label
    folder.mkdir()
    programs, failures = cases(label, wide, narrow)
    for name, expected in programs.items():
        image = folder / (name + (".exe" if label == "windows-x64" else ""))
        subprocess.run([*builder, HERE / f"{name}.oil", "-o", image, *suffix],
                       check=True, timeout=30)
        if not image.stat().st_size:
            raise ValueError(f"{label} produced an empty {name} image")
        if runner is not None:
            result = subprocess.run([*runner, image], env=env, input=b"", capture_output=True,
                                    timeout=60)
            if result.returncode or result.stdout != expected:
                raise RuntimeError(f"{label} {name} expected {expected!r}, got {result}")
    for i, (reason, source) in enumerate(failures):
        bad, dest = folder / f"bad{i}.oil", folder / "invalid"
        bad.write_text(source + " fn main()->unit{}")
        result = subprocess.run([*builder, bad, "-o", dest, *suffix], capture_output=True,
                                timeout=30)
        if (result.returncode != 2 or result.stdout or reason.encode() not in result.stderr
                or dest.exists()):
            raise RuntimeError(f"{label} should reject {source} for {reason}, got {result}")
    outcome = "executed" if runner is not None else "built (SKIP execution, no runner)"
    print(f"{label}: {len(programs)} {outcome}, {len(failures)} rejected", flush=True)


def linux(tmp, wide, narrow=True):
    host = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
    other, emulator = ("arm64", "aarch64") if host == "x64" else ("x64", "x86_64")
    seed = ROOT / "seeds" / f"oil-linux-{host}"
    exercise(tmp, f"linux-{host}", [seed, "build"], [], narrow=narrow)
    qemu = os.getenv(f"QEMU_{emulator.upper()}") or shutil.which(f"qemu-{emulator}")
    if qemu:
        other_seed = ROOT / "seeds" / f"oil-linux-{other}"
        exercise(tmp, f"linux-{other}", [qemu, other_seed, "build"], [qemu], narrow=narrow)
    else:
        exercise(tmp, f"linux-{other}", [seed, "build"], None, narrow=narrow,
                 suffix=["--target", f"linux-{other}"])

    def generator(name, files):
        sources = [ROOT / "targets" / name / f"{file}.oil" for file in files.split()]
        binary = tmp / f"oil-{name}"
        subprocess.run([seed, "build", *sources, "-o", binary], check=True, timeout=30)
        return binary

    wasm = generator("wasm", "source binary compile")
    node = ["node", HERE / "run.mjs"] if shutil.which("node") else None
    exercise(tmp, "wasm", [wasm], node, wide=wide, narrow=narrow)
    exercise(tmp, "wasm-runtime", [wasm, "--runtime"], node, wide=wide, narrow=narrow)

    windows = generator("windows", "source expressions statements pe x64 main")
    wine = os.getenv("WINE") or shutil.which("wine")
    env = dict(os.environ, WINEPREFIX=str(tmp / "wine"), WINEDEBUG="-all",
               WINEDLLOVERRIDES="winemenubuilder.exe=d")
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    try:
        exercise(tmp, "windows-x64", [windows, "build"], [wine] if wine else None,
                 wide=wide, narrow=narrow, env=env)
    finally:
        if wine and shutil.which(wine):
            server = Path(shutil.which(wine)).with_name("wineserver")
            if server.exists():
                subprocess.run([server, "-w"], env=env, check=True, timeout=30)


def remote_mac(host, narrow=True):
    if not host or host.startswith("-"):
        raise ValueError("Expected an SSH host or alias")
    programs, _ = cases("macos-arm64", narrow=narrow)
    files = ["seeds/oil-macos-arm64", "tests/portable/verify.py",
             *(f"tests/portable/{name}.oil" for name in programs)]
    bundle = subprocess.check_output(["tar", "-C", ROOT, "-czf", "-", *files])
    subprocess.run(["ssh", "-T", "-oBatchMode=yes", "-oConnectTimeout=10", host, f"""
        set -eu
        test "$(uname -sm)" = "Darwin arm64"
        work=$(mktemp -d)
        cleanup() {{ rm -rf "$work"; }}
        trap cleanup EXIT
        tar -xzf - -C "$work"
        python3 -IB "$work/tests/portable/verify.py" {"--narrow" if narrow else "--no-narrow"}
    """], input=bundle, check=True, timeout=180)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mac", metavar="HOST", help="also build and run on this Apple silicon Mac")
    parser.add_argument("--wide", action=argparse.BooleanOptionalAction, default=True,
                        help="require full-width results on Wasm and PE (default)")
    parser.add_argument("--narrow", action=argparse.BooleanOptionalAction, default=True,
                        help="check u8, u16 and u32 annotations on every target (default)")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        if platform.system() == "Linux":
            linux(Path(folder), args.wide, args.narrow)
            if args.mac:
                remote_mac(args.mac, args.narrow)
        elif platform.system() == "Darwin" and platform.machine() == "arm64":
            exercise(Path(folder), "macos-arm64", [ROOT / "seeds/oil-macos-arm64", "build"], [],
                     narrow=args.narrow)
        else:
            parser.error("Run from Linux x64, Linux ARM64 or macOS ARM64")
