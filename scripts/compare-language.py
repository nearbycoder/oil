"""Show how the same Oil source checks in the reference and Linux compilers.

This is a capability report. A newly accepted feature is progress, so the
only enforced comparisons are agreement across the checked Linux seeds and
the shared language features and safety checks listed in COMMON.
"""

import json
import os
import platform
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROBES = {
    "Enum": "enum Switch { On(bool), Off(u64) } fn main()->unit { let b=match Switch.On(true) { Switch.Off(n){n>0} Switch.On(x){x} }; }",
    "Record": "record Point(x: u64, y: u64); fn main() -> unit { let p = Point(2, 4); let x = p.x; }",
    "Record in enum": "record P(x:u64); enum Event{Move(P)} fn main()->unit{let x=match Event.Move(P(2)){Event.Move(p){p.x}};}",
    "Sibling import": "use math; fn main() -> unit { let x = seven(); }",
    "Forward call": "fn main() -> unit { let x = seven(); } fn seven() -> u64 { 7 }",
    "Direct recursion": "fn next(x: u64) -> u64 { next(x) } fn main() -> unit {}",
    "Range parameter": "fn score(x: u64[0..=10]) -> u64 { x + 1 } fn main() -> unit {}",
    "Guarded division": "fn avg(x:u64, y:u64) -> u64 { if y > 0 { x / y } else { 0 } } fn main() -> unit {}",
    "Unguarded division": "fn avg(x:u64, y:u64) -> u64 { x / y } fn main() -> unit {}",
    "Undeclared stdout": "fn main() -> unit { print(1) }",
    "While loop": "fn main() -> unit { while false {} }",
    "Loop exits": "fn main()->unit{for i in range(3){if i==0{continue};break}}",
    "Break outside loop": "fn main()->unit{break}",
    "Full-width success": "fn identity(x:u64) -> result { ok(x) } fn main() -> unit {}",
    "Try binding": "fn first() -> result { ok(1) } fn second() -> result { let x = try first(); ok(x) } fn main() -> unit {}",
    "Typed result": "record Point(x:u64); fn point()->result<Point,bytes>{ok(Point(1))} fn main()->unit{}",
    "Typed recovery": "fn f(n:u64,s:bool)->result<u64,bytes>{err(\"missing\")} fn g(e:bytes,s:bool)->result<u64,bytes>{ok(len(e))} fn main()->unit{let r=run(recover(defer(f,1),g),false);}",
    "Borrowed slice": "fn size(borrow data:slice)->u64{slice_len(data)} fn main()->unit{}",
    "Borrow escape": "fn escape(borrow data:slice)->result<slice,bool>{ok(data)} fn main()->unit{}",
    "Generic function": "fn keep<T,U>(x:T,y:U)->T{x} fn main()->unit{let answer:u64=keep(42,true);}",
    "Generic mismatch": "fn pick<T>(x:T,y:T)->T{x} fn main()->unit{let answer=pick(42,true);}",
    "Generic result": "fn relay<T,E>(r:result<T,E>)->result<T,E>{let x=try r;ok(x)} fn main()->unit{let r:result<bool,bytes>=ok(true);let s=relay(r);}",
    "Hidden error mismatch": "fn pair<T,E>(x:result<T,E>,y:result<T,E>)->result<T,E>{x} fn main()->unit{let a:result<bool,bytes>=ok(true);let b:result<bool,u64>=ok(false);let c=pair(a,b);}",
    "Signed integer": "fn identity(x:i32) -> i32 { x } fn main() -> unit {}",
    "Float": "fn identity(x:f32) -> f32 { x } fn main() -> unit {}",
}
COMMON = {
    "Guarded division": True, "Unguarded division": False, "Undeclared stdout": False,
    "Sibling import": True, "Forward call": True, "Direct recursion": False,
    "Borrow escape": False, "Generic mismatch": False, "Hidden error mismatch": False,
    "Record": True, "Enum": True, "Full-width success": True,
    "Break outside loop": False,
    "Range parameter": True, "While loop": True, "Try binding": True,
}


def compilers():
    yield "Reference", [ROOT / "target/release/oil"]
    host = platform.machine()
    for arch, machine in (("x64", "x86_64"), ("arm64", "aarch64")):
        command = [ROOT / f"bootstrap/seeds/oil-linux-{arch}"]
        if host != machine:
            emulator = os.environ.get("QEMU_" + machine.upper())
            if not emulator:
                continue
            command.insert(0, emulator)
        yield arch, command


def accepts(command, path):
    result = subprocess.run([*command, "check", path, "--json"], capture_output=True, timeout=10)
    if result.returncode not in (0, 1, 2):
        result.check_returncode()
    report = json.loads(result.stdout)
    if bool(report["diagnostics"]) != (result.returncode != 0):
        raise ValueError(f"inconsistent checker output from {command}")
    return result.returncode == 0


def main():
    builds = dict(compilers())
    if len(builds) < 2:
        raise SystemExit("Use Linux x64 or ARM64, or set QEMU_AARCH64 or QEMU_X86_64.")
    print("| Probe | " + " | ".join(builds) + " |")
    print("|---" * (len(builds) + 1) + "|")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "app.oil"
        path.with_name("math.oil").write_text("fn seven() -> u64 { 7 }\n")
        for name, source in PROBES.items():
            path.write_text(source + "\n")
            outcomes = [accepts(command, path) for command in builds.values()]
            print("|", name, "|", " | ".join("Accept" if ok else "Reject" for ok in outcomes), "|")
            if len(set(outcomes[1:])) != 1:
                raise SystemExit(f"Linux seeds disagree on {name}")
            if name in ("Typed result", "Borrowed slice", "Generic function",
                        "Generic result", "Record in enum", "Loop exits", "Typed recovery") and not outcomes[1]:
                raise SystemExit(f"self-hosted compiler regression on {name}")
            if name in COMMON and any(ok != COMMON[name] for ok in outcomes):
                raise SystemExit(f"unexpected checker result for {name}")


if __name__ == "__main__":
    main()
