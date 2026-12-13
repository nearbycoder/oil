"""One checked Linux build and the verified source locations usable by a debugger."""

from bisect import bisect_right
from collections import defaultdict
from hashlib import sha256
import json
import platform
import re
import subprocess

from positions import Positions
from project import ContextError, HOSTS, Project, TOOLS, require, run


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


class DebugBuild:
    def __init__(self, root, work, expected_lock):
        host = HOSTS.get((platform.system(), platform.machine()))
        require(host in ("linux-x64", "linux-arm64"), "unsupported_host")
        compiler = "seeds/oil-" + host
        self.seed_hash = digest(TOOLS.parent / compiler)
        require(self.seed_hash + "  " + compiler in (TOOLS.parent / "SHA256SUMS").read_text().splitlines(),
                "compiler_mismatch")
        self.image, self.table = work / "app", work / "map"
        self.project = p = Project(root, work, ["--checked"], self.image, self.table)
        require(digest(p.seed) == self.seed_hash, "compiler_mismatch")
        if expected_lock is not None:
            require(digest(p.directory / "Oil.lock") == expected_lock, "stale_snapshot")
        report = p.check()
        if not report["ok"]:
            row = report["diagnostics"][0]
            raise ContextError(f'{row["file"]}:{row["line"]}:{row["column"]} {row["message"]}')
        require(list(p.base) == p.paths, "stale_files")
        run("build", p.seed, "build", "--checked", "--map", self.table, *p.paths, "-o", self.image,
            cwd=p.directory)
        self.image_hash = digest(self.image)
        self.map_hash = digest(self.table)
        sources = [arg for path in p.paths for arg in ("--source", path)]
        self.stamp = run("build_mismatch", p.reader, "--image", self.image, "--snapshot", *sources, self.table,
                         cwd=p.directory).decode().strip()
        require(re.fullmatch("[a-f0-9]{64}", self.stamp), "build_mismatch")
        self.reader = [p.reader, "--image", self.image, "--expect", self.stamp, *sources]
        self.positions = {name: Positions(data, "utf-16") for name, data in p.sources.items()}
        self.lines = defaultdict(list)
        self.statements = defaultdict(set)
        self.entries = {}
        self.main = None
        self.listing()
        self.parameters = {}
        # The optional symbol index has a smaller source limit than the map.
        # Source stepping and call stacks work independently of that index.
        try:
            rows = p.index().query(dict(mode="all", sampleBytes=0))["declarations"]
        except ContextError as exc:
            if exc.code not in ("check", "index"):
                raise
            rows = []
        for row in rows:
            params = row.get("parameters", [])
            if params and all(re.fullmatch(r"(?:bool|[iu](?:8|16|32|64))(?:\[.*\])?", a["type"]) for a in params):
                self.parameters[row["file"], row["location"]["byte"]] = params
        self.verify()

    def verify(self):
        self.project.verify()
        require(digest(self.project.seed) == self.seed_hash, "stale_snapshot")
        require(digest(self.image) == self.image_hash and digest(self.table) == self.map_hash, "build_mismatch")

    def listing(self):
        p = self.project
        functions = run("build_mismatch", *self.reader, "--functions", self.table, cwd=p.directory)
        self.bounds = {}
        for row in functions.splitlines():
            start, end, _ = row.split(b"\t", 2)
            self.bounds[int(start, 16)] = int(end, 16)
        self.starts = sorted(self.bounds)
        listing = run("build_mismatch", *self.reader, "--lines", self.table, cwd=p.directory)
        # Oil rows count LF only, DAP also counts CR and uses UTF-16 columns.
        lf = {name: [0] + [m.end() for m in re.finditer(b"\n", data)] for name, data in p.sources.items()}
        function = None
        for row in listing.decode("ascii").splitlines():
            start, _, name, where = row.split("\t")
            pc = int(start, 16)
            if pc in self.bounds:
                function = pc
                if name == "main":
                    self.main = pc
                continue  # A prologue is a declaration, not a statement.
            path, line, column = where.rsplit(":", 2)
            require(path in p.sources and function is not None, "build_mismatch")
            byte = lf[path][int(line) - 1] + int(column) - 1
            pos = self.positions[path].position(byte)
            self.lines[path, pos["line"]].append((pos["character"], pc))
            self.statements[function].add(pc)
            self.entries.setdefault(function, pc)
        require(self.main is not None, "missing_main")
        self.entry = self.entries.get(self.main, self.main)

    def has_frame(self, pc):
        # An asynchronous pause may hit a prologue before the frame pointer
        # is established, or the final return after it has been restored.
        i = bisect_right(self.starts, pc) - 1
        if i < 0:
            return False
        start = self.starts[i]
        setup, ret = (4, 1) if self.project.host == "linux-x64" else (8, 4)
        return start + setup <= pc < self.bounds[start] - ret

    def source(self, name):
        path = self.project.root / name
        return dict(name=path.name, path=str(path), sourceReference=0)

    def path(self, source):
        supplied = source.get("path")
        for name in self.project.paths:
            if str(self.project.root / name) == supplied:
                return name
        raise ContextError("unknown_file")

    def stack(self, addresses):
        """Resolve saved return PCs at the preceding call, never at its successor."""
        rows = "".join(f'{"pc" if i == 0 else "return"} {pc:#x}\n' for i, pc in enumerate(addresses))
        proc = subprocess.run([*self.reader, "--json", "--neighbors", "--stack", "-", self.table],
                              input=rows.encode(), capture_output=True, cwd=self.project.directory)
        require(proc.returncode in (0, 1), "build_mismatch")
        result = json.loads(proc.stdout)
        require(result["imageChecked"] and result["snapshot"] == self.stamp
                and result["target"] == self.project.host
                and [f["path"] for f in result["files"]] == self.project.paths, "build_mismatch")
        frames = []
        for i, row in enumerate(result["frames"]):
            if i and not row.get("callReturn"):
                break
            frames.append(row)
        return frames
