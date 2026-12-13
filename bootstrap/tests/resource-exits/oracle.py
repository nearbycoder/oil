#!/usr/bin/env python3
"""Run an FX-1 or FX-2 executable against the nested transit exit contract."""
import argparse
from contextlib import ExitStack
from itertools import zip_longest
import os
import subprocess
from typing import NamedTuple, Optional


class Case(NamedTuple):
    mode: str
    request: Optional[bytes]  # None keeps the write end open and empty
    outcome: str
    value: int
    prefix: int = 3          # successful acquisitions inside the subscriber


CASES = {
    "success": Case("normal", b"\0", "ok", 42),
    "early-return": Case("normal", b"\xff", "ok", 0),
    "early-try": Case("normal", b"\1", "bad-stop", 5),
    "disconnect": Case("normal", b"", "disconnect", 61),
    "timeout": Case("normal", None, "timeout", 110),
    "deadline-tie": Case("tie", None, "timeout", 110),
    "cancel": Case("cancel", None, "cancelled", 125),
    "loan-conflict": Case("loan", None, "setup", 6, 0),
    "no-storage": Case("storage", None, "setup", 3, 1),
    "scope-full": Case("scope", None, "setup", 11, 2),
    "descriptor-busy": Case("descriptor", None, "setup", 16, 3),
}
PUBLISHER = ("route", "view")
SUBSCRIBER = ("stop", "scratch", "buffer")
REFILL = ("data", "pin1", "pin2", "pin3", "pin4")
OWNERS = {"route", "scratch", "data"}


def predict(case):
    """Compute observable events with a stack, one queue slot and virtual ticks."""
    rows = ["save 0", "open 0", "spawn 1", "poll 0 1"]
    live = []
    tasks = 2
    queued = 1
    channel = 0
    now = 0

    def counts(stage, head, due):
        owners = len(OWNERS.intersection(live))
        rows.append(f"counts {stage} {owners} {len(live)-owners} {tasks} {head} {due} "
                    f"{queued} {queued} {channel}")

    def enter(names):
        for name in names:
            live.append(name)
            rows.append(f"take {name}")

    def leave(tag, state, depth, value):
        nonlocal tasks
        rows.extend((f"done {tag} {state}", "cleanup 0"))
        while len(live) > depth:
            name = live.pop()
            kind = "owner" if name in OWNERS else "loan"
            rows.append(f"drop {kind} {name} 0")
        rows.extend((f"join {value}", "stale !116"))
        tasks -= 1

    enter(PUBLISHER)
    rows.extend(("send 1", "send !11", "spawn 2"))
    counts("open", 0, now)
    rows.append("poll 0 2")
    enter(SUBSCRIBER[:case.prefix])
    if case.outcome == "setup":
        action = "save" if case.prefix == 3 else f"take {SUBSCRIBER[case.prefix]}"
        rows.append(f"{action} !{case.value}")
    elif case.request is None:
        # A wake strictly before the cutoff retries. A tie belongs to the cutoff.
        cutoff = {"normal": 5, "tie": 3, "cancel": 2}[case.mode]
        for now in range(0, cutoff, 3):
            if now:
                rows.append(f"poll {now} 2")
            rows.append("read !11")
            counts("stalled", 0, now + 3)
        now = cutoff
        if case.mode == "cancel":
            rows.extend((f"poll {now} 0", "cancel 1"))
        else:
            rows.append(f"poll {now} !110")
    else:
        rows.append(f"read {len(case.request)}")
        if case.request == b"\0":
            queued = 0
            rows.append("receive 1")

    success = case.outcome == "ok"
    timeout = case.outcome == "timeout"
    stopped = timeout or case.outcome == "cancelled"
    reply = f"finish {'' if success else '!'}{case.value}"
    if not stopped:
        rows.append(reply)
    # On expiry both tasks queue in slot order. Otherwise the publisher
    # sleeps until tick 9 and the subscriber's join lets us wake it early.
    due = "!11" if timeout else 9
    counts("exit", 2, due)
    delivered = 4 if success else 5
    leave(2, 6 if stopped else delivered, len(PUBLISHER), case.value)
    counts("inner", int(timeout), due)
    channel = 2 if queued else 1
    rows.append("abandon 1" if queued else "close 0")
    queued = 0
    if not timeout:
        rows.extend(("wake 1", f"poll {now} 1", reply))
    leave(1, 6 if timeout else delivered, 0, case.value)
    counts("outer", 0, "!11")
    rows.extend(("restore 0", "save 0", "restore 0", f"{case.outcome} {case.value}"))
    rows.extend(("spawn 3", "poll 9 3"))
    tasks += 1
    enter(REFILL)
    rows.append("finish 0")
    leave(3, 4, 0, 0)
    counts("reused", 0, "!11")
    return rows


class Mismatch(ValueError):
    def __init__(self, index, want, got):
        self.want, self.got = want, got
        super().__init__(f"event {index} expected {want!r}, got {got!r}")


def check(expected, output):
    # Resolve opaque handles by first successful acquisition. Retain the
    # mapping after release so a repeated or misdirected call stays visible.
    ids = {}
    lines = output.decode("ascii").split("\n")
    for i, (want, got) in enumerate(zip_longest([*expected, ""], lines), 1):
        if got is not None:
            fields = got.split(" ")
            if len(fields) == 2 and fields[0] == "take":
                raise Mismatch(i, "acquisition result", got)
            if len(fields) == 3 and fields[0] == "take" and fields[2].isdigit():
                _, name, h = fields
                if len(h) > 19 or h.startswith("0") or int(h) >= 2**63 or h in ids:
                    raise Mismatch(i, "fresh handle", got)
                ids[h] = name
                got = f"take {name}"
            elif len(fields) == 4 and fields[0] == "drop":
                _, kind, h, status = fields
                got = f"drop {kind} {ids.get(h, '?')} {status}"
        if want != got:
            raise Mismatch(i, want, got)


def execute(command, case):
    # Feed before launch. No wall clock or race with the reader determines
    # whether the first read gets a request, an EOF or EAGAIN.
    with ExitStack() as stack:
        reader, writer = os.pipe2(os.O_NONBLOCK)
        stack.callback(os.close, reader)
        if case.request is None:
            stack.callback(os.close, writer)
        else:
            with os.fdopen(writer, "wb") as stream:
                stream.write(case.request)
        p = subprocess.run([*command, case.mode], stdin=reader, capture_output=True, timeout=5)
    if p.returncode or p.stderr:
        raise ValueError(f"{p.args} exited {p.returncode}, stderr {p.stderr!r}")
    return p.stdout


def replay(command, name, *, instrumented=True):
    case = CASES[name]
    expected = predict(case)
    if not instrumented:
        expected = [row for row in expected if not row.startswith("drop ")]
    output = execute(command, case)
    check(expected, output)
    if execute(command, case) != output:
        raise ValueError("nondeterministic replay")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES, help="select a single exit")
    parser.add_argument("--trace", action="store_true", help="show all observed events")
    parser.add_argument("command", nargs="+", help="probe executable, optionally preceded by QEMU")
    args = parser.parse_args()
    for name in ([args.case] if args.case else CASES):
        try:
            output = replay(args.command, name)
        except (OSError, ValueError, subprocess.TimeoutExpired) as error:
            parser.exit(1, f"{name} failed: {error}\n")
        if args.trace:
            print(f"--- {name} ---")
            print(output.decode("ascii"), end="")
        else:
            print(f"{name} passed")


if __name__ == "__main__":
    main()
