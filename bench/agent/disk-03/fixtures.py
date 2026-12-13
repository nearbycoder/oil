"""Bounded, private Linux directory fixtures and an independent stat oracle."""

from hashlib import sha256
import os
from pathlib import Path
import stat
import subprocess

# Packages, files per package, maximum directory depth below root, names per inode.
SHAPES = {
    "shallow": (128, 128, 1, 1),
    "deep": (128, 128, 128, 1),
    "linked": (128, 128, 1, 4),
    "million": (1000, 999, 1, 1),
}


def storage(base, shape):
    fs = subprocess.check_output(["stat", "-fc", "%T", base], text=True).strip()
    info = os.statvfs(base)
    # Btrfs reports zero slots, growing metadata dynamically.
    slots = None if fs == "btrfs" and not info.f_files else info.f_favail
    available = next(int(line.split()[1]) * 1024 for line in Path("/proc/meminfo").read_text().splitlines()
                     if line.startswith("MemAvailable:"))
    result = dict(filesystem=fs, free_bytes=info.f_bavail * info.f_frsize,
                  free_inodes=slots, available_memory=available)
    budget(result, shape)
    return result


def budget(info, shape):
    large = shape == "million"
    if large and info["filesystem"] != "tmpfs":
        raise ValueError("the million-entry fixture requires tmpfs")
    packages, count, *_ = SHAPES[shape]
    reserve = (8 if large else 1) * 2**30
    if min(info["free_bytes"], info["available_memory"]) < reserve:
        raise ValueError(f"insufficient free space or memory for {shape}")
    slots = info["free_inodes"]
    if slots is not None and slots < packages * (count + 1) + 100_000:
        raise ValueError(f"insufficient free inodes for {shape}")


def filename(i, j):
    ext = ("rs", "md", "oil", "txt")[(i + j) % 4]
    return f"part{j:03}.{ext}"


def layout(shape):
    packages, count, depth, links = SHAPES[shape]
    parent = Path()
    for i in range(packages):
        folder = parent / f"pkg{i:03}"
        if depth > 1:
            parent = folder
        for j in range(count):
            # In each group of four packages share files of equal length.
            # 35 is the inverse of 11 mod 128, preserving the shallow payloads.
            offset = i % links
            original = None
            if offset:
                source, part = i - offset, (j + 35 * offset) % count
                original = Path(f"pkg{source:03}") / filename(source, part)
            size = (11 * j + i) % 128
            if shape == "million":
                size = 1 + i % 128 if j == 0 else 0
            yield folder, filename(i, j), size, original


def create(root, shape):
    previous = None
    for folder, name, size, original in layout(shape):
        if folder != previous:
            (root / folder).mkdir()
            previous = folder
        path = root / folder / name
        if original is not None:
            path.hardlink_to(root / original)
        elif size:
            path.write_bytes(b"x" * size)
        else:
            path.touch(exist_ok=False)


def inspect(root, shape):
    """Read actual paths, bytes, link relationships and allocation, including the root."""
    packages, count, depth, links = SHAPES[shape]
    contents = sha256()
    unique_bytes = file_blocks = 0
    directory_blocks = root.stat().st_blocks
    if len(os.listdir(root)) != (packages if depth == 1 else 1):
        raise ValueError("unexpected root entries")
    previous = None
    for folder, name, size, original in layout(shape):
        if folder != previous:
            path = root / folder
            info = path.lstat()
            subdir = depth > 1 and folder.name != f"pkg{packages - 1:03}"
            if not stat.S_ISDIR(info.st_mode) or len(os.listdir(path)) != count + subdir:
                raise ValueError(f"unexpected directory layout in {folder}")
            directory_blocks += info.st_blocks
            previous = folder
        path = root / folder / name
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size != size or info.st_nlink != links:
            raise ValueError(f"incorrect file metadata for {path}")
        if original is None:
            unique_bytes += info.st_size
            file_blocks += info.st_blocks
        elif not os.path.samestat(info, (root / original).lstat()):
            raise ValueError(f"wrong hard link for {path}")
        data = path.read_bytes() if size else b""
        if data != b"x" * size:
            raise ValueError(f"incorrect payload for {path}")
        contents.update(f"{folder}/{name}\0".encode() + data + b"\0")
    return dict(entries=packages * (1 + count), directories=packages, depth=depth,
                files=packages * count, inodes=packages * count // links, links=links,
                unique_bytes=unique_bytes, file_blocks=file_blocks, directory_blocks=directory_blocks,
                contents_sha256=contents.hexdigest())


def oracle(tree):
    # GNU -b counts regular payloads here. -k rounds the whole 512-byte block
    # sum up to KiB once. Only file contributions change with -l.
    expected = {}
    for suffix in (["l", ""] if tree["links"] > 1 else ["l"]):
        copies = tree["links"] if suffix else 1
        blocks = tree["directory_blocks"] + copies * tree["file_blocks"]
        expected["-sk" + suffix] = f"{(blocks + 1) // 2}\t.\n"
        expected["-sb" + suffix] = f"{copies * tree['unique_bytes']}\t.\n"
    return expected
