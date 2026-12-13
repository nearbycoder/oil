"""One verified project, a private editable copy and its current analysis."""

from hashlib import sha256
import json
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS / "ocontext03"))
from context03 import Context, ContextError, HOSTS, require, run


def invoke(*args, cwd):
    return subprocess.run(args, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True)


class Project:
    def __init__(self, root, work, flags, image=None, source_map=None):
        self.root = root.resolve()
        self.host = HOSTS.get((platform.system(), platform.machine()))
        require(self.host, "unsupported_host")
        self.flags = flags
        self.compiler = TOOLS.parent / "seeds" / ("oil-" + self.host)
        self.seed = work / "seed"
        self.seed.write_bytes(self.compiler.read_bytes())
        self.seed.chmod(0o700)
        self.pack = work / "opack"
        run("build", TOOLS / "opack/build.sh", self.pack, self.host)
        self.reader = work / "oaddr"
        self.image, self.source_map = image, source_map
        if image:
            run("build", TOOLS / "oaddr/build.sh", self.reader, self.host)

        self.directory = work / "source"
        self.directory.mkdir()
        self.original = self.capture(self.root, "lock")
        fields = self.original.split(b"\n", 1)[1].split(b"\0")
        require(len(fields) >= 4 and len(fields) % 2 == 0 and fields[-2:] == [b"", b""], "lock")
        self.base = {}
        for name, data in zip(fields[:-2:2], fields[1:-2:2]):
            path = name.decode("ascii")
            data.decode()
            self.base[path] = data
            dest = self.directory / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        for name in ("Oil.pack", "Oil.lock"):
            (self.directory / name).write_bytes((self.root / name).read_bytes())
        require(self.capture(self.directory) == self.original, "stale_snapshot")
        self.sources = self.base.copy()
        self.paths = list(self.sources)
        self.report = self.context = self.last_index = None
        self.tried_base_index = False

    def capture(self, directory, code="stale_snapshot"):
        return run(code, self.pack, "snapshot-locked", directory, "--manifest-digest")

    def verify(self):
        # Compare contents, not file times. Even another valid lock must not
        # silently rebase a client's open documents or snapshot-local IDs.
        try:
            require(self.capture(self.root) == self.original
                    and self.seed.read_bytes() == self.compiler.read_bytes(), "stale_snapshot")
        except (ContextError, OSError):
            self.report = self.context = self.last_index = None
            raise

    def replace(self, path, source):
        if source == self.sources[path]:
            return
        total = sum(map(len, self.sources.values())) - len(self.sources[path]) + len(source)
        if total + len(self.sources) - 1 > 4 * 1024 * 1024:
            raise ValueError("combined source exceeds opack limit")
        self.report = self.context = None
        (self.directory / path).write_bytes(source)
        self.sources[path] = source

    def check(self):
        if self.report is None:
            # A draft can change leading imports and therefore file indices.
            # If imports are incomplete, still ask the seed for diagnostics
            # on the original list. No undeclared files exist in this copy.
            lock = invoke(self.pack, "lock", ".", cwd=self.directory)
            self.paths = list(self.base)
            if lock.returncode == 0:
                (self.directory / "Oil.lock").write_bytes(lock.stdout)
                self.paths = [line.split("  ", 1)[1] for line in lock.stdout.decode("ascii").splitlines()[1:]]
                require(set(self.paths) == self.sources.keys(), "stale_files")
            proc = invoke(self.seed, "check", "--json", "--all", *self.flags, *self.paths,
                          cwd=self.directory)
            require(proc.returncode in (0, 2) and proc.stdout, "checker_unavailable")
            report = json.loads(proc.stdout)
            require(report["schema"] == "oil.check.v1" and report["ok"] == (proc.returncode == 0),
                    "checker_unavailable")
            require(not report["ok"] or lock.returncode == 0, "invalid_imports")
            self.report = report
        return self.report

    def index(self):
        require(self.check()["ok"], "check_failed")
        if self.context is None:
            current = Context(self.directory)
            require(current.sources == tuple(self.sources[p] for p in self.paths), "stale_snapshot")
            # Only completion hints may consult an accepted index while
            # the live prefix is incomplete. All semantic queries use index().
            self.context = self.last_index = current
        return self.context

    def completion_index(self):
        try:
            if self.check()["ok"]:
                return self.index()
            # A client may open an incomplete buffer before ever requesting
            # navigation. Obtain initial hints from a checked locked copy.
            if self.last_index is None and not self.tried_base_index and self.sources != self.base:
                self.tried_base_index = True
                with tempfile.TemporaryDirectory(dir=self.directory.parent) as tmp:
                    original = Project(self.root, Path(tmp), self.flags)
                    require(original.original == self.original, "stale_snapshot")
                    if original.check()["ok"]:
                        self.last_index = original.index()
        except ContextError as exc:
            if exc.code not in ("check", "index"):
                raise
        return self.last_index

    def address(self, params):
        """Bind an explicitly configured pair to both trusted build digests."""
        require(self.image is not None, "no_image")
        require(params.keys() == {"address", "imageSha256", "buildSnapshot"}, "invalid_request")
        address = params["address"]
        require(isinstance(address, str) and re.fullmatch(r"(?:0[xX][0-9a-fA-F]{1,16}|[0-9]{1,20})", address)
                and int(address, 16 if address[:2].lower() == "0x" else 10) < 2**64, "invalid_address")
        for key in ("imageSha256", "buildSnapshot"):
            require(isinstance(params[key], str) and re.fullmatch("[0-9a-f]{64}", params[key]),
                    "invalid_digest")
        require(self.check()["ok"], "check_failed")
        with tempfile.TemporaryDirectory(dir=self.directory.parent) as tmp:
            # oaddr must read the same bytes we hashed. Never interpret a
            # client-supplied path or a map's file table as an input path.
            image, source_map = Path(tmp) / "image", Path(tmp) / "map"
            for src, dest, limit in ((self.image, image, 16 << 20), (self.source_map, source_map, 24 << 20)):
                require(src.is_file() and src.stat().st_size <= limit, "invalid_artifact")
                data = src.read_bytes()
                if dest == image:
                    require(sha256(data).hexdigest() == params["imageSha256"], "image_mismatch")
                dest.write_bytes(data)
            sources = [arg for path in self.paths for arg in ("--source", path)]
            proc = invoke(self.reader, "--image", image, "--expect", params["buildSnapshot"],
                          *sources, "--json", source_map, address, cwd=self.directory)
            require(proc.returncode in (0, 1), "build_mismatch")
            result = json.loads(proc.stdout)
        require(result["imageChecked"] and result["snapshot"] == params["buildSnapshot"]
                and [f["path"] for f in result["files"]] == self.paths, "build_mismatch")
        return result
