"""A restricted GDB/MI client for one newly built Oil child."""

import asyncio
import codecs
import os
import re
import shutil
import termios

from project import ContextError, require


def field(record, name):
    # Only unescaped MI atoms (addresses, numbers and stop reasons) are
    # consumed. Human-readable diagnostics never become debugger commands.
    match = re.search(r'(?:^|[,{])' + name + r'="([-.A-Za-z_0-9]+)"', record)
    return match[1] if match else ""


class Gdb:
    def __init__(self, build, queue, output):
        self.build = build
        self.queue = queue
        self.output = output
        self.process = self.master = self.slave = None
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.pending = None
        self.breakpoints = {}
        self.seq = 0

    async def start(self):
        debugger = shutil.which("gdb")
        require(debugger is not None, "Install GDB on this Linux host to debug Oil.")
        # The project's stdout and stderr go to a separate terminal. Even
        # program output resembling an MI result or DAP frame stays data.
        self.master, self.slave = os.openpty()
        attrs = termios.tcgetattr(self.slave)
        attrs[1] &= ~termios.OPOST
        termios.tcsetattr(self.slave, termios.TCSANOW, attrs)
        os.set_blocking(self.master, False)
        asyncio.get_running_loop().add_reader(self.master, self.drain)
        self.process = await asyncio.create_subprocess_exec(
            debugger, "--nx", "--quiet", "--interpreter=mi2",
            "-iex", "set auto-load off", "-iex", "set debuginfod enabled off",
            "-ex", "set confirm off", "-ex", "set startup-with-shell off",
            "-ex", "set disable-randomization off", "--tty=" + os.ttyname(self.slave),
            "--args", str(self.build.image), cwd=self.build.project.root,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT, start_new_session=True)
        self.listener = asyncio.create_task(self.listen())
        await self.command("-gdb-set mi-async on")

    def drain(self):
        try:
            chunk = os.read(self.master, 65536)
        except BlockingIOError:
            return False
        if chunk:
            self.output(self.decoder.decode(chunk))
        return bool(chunk)

    async def listen(self):
        try:
            while True:
                data = await self.process.stdout.readline()
                if not data:
                    break
                line = data.decode("utf-8", "replace").rstrip()
                if line.startswith("*stopped"):
                    self.queue.put_nowait(("stopped", line))
                elif line.startswith("=thread-group-started"):
                    self.queue.put_nowait(("process", int(field(line, "pid"))))
                elif line.startswith(str(self.seq) + "^") and self.pending and not self.pending.done():
                    self.pending.set_result(line.split("^", 1)[1])
        finally:
            if self.pending and not self.pending.done():
                self.pending.set_exception(ContextError("GDB exited"))
            self.queue.put_nowait(("closed", None))

    async def command(self, command):
        # Requests are serialized by the DAP event loop. A stop notification
        # can arrive before the response to the request that caused it.
        self.seq += 1
        self.pending = asyncio.get_running_loop().create_future()
        self.process.stdin.write(f"{self.seq}{command}\n".encode("ascii"))
        try:
            result = await asyncio.wait_for(self.pending, timeout=10)
        except asyncio.TimeoutError as exc:
            raise ContextError("GDB command timed out") from exc
        finally:
            self.pending = None
        if result.startswith("error"):
            raise ContextError("GDB failed: " + result.partition('msg="')[2].rstrip('"')[:300])
        require(result.startswith(("running", "done", "exit")), "unexpected_gdb_result")
        return result

    async def reconcile(self, addresses):
        removed = self.breakpoints.keys() - addresses
        if removed:
            numbers = " ".join(self.breakpoints[pc] for pc in removed)
            await self.command("-break-delete " + numbers)
            for pc in removed:
                del self.breakpoints[pc]
        for pc in sorted(addresses - self.breakpoints.keys()):
            result = await self.command(f"-break-insert *{pc:#x}")
            number = field(result, "number")
            require(number.isdigit() and int(field(result, "addr"), 16) == pc, "breakpoint_failed")
            self.breakpoints[pc] = number

    async def memory(self, address, length):
        result = await self.command(f"-data-read-memory-bytes {address:#x} {length}")
        data = bytes.fromhex(field(result, "contents"))
        require(len(data) == length, "invalid_frame")
        return data

    async def stack(self, pc):
        # Oil ELF has no DWARF. Its prologue saves the previous frame pointer
        # and return PC as consecutive words on both Linux targets. Follow only
        # aligned, ascending frame records and only inside the active image.
        addresses, pointers = [pc], [None]
        build = self.build
        if build.has_frame(pc):
            register = "rbp" if build.project.host == "linux-x64" else "x29"
            result = await self.command(f'-data-evaluate-expression "${register}"')
            fp = int(field(result, "value"), 0)
            for _ in range(64):
                if not fp or fp % 8:
                    break
                pointers[-1] = fp
                if len(addresses) == 64:
                    break
                try:
                    record = await self.memory(fp, 16)
                except ContextError:
                    break
                previous = int.from_bytes(record[:8], "little")
                caller = int.from_bytes(record[8:], "little")
                if not (build.has_frame(caller) and fp < previous <= fp + (1 << 20)):
                    break
                addresses.append(caller)
                pointers.append(None)
                fp = previous
        return list(zip(build.stack(addresses), pointers))

    async def arguments(self, frame, pointer):
        if not pointer or not frame.get("statement"):
            return []
        site = frame["declaration"]
        params = self.build.parameters.get((site["fileIndex"], site["byte"]))
        if not params:
            return []
        # Scalar parameters are pushed from left to right, above the saved
        # frame. ARM64 gives each one a 16-byte slot to keep SP aligned.
        stride = 8 if self.build.project.host == "linux-x64" else 16
        data = await self.memory(pointer + 16, stride * len(params))
        variables = []
        for i, param in enumerate(params):
            offset = (len(params) - i - 1) * stride
            ty = param["type"]
            value = int.from_bytes(data[offset:offset+8], "little", signed=ty.startswith("i"))
            shown = str(bool(value)).lower() if ty == "bool" else str(value)
            variables.append(dict(name=param["name"], type=ty, value=shown, variablesReference=0))
        return variables

    async def close(self):
        if self.process:
            if self.process.returncode is None:
                try:
                    self.process.stdin.write(b"-gdb-exit\n")
                    await asyncio.wait_for(self.process.wait(), 3)
                except (asyncio.TimeoutError, OSError):
                    if self.process.returncode is None:
                        self.process.kill()
                    await self.process.wait()
            await self.listener
        if self.master is not None:
            asyncio.get_running_loop().remove_reader(self.master)
            os.close(self.master)
            os.close(self.slave)
            self.master = self.slave = None
