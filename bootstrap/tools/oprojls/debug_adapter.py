"""Debug Adapter Protocol for a local, checked and locked Oil application."""

import asyncio
import json
import sys

from debug_build import DebugBuild
from native_debug import Gdb, field
from project import ContextError, require


def number(value, minimum=0):
    require(type(value) is int and minimum <= value <= 2**31 - 1, "invalid_number")
    return value


async def requests(queue):
    reader = asyncio.StreamReader(limit=8192)
    pipe = await asyncio.get_running_loop().connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader),
                                                              sys.stdin.buffer)
    try:
        while True:
            header = await reader.readuntil(b"\r\n\r\n")
            lengths = [row.split(b":", 1)[1].strip() for row in header.split(b"\r\n")
                       if row.lower().startswith(b"content-length:")]
            if len(lengths) != 1 or not lengths[0].isdigit() or int(lengths[0]) > 16 << 20:
                break
            data = json.loads((await reader.readexactly(int(lengths[0]))).decode())
            if (not isinstance(data, dict) or data.get("type") != "request"
                    or type(data.get("seq")) is not int or not isinstance(data.get("command"), str)):
                break
            await queue.put(("request", data))
    except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, ValueError, RecursionError):
        pass
    finally:
        pipe[0].close()
        queue.put_nowait(("eof", None))


class Adapter:
    def __init__(self, root, work, lock):
        self.root, self.work, self.lock = root, work, lock
        self.queue = asyncio.Queue()
        self.seq = self.last_id = 0
        self.state = "new"
        self.gdb = self.build = None
        self.breakpoints = {}  # file -> {address: DAP breakpoint ID}
        self.transient = set()
        self.frames, self.scopes = {}, {}

    def next_id(self):
        self.last_id += 1
        return self.last_id

    def write(self, **message):
        self.seq += 1
        data = json.dumps(dict(seq=self.seq, **message), separators=(",", ":")).encode()
        sys.stdout.buffer.write(b"Content-Length: %d\r\n\r\n" % len(data) + data)
        sys.stdout.buffer.flush()

    def event(self, event, **body):
        self.write(type="event", event=event, body=body)

    def output(self, text, category="stdout"):
        if text:
            self.event("output", category=category, output=text)

    def user_breakpoints(self):
        return {pc: identifier for group in self.breakpoints.values() for pc, identifier in group.items()}

    async def set_breakpoints(self, args):
        require(args.get("sourceModified", False) is False, "stale_snapshot")
        path = self.build.path(args["source"])
        requested = args.get("breakpoints", [])
        require(isinstance(requested, list) and len(requested) <= 8192, "invalid_breakpoints")
        old = self.breakpoints.get(path, {})
        selected, rows = {}, []
        for point in requested:
            line = number(point["line"], self.line_base)
            column = point.get("column")
            if column is not None:
                column = number(column, self.column_base) - self.column_base
            matches = self.build.lines.get((path, line - self.line_base), [])
            if column is not None:
                matches = [(c, pc) for c, pc in matches if c == column]
            if self.no_debug:
                rows.append(dict(verified=False, line=line, message="Running without breakpoints."))
            elif point.keys() - {"line", "column"}:
                rows.append(dict(verified=False, line=line, message="Only unconditional breakpoints are available."))
            elif not matches:
                rows.append(dict(verified=False, line=line, message="No Oil statement starts here."))
            else:
                # A gutter click selects the leftmost statement on the line.
                char, pc = min(matches)
                if sum(c == char for c, _ in matches) != 1:
                    rows.append(dict(verified=False, line=line, message="Multiple PCs share this statement start."))
                    continue
                if pc not in selected:
                    selected[pc] = old[pc] if pc in old else self.next_id()
                rows.append(dict(id=selected[pc], verified=True, line=line, column=char + self.column_base,
                                 source=self.build.source(path), instructionReference=hex(pc)))
        self.breakpoints[path] = selected
        await self.gdb.reconcile(set(self.user_breakpoints()) | self.transient)
        return dict(breakpoints=rows)

    def locations(self, args):
        path = self.build.path(args["source"])
        line = number(args["line"], self.line_base)
        start = line, number(args.get("column", self.column_base), self.column_base)
        end = number(args.get("endLine", line), line), number(args.get("endColumn", 2**31-1), self.column_base)
        found = {(row + self.line_base, col + self.column_base)
                 for (name, row), sites in self.build.lines.items() if name == path
                 for col, _ in sites if start <= (row + self.line_base, col + self.column_base) <= end}
        return dict(breakpoints=[dict(line=row, column=col) for row, col in sorted(found)])

    def stack(self, args):
        first = number(args.get("startFrame", 0))
        count = number(args.get("levels", 0)) or len(self.frames)
        frames = []
        for identifier, (row, _) in list(self.frames.items())[first:first+count]:
            frame = dict(id=identifier, name=row.get("function", "Oil runtime"), line=0, column=0,
                         instructionPointerReference=row["address"])
            if row["mapped"]:
                location = row["location"]
                path = self.build.project.paths[location["fileIndex"]]
                pos = self.build.positions[path].position(location["byte"])
                frame.update(source=self.build.source(path), line=pos["line"] + self.line_base,
                             column=pos["character"] + self.column_base)
            frames.append(frame)
        return dict(stackFrames=frames, totalFrames=len(self.frames))

    async def frame_scopes(self, args):
        identifier = number(args["frameId"])
        require(identifier in self.frames, "stale_frame")
        row, pointer = self.frames[identifier]
        arguments = await self.gdb.arguments(row, pointer)
        fields = [("Program counter" if row["kind"] == "pc" else "Return address", row["address"]),
                  ("Target", self.build.project.host), ("Flags", "--checked --map"),
                  ("Compiler SHA-256", self.build.seed_hash), ("Image SHA-256", self.build.image_hash),
                  ("Build snapshot", self.build.stamp)]
        values = [dict(name=name, value=value, variablesReference=0) for name, value in fields]
        scopes = []
        for name, variables, hint in (("Arguments", arguments, "arguments"), ("Oil build", values, None)):
            if variables:
                key = self.next_id()
                self.scopes[key] = variables
                scope = dict(name=name, variablesReference=key, expensive=False, namedVariables=len(variables))
                if hint:
                    scope["presentationHint"] = hint
                scopes.append(scope)
        return dict(scopes=scopes)

    async def resume(self, action):
        # Statement stepping uses compiler-owned instruction starts. A step
        # out targets the checked return PC, not the caller's statement start.
        stops = set()
        if action != "continue":
            frames = list(self.frames.values())
            row = frames[0][0]
            if action != "stepOut":
                require(row["mapped"], "Cannot step through the unmapped runtime. Use Continue.")
                stops.update(self.build.statements[int(row["functionStart"], 16)])
                if action == "stepIn":
                    stops.update(self.build.entries.values())
            if len(frames) > 1:
                stops.add(int(frames[1][0]["address"], 16))
            require(len(stops) <= 4096, "This step requires over 4096 temporary breakpoints. Use Continue.")
        self.transient = stops
        await self.gdb.reconcile(set(self.user_breakpoints()) | stops)
        self.build.verify()
        await self.gdb.command("-exec-continue")
        self.state = "running"
        self.frames.clear()
        self.scopes.clear()
        return dict(allThreadsContinued=True) if action == "continue" else {}

    async def stopped(self, record):
        reason = field(record, "reason")
        if reason.startswith("exited"):
            while self.gdb.drain():
                pass
            self.output(self.gdb.decoder.decode(b"", final=True))
            if reason == "exited-signalled":
                self.output("Terminated by " + field(record, "signal-name") + "\n", "stderr")
            code = int(field(record, "exit-code") or ("1" if reason == "exited-signalled" else "0"), 8)
            self.event("exited", exitCode=code)
            self.finish()
            return
        self.build.verify()
        pc = int(field(record, "addr"), 16)
        frames = await self.gdb.stack(pc)
        self.frames = {self.next_id(): frame for frame in frames}
        self.scopes.clear()
        body = dict(threadId=1, allThreadsStopped=True)
        if pc in self.user_breakpoints():
            body.update(reason="breakpoint", hitBreakpointIds=[self.user_breakpoints()[pc]])
        elif reason == "signal-received":
            signal = field(record, "signal-name")
            body.update(reason="pause" if signal == "SIGINT" else "exception", description=signal)
        elif self.entry_pending:
            body.update(reason="entry")
        else:
            body.update(reason="step")
        self.state, self.entry_pending = "stopped", False
        self.transient.clear()
        self.build.verify()
        self.event("stopped", **body)

    async def request(self, command, args):
        require(isinstance(args, dict), "invalid_arguments")
        if command == "initialize":
            require(self.state == "new" and args.get("pathFormat", "path") == "path"
                    and type(args.get("linesStartAt1", True)) is bool
                    and type(args.get("columnsStartAt1", True)) is bool, "invalid_initialize")
            self.line_base = int(args.get("linesStartAt1", True))
            self.column_base = int(args.get("columnsStartAt1", True))
            self.state = "ready"
            return dict(supportsConfigurationDoneRequest=True, supportsTerminateRequest=True,
                        supportsBreakpointLocationsRequest=True)
        if command == "launch":
            require(self.state == "ready", "invalid_launch")
            require(not (args.keys() & {"program", "args", "cwd", "env", "pid", "processId", "miDebuggerPath"})
                    and type(args.get("stopOnEntry", False)) is bool and type(args.get("noDebug", False)) is bool,
                    "Only a locked Oil project can be launched.")
            self.build = DebugBuild(self.root, self.work, self.lock)
            self.gdb = Gdb(self.build, self.queue, self.output)
            await self.gdb.start()
            self.state = "configuring"
            self.no_debug = args.get("noDebug", False)
            self.entry_pending = args.get("stopOnEntry", False) and not self.no_debug
            if self.entry_pending:
                self.transient.add(self.build.entry)
            return {}
        require(self.state in ("configuring", "running", "stopped"), "not_launched")
        if "threadId" in args:
            require(number(args["threadId"]) == 1, "invalid_thread")
        if command == "threads":
            return dict(threads=[dict(id=1, name="Oil main")])
        if command == "setExceptionBreakpoints":
            return dict(breakpoints=[])
        if command == "pause":
            require(self.state == "running", "not_running")
            await self.gdb.command("-exec-interrupt")
            return {}
        self.build.verify()
        if command == "setBreakpoints":
            return await self.set_breakpoints(args)
        if command == "breakpointLocations":
            return self.locations(args)
        if command == "configurationDone":
            require(self.state == "configuring", "already_launched")
            await self.gdb.reconcile(set(self.user_breakpoints()) | self.transient)
            self.build.verify()
            await self.gdb.command("-exec-run")
            self.state = "running"
            return {}
        require(self.state == "stopped", "not_stopped")
        if command == "stackTrace":
            return self.stack(args)
        if command == "scopes":
            return await self.frame_scopes(args)
        if command == "variables":
            key = number(args["variablesReference"])
            require(key in self.scopes, "stale_scope")
            return dict(variables=self.scopes[key])
        if command in ("continue", "stepIn", "stepOut", "next"):
            return await self.resume(command)
        raise ContextError("Unsupported Oil debug request.")

    def finish(self):
        if self.state != "terminated":
            self.state = "terminated"
            self.event("terminated")

    async def handle(self, message):
        command = message["command"]
        reply = dict(type="response", command=command, request_seq=message["seq"])
        if command in ("disconnect", "terminate"):
            self.write(**reply, success=True)
            self.finish()
            return command == "disconnect"
        try:
            result = await self.request(command, message.get("arguments", {}))
            if self.build and command in ("stackTrace", "scopes", "variables", "setBreakpoints", "breakpointLocations"):
                self.build.verify()
        except (ContextError, ValueError, TypeError, KeyError, AttributeError, OSError) as exc:
            self.write(**reply, success=False, message=str(exc))
            if ((command == "launch" and self.state == "ready") or str(exc).startswith("GDB ")
                    or str(exc) in ("stale_snapshot", "build_mismatch")):
                self.finish()
            return False
        self.write(**reply, success=True, body=result)
        if command == "launch":
            self.output(f"Oil {self.build.project.host} --checked --map\nSnapshot {self.build.stamp}\n", "console")
            self.event("initialized")
        elif command in ("continue", "stepIn", "stepOut", "next"):
            self.event("continued", threadId=1, allThreadsContinued=True)
        return False

    async def run(self):
        input_task = asyncio.create_task(requests(self.queue))
        try:
            while True:
                kind, data = await self.queue.get()
                if kind == "eof" or (kind == "request" and await self.handle(data)):
                    return
                if kind == "process" and self.state == "running":
                    self.event("process", name=self.root.name, systemProcessId=data, isLocalProcess=True,
                               startMethod="launch")
                if kind == "stopped" and self.state == "running":
                    try:
                        await self.stopped(data)
                    except (ValueError, ContextError, OSError) as exc:
                        self.output(f"Oil debug stopped: {exc}\n", "stderr")
                        self.finish()
                if kind == "closed" and self.state != "terminated":
                    self.output("GDB exited unexpectedly.\n", "stderr")
                    self.finish()
                if self.state == "terminated" and self.gdb:
                    await self.gdb.close()
                    self.gdb = None
        finally:
            input_task.cancel()
            if self.gdb:
                await self.gdb.close()
