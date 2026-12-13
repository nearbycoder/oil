"""Produce guarded LSP edits without running project code or touching its lock."""

from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
import tempfile

from project import ContextError, TOOLS, invoke, require, run


class Renamer:
    def __init__(self, project):
        self.project = project
        self.tools = {}

    def helper(self, entry):
        if entry not in self.tools:
            sources = [TOOLS / "oindex" / (name + ".oil")
                       for name in ("scan", "declarations", "links", "query", "buffer", "json")]
            sources += [TOOLS / "olint/builtins.oil", TOOLS / "oindex/rename.oil", TOOLS / entry]
            seed = self.project.seed
            output = self.project.directory.parent / Path(entry).stem
            run("build", seed, "check", "--json", "--all", "--checked", *sources)
            run("build", seed, "build", "--checked", *sources, "-o", output)
            self.tools[entry] = output
        return self.tools[entry]

    def plan(self, path, byte, replacement, snapshot):
        project = self.project
        context = project.index()
        if snapshot is not None:
            require(context.before["snapshot"] == snapshot, "stale_snapshot")
        source = project.sources[path]
        # oindex coordinates use LF and UTF-8, independent of LSP encoding.
        file = project.paths.index(path)
        line = source.count(b"\n", 0, byte) + 1
        column = byte - source.rfind(b"\n", 0, byte)
        prepare = replacement is None
        if prepare:
            # A valid, fresh uppercase identifier also works for types and variants.
            replacement = "OilRename" + sha256(source).hexdigest()[:24]
        require(isinstance(replacement, str) and re.fullmatch("[a-zA-Z_][a-zA-Z_0-9]{0,255}", replacement),
                "invalid_identifier")
        args = ("--rename-position", str(file), str(line), str(column), replacement, *project.paths)
        index = invoke(self.helper("oindex/main.oil"), *args, cwd=project.directory)
        require(index.returncode in (0, 2) and index.stdout, "index")
        result = json.loads(index.stdout)
        require(result["schema"] == "oil.index.v1", "index")
        if not result["ok"]:
            raise ContextError(result["error"]["code"])
        require([f["path"] for f in result["files"]] == project.paths, "stale_files")
        plan = result["rename"]
        original = plan["name"].encode("ascii")
        edits = defaultdict(list)
        selected = None
        for edit in plan["edits"]:
            site = edit["location"]
            f, start, end = site["file"], site["byte"], site["endByte"]
            require(0 <= f < len(project.paths), "invalid_edit")
            name = project.paths[f]
            ranges = edits[name]
            require(0 <= start < end <= len(project.sources[name])
                    and project.sources[name][start:end] == original
                    and edit["newText"] == replacement and (not ranges or ranges[-1][1] <= start),
                    "invalid_edit")
            ranges.append((start, end))
            if f == file and start <= byte < end:
                selected = start, end
        require(selected is not None, "invalid_edit")

        # oagent's rewrite helper protects model and test identities, private
        # scope and the source limit. Compare its entire result to our edits.
        rewrite = invoke(self.helper("oagent/rewrite.oil"), *args, cwd=project.directory)
        if rewrite.returncode:
            require(rewrite.returncode == 2 and rewrite.stdout, "index")
            raise ContextError(json.loads(rewrite.stdout)["error"]["code"])
        if prepare:
            return selected, plan["name"]
        changed = {}
        for name in project.paths:
            data = project.sources[name]
            pieces, offset = [], 0
            for start, end in edits.get(name, ()):
                pieces.extend([data[offset:start], replacement.encode("ascii")])
                offset = end
            changed[name] = b"".join(pieces + [data[offset:]])
        stream = b"".join(name.encode("ascii") + b"\0" + data + b"\0"
                          for name, data in changed.items()) + b"\0"
        require(stream == rewrite.stdout, "invalid_edit")
        self.validate(changed)
        return edits

    def validate(self, changed):
        project = self.project
        with tempfile.TemporaryDirectory(dir=project.directory.parent) as temp:
            work = Path(temp)
            candidate = work / "source"
            candidate.mkdir()
            (candidate / "Oil.pack").write_bytes((project.directory / "Oil.pack").read_bytes())
            for name, data in changed.items():
                dest = candidate / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
            lock = run("invalid_imports", project.pack, "lock", ".", cwd=candidate)
            require([row.split("  ", 1)[1] for row in lock.decode("ascii").splitlines()[1:]]
                    == project.paths, "stale_files")
            (candidate / "Oil.lock").write_bytes(lock)
            run("rename_check_failed", project.seed, "check", "--json", "--all",
                *project.flags, *project.paths, cwd=candidate)
            # The original passed project.index() under the same policy.
            for directory, image in ((project.directory, "original"), (candidate, "candidate")):
                run("build", project.seed, "build", *project.flags, *project.paths, "-o", work / image,
                    cwd=directory)
            require((work / "original").read_bytes() == (work / "candidate").read_bytes(),
                    "rename_image_changed")
