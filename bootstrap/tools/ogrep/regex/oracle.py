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
