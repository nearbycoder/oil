"""Check frame_next after each scripted call on two independent Linux pipes."""
import argparse
from collections import Counter
from contextlib import ExitStack
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import struct
import subprocess
import sys
import tempfile
import termios
import time

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]
from cases import CASES
from generics.verify import hosts
from targets.check_elf import check_elf

FRAMES = BOOT / "lib/frames"
ARGS = ("--must-use", "--strict-borrows", FRAMES / "frames.oil", FRAMES / "input.oil",
        HERE / "probe.oil")
COMMAND = struct.Struct("<QQQ")
PAIR = struct.Struct("<QQ")
ERRORS = {"again": 11, "invalid": 22, "truncated": 4096, "large": 4097, "room": 4098}
READERS = (3 * 8, 39 * 8)
SIZE = 75 * 8


def run(*command):
    p = subprocess.run(command, cwd=BOOT.parent, stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=30)
    if p.returncode or p.stderr:
        raise SystemExit(f"{command} exited {p.returncode}\n{p.stdout!r}\n{p.stderr!r}")
    return p.stdout


def build(folder, runners, targets):
    hashes = {name: digest for digest, name in
              (line.split() for line in (BOOT / "SHA256SUMS").read_text().splitlines())}
    images = {}
    for host, runner in runners.items():
        name = f"seeds/oil-{host}"
        seed = BOOT / name
        if sha256(seed.read_bytes()).hexdigest() != hashes[name]:
            raise SystemExit(f"seed hash mismatch for {seed}")
        compiler = [*runner, seed]
        report = json.loads(run(*compiler, "check", "--json", "--all", *ARGS))
        if report["schema"] != "oil.check.v1" or not report["ok"] or report["diagnostics"]:
            raise SystemExit(str(report))
        for target in targets:
            exe = folder / f"{host}-{target}"
            run(*compiler, "build", *ARGS, "-o", exe, "--target", target)
            image = exe.read_bytes()
            check_elf(image, target)
            if images.setdefault(target, exe).read_bytes() != image:
                raise SystemExit(f"different images for {target}")
    return images


def path(fd):
    return f"/proc/self/fd/{fd}"


class Pipe:
    def __init__(self, stack):
        self.reader, self.writer = os.pipe2(os.O_NONBLOCK)
        stack.callback(os.close, self.reader)
        stack.callback(self.close)
        self.queued = b""

    def close(self):
        if self.writer is not None:
            os.close(self.writer)
            self.writer = None

    def feed(self, call):
        if self.writer is None and (call.send or not call.closed):
            # Keep the same kernel pipe and read descriptor across EOF.
            self.writer = os.open(path(self.reader), os.O_WRONLY | os.O_NONBLOCK)
        if call.send and os.write(self.writer, call.send) != len(call.send):
            raise ValueError("short pipe write")
        if call.closed:
            self.close()
        self.queued += call.send

    def check(self):
        pending, = struct.unpack("i", fcntl.ioctl(self.reader, termios.FIONREAD, bytes(4)))
        if pending != len(self.queued):
            raise ValueError(f"expected {len(self.queued)} bytes left in pipe, got {pending}")
        return pending


def expected(snapshot, pipe, call):
    # The script specifies the entire visible wire prefix. Only bytes
    # following the retained part may disappear from the kernel queue.
    base = READERS[call.pipe]
    used, scratch = PAIR.unpack_from(snapshot, base)
    start = base + PAIR.size
    wire = call.wire
    if len(wire) > 264 or wire[:used] != snapshot[start:start + used]:
        raise ValueError("script changed the retained prefix")
    suffix = wire[used:]
    if not pipe.queued.startswith(suffix):
        raise ValueError("script consumed bytes outside the queue")
    pipe.queued = pipe.queued[len(suffix):]
    snapshot[start + used:start + len(wire)] = suffix
    if call.outcome == "some":
        length = len(wire) - 4
        if int.from_bytes(wire[:4], "big") != length:
            raise ValueError("script delivered an incomplete frame")
        PAIR.pack_into(snapshot, 0, 1, length)
        PAIR.pack_into(snapshot, base, 0, 0)
    elif call.outcome == "none":
        if wire or pipe.queued or not call.closed:
            raise ValueError("script expected EOF away from a boundary")
        PAIR.pack_into(snapshot, 0, 0, 0)
        PAIR.pack_into(snapshot, base, 0, 0)
    else:
        code = ERRORS[call.outcome]
        PAIR.pack_into(snapshot, 0, 2, code)
        # Invalid range/count returns before the scratch cell is cleared.
        PAIR.pack_into(snapshot, base, len(wire), scratch if code == 22 else code)


def receive(reader, deadline):
    data = bytearray()
    while len(data) < SIZE:
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([reader], [], [], left)[0]:
            raise TimeoutError(f"timeout after {len(data)} snapshot bytes")
        chunk = os.read(reader.fileno(), SIZE - len(data))
        if not chunk:
            raise ValueError(f"unexpected EOF after {len(data)} snapshot bytes")
        data.extend(chunk)
    return data


def check(command, case, trace):
    counts = Counter()
    snapshot = bytearray((i + 71) & 255 for i in range(SIZE))
    for base in READERS:
        struct.pack_into("<Q", snapshot, base, 0)
    with ExitStack() as stack:
        pipes = [Pipe(stack), Pipe(stack)]
        control, writer = os.pipe()
        stack.callback(os.close, control)
        stack.callback(os.close, writer)
        args = [*command, path(control), path(pipes[1].reader)]
        p = stack.enter_context(subprocess.Popen(
            args, stdin=pipes[0].reader, pass_fds=(control, pipes[1].reader),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0))
        deadline = time.monotonic() + 15
        where = case.__name__
        try:
            for index, call in enumerate(case()):
                where = f"{case.__name__}[{index}] pipe {call.pipe} {call.outcome} wire={len(call.wire)}"
                pipe = pipes[call.pipe]
                pipe.feed(call)
                expected(snapshot, pipe, call)
                message = COMMAND.pack(call.pipe, call.capacity, call.limit)
                if os.write(writer, message) != len(message):
                    raise ValueError("short control write")
                got = receive(p.stdout, deadline)
                pending = [item.check() for item in pipes]
                if got != snapshot:
                    pos = next(i for i in range(SIZE) if got[i] != snapshot[i])
                    raise ValueError(f"byte {pos}: expected {snapshot[pos]}, got {got[pos]}, "
                                     f"result {PAIR.unpack_from(got)}, queued {pending}")
                counts[call.outcome] += 1
                if trace:
                    cells = [PAIR.unpack_from(got, offset) for offset in READERS]
                    print(where, f"send={call.send.hex()} closed={call.closed} "
                          f"capacity={call.capacity} limit={call.limit} "
                          f"result={PAIR.unpack_from(got)} cells={cells} queued={pending} "
                          f"bytes={call.wire.hex()}")
            os.write(writer, COMMAND.pack(2, 0, 0))
            out, err = p.communicate(timeout=max(0, deadline - time.monotonic()))
            if p.returncode or out or err:
                raise ValueError(f"exit {p.returncode}, extra stdout {out!r}, stderr {err!r}")
            for pipe in pipes:
                pipe.close()
                if os.read(pipe.reader, 4096) != pipe.queued:
                    raise ValueError("wrong unread tail after exit")
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            raise SystemExit(f"{args} {where}: {exc}") from exc
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--both", action="store_true", help="require both seeds and executions")
    parser.add_argument("--trace", action="store_true", help="print each verified call")
    args = parser.parse_args()
    runners, targets = hosts()
    if "linux-x64" not in targets:
        parser.error("requires Linux x64 or ARM64")
    if args.both and len(runners) != 2:
        parser.error("set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    with tempfile.TemporaryDirectory() as tmp:
        images = build(Path(tmp), runners, targets)
        for target, runner in runners.items():
            counts = Counter()
            for case in CASES:
                counts.update(check([*runner, images[target]], case, args.trace))
            print(target, sum(counts.values()), "calls,", ", ".join(
                f"{key}={value}" for key, value in sorted(counts.items())))
    if len(runners) == 2:
        print("Both seeds emitted identical images per target.")
    else:
        print("Built both targets. Use --both with QEMU to require guest execution.")


if __name__ == "__main__":
    main()
