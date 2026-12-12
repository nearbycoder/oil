"""Compare a native scoped-task probe with an independent state model."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
BOOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent)]
from cases import blocked_cases, cases, describe, parse
from generics.verify import hosts
from model import FIELDS, REFILL, TRACKED, Invalid, predict
from targets.check_elf import check_elf

FLAGS = ("--must-use", "--strict-borrows")
LIBS = ("ascii", "parse_u64", "tasks/tasks", "deadline/deadline", "schedule/schedule",
        "owned/table", "owned/owner", "tasks/scope", "schedule/scope")


def compile_probe(folder, runners, targets, change=None):
    sources = {lib: BOOT / "lib" / (lib + ".oil") for lib in LIBS}
    sources["probe"] = HERE / "probe.oil"
    if change:
        lib, before, after = change
        original = sources[lib].read_text()
        if original.count(before) != 1:
            raise ValueError(f"review mutation in {lib}: {before}")
        if lib == "schedule/schedule":
            queue = sources[lib].with_name("queue.oil")
            (folder / queue.name).write_bytes(queue.read_bytes())
        sources[lib] = folder / sources[lib].name
        sources[lib].write_text(original.replace(before, after))
    inputs = sources.values()
    images = {}
    for host, runner in runners.items():
        compiler = [*runner, BOOT / "seeds" / f"oil-{host}"]

        def run(*args):
            p = subprocess.run([*compiler, *args], cwd=BOOT.parent, capture_output=True, timeout=30)
            if p.returncode or p.stderr:
                raise SystemExit(f"{p.args} exited {p.returncode}\n{p.stdout!r}\n{p.stderr!r}")
            return p.stdout

        report = json.loads(run("check", "--json", "--all", *FLAGS, *inputs))
        assert report["ok"] and not report["diagnostics"], report
        for target in targets:
            exe = folder / f"{host}-{target}"
            source_map = exe.with_suffix(".map")
            run("build", *FLAGS, "--map", source_map, *inputs, "-o", exe, "--target", target)
            image = exe.read_bytes()
            check_elf(image, target)
            assert source_map.stat().st_size
            if target in images:
                prior = images[target]
                assert prior.read_bytes() == image, (folder.name, target, "image")
                assert prior.with_suffix(".map").read_bytes() == source_map.read_bytes(), (
                    folder.name, target, "map")
            else:
                images[target] = exe
    return {target: [*runner, images[target]] for target, runner in runners.items()}


def compare(command, header, actions):
    """First discrepancy is keyed by operation, field and both exact values."""
    steps, expected = predict(header, actions)
    argv = [*command, *map(str, header), *(str(n) for action in actions for n in action)]
    try:
        p = subprocess.run(argv, capture_output=True, timeout=5)
    except subprocess.TimeoutExpired:
        return ("process", "timeout", "exit", "5s"), []
    rows = p.stdout.decode("ascii", "backslashreplace").splitlines(keepends=True)
    observed = []
    for index, (line, wanted) in enumerate(zip(rows, expected)):
        op = "new" if not index else steps[min(index, len(steps)) - 1][0]
        fields = FIELDS if index <= len(steps) else REFILL
        values = line.split()
        observed.append(dict(zip(fields, values)))
        if line != " ".join(wanted) + "\n":
            for name, want, got in zip(fields, wanted, values):
                if want != got:
                    return (op, name, want, got), []
            return (op, "row", repr(wanted), repr(line)), []
    if p.returncode or p.stderr:
        return ("process", "status/stderr", "0, empty", f"{p.returncode}, {p.stderr!r}"), []
    if len(rows) != len(expected):
        return ("process", "lines", str(len(expected)), str(len(rows))), []
    return None, (steps, observed)


def edits(header, actions):
    for i in reversed(range(len(actions))):
        yield header, actions[:i] + actions[i + 1:]
    for i, value in enumerate(header):
        for small in range(min(2, value)):
            yield (*header[:i], small, *header[i + 1:]), actions
    for i, (op, x, y) in enumerate(actions):
        for small in range(min(2, y)):
            yield header, actions[:i] + [(op, x, small)] + actions[i + 1:]
        if op == "begin":
            for small in range(min(2, x)):
                yield header, actions[:i] + [(op, small, y)] + actions[i + 1:]


def reduce_case(command, header, actions, difference):
    # Replay every retained edit. A change in the reason for failure
    # (including a different result tag or payload) disqualifies the edit.
    while True:
        for h, a in edits(header, actions):
            try:
                if compare(command, h, a)[0] == difference:
                    header, actions = h, a
                    break
            except Invalid:
                continue
        else:
            return header, actions


def account(steps, rows, totals, held):
    """Count actual transitions by handle identity, independently of return status."""
    live = set()
    joined = set()
    stale_joins = set()
    busy = Counter()
    totals["actions"] += len(steps)
    for (op, j, _), before, after in zip(steps, rows, rows[1:]):
        for job in (0, 1):
            for handle in TRACKED:
                key = handle + str(job)
                if before[key] == "-" and after[key] != "-":
                    assert op == "setup" and j == job and after[key].isdigit()
                    live.add(key)
                    totals["acquired"] += 1
                elif before[key].isdigit() and after[key] == "!4":
                    assert op in ("release", "replace") and j == job
                    live.remove(key)
                    totals[op] += 1
                else:
                    assert before[key] == after[key]
        result = after["return"]
        if op == "release" and result == "!6":
            busy[j] += 1
        if op == "join" and not result.startswith("!"):
            assert j not in joined and result == before[f"outcome{j}"]
            assert not any(name + str(j) in live for name in TRACKED)
            joined.add(j)
            totals[result if result.startswith("stopped=") else result.split("=")[0]] += 1
        elif op == "join" and j in joined:
            assert result == "!116"
            stale_joins.add(j)
        if op == "setup" and result.startswith("!"):
            totals["rollback"] += 1
        if op == "poll":
            totals["polls"] += 1
        if op == "reuse":
            assert not live and joined == {0, 1}
            totals["reused"] += 1

    if held is None:  # A replay may be an arbitrary prefix.
        return
    # Keep the published per-trace bounds independent of the scheduler's
    # remaining credit and of the model's decision to continue retrying.
    assert len(steps) <= 573 and int(rows[len(steps)]["polls"]) <= 138
    for j in (0, 1):
        assert sum(op == "release" and x == j for op, x, _ in steps) <= 73
    assert joined == stale_joins == {0, 1} - set(held)
    assert live == {f"owner{j}" for j in held}
    if held:
        last = rows[-1]
        assert last["count"] == str(len(held)) and last["deadline"] == "!11"
        assert last["head"] == str(held[0])
        for j in held:
            assert busy[j] >= 2 and last[f"pin{j}"] == last[f"owner{j}"] == str(70 + j)
        totals["blocked"] += 1
        totals["held"] += len(held)
    else:
        assert steps[-1][0] == "reuse"


# Successful compilation is mandatory. Only a specific observable runtime
# difference counts, and the smaller trace must reproduce it as well.
CONTROLS = {
    "leak": (("tasks/scope", "own_release(table, entry)", "ok(0)"),
             "0 3 0 2, setup 1 0, setup 0 0, all, join 0, release 0, poll",
             ("release", "owner0", "!4", "70")),
    "stale-retry": (("tasks/scope", "if code == 4 { _task_set", "if code == 3 { _task_set"),
                    "0 3 0 2, setup 0 0, all, replace 0 0, release 0, poll, release 0, join 0",
                    ("release", "return", "0", "!4")),
    "lost-error": (("tasks/tasks", "ok(payload & 9223372036854775807)", "ok(0)"),
                   "0 2 1 3, setup 0 0, begin 0 1, poll, read 0 1, all, release 0, join 0",
                   ("join", "return", "failure=5", "failure=0")),
    "tie": (("deadline/deadline", "if at_ms <= d.stop_ms", "if at_ms < d.stop_ms"),
            "0 2 0 3, setup 0 0, begin 2 0, poll, cancel 0, cancel 0",
            ("cancel", "outcome0", "stopped=125", "stopped=110")),
    "idle-credit": (("schedule/schedule", "ok(ScheduleEvent.Idle(now))",
                     "_schedule_charge(s, work, ScheduleEvent.Idle(now))"),
                    "0 2 0 3, begin 0 1, all, all, poll, poll",
                    ("poll", "budget", "1", "0")),
    "lost-busy": (("tasks/scope", "if code == 4 { _task_set",
                   "if code == 4 || code == 6 { _task_set"),
                  "0 3 0 3, setup 0 0, pin 0, all, retry 0 2, join 0",
                  ("release", "return", "!6", "0")),
    "extra-poll": (("probe", "poll(f.s); inspect(f, a, b);",
                    "if i > 0 { match counted_next(f.s) { ok(event) {} err(e) {} } }; "
                    "poll(f.s); inspect(f, a, b);"),
                   "0 3 0 3, setup 0 0, pin 0, all, begin 0 1, retry 0 2, join 0",
                   ("poll", "polls", "2", "3")),
    "duplicate-join": (("schedule/schedule",
                        "let state = try task_state(g, task);\n    let payload = try task_join(g, task);\n"
                        "    ok(_schedule_outcome(state, payload))",
                        "match task_state(g, task) { err(e) { ok(ScheduleOutcome.Stopped(125)) } "
                        "ok(state) { let payload = try task_join(g, task); "
                        "ok(_schedule_outcome(state, payload)) } }"),
                       "0 3 0 3, setup 0 0, pin 0, all, retry 0 2, unpin 0, retry 0 2, join 0",
                       ("join", "return", "!116", "stopped=125")),
}


def controls(tmp, runners, targets, baseline):
    for name, (change, script, wanted) in CONTROLS.items():
        folder = tmp / name
        folder.mkdir()
        header, actions = parse(script)
        for target, command in compile_probe(folder, runners, targets, change).items():
            assert compare(baseline[target], header, actions)[0] is None, (name, target)
            diff, _ = compare(command, header, actions)
            assert diff == wanted, (name, target, diff)
            h, a = reduce_case(command, header, actions, diff)
            assert len(a) < len(actions) and compare(command, h, a)[0] == wanted
            assert compare(baseline[target], h, a)[0] is None, (name, target, h, a)
            print(f"{target} detected {name} in {len(a)} commands ({describe(h, a)})")


def verify(target, command, traces, replay):
    totals = Counter()
    if replay:
        print(target)
        print(" ".join(FIELDS))
    for header, actions, held in traces:
        diff, observed = compare(command, header, actions)
        if diff:
            op, field, want, got = diff
            # Do not turn one hung probe into a timeout for each edit.
            h, a = header, actions
            if field != "timeout":
                h, a = reduce_case(command, header, actions, diff)
            raise SystemExit(f"{target} {op} {field} expected {want}, got {got}\n"
                             f"Replay with --replay '{describe(h, a)}'")
        steps, rows = observed
        account(steps, rows, totals, held)
        if replay:
            for row in rows:
                if "cancelled" in row:
                    print(" ".join(REFILL))
                print(" ".join(row.values()))
    if replay:
        return
    assert totals["reused"] == 662 and totals["rollback"] == 16
    assert totals["blocked"] == 96 and totals["held"] == 112
    assert totals["acquired"] == totals["release"] + totals["replace"] + totals["held"]
    joins = sum(totals[key] for key in ("success", "failure", "stopped=110", "stopped=125"))
    assert joins + totals["held"] == len(traces) * 2
    print(f"{target} matched {len(traces)} traces, {totals['actions']} actions, {totals['polls']} polls, "
          f"{totals['rollback']} failed setups and {joins} joins ("
          f"{totals['success']} successes, {totals['failure']} failures, "
          f"{totals['stopped=110']} timeouts, {totals['stopped=125']} cancellations). "
          f"{totals['release']} scoped and {totals['replace']} external retirements. "
          f"{totals['held']} owners still blocked in {totals['blocked']} traces.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--both", action="store_true", help="require both seeds and both executions")
    parser.add_argument("--replay", help="one comma-separated trace, including a reduced prefix")
    args = parser.parse_args()
    runners, targets = hosts()
    if "linux-x64" not in targets:
        parser.error("requires Linux x64 or ARM64")
    if args.both and len(runners) != 2:
        parser.error("set QEMU_AARCH64 on x64 or QEMU_X86_64 on ARM64")
    hashes = {name: digest for digest, name in
              (line.split() for line in (BOOT / "SHA256SUMS").read_text().splitlines())}
    for host in runners:
        name = f"seeds/oil-{host}"
        assert sha256((BOOT / name).read_bytes()).hexdigest() == hashes[name], name
    try:
        if args.replay:
            traces = [(*parse(args.replay), None)]
        else:
            traces = [(*trace, ()) for trace in cases()]
            traces.extend(blocked_cases())
            assert len({describe(h, a) for h, a, _ in traces}) == len(traces) == 758
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            commands = compile_probe(folder, runners, targets)
            for target, command in commands.items():
                verify(target, command, traces, args.replay)
            if not args.replay:
                controls(folder, runners, targets, commands)
    except ValueError as error:
        parser.error(str(error))
    if len(runners) == 2:
        print("Both seeds produced identical images and maps for each target.")
    else:
        print("Built both targets. Use --both with QEMU to require guest execution.")


if __name__ == "__main__":
    main()
