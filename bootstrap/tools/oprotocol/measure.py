"""Measure the delays fixture using the compilers and images from verify.sh --bench."""
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
from struct import unpack_from
import subprocess
import sys
from time import perf_counter_ns


tmp, host, other, emulator = sys.argv[1:]
work = Path(tmp)
tool, compiler = work / host, work / f"oil-{host}"
fixture = Path(__file__).with_name("delays.oprotocol")
source = work / "delays.oil"
strict = ["--must-use", "--strict-borrows"]
runs = 7


def timed(*args):
    start = perf_counter_ns()
    p = subprocess.run(args, capture_output=True, check=True, timeout=45)
    elapsed = perf_counter_ns() - start
    assert not p.stderr, p.stderr
    return elapsed, p.stdout


def samples(times):
    return dict(samplesNs=times, medianNs=median(times))


def functions(target, image, table):
    # Linux oil.map1 stores function starts in emission order, then the
    # last function ends exactly at the end of the executable.
    magic, machine, length, _, size, files, count, _ = unpack_from("<8s7Q", table)
    assert magic == b"oil.map1" and length == len(image) and files == 1
    assert machine == {"linux-x64": 62, "linux-arm64": 183}[target]
    raw = source.read_bytes()
    end, path_size = unpack_from("<2Q", table, 64)
    assert end == size == len(raw) and table[80:80 + path_size] == bytes(source)
    pos = 80 + path_size
    starts = []
    for _ in range(count):
        pc, off, n = unpack_from("<3Q", table, pos)
        name = table[pos + 24:pos + 24 + n]
        assert raw[off:off + n] == name
        starts.append((name.decode("ascii"), pc - 0x400000))
        pos += 24 + n
    return {name: (start, end) for (name, start), (_, end) in
            zip(starts, starts[1:] + [(None, length)])}


def direct_calls(target, image, bounds, callee):
    # Each of the two straight-line additions has two CALL rel32 / BL
    # instructions. Check the displacement against the mapped target.
    start, end = bounds
    if target == "linux-x64":
        return sum(image[p] == 0xe8 and p + 5 + unpack_from("<i", image, p + 1)[0] == callee
                   for p in range(start, end - 4))
    return sum(unpack_from("<I", image, p)[0] == (0x94000000 | (((callee - p) // 4) & 0x3ffffff))
               for p in range(start, end, 4))


def measure_target(target, instances):
    # verify.py already checked this map against a plain build, a strict
    # build, a handwritten equivalent and (when configured) the guest.
    image = (work / f"delays-mapped-{target}").read_bytes()
    table = (work / f"delays-{target}.map").read_bytes()
    symbols = functions(target, image, table)
    assert set(symbols) == {"measured", "connection", "main", *(row["name"] for row in instances)}
    sizes, calls = {}, {}
    for row, method in zip(instances, ("measured", "connection")):
        name = row["name"]
        begin, end = symbols[name]
        count = direct_calls(target, image, (begin, end), symbols[method][0])
        assert count == 2
        calls[name] = dict(target=method, count=count)
        sizes[name] = end - begin
    times = []
    for trial in range(runs + 1):
        exe = work / f"timed-{target}-{trial}"
        elapsed, out = timed(compiler, "build", *strict, source, "-o", exe, "--target", target)
        assert not out and exe.read_bytes() == image
        if trial:
            times.append(elapsed)
    ran = target == host or bool(emulator)
    if ran:
        prefix = [] if target == host else [emulator]
        assert timed(*prefix, exe)[1] == b"12\n10\n7\n"
    return dict(target=target, imageBytes=len(image), imageSha256=sha256(image).hexdigest(),
                instanceBytes=sizes, totalInstanceBytes=sum(sizes.values()), directCalls=calls, build=samples(times),
                execution=("native" if target == host else "emulated") if ran else "unavailable")


report = json.loads(timed(tool, "--specialize", "--report", fixture)[1])
assert report["instanceCount"] == len(report["instances"]) == 2
lower_times = []
for trial in range(runs + 1):
    elapsed, out = timed(tool, "--specialize", fixture)
    assert out == source.read_bytes()
    if trial:
        lower_times.append(elapsed)
print(json.dumps(dict(
    schema="oil.oprotocol.measure.v1", host=host, runs=runs, warmups=1,
    compilerSha256=sha256(compiler.read_bytes()).hexdigest(), buildFlags=strict,
    lowererSha256=sha256(tool.read_bytes()).hexdigest(), fixtureSha256=sha256(fixture.read_bytes()).hexdigest(),
    lowerFlags=["--specialize"], lower=samples(lower_times), generated=report,
    sourceSha256=sha256(source.read_bytes()).hexdigest(),
    targets=[measure_target(target, report["instances"]) for target in (host, other)])))
