"""Report remaining GNU awk differences in a reproducible, ambiguous ERE corpus."""
import random

from verify import ORACLE, binary_words, differences, run, verify


def alternatives():
    yield from [
        "(a|aa)*", "(a|aa)+", "(a|aa)(a?)", "(a|aa)(a*)", "(a|aa)(aa|a)",
        "(a|a+)(a?)", "(a|aa)(a|)", "(a|ab)*(b?)", "(a|b(c)?)+", "((a)|b)+",
        "(.*)(.*)", "(a?)(a?)", "(a*)+", "(a*)*", "(a|aa){1,2}", "(a|aa){2,3}",
        "((a|aa)*)", "((a)?)*", "((a)|a)", "(a|(a))", "(a|())*", "(a+|b)*",
        "(a|)(a|)", "(|a)+", "(a|b)*b", "((ab)|(a))+", "((a)|(ab))+",
        "(x|aa|a)+", "(a*|b)*", "(a*){0,2}", "(a*){2}", "(a|a())",
        "(a()|a)", "(aa|a)+", "(aa|a)*", "(b?)*", "(a?)a?", "((a|aa)+)(a*)",
    ]
    rng = random.Random(13)
    choices = ["a", "ab", "aa", "b", "ba", "b+", "a?", "a*", "a+", "(a)",
               "(ab)", "a(b?)", "[ab]", "[ab]a", "[ab]+", "a(b)?", "b?", "", "."]
    for _ in range(160):
        left, right = rng.sample(choices, 2)
        prefix = rng.choice(["", "^", "a?", "(a*)"])
        suffix = rng.choice(["", "b*", "(a+)?", "(a?)", "(a*)", "(ab|a)*", "a", "b", "$"])
        repeat = rng.choice(["", "+", "*", "?", "{1,2}"])
        yield f"{prefix}({left}|{right}){repeat}{suffix}"


def shortest():
    rng = random.Random(61)
    for _ in range(240):
        left = rng.choice(["", "a", "a*", "(a+)", "a?", "ab|", "a+?", "^", "b*", "(a*)"])
        atom = rng.choice(["a", "[ab]", "(a)", "a", "(a|aa)", "(a?)", ".", "(a|b)", "b"])
        repeat = rng.choice(["*?", "+?", "??", "{0,2}?", "{1,2}?", "{1,}?"])
        right = rng.choice(["a", "a*", "b+", "(a*)", "(a+?)", "(b?)", "b", "$", "ab", "|aa", "|b*", ""])
        yield left + atom + repeat + right


def report(command, name, patterns):
    words = binary_words()
    cases = [(text, pattern, 0, 0) for pattern in patterns for text in words]
    whole, groups = [], []
    for i in range(0, len(cases), 250):
        for case, oil, native in differences(command, cases[i:i + 250]):
            bucket = whole if oil.get("0") != native.get("0") else groups
            bucket.append((case, oil, native))
    print(f"{name}, {len(cases)} probes, {len(whole)} whole-span and {len(groups)} capture-only differences")
    for bucket in [whole, groups]:
        if bucket:
            case, oil, native = bucket[0]
            print(f"  text={case[0]!r} regex={case[1]!r} oil={oil} gawk={native}")


def survey(command):
    report(command, "alternatives", alternatives())
    if run("gawk", "--", ORACLE, "aaa", "a+?", "0", "0").strip() == b"0=0,1":
        report(command, "shortest", shortest())


if __name__ == "__main__":
    verify(survey)
