"""Emit pure schedule checks using Python's arbitrary-precision arithmetic."""
import random

MAX = (1 << 63) - 1
U64 = (1 << 64) - 1


def check(call, value=None, error=None):
    if error is None:
        print(f"    expect({call}, {value});")
    else:
        print(f"    reject({call}, {error});")


def vector(now, failed, attempts, initial, cap, deadline, sample):
    args = f"{now},{failed},{attempts},{initial},{cap},{deadline}"
    invalid = not failed or initial > cap or cap > MAX
    # For larger exponents any positive initial already exceeds every valid cap.
    delay = min(cap, initial << min(128, max(failed - 1, 0)))
    check(f"fx_backoff({failed},{initial},{cap})", delay, 22 if invalid else None)
    for name, extra, reduction in [
        ("fx_retry_at", "", 0),
        ("fx_retry_jitter", f",{sample}", sample % (delay // 2 + 1)),
    ]:
        at = now + delay - reduction
        error = None
        if invalid or not attempts or deadline > MAX:
            error = 22
        elif failed >= attempts:
            error = 11
        elif deadline and at >= deadline:
            error = 110
        elif at > MAX:
            error = 75
        check(f"{name}({args}{extra})", at, error)


print("fn main() -> unit needs { native } {")
for args in [
    (MAX, 1, 2, 0, 0, 0, U64),
    (MAX, 1, 2, 1, 1, 0, 1),
    (0, 63, 64, 1, MAX, 0, MAX),
    (0, 64, 65, 1, MAX, 0, MAX),
    (0, U64 - 1, U64, 1, MAX, 0, U64),
    (0, U64, U64, 0, 0, 0, 0),
    (10, 1, 2, 10, 20, 20, 1),
    (10, 1, 2, 10, 20, 21, 0),
    (11, 1, 2, 0, 0, 11, 0),
    (12, 1, 2, 0, 0, 11, 0),
    (0, 0, 1, 1, 1, 0, 0),
    (0, 1, 0, 1, 1, 0, 0),
    (0, 1, 2, 1, 0, 0, 0),
    (0, 1, 2, 1, U64, 0, 0),
    (0, 1, 2, 1, 2, MAX + 1, 0),
]:
    vector(*args)
rng = random.Random(932)
for _ in range(256):
    cap = rng.randrange(1 << rng.randrange(1, 64))
    vector(
        rng.choice([rng.randrange(100), MAX - rng.randrange(100), rng.getrandbits(64)]),
        rng.randrange(1, 80),
        rng.randrange(1, 120),
        rng.randrange(1 + cap),
        cap,
        rng.choice([0, 0, rng.getrandbits(63)]),
        rng.getrandbits(64),
    )
print("}")
