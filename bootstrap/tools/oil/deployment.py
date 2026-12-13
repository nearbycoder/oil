"""Validate an oil package and atomically switch a private local launcher."""

import fcntl
import gzip
import io
import json
import os
from pathlib import Path
import re
import stat
import tarfile
from tempfile import TemporaryDirectory
import zlib

from projects import (NAME, SHA, digest, directory, encode, lock_sources, read_json, regular,
                      test_names, verify_tree, write_tree)


LIMIT = 128 * 1024 * 1024
MACHINE = {"linux-x64": 62, "linux-arm64": 183}


def package_files(archive, pin, host):
    if digest(archive) != pin:
        raise ValueError("archive SHA-256 mismatch")
    # Decode into bounded memory. Never let tarfile extract paths or links.
    files, modes = {}, {}
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(archive)) as stream:
            raw = stream.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError("archive expands beyond 128 MiB")
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tar:
            for member in tar:
                name = member.name
                if (member.type != tarfile.REGTYPE or member.issparse()
                        or member.size < 0 or member.size > LIMIT
                        or name in files or len(files) >= 4096 or len(name) > 1024
                        or any(not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,254}", part)
                               for part in name.split("/"))):
                    raise ValueError(f"invalid archive entry: {name!r}")
                files[name] = tar.extractfile(member).read()
                modes[name] = member.mode
            if len(raw) - tar.offset < 1024 or raw[tar.offset:].strip(b"\0"):
                raise ValueError("invalid trailing package data")
    except (tarfile.TarError, EOFError, zlib.error, RecursionError) as error:
        raise ValueError("invalid package archive") from error
    if not {"manifest.json", "Oil.lock", "tests.json"}.issubset(files):
        raise ValueError("missing application metadata")
    manifest = read_json(files["manifest.json"])
    fields = {"schema", "name", "target", "entry", "smoke", "flags", "compiler", "files"}
    if (not isinstance(manifest, dict) or set(manifest) != fields
            or manifest["schema"] != "oil.package.v1"
            or not isinstance(manifest["name"], str) or not re.fullmatch(NAME, manifest["name"])
            or manifest["entry"] != "bin/" + manifest["name"] or manifest["entry"] not in files
            or manifest["flags"] != ["--checked"] or type(manifest["smoke"]) is not bool
            or encode(manifest) != files["manifest.json"]):
        raise ValueError("invalid oil.package.v1 manifest")
    compiler = manifest["compiler"]
    hashes = {"seedSha256", "sourceSha256", "driverSha256"}
    if (not isinstance(compiler, dict) or set(compiler) != hashes | {"seedTarget"}
            or compiler["seedTarget"] not in tuple(MACHINE)
            or any(not isinstance(compiler[k], str) or not re.fullmatch(SHA, compiler[k])
                   for k in hashes)):
        raise ValueError("invalid package compiler identity")
    entry = manifest["entry"]
    elf = files[entry]
    if (manifest["target"] != host or len(elf) < 64 or elf[:7] != b"\x7fELF\x02\x01\x01"
            or elf[16:20] != bytes([2, 0, MACHINE[host], 0])):
        raise ValueError(f"expected a {host} package and ELF executable")
    allowed = {entry, "Oil.lock", "tests.json", "manifest.json"}
    for path in lock_sources(files["Oil.lock"]):
        allowed.update(str(parent / "LICENSE") for parent in Path(path).parents)
    facts = {}
    for name, data in files.items():
        if (modes[name] != (0o755 if name == entry else 0o644)
                or any(str(p) in files for p in Path(name).parents)
                or name not in allowed):
            raise ValueError(f"unexpected package file or mode: {name}")
        if name != "manifest.json":
            facts[name] = {"bytes": len(data), "sha256": digest(data)}
    if encode(manifest["files"]) != encode(facts):
        raise ValueError("package content differs from manifest")
    test_names(files["tests.json"])
    return manifest, files


def private(path, create):
    if create and not os.path.lexists(path):
        path.mkdir(mode=0o700)
    directory(path)
    info = path.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise ValueError(f"expected a private directory owned by this user (0700): {path}")


def read_archive(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > LIMIT:
        raise ValueError(f"expected a regular archive up to 128 MiB: {path}")
    return regular(path)


def release(folder, name, pin, host, package=None):
    # Retain the reviewed archive so rollback can authenticate every file
    # against the original digest without a registry or the original path.
    dest = folder / pin
    if package is None:
        private(dest, False)
        archive = read_archive(dest / "package.tar.gz")
        manifest, files = package_files(archive, pin, host)
    else:
        archive, manifest, files = package
    if manifest["name"] != name:
        raise ValueError("release name differs from launcher")
    tree = {"package.tar.gz": archive, **{"tree/" + key: data for key, data in files.items()}}
    entry = "tree/" + manifest["entry"]
    if not os.path.lexists(dest):
        with TemporaryDirectory(dir=folder) as staging:
            source = Path(staging) / "release"
            source.mkdir(mode=0o700)
            write_tree(source, tree)
            for key in tree:
                (source / key).chmod(0o700 if key == entry else 0o600)
            source.rename(dest)
    private(dest, False)
    verify_tree(dest, tree)
    for key in tree:
        info = (dest / key).stat()
        if (info.st_uid != os.getuid() or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) != (0o700 if key == entry else 0o600)):
            raise ValueError(f"unexpected release file metadata: {dest / key}")
    return manifest


def selector(folder, current, previous, create):
    # One immutable link records both release IDs, so the launcher and its
    # rollback target change together in one rename.
    path = folder / "links" / (current + "-" + (previous or "none"))
    target = f"../{current}/tree/bin/{folder.name}"
    if create and not os.path.lexists(path):
        path.symlink_to(target)
    if not path.is_symlink() or os.readlink(path) != target:
        raise ValueError(f"inconsistent release selector: {path}")
    return f"../releases/{folder.name}/links/{path.name}"


def activate(args, host):
    deploy = args.mode == "deploy"
    prefix = args.prefix
    if deploy:
        archive = read_archive(args.archive)
        manifest, files = package_files(archive, args.sha256, host)
        name = manifest["name"]
    else:
        name = args.name
        if not re.fullmatch(NAME, name):
            raise ValueError("invalid application name")
    private(prefix, deploy)
    lock = os.open(prefix, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        launcher = prefix / "bin" / name
        folder = prefix / "releases" / name
        for path in [launcher.parent, folder.parent, folder, folder / "links"]:
            private(path, deploy)
        current = previous = None
        if os.path.lexists(launcher):
            link = os.readlink(launcher) if launcher.is_symlink() else ""
            match = re.fullmatch(rf"\.\./releases/{name}/links/({SHA})-(none|{SHA})", link)
            if not match or match[1] == match[2]:
                raise ValueError(f"unexpected local launcher: {launcher}")
            current, previous = match[1], None if match[2] == "none" else match[2]
            selector(folder, current, previous, False)
            release(folder, name, current, host)
            if previous:
                old_manifest = release(folder, name, previous, host)
        elif any((folder / "links").iterdir()):
            raise ValueError(f"missing local launcher: {launcher}")
        if deploy:
            pin = args.sha256
        elif previous:
            pin, manifest = previous, old_manifest
        else:
            raise ValueError(f"no previous release for {name}")
        if current != pin:
            if deploy and previous != pin:
                release(folder, name, pin, host, (archive, manifest, files))
            previous = current
            target = selector(folder, pin, previous, True)
            with TemporaryDirectory(dir=prefix) as staging:
                link = Path(staging) / "launcher"
                link.symlink_to(target)
                link.replace(launcher)
        print(json.dumps({"schema": "oil.deploy.v1", "action": args.mode, "target": host,
                          "name": name, "path": str(launcher.absolute()), "sha256": pin,
                          "previous": previous, "changed": current != pin,
                          "smoke": manifest["smoke"]}))
    finally:
        os.close(lock)
