"""Compare a linked C object and its integer controls with the bootstrap oracle."""
import ctypes as c
from pathlib import Path
from itertools import product
import runpy
import sys


def check(path):
    oracle = runpy.run_path(str(Path(__file__).resolve().parents[1]
                              / "bootstrap/lib/float32/tests/oracle.py"))
    library = c.CDLL(str(Path(path).resolve(strict=True)))
    word = c.c_uint64

    class Answer(c.Structure):
        _fields_ = [(f"field_{prefix}{name}", word) for prefix in ("", "soft_")
                    for name in oracle["PAIR"][:4]]

    probe = library.oil_pair
    probe.argtypes = [word, word, c.POINTER(Answer), c.c_size_t]
    probe.restype = word
    output = Answer()
    fields = [name for name, _ in output._fields_]
    count = 0
    for a, b in oracle["pairs"]():
        expected = oracle["pair"](a, b)[:4]
        if probe(a, b, c.byref(output), c.sizeof(output)) != 1:
            raise AssertionError("rejected a valid argument")
        for key, want in zip(fields, expected * 2):
            actual = getattr(output, key)
            if actual != want:
                raise AssertionError(f"{key}({a:#010x}, {b:#010x}) got {actual:#010x}, expected {want:#010x}")
        count += 1
    print(f"{count} pairs, {count * 4} native and {count * 4} software results")

    # A NaN can cross a nested call, record construction and record update
    # without exposing its payload. An integer comparison must see exact bits.
    class Terms(c.Structure):
        _fields_ = [("field_product", word), ("field_quotient", word), ("field_delta", word)]

    chain = library.oil_chain
    chain.argtypes = [word, word, c.POINTER(Terms), c.c_size_t]
    chain.restype = word
    observe = library.oil_observe
    observe.argtypes = [word, word]
    observe.restype = word
    terms = Terms()
    pair = oracle["pair"]
    for a, b in product(oracle["EDGES"], repeat=2):
        _, diff, p, q = pair(a, b)[:4]
        combined = pair(pair(p, q)[1], diff)[0]
        if not chain(a, b, c.byref(terms), c.sizeof(terms)):
            raise AssertionError("rejected a valid arithmetic chain")
        actual = (terms.field_product, terms.field_quotient, terms.field_delta)
        if actual != (p, q, combined):
            raise AssertionError((a, b, actual, (p, q, combined)))
        if observe(a, b) != (42 if p == oracle["NAN"] else p & oracle["SIGN"]):
            raise AssertionError(f"wrong observed product bits at ({a:#010x},{b:#010x})")


if __name__ == "__main__":
    check(sys.argv[1])
