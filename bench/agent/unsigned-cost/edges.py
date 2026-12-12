"""Compare complete Oil check responses on numeric and call boundaries."""

import subprocess

from . import run


def programs():
    widths = {"u8", "u16", "u32", "u64", "i64"}
    names = ["u", "u0", "u08", "u64x", "u64_0", "i", "i64x", "i32"]
    names += [f"u{i}" for i in range(1, 100)] + ["i64"]
    for name in names:
        yield f"fn f(x:{name})->{name}{{x}}fn main()->unit{{}}", name in widths

    # Test both sides of the last-digit overflow check and long leading zeros.
    for zeros in ("", "0" * 128):
        for ty, sign, limit in (("u64", "", 2**64 - 1), ("i64", "", 2**63 - 1), ("i64", "-", 2**63)):
            for n in (limit - 1, limit, limit + 1, 2**64, 10**21):
                yield f"fn f()->{ty}{{{sign}{zeros}{n}}}fn main()->unit{{}}", n <= limit

    # An unrestricted call after a restricted one reuses the continuation.
    # The mixed call interleaves ordinary, indexed and constrained arguments.
    header = ("fn plain(a:u64,b:bool,c:bytes)->u64{a}"
              "fn mixed(a:u8,b:i64[-1..=2],c:bool,d:u64,e:i64)->i64{b}")
    for args, valid in [
        ("255,-1,true,7,0", True), ("0,2,false,plain(1,true,\"b\"),-1", True),
        ("256,0,true,7,0", False), ("0,3,true,7,0", False),
        ("0,plain(0,true,\"\"),true,7,0", False), ("0,1,true,-1,0", False),
        ("0,1,true,7", False), ("0,1,true,7,2,3", False),
    ]:
        body = f'fn main()->unit{{let a=mixed({args});let b=plain(1,false,"b");}}'
        yield header + body, valid
        yield body + header, valid


def verify(work):
    path = work / "edges.oil"
    for host, seed in run.signed.integrated.SEEDS.items():
        runner = run.language.runner(host, run.original.HOST)
        before = work / run.signed.CURRENT / seed
        before.chmod(0o700)
        for source, valid in programs():
            path.write_text(source)
            responses = []
            for compiler in (before, work / f"oil-{host}"):
                p = subprocess.run([*runner, compiler, "check", "--json", "--detail", path],
                                   capture_output=True, timeout=15)
                if p.returncode != (0 if valid else 2) or p.stderr or not p.stdout:
                    raise ValueError(f"{source}: unexpected response from {compiler}: {p}")
                responses.append(p.stdout)
            if responses[0] != responses[1]:
                raise ValueError(f"{host}: changed check response for {source}: {responses}")
