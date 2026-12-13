#!/usr/bin/env python3
"""Build the persistent editor, optional browser sync client and native Oil room server."""
import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from persistence.build import build as editor
from migrate import BOOT, FLAGS, HOST, SEED, native, save, sha


def build_room(out, base=None):
    base = editor(out, base, HERE / "browser.js")
    modules = ("core", "request", "headers", "trailers", "framing", "chunks", "parser", "response", "emit")
    sources = [*(BOOT / "lib/http" / (name + ".oil") for name in modules),
               base / "project/events/events.oil", HERE / "storage.oil", HERE / "http.oil", HERE / "main.oil"]
    native(out / "serve", sources)
    report = dict(schema="oil.transit.sync.v1", target=HOST, seed=SEED.name, seedSha256=sha(SEED),
                  flags=FLAGS, inputs=[[p.name, sha(p)] for p in sources], imageSha256=sha(out / "serve"),
                  editorSha256=sha(out / "app/build.json"), buildSha256=sha(HERE / "build.py"))
    save(out / "sync.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--base", type=Path, help="reuse a trusted local migration output directory")
    args = parser.parse_args()
    build_room(args.directory.resolve(), args.base.resolve() if args.base else None)
    print(args.directory / "serve")
