"""Freeze one offline, tool-free trial and produce five independent Oil prompts."""
import argparse
import hashlib
import json
from pathlib import Path
import platform

ROOT = Path(__file__).resolve().parents[3]
SUITE = ROOT / "bench/agent/tasks"
SUITE_SHA256 = "9df6c0a688510961e532bce6b9b0adea34c31204f4463da94128f1a1f90ae2bc"
FILES = {
    "batches": ("numbers.oil",),
    "slug": ("solution.oil",),
    "parcel": ("numbers.oil", "schema.oil", "solution.oil"),
    "stamp": ("numbers.oil", "solution.oil"),
    "frames": (),
}
INTRO = b"""Write the first, untested Oil solution to the task below.
Use only this prompt. Do not use tools, open files, or run any commands,
including commands mentioned in the guide. The caller is already provided.
Reply with the entire contents of solution.oil only, as raw Oil source.
Do not include Markdown fences, an explanation, or a main function.

"""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def render(name, guide, hashes):
    prompt = INTRO + b"## Language guide\n\n" + guide
    for filename in ("INSTRUCTIONS.md", "TASK.md", "main.oil", *FILES[name]):
        path = Path("public") / filename
        if filename not in ("INSTRUCTIONS.md", "numbers.oil"):
            path = path.parent / name / filename
        data = (SUITE / path).read_bytes()
        if digest(data) != hashes[str(path)]:
            raise ValueError(f"changed public input {path}")
        prompt += f"\n\n## {filename}\n\n".encode() + data
    return prompt + b"\nReturn only the complete raw source of solution.oil.\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, metavar="NEW_DIR")
    parser.add_argument("--guide", type=Path, default=ROOT / "llms.txt")
    parser.add_argument("--model", required=True, help="exact model or local runner label")
    parser.add_argument("--order-seed", default="0")
    parser.add_argument("--max-output-tokens", type=int)
    parser.add_argument("--seconds", type=int)
    parser.add_argument("--seed", type=Path)
    args = parser.parse_args()
    if any(v is not None and v <= 0 for v in (args.max_output_tokens, args.seconds)):
        parser.error("budgets must be positive")
    if SUITE.resolve() in args.guide.resolve().parents:
        parser.error("choose a language guide outside the benchmark suite")
    manifest = (SUITE / "SHA256SUMS").read_bytes()
    if digest(manifest) != SUITE_SHA256:
        parser.error("expected frozen first-draft suite v1")
    hashes = {path: h for h, path in (line.split("  ") for line in manifest.decode().splitlines())}
    guide = args.guide.read_bytes()
    guide.decode("utf-8")
    cpu = {"x86_64": "x64", "aarch64": "arm64"}.get(platform.machine())
    seed = args.seed or ROOT / "bootstrap/seeds" / f"oil-linux-{cpu}"
    order = sorted(FILES, key=lambda name: digest(f"{args.order_seed}/{name}".encode()))
    prompts = {name: render(name, guide, hashes) for name in order}
    record = {
        "schema": "oil.trial.v1", "model": args.model, "tools": "none",
        "maxOutputTokens": args.max_output_tokens, "seconds": args.seconds,
        "orderSeed": args.order_seed, "order": order,
        "suiteSha256": SUITE_SHA256, "seedSha256": digest(seed.read_bytes()),
        "guideSha256": digest(guide), "prepareSha256": digest(Path(__file__).read_bytes()),
        "prompts": {n: {"sha256": digest(p), "bytes": len(p)} for n, p in prompts.items()},
    }
    trial = args.destination
    trial.mkdir(mode=0o700)
    (trial / "prompts").mkdir()
    for name, prompt in prompts.items():
        (trial / "prompts" / (name + ".txt")).write_bytes(prompt)
    data = (json.dumps(record, indent=2) + "\n").encode()
    (trial / "trial.json").write_bytes(data)
    print(json.dumps({"trialSha256": digest(data), "order": order}))


if __name__ == "__main__":
    main()
