"""Generate native-oracle records from a deterministic expression grammar."""

import json
import os
import random
import subprocess


def patterns(count, seed):
    rng = random.Random(seed)
    terms = ["a", "b", "c", "A", "1", ".", "[a-c]", "[^ab]", r"\d", r"\w", r"\s",
             "[[:alpha:]]", "[0-9]", r"\x61", "é", "(?i:a)", "(ab|a)", "(?:b|bc)"]
    repeats = ["", "", "", "?", "??", "*", "+", "+?", "*?", "{2}", "{1,3}?", "{0,2}", "{1,}"]

    def chain():
        return "".join(rng.choice(terms) + rng.choice(repeats) for _ in range(rng.randint(1, 4)))

    for _ in range(count):
        expr = chain()
        if rng.random() < 0.45:
            expr = "(?:" + expr + "|" + chain() + ")" + rng.choice(repeats)
        if rng.random() < 0.35:
            expr += chain()
        expr = rng.choice(["", "", "", "^", r"\b"]) + expr + rng.choice(["", "", "", "$", r"\b"])
        yield expr


def generate(count=125, seed=731):
    lines = ["", "aaa", "ababc", "caba11", "id=33", "Aa b1", " x-1 ", "zz!"]
    data = ("\n".join(lines) + "\n").encode()
    for pattern in patterns(count, seed):
        run = subprocess.run([os.environ.get("RG", "rg"), "--no-config", "--text", "--json",
                              "-e", pattern], input=data, capture_output=True, timeout=5)
        if run.returncode not in (0, 1):
            raise RuntimeError((pattern, run.returncode, run.stderr[:240]))
        expected = ["error 1"] * len(lines)
        for raw in run.stdout.splitlines():
            event = json.loads(raw)
            if event["type"] != "match":
                continue
            row = event["data"]
            match = row["submatches"][0]
            expected[row["line_number"] - 1] = f"{match['start']} {match['end'] - match['start']}"
        for text, output in zip(lines, expected):
            yield pattern, text, output, ""


def capture_probes():
    """Use rg for group contents and Python for independent byte coordinates."""
    import re

    expressions = [
        r"([A-Z]+)-(\d+)", r"(a|ab)(b?)", r"(a)?(b+)", r"([ab])+",
        r"(x(\d+))|(y(\d+))", r"(?P<lang>[a-z]+)-v(?P<rev>\d+)",
        r"(é+)(λ?)", r"((?:ab|a)+)(b?)", r"(a.*?)(b+)", r"(a.*)(b+)",
        r"(a(b)?)+", r"(?:(abc)|(ab)|(a))", r"((ab){1,3})(c?)",
        r"([\w]+)=([^;]+)", r"(α(β|γ)?)", r"(\d+)(?:[.](\d+))?",
        r"([A-Z])(?i:([a-z]+))", r"([^:]+):([^:]+)", r"(.)(.)",
    ]
    lines = ["oil-v12", "x-v3", "id=42;", "ababc", "aaa", "aba", "aabb", "bbb", "x42;y99",
             "y4", "A-12", "9.135", "ééλ", "prefix αβ", "αγ", "XyZ", "óleo:油", "aa bbb"]
    for expr in expressions:
        compiled = re.compile(expr)
        template = "|".join("$" + str(i + 1) for i in range(compiled.groups))
        raw = subprocess.run(
            [os.environ.get("RG", "rg"), "--no-config", "--text", "--json",
             "-r", template, "-e", expr],
            input=("\n".join(lines) + "\n").encode(), capture_output=True, check=True, timeout=5,
        ).stdout
        for event in map(json.loads, raw.splitlines()):
            if event["type"] != "match":
                continue
            row = event["data"]
            text = lines[row["line_number"] - 1]
            match = compiled.search(text)
            native = row["submatches"][0]
            assert match and native["replacement"]["text"] == "|".join(match.groups("")), (expr, text)
            for i in range(compiled.groups + 1):
                start, end = match.span(i)
                if start < 0:
                    output = "error 1"
                else:
                    left = len(text[:start].encode())
                    right = len(text[:end].encode())
                    if i == 0:
                        assert (left, right) == (native["start"], native["end"])
                    output = f"{left} {right-left}"
                yield expr, text, output, f"00000{i}"
