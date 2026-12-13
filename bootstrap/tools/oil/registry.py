"""Offline library publication, deterministic resolution and checked installation."""

from contextlib import ExitStack
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import sys
from tempfile import TemporaryDirectory

from projects import (NAME, SHA, digest, directory, encode, fresh, license_paths,
                      lock_sources, locked_snapshot, regular, run, test_names, test_suite,
                      verify_tree, write_tree)


NUMBER = r"(?:0|[1-9][0-9]{0,8})"
VERSION = rf"{NUMBER}\.{NUMBER}\.{NUMBER}"
RANGE = rf"(?:[~^]?{VERSION}|\*|{NUMBER}\.(?:{NUMBER}\.)?\*)"
MARKER = b"# oil:registry v1"
MAX_CHOICES = 4096


def request(spec):
    if not re.fullmatch(rf"{NAME}@{RANGE}", spec):
        raise ValueError(f"expected NAME@RANGE, e.g. math@^1.2.0, got {spec!r}")
    return spec.split("@")


def version(value):
    return tuple(map(int, value.split(".")))


def accepts(constraint, candidate):
    if constraint == "*":
        return True
    if constraint.endswith(".*"):
        return candidate.startswith(constraint[:-1])
    if constraint[0] not in "^~":
        return constraint == candidate
    low, actual = version(constraint[1:]), version(candidate)
    # Caret preserves the first nonzero component (all three for 0.0.0).
    keep = 2 if constraint[0] == "~" else next((i + 1 for i, n in enumerate(low) if n), 3)
    return actual >= low and actual[:keep] == low[:keep]


def split_manifest(manifest):
    """Remove only the generated root edges and reserved suffix.

    Before using these for writes, also require byte-for-byte regeneration
    from the checked releases. The remainder belongs entirely to the user.
    """
    base, requirements, pins = [], {}, {}
    managed = False
    for line in manifest.splitlines(keepends=True):
        if line.rstrip(b"\r\n") == MARKER and not managed:
            managed = True
        elif managed:
            if line.startswith(b"# "):
                match = re.fullmatch(rf"# ({NAME})@({VERSION}) sha256 ({SHA})",
                                     line.decode("ascii").rstrip("\r\n"))
                if not match or match[1] in pins:
                    raise ValueError("malformed or duplicate registry pin in Oil.pack")
                pins[match[1]] = (match[2], match[3])
        elif b"# oil:require " in line:
            match = re.fullmatch(rf"  dep ({NAME}) # oil:require ({RANGE})",
                                 line.decode("ascii").rstrip("\r\n"))
            if not match or match[1] in requirements:
                raise ValueError("malformed or duplicate registry requirement in Oil.pack")
            requirements[match[1]] = match[2]
        else:
            base.append(line)
    if managed != bool(requirements) or managed != bool(pins):
        raise ValueError("incomplete registry metadata in Oil.pack")
    return b"".join(base), requirements, pins


def compose(base, root, requirements, packages):
    if not packages:
        return base
    newline = b"\r\n" if b"\r\n" in base else b"\n"
    lines = base.splitlines(keepends=True)
    position = next((i for i, line in enumerate(lines)
                     if line.partition(b"#")[0].split() == [b"package", root.encode()]), None)
    if position is None:
        raise ValueError("missing root package in Oil.pack")
    edges = [f"  dep {name} # oil:require {constraint}".encode() + newline
             for name, constraint in sorted(requirements.items())]
    lines[position + 1:position + 1] = edges
    if not lines[-1].endswith(b"\n"):
        lines.append(newline)
    lines.append(MARKER + newline)
    for name, lib in sorted(packages.items()):
        block = [f"# {name}@{lib.version} sha256 {lib.sha256}", f"package {name}"]
        block.extend(f"  dep {child} # {spec}" for child, spec in sorted(lib.requires.items()))
        block.extend(f"  source vendor/{name}/{path}" for path in lib.sources)
        lines.extend(line.encode() + newline for line in block)
    return b"".join(lines)


@dataclass
class Release:
    name: str
    version: str
    sha256: str
    requires: dict
    pins: dict
    sources: list
    files: dict

    def record(self):
        return {"release": f"{self.name}@{self.version}", "sha256": self.sha256,
                "requires": self.requires}


def library(project, graph, notices, name, number):
    _, requires, pins = split_manifest((project / "Oil.pack").read_bytes())
    packages = {p["name"]: p["dependencies"] for p in graph["packages"]}
    if (graph["root"] != name or set(packages) != {name, *pins}
            or packages[name] != sorted(requires) or name in pins):
        raise ValueError(f"expected library {name} with only registry dependencies")
    # Keep the original v1 receipt for single-package releases. Oil.lock
    # also binds the selected edges, exact pins and source bytes for a graph.
    hashes = {p: digest((project / p).read_bytes()) for p in ["Oil.lock", *notices]}
    pin = digest(encode({"schema": "oil.library.v1", "release": f"{name}@{number}",
                         "files": hashes}))
    # Do not recursively copy a library's vendor tree into a consumer.
    # Resolve its declared edges again and flatten shared packages once.
    sources = [m["path"] for m in graph["modules"] if m["package"] == name]
    files = {p: (project / p).read_bytes() for p in [*sources, *license_paths(project, sources)]}
    return Release(name, number, pin, requires, pins, sources, files)


class Registry:
    def __init__(self, store, work, opack):
        directory(store)
        self.store = store
        self.work = work
        self.opack = opack
        self.catalog = {}
        self.cache = {}

    def versions(self, name):
        if not re.fullmatch(NAME, name):
            raise ValueError(f"invalid package name: {name}")
        if name not in self.catalog:
            folder = self.store / name
            available = []
            if os.path.lexists(folder):
                directory(folder)
                available = [p.name for p in folder.iterdir() if re.fullmatch(VERSION, p.name)]
            self.catalog[name] = sorted(available, key=version, reverse=True)
        return self.catalog[name]

    def load(self, name, number):
        key = (name, number)
        if key not in self.cache:
            source = self.store / name / number
            directory(source.parent)
            directory(source)
            snapshot = self.work / "releases" / str(len(self.cache))
            graph, notices = locked_snapshot(self.opack, source, snapshot)
            self.cache[key] = library(snapshot, graph, notices, name, number)
        return self.cache[key]

    def inspect(self, name):
        names = [name] if name else sorted(p.name for p in self.store.iterdir()
                                          if re.fullmatch(NAME, p.name) and p.is_dir())
        releases = [self.load(n, v).record() for n in names for v in self.versions(n)]
        if name and not releases:
            raise ValueError(f"no releases for {name}")
        print(json.dumps({"schema": "oil.registry.v1", "releases": releases}))

    def pinned(self, manifest, root):
        base, requires, pins = split_manifest(manifest)
        selected = {}
        for name, (number, pin) in pins.items():
            lib = self.load(name, number)
            if lib.sha256 != pin:
                raise ValueError(f"SHA-256 mismatch for {name}@{number}")
            selected[name] = lib
        if compose(base, root, requires, selected) != manifest:
            raise ValueError("managed Oil.pack entries differ from the pinned releases")
        for owner, edges in [(root, requires), *((n, lib.requires) for n, lib in selected.items())]:
            for name, spec in edges.items():
                if name not in selected or not accepts(spec, selected[name].version):
                    raise ValueError(f"pin violates {owner}'s requirement {name}@{spec}")
        return base, requires, selected


def cycle(selected):
    path, done = [], set()

    def visit(name):
        if name in path:
            return " -> ".join(path[path.index(name):] + [name])
        if name not in done:
            path.append(name)
            for dep in selected[name].requires:
                found = visit(dep)
                if found:
                    return found
            path.pop()
            done.add(name)
        return None

    for name in selected:
        found = visit(name)
        if found:
            return found
    return None


def resolve(registry, local, requirements):
    """Try direct names first, then transitive names. Backtrack on conflicts."""
    choices = 0
    selected = {}
    failure = ""

    def search():
        nonlocal choices, failure
        constraints = {name: [(spec, "root")] for name, spec in requirements.items()}
        for owner, lib in selected.items():
            for name, spec in lib.requires.items():
                constraints.setdefault(name, []).append((spec, f"{owner}@{lib.version}"))
        if len(constraints) + len(local) > 256:
            failure = "more than 256 packages"
            return False
        pending = None
        for name in sorted(constraints, key=lambda n: (n not in requirements, n)):
            if name in local:
                failure = f"registry package already present locally: {name}"
                return False
            if name not in selected:
                pending = pending or name
            elif any(not accepts(spec, selected[name].version) for spec, _ in constraints[name]):
                pending = name
                break
        if not pending:
            loop = cycle(selected)
            if loop:
                failure = f"dependency cycle: {loop}"
            return not loop
        edges = constraints[pending]
        failure = (f"no compatible release for {pending}: " +
                   ", ".join(f"{spec} from {owner}" for spec, owner in edges))
        if pending in selected:
            return False
        for number in registry.versions(pending):
            if not all(accepts(spec, number) for spec, _ in edges):
                continue
            choices += 1
            if choices > MAX_CHOICES:
                raise ValueError(f"resolution exceeded {MAX_CHOICES} choices, narrow the ranges")
            selected[pending] = registry.load(pending, number)
            if search():
                return True
            del selected[pending]
        return False

    if not search():
        raise ValueError(f"cannot resolve dependencies: {failure}")
    return selected


def stage_packages(project, base, root, requires, selected):
    for name, lib in selected.items():
        write_tree(project / "vendor" / name, lib.files)
    (project / "Oil.pack").write_bytes(compose(base, root, requires, selected))


def publish(args, work, driver, opack, seed):
    args.registry.mkdir(parents=True, exist_ok=True)
    registry = Registry(args.registry, work, opack)
    with TemporaryDirectory(dir=args.registry) as staging:
        project = Path(staging) / "library"
        graph, notices = locked_snapshot(opack, args.directory, project)
        name = graph["root"]
        if not re.fullmatch(NAME, name) or not re.fullmatch(VERSION, args.version):
            raise ValueError("expected NAME@X.Y.Z")
        dest = args.registry / name / args.version
        if os.path.lexists(dest.parent):
            directory(dest.parent)
        fresh(dest)
        lib = library(project, graph, notices, name, args.version)
        _, requires, selected = registry.pinned((project / "Oil.pack").read_bytes(), name)
        for dep, release in selected.items():
            verify_tree(project / "vendor" / dep, release.files)

        # A library must leave main available to the importing application.
        entry = work / "consumer.oil"
        entry.write_text("fn main() -> unit {}\n")
        paths = [m["path"] for m in graph["modules"]]
        run(seed, "check", "--json", "--all", "--checked", *paths, entry, cwd=project)
        tests = test_names(test_suite(work, driver, [], project))
        if selected:
            # Let odriver discover tests in the exact dependency closure.
            # A library that only inherits passing tests has no suite of its own.
            deps = work / "dependencies"
            base = f"root {name}\npackage {name}\n  source empty.oil\n".encode()
            stage_packages(deps, base, name, requires, selected)
            (deps / "empty.oil").write_bytes(b"\n")
            (deps / "Oil.lock").write_bytes(run(opack, "lock", deps))
            dependency_tests = test_names(test_suite(work, driver, [], deps, "dependency-suite"))
            if not tests - dependency_tests:
                raise ValueError(f"{name} must provide its own passing tests")
        dest.parent.mkdir(exist_ok=True)
        project.rename(dest)
    print(json.dumps({"schema": "oil.publish.v1", "release": f"{name}@{args.version}",
                      "sha256": lib.sha256, "passed": len(tests)}))


def validate_vendor(project, previous, selected, frozen):
    vendor = project / "vendor"
    if os.path.lexists(vendor):
        directory(vendor)
    for name in selected.keys() - previous.keys():
        fresh(vendor / name)
    # An update can remove a dependency. Only touch a directory after
    # verifying every file, including licenses outside Oil.lock.
    changed = set(selected) - set(previous)
    for name, lib in previous.items():
        complete = verify_tree(vendor / name, lib.files, missing=frozen)
        if not complete or name not in selected or lib.sha256 != selected[name].sha256:
            changed.add(name)
    return changed


def commit(project, staged, changed, *, manifests):
    # Single writer. Keep backups beside the staged tree and roll back
    # completed moves on ordinary filesystem errors. Oil.lock goes last.
    vendor = project / "vendor"
    backup = staged.parent / "backup"
    backup.mkdir()
    with ExitStack() as undo:
        if changed and not vendor.exists():
            vendor.mkdir()
            undo.callback(vendor.rmdir)
        for name in sorted(changed):
            dest = vendor / name
            source = staged / "vendor" / name
            if dest.exists():
                dest.rename(backup / name)
                undo.callback((backup / name).rename, dest)
            if source.exists():
                source.rename(dest)
                undo.callback(dest.rename, source)
        if manifests:
            for key in ("Oil.pack", "Oil.lock"):
                original = project / key
                shutil.copymode(original, staged / key)
                os.link(original, backup / key)
                (staged / key).replace(original)
                undo.callback((backup / key).replace, original)
        undo.pop_all()


def frozen_sources(project, lock, packages):
    for name in lock_sources(lock):
        parts = name.split("/")
        if len(parts) > 2 and parts[0] == "vendor" and parts[1] in packages:
            continue
        path = project
        for part in parts[:-1]:
            path = path / part
            directory(path)
        yield name, regular(project / name)


def install(args, work, driver, registry):
    # No version enumeration or lock generation on this path.
    project = args.directory
    manifest, lock = (regular(project / key) for key in ("Oil.pack", "Oil.lock"))
    if not lock.startswith(digest(manifest).encode() + b"  Oil.pack\n"):
        raise ValueError("Oil.lock mismatch: Oil.pack")
    roots = [words[1].decode("ascii") for line in manifest.splitlines()
             for words in [line.partition(b"#")[0].split()]
             if len(words) == 2 and words[0] == b"root"]
    if len(roots) != 1:
        raise ValueError("expected one root in Oil.pack")
    base, requires, selected = registry.pinned(manifest, roots[0])
    if not selected:
        raise ValueError("no registry pins in Oil.pack")
    changed = validate_vendor(project, selected, selected, True)
    with TemporaryDirectory(dir=project) as staging:
        staged = Path(staging) / "project"
        write_tree(staged, dict(frozen_sources(project, lock, selected)))
        stage_packages(staged, base, roots[0], requires, selected)
        (staged / "Oil.lock").write_bytes(lock)
        run(registry.opack, "graph-locked", staged)
        tests = test_suite(work, driver, [], staged)
        if (regular(project / "Oil.pack") != manifest or regular(project / "Oil.lock") != lock
                or changed != validate_vendor(project, selected, selected, True)
                or any((staged / n).read_bytes() != data
                       for n, data in frozen_sources(project, lock, selected))):
            raise ValueError("project changed before installation")
        commit(project, staged, changed, manifests=False)
    sys.stdout.buffer.write(tests)


def changes(old, new):
    return [{"name": name, "from": old.get(name), "to": new.get(name)}
            for name in sorted(old.keys() | new.keys()) if old.get(name) != new.get(name)]


def resolution(root, original, requires, previous, selected, before, after):
    old = {name: lib.version for name, lib in previous.items()}
    new = {name: lib.version for name, lib in selected.items()}
    report = {"schema": "oil.resolve.v1", "root": root, "requires": requires,
              "before": digest(before), "after": digest(after), "changes": changes(old, new),
              "requirementChanges": changes(original, requires),
              "packages": [selected[name].record() for name in sorted(selected)]}
    return {**report, "sha256": digest(encode(report))}


def accepts_receipt(args, previous, selected):
    # Keep the original exact-add workflow. The single receipt can authorize
    # only the published closure, with every existing package unchanged.
    if args.mode != "add" or len(args.requests) != 1:
        return False
    name, spec = request(args.requests[0])
    lib = selected[name]
    expected = {n: (pkg.version, pkg.sha256) for n, pkg in previous.items()}
    actual = {n: (pkg.version, pkg.sha256) for n, pkg in selected.items()}
    return (spec == lib.version and args.sha256 == lib.sha256
            and all(actual.get(n) == pin for n, pin in expected.items())
            and actual == {**expected, **lib.pins, name: (spec, args.sha256)})


def change(args, work, driver, registry):
    project = args.directory
    preview = args.mode == "resolve"
    with TemporaryDirectory(dir=work if preview else project) as staging:
        staged = Path(staging) / "project"
        graph, _ = locked_snapshot(registry.opack, project, staged, distributing=False)
        root = graph["root"]
        before = (staged / "Oil.lock").read_bytes()
        base, original, previous = registry.pinned((staged / "Oil.pack").read_bytes(), root)
        local = {p["name"] for p in graph["packages"]} - previous.keys()
        requested = dict(request(spec) for spec in args.requests)
        if len(requested) != len(args.requests):
            raise ValueError("duplicate dependency request")
        existing = requested.keys() & original.keys()
        if existing and (args.mode == "add" or len(existing) != len(requested)):
            raise ValueError(f"package already present: {min(existing)}. Use oil update separately")
        if args.mode == "update" and requested.keys() - original.keys():
            raise ValueError("oil update changes direct requirements only. Use oil add for new ones")
        requires = {**original, **requested}
        if not requires:
            raise ValueError("no registry requirements. Specify NAME@RANGE")
        selected = resolve(registry, local, requires)
        changed = validate_vendor(project, previous, selected, False)
        for name in previous:
            shutil.rmtree(staged / "vendor" / name)
        stage_packages(staged, base, root, requires, selected)
        after = run(registry.opack, "lock", staged)
        (staged / "Oil.lock").write_bytes(after)
        run(registry.opack, "graph-locked", staged)
        plan = resolution(root, original, requires, previous, selected, before, after)
        if preview:
            sys.stdout.buffer.write(encode(plan))
            return
        if args.sha256 != plan["sha256"] and not accepts_receipt(args, previous, selected):
            raise ValueError("SHA-256 mismatch. Review oil resolve for this project and request")

        if changed & previous.keys():
            baseline = work / "before"
            old, _ = locked_snapshot(registry.opack, project, baseline, distributing=False)
            if old != graph:
                raise ValueError("project changed before testing")
            prior = test_names(test_suite(work, driver, [], baseline, "before-suite"))
        else:
            prior = set()
        tests = test_suite(work, driver, [], staged)
        missing = prior - test_names(tests)
        if missing:
            raise ValueError("update would remove tests: " + ", ".join(sorted(missing)))
        if (json.loads(run(registry.opack, "graph-locked", project)) != graph
                or changed != validate_vendor(project, previous, selected, False)):
            raise ValueError("project changed before installation")
        commit(project, staged, changed, manifests=before != after)
    sys.stdout.buffer.write(tests)
