"""Cross-build byte-identical Linux programs and execute available targets."""
import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BOOT = ROOT.parents[1]
HTTP = ROOT.parent / "http"
REQUEST = ["core", "request", "headers", "trailers", "framing", "chunks", "parser", "query"]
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


def portable(folder, sources):
    # Reuse the existing signed Mach-O adapter, Wine isolation and Node runner.
    sys.path.insert(0, str(BOOT / "tests/portable-03"))
    from drivers import HOST as profile
    from drivers import compilers

    matrix = json.loads(profile["MATRIX"].read_bytes())
    required = {"macos-arm64", "windows-x64", "wasm-runtime"}
    original = Path.cwd()
    work = folder / "portable"
    work.mkdir()
    try:
        os.chdir(work)
        for target, _, mode, compile_source, run in compilers(BOOT, work):
            if target not in required:
                continue
            assert run is not None, f"missing runner for {target}"
            driver = matrix["drivers"][matrix["targets"][target]["driver"]]
            names = []
            for i, source in enumerate(sources):
                name = f"module{i}.oil"
                data = source.read_bytes()
                if target == "windows-x64" and source.parent == HTTP:
                    # PE has no export prefix. Keep each private scope separate.
                    data = b"".join(line.removeprefix(b"export ") if line.startswith(b"export fn ")
                                    else line for line in data.splitlines(keepends=True))
                Path(name).write_bytes(data)
                names.append(name)
            output = target + (".exe" if target == "windows-x64" else ".bin")
            args = []
            for part in driver["buildArgs"]:
                if part == "{source}":
                    args.extend(names)
                else:
                    args.append(part.format(target=target, output=output))
            result = compile_source(args)
            assert result.returncode == 0 and not result.stderr, result
            process = run(work / output, b"")
            assert process.returncode == 0 and not process.stdout and not process.stderr, process
            required.remove(target)
            print(f"Router and cache passed on {target} ({mode})", flush=True)
    finally:
        os.chdir(original)
    assert not required, required


def verify(folder, args):
    unit = [*LIBS, HTTP / "tests/assertions.oil", HERE / "core.oil"]
    for program in build(folder, "unit", unit).values():
        subprocess.run(program, timeout=30, check=True)
    if args.portable:
        portable(folder, unit)
    services = build(folder, "service", [*LIBS, *SERVER, ROOT / "examples/server.oil"])
    loops = build(folder, "loopback", [*LIBS, *SERVER[:2], ROOT / "pool.oil", ROOT / "examples/loopback.oil"])
    for cpu, service in services.items():
        subprocess.run([sys.executable, "-IB", HERE / "server.py", service[-1], loops[cpu][-1],
                        *RUNNERS[cpu]], check=True, timeout=90)

    sql = [ROOT / name for name in ("sql.oil", "postgres.oil", "mysql.oil")]
    clients = build(folder, "query", [HTTP / "core.oil", *sql, ROOT / "examples/query.oil"])
    lookups = build(folder, "lookup", [*LIBS[:-1], *SERVER[:-1], *sql, ROOT / "examples/lookup.oil"])
    sessions = build(folder, "session", [HTTP / "core.oil", *sql, ROOT / "examples/session.oil"])
    rows = build(folder, "rows", [HTTP / "core.oil", *sql, HERE / "rows.oil"])
    for cpu, client in clients.items():
        subprocess.run([sys.executable, "-IB", HERE / "sql.py", client[-1], lookups[cpu][-1],
                        sessions[cpu][-1], rows[cpu][-1], *RUNNERS[cpu]], check=True, timeout=360)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--portable", action="store_true", help="also run the router/cache on macOS, Windows and runtime Wasm")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable Python assertions")
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp).resolve(), args)
    print("Oil web tests passed on", ", ".join(RUNNERS))
