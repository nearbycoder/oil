"""Deterministic traces. Each command is a name followed by zero to two integers."""
from itertools import product

from model import MAX, Invalid

ARITY = {
    "setup": 2, "pin": 1, "unpin": 1, "replace": 2, "drop": 1,
    "begin": 2, "poll": 0, "sleep": 2, "read": 2, "success": 2, "failure": 2,
    "at": 2, "cancel": 1, "all": 0, "release": 1, "join": 1, "reuse": 0, "retry": 2,
}


def parse(text):
    first, *rest = text.split(",")
    header = tuple(map(int, first.split()))
    if len(header) != 4:
        raise Invalid("expected delay and timeout for each of two jobs")
    actions = []
    for command in rest:
        words = command.split()
        if not words or ARITY.get(words[0]) != len(words) - 1:
            raise Invalid(f"bad command {command!r}")
        args = list(map(int, words[1:]))
        if any(n < 0 or n >= 1 << 64 for n in args):
            raise Invalid("expected unsigned word")
        actions.append((words[0], *(args + [0, 0])[:2]))
    return header, actions


def describe(header, actions):
    words = [" ".join(map(str, header))]
    for action in actions:
        words.append(" ".join(map(str, action[:1 + ARITY[action[0]]])))
    return ", ".join(words)


def drain(first, pinned, replaced):
    # Settle any remaining work, then check idle polls with credit left.
    yield from ("all", "all", f"begin {MAX} 1", "poll", "poll")
    for j in (first, 1 - first):
        yield from (f"cancel {j}", f"join {j}", f"release {j}", f"release {j}",
                    "poll", f"join {j}")
    # A blocked job remains queued while its peer can be joined.
    for j in pinned:
        yield from (f"unpin {j}", f"release {j}", f"release {j}", f"join {j}")
    for j in replaced:
        yield f"drop {j}"
    for j in (0, 1):
        yield from (f"join {j}", f"release {j}", f"cancel {j}")
    yield from ("poll", "poll", "reuse")


def case(header, body, first=0, pinned=(), replaced=()):
    return parse(", ".join([header, *body, *drain(first, pinned, replaced)]))


def blocked_cases():
    # Each prefix is a complete test with no unpin or forced drain. Run
    # it again in a fresh process with a late release and full refill.
    for j, credits, limit in product(range(2), (0, 3), (0, 1, 8, 64)):
        peer = 1 - j
        header = "0 1 2 4" if j == 0 else "2 4 0 1"
        for finish in (f"begin 0 1, poll, read {j} 0", f"begin 0 1, poll, read {j} 1",
                       f"begin 0 1, poll, cancel {j}", "begin 1 1, poll",
                       f"at {j} 1, at {j} 1, begin 1 1, poll", "all"):
            both = finish == "all"
            held = (j, peer) if both else (j,)
            body = [header, "setup 0 0", "setup 1 0", *(f"pin {k}" for k in held),
                    finish, f"release {j}", f"join {j}", f"retry {j} 2"]
            # With one blocker these polls promote and dispatch the peer.
            # Cancel the open turn and join it behind the blocked head.
            body += ["begin 2 2", f"retry {j} 2", "all", "all"]
            if both:
                body.append(f"retry {peer} 2")
            else:
                body += [f"release {peer}", f"join {peer}", f"join {peer}"]
            body += [f"begin {MAX} {credits}", *(f"retry {k} {limit}" for k in held)]
            yield (*parse(", ".join(body)), held)

            # A clean retry must stop after one poll even with 64 allowed.
            # Unpinning alone does not detach a scope. Check the other
            # blocked owner again after consuming its successor.
            if both:
                body += [f"unpin {peer}", f"join {peer}", f"retry {peer} 64",
                         f"join {peer}", f"retry {j} 2"]
            body += [f"unpin {j}", f"join {j}", f"retry {j} 64", f"join {j}",
                     f"release {j}", f"cancel {j}", "all", "reuse"]
            yield (*parse(", ".join(body)), ())


def cases():
    # Refuse each acquisition in turn. An already submitted peer still
    # needs cleanup even when the failing job acquired nothing.
    for j, mode, timeout in product(range(2), range(1, 5), (0, 1)):
        peer = 1 - j
        yield case(f"0 {timeout} 1 1", [f"setup {peer} 0", f"pin {peer}",
                                        f"setup {j} {mode}"], peer, (peer,))

    setup = ["setup 0 0", "setup 1 0"]
    # Application errors 110 and 125 must stay distinct from stop reasons.
    # Reject a delivery outside the run and an oversized payload inside it.
    results = ["read 0 0", "read 0 1", *(f"{kind} 0 {n}" for kind, n in
                product(("success", "failure"), (0, 110, 125, MAX)))]
    for finish, pin, stale in product(results, (False, True), (None, 0, 2)):
        body = setup + ["release 0", "join 1", "failure 0 5", "begin 0 1",
                        "poll", "poll", "begin 1 3", f"success 0 {MAX + 1}",
                        finish, "failure 0 6", "poll"]
        if pin:
            body.append("pin 0")
        if stale is not None:
            body.append(f"replace 0 {stale}")
        yield case("0 2 0 3", body, pinned=(0,) if pin else (),
                   replaced=(0,) if stale is not None else ())

    # Compete with the timeout before, at and after the same tick.
    # Job 1 supplies an existing tie at 2. A revised cutoff goes behind
    # that job, a change of cause alone leaves job 0 in front of it.
    for wake, timeout, cancel, now, action in product(
            (0, 2, 4), range(4), (None, 0, 1, 2, 3, 4), (2, 3), ("poll", "cancel 0", "all")):
        body = setup + ["pin 0"]
        if cancel is not None:
            body += [f"at 0 {cancel}"] * 2
        body += [f"begin {now} 0", "poll", "poll", f"begin {now} 1", action,
                 "poll", "poll", f"begin {now} 1", "poll", "poll"]
        yield case(f"{wake} {timeout} 2 2", body, pinned=(0,))

    # Cancel before a turn, during a turn, on a yield or during sleep.
    # Change both release order and which loan is made stale first.
    for step, first, stale in product(("", "poll", "poll, sleep 0 0", "poll, sleep 0 3"),
                                      range(2), (0, 2)):
        body = setup + ["begin 0 1"]
        if step:
            body.append(step)
        body += ["pin 0", "pin 1", f"replace {first} {stale}", "all", "poll"]
        yield case("0 3 0 1", body, first, (first, 1 - first), (first,))

    # Equal wakes, re-dispatch, and a failure after a peer has returned.
    for tick in (1, MAX):
        body = setup + ["begin 0 2", "poll", "sleep 0 1", "poll", "sleep 1 1",
                        f"begin {tick} 5", "at 1 0", "poll", "poll", "poll",
                        "read 0 0", "poll", "read 1 1", "poll", "poll"]
        yield case(f"0 {MAX} 0 {MAX}", body, first=1)

    # Job 1 first. A finish can beat future cancellation, a cancellation
    # can invalidate the current turn, and a repeated request is harmless.
    for command in ("cancel 1", "at 1 0", "at 1 1", "at 1 2", "at 1 3"):
        yield case("1 2 0 2", setup + ["begin 0 1", "poll", command, command,
                                       "success 1 125", "begin 1 2", "poll", "poll",
                                       "failure 0 110"], first=1)

    # Retry job 0 before or during job 1's turn. Neither a busy owner
    # nor a join should consume a credit or disturb that turn.
    for left, right, during in product(range(2), repeat=3):
        body = setup + ["begin 0 3", "poll", f"read 0 {left}", "pin 0", "release 0", "join 0"]
        if during:
            body += ["poll", "poll"]
        body += ["unpin 0", "release 0", "release 0", "join 0"]
        if not during:
            body.append("poll")
        yield case("0 1 0 1", body + [f"read 1 {right}", "poll", "poll"])

    # Leave only a sleeper behind. Reconsider its cancellation before,
    # on or after the wake/timeout tie, poll on either side of that cutoff.
    for first, second, now in product((1, 2, 3), repeat=3):
        body = setup + ["begin 0 2", "poll", "sleep 0 2", "poll", "read 1 0",
                        "release 1", "join 1", f"at 0 {first}", f"at 0 {second}",
                        f"begin {now} 1", "poll", "poll", "poll"]
        yield case("0 2 0 3", body)
