"""Cross-build byte-identical Linux programs and execute available targets."""
import hashlib
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BOOT = ROOT.parents[1]
HTTP = ROOT.parent / "http"
REQUEST = "core request headers trailers framing chunks parser query".split()
LIBS = [HTTP / (s + ".oil") for s in REQUEST] + [ROOT / "router.oil", ROOT / "cache.oil"]
SERVER = [HTTP / (s + ".oil") for s in ("response", "emit", "local")] + [ROOT / "resp.oil"]
HOST = {"x86_64": "x64", "aarch64": "arm64"}[platform.machine()]
RUNNERS = {HOST: []}
for cpu, var in (("arm64", "QEMU_AARCH64"), ("x64", "QEMU_X86_64")):
    if cpu != HOST and os.environ.get(var):
        RUNNERS[cpu] = [os.environ[var]]


def build(folder, name, sources):
    images, commands = {}, {}
    sums = {Path(path).name: sha for sha, path in
            (entry.split() for entry in (BOOT / "SHA256SUMS").read_text().splitlines())}
    for host, prefix in RUNNERS.items():
        seed = BOOT / "seeds" / f"oil-linux-{host}"
        assert hashlib.sha256(seed.read_bytes()).hexdigest() == sums[seed.name]
        compiler = [*prefix, seed]
        subprocess.run([*compiler, "check", "--json", "--checked", *sources], check=True, timeout=90)
        for cpu in ("x64", "arm64"):
            image = folder / f"{name}-{host}-{cpu}"
            subprocess.run([*compiler, "build", "--checked", *sources, "-o", image,
                            "--target", f"linux-{cpu}"], check=True, timeout=90)
            data = image.read_bytes()
            assert images.setdefault(cpu, data) == data, (name, host, cpu)
            if host == cpu:
                commands[cpu] = [*prefix, image]
    return commands


def verify(folder):
    for program in build(folder, "unit", [*LIBS, HTTP / "tests/assertions.oil", ROOT / "tests/core.oil"]).values():
        subprocess.run(program, timeout=30, check=True)
    for program in build(folder, "service", [*LIBS, *SERVER, ROOT / "examples/server.oil"]).values():
        subprocess.run([sys.executable, "-IB", HERE / "server.py", *program], check=True, timeout=90)

    sql = [ROOT / name for name in ("sql.oil", "postgres.oil", "mysql.oil")]
    clients = build(folder, "query", [HTTP / "core.oil", *sql, ROOT / "examples/query.oil"])
    lookups = build(folder, "lookup", [*LIBS[:-1], *SERVER[:-1], *sql, ROOT / "examples/lookup.oil"])
    for cpu, client in clients.items():
        subprocess.run([sys.executable, "-IB", HERE / "sql.py", client[-1], lookups[cpu][-1],
                        *RUNNERS[cpu]], check=True, timeout=360)


with tempfile.TemporaryDirectory() as tmp:
    verify(Path(tmp))
print("Oil web tests passed on", ", ".join(RUNNERS))
