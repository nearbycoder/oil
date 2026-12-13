"""Measure complete replies including pagination, envelopes, escapes and LF."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from context03 import Context, TOOLS, encode, read_pages


CASES = {"project": "stock::order", "tiles": "tiles::src/left.oil::edge", "frames": "decode",
         "inventory": "collect", "events": "on_click"}


def measure(ctx, query, budget, count):
    def capture():
        lines = []

        def fetch(request):
            line = encode(ctx.page(request)) + "\n"
            assert count(line) <= budget
            lines.append(line)
            return json.loads(line)

        assert read_pages(fetch, dict(query, budget=budget)) == ctx.query(query)
        return lines

    lines = capture()
    assert lines == capture()
    wire = "".join(lines).encode()
    return dict(cost=sum(map(count, lines)), pages=len(lines), bytes=len(wire),
                sha256=sha256(wire).hexdigest())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--encoding", choices=("bytes", "o200k_base", "cl100k_base"), default="bytes")
    parser.add_argument("--budget", type=int, default=4096)
    args = parser.parse_args()
    report = dict(encoding=args.encoding, budget=args.budget, repetitions=2,
                  collectorFlags=["--must-use", "--strict-borrows"], projectCheck=["check", "--json"],
                  cases={})
    if args.encoding == "bytes":
        def count(text):
            return len(text.encode())
    else:
        import tiktoken
        report["tiktoken"] = tiktoken.__version__
        enc = tiktoken.get_encoding(args.encoding)

        def count(text):
            return len(enc.encode_ordinary(text))

    for project, name in CASES.items():
        ctx = Context(TOOLS.parent / "examples" / project, token_count=count)
        state = ctx.before
        report["target"] = state["target"]
        seed = TOOLS.parent / "seeds" / ("oil-" + state["target"])
        report["compilerSha256"] = sha256(seed.read_bytes()).hexdigest()
        report["cases"][project] = dict(
            name=name, snapshot=state["snapshot"], lockSha256=state["lockSha256"],
            sources=sum(count(source.decode()) for source in ctx.sources),
            state=count(encode(state) + "\n"),
            all=measure(ctx, dict(mode="all"), args.budget, count),
            impact=measure(ctx, dict(mode="impact", name=name), args.budget, count),
            refs=measure(ctx, dict(mode="refs", name=name), args.budget, count))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
