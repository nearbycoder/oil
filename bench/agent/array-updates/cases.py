"""Fixed 64-request traces, expected receipts and untimed state probes."""

from itertools import product

BATCHES = 16384
MAX = 2**64 - 1
TEAMS = "9175695468387853422212349693912651869738653579472158141176344278"
BAD_DAYS = "797///7/99////7/97//9777/97/999977999/97/79/777/7/99//7797797/99"
TRACES = {
    "pulses": {
        "spread": ["2101330134301010101223/20312210222332200001210123133231213331200"],
        "hot": ["0300000004000000300000/00002000000000010000001000000200000000000"],
        "mixed": ["120/9921243/3200014249/9/0//334134/31940/1399210424/149024/4/939"],
        "miss": ["/9/9499/4/9/4/4//44/99/994/4944//9//944/999//44/44449/994/949494"],
    },
    "roster": {
        "spread": ["1130140633342665150654242022145534456324/00131521616236005402336",
                   "5046361131303252145144450436222056435650174356206316106450120232", TEAMS],
        "mixed": ["71301///333429651506547420229/9534956/24500131521916737005402377",
                  "50463611319732921/57474704/62220564/5650/4439690639/1064/7120232", TEAMS],
        "first": [BAD_DAYS, "5046361131303252145144450436222056435650144356206316106450120232", TEAMS],
        "second": ["1130140633342665150654242022145534456324500131521616236005402336", BAD_DAYS, TEAMS],
    },
}


def expected(name, args, *, once=False):
    """Every successful request overwrites its destinations independently of their old values."""
    batches = 1 if once else BATCHES
    misses = []
    second = 0
    if name == "pulses":
        ids, = args
        # Last occurrence in the entire stream gives the one-based tick. Absent meters stay zero.
        stream = ids * batches
        state = [stream.rfind(meter) + 1 for meter in "0123"]
        misses = [meter for meter in ids if meter not in "0123"]
        hits = len(ids) - len(misses)
    else:
        # Validate both days before writing anything. One pass gives the same last
        # assignment per day as any positive number of repetitions of this batch.
        week = dict(zip("0123456", range(11, 18)))
        for old, new, team in zip(*args, strict=True):
            if old not in week:
                misses.append(old)
            elif new not in week:
                misses.append(new)
                second += 1
            else:
                week[old] = 0
                week[new] = int(team)
        state = list(week.values())
        hits = 2 * (len(args[0]) - len(misses)) + second
    last = misses[-1] if misses else "0"
    receipt = [*state, len(misses) * batches, MAX if last == "/" else int(last)]
    return {"args": [*args, "once"] if once else args, "hits_per_batch": hits,
            "first_misses": len(misses) - second, "second_misses": second,
            "stdout": "".join(f"{value}\n" for value in receipt)}


def probes(name):
    # Check the full committed state after every prefix, before later writes can hide mistakes.
    for args in TRACES[name].values():
        for end in range(1, len(args[0]) + 1):
            yield expected(name, [s[:end] for s in args], once=True)
    # Fresh initial state makes every valid write observable, including rollback on day two.
    if name == "pulses":
        for meter in "012349/":
            yield expected(name, [meter], once=True)
    else:
        for old, new in product("012345679/", repeat=2):
            yield expected(name, [old, new, "5"], once=True)
