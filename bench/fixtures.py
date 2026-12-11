"""Materialize a trusted local conformance fixture in a fresh directory."""

import os
from pathlib import Path


def prepare(root: Path, spec: dict) -> None:
    def output(name):
        if not name or Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError(f"expected a relative filename, got {name!r}")
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        return path

    for name in spec.get("dirs", []):
        output(name).mkdir(exist_ok=True)
    for name, text in spec.get("files", {}).items():
        output(name).write_bytes(text.encode())
    for name, length in spec.get("sparse", {}).items():
        with output(name).open("xb") as file:
            file.truncate(length)
    for name, source in spec.get("hardlinks", {}).items():
        output(name).hardlink_to(output(source))
    for name, source in spec.get("symlinks", {}).items():
        path = output(name)
        if Path(source).is_absolute() or not Path(
            os.path.abspath(path.parent / source)
        ).is_relative_to(root):
            raise ValueError(f"link outside temporary tree: {source!r}")
        path.symlink_to(source)


def normalize(data, order=None):
    if not order:
        return data
    delimiter = {"nul": b"\x00", "lines": b"\n"}[order]
    # Keep duplicates, empty records and the final delimiter significant.
    records = data.split(delimiter)
    return sorted(records[:-1]), records[-1]
