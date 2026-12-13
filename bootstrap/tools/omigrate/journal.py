"""One cooperating writer per project. A durable pending file always means undo."""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
import re
import stat


DIRECTORY = ".omigrate"
JOURNAL = "oil.migrate.journal.v1"


class Refusal(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def require(condition, code, message):
    if not condition:
        raise Refusal(code, message)


def digest(data):
    return sha256(data).hexdigest()


def wire(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


@contextmanager
def locked(project, command):
    fd = os.open(project, os.O_DIRECTORY | os.O_RDONLY)
    try:
        mode = fcntl.LOCK_SH if command in ("plan", "validate") else fcntl.LOCK_EX
        try:
            fcntl.flock(fd, mode | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Refusal("busy", "another reader or writer holds the project") from exc
        require(command == "recover" or not os.path.lexists(project / DIRECTORY),
                "recovery_required", "run omigrate recover on this project")
        yield
    finally:
        os.close(fd)


def sync_dir(path):
    fd = os.open(path, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def regular(path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
            "unsafe_path", f"expected a regular file without aliases: {path}")
    return stat.S_IMODE(info.st_mode)


def inspect(project, name):
    # Also used when the interrupted project cannot pass graph-locked.
    require(name in ("Oil.pack", "Oil.lock") or
            re.fullmatch(r"(?:\w[\w.-]*/)*\w[\w.-]*\.oil", name, re.ASCII),
            "unsafe_path", "expected a project source or lock")
    path = project / name
    require(path.resolve(strict=True) == path, "unsafe_path", f"symlink: {name}")
    mode = regular(path)
    return path.read_bytes(), mode


def fresh(path, data, mode):
    with path.open("xb") as stream:
        stream.write(data)
        stream.flush()
        os.fchmod(stream.fileno(), mode)
        os.fsync(stream.fileno())


def replace(folder, path, data, mode):
    stage = folder / "stage"
    fresh(stage, data, mode)
    os.replace(stage, path)
    sync_dir(path.parent)
    sync_dir(folder)


def finish(folder):
    # The unlink is the commit point. Flush the files and their parents first.
    (folder / "pending").unlink(missing_ok=True)
    sync_dir(folder)
    folder.rmdir()
    sync_dir(folder.parent)


def recover(project):
    folder = project / DIRECTORY
    if not os.path.lexists(folder):
        return []
    require(stat.S_ISDIR(folder.lstat().st_mode), "unsafe_path", "invalid journal directory")
    for path in folder.iterdir():
        require(path.name in ("prepare", "pending", "stage"), "journal", "unexpected journal entry")
        regular(path)
    pending = folder / "pending"
    undo = {}
    if pending.exists():
        checksum, _, data = pending.read_bytes().partition(b"\n")
        require(digest(data).encode() == checksum, "journal", "journal digest mismatch")
        saved = json.loads(data)
        require(saved["schema"] == JOURNAL and saved["identity"] == identity(project),
                "journal", "wrong project or journal version")
        # Check every input before modifying any. Never overwrite a third version.
        for name, entry in saved["files"].items():
            old = entry["old"].encode()
            current, mode = inspect(project, name)
            require(mode == entry["mode"] and (current == old or digest(current) == entry["newSha256"]),
                    "conflict", f"{name} changed during the interruption")
            if current != old:
                undo[name] = (old, mode)
    # No pending file means a crash before first publication or after commit.
    for name in ("stage", "prepare"):
        (folder / name).unlink(missing_ok=True)
    ordered = sorted(undo, key=lambda name: (name == "Oil.lock", name))
    for name in ordered:
        replace(folder, project / name, *undo[name])
    finish(folder)
    return ordered


def identity(project):
    st = project.stat()
    return [st.st_dev, st.st_ino]


def publish(project, before, after):
    # Dict insertion order is manifest, ordered sources, lock. Hold the
    # directory lock from before validation until the journal is removed.
    entries = {}
    for name, old in before.items():
        current, mode = inspect(project, name)
        require(current == old, "conflict", f"{name} changed before publication")
        entries[name] = dict(old=old.decode(), mode=mode, newSha256=digest(after[name]))
    data = wire(dict(schema=JOURNAL, identity=identity(project), files=entries))
    folder = project / DIRECTORY
    folder.mkdir(mode=0o700)
    try:
        sync_dir(project)
        fresh(folder / "prepare", digest(data).encode() + b"\n" + data, 0o600)
        os.replace(folder / "prepare", folder / "pending")
        sync_dir(folder)
        for name, old in before.items():
            if old != after[name]:
                mode = entries[name]["mode"]
                require(inspect(project, name) == (old, mode), "conflict", f"{name} changed during apply")
                replace(folder, project / name, after[name], mode)
        for name, new in after.items():
            require(inspect(project, name) == (new, entries[name]["mode"]),
                    "conflict", f"{name} differs after publication")
    except BaseException:
        recover(project)
        raise
    finish(folder)
