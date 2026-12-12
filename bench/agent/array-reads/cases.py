"""Fixed argv traces and an independent integer model of one batch."""

BATCHES = 16384
TRACES = {
    "fares": {
        "mostly": ["211123212321002030031312012222103033031223/321103040311001331200"],
        "miss": ["//4944949//444494/4/444499449499/4/494944/4/4//9/4/4944944//4994"],
        "mixed": ["91///230413/234944194214213140/03004140100914/99444340/0/914/342"],
    },
    "shifts": {
        "mostly": ["1452776747742673050556501335603044322684510706520536165146365567",
                   "3677505132315318661231427442246706706203154470364615770511131734"],
        "miss": ["8988/88/99/8/8/8/88/999988/8//88//88898/99888/998998/888/8888899",
                 "3055045254514510565556422643710371047005211270437536501234221602"],
        "mixed": ["30946/7170156081712564638388852797485997/20228348548591051160263",
                  "28114380/383966988330528311432536/75310437856695582734880674/404"],
    },
}
FARES = (125, 175, 240, 315)
# Eight identical days per worker. Use sets of free hours, independently of Oil's masks.
DAYS = ("01234567", "0123", "4567", "0145", "2367", "1357", "0246", "07")


def expected(name, args):
    total = hits = misses = bad = 0
    for request in zip(*args, strict=True):
        indices = [2**64 - 1 if digit == "/" else int(digit) for digit in request]
        for index in indices:
            if index >= (len(FARES) if name == "fares" else len(DAYS)):
                misses += 1
                bad = index
                break
            hits += 1
        else:
            if name == "fares":
                total += FARES[indices[0]]
            else:
                a, b = indices
                total += 8 * len(set(DAYS[a]).intersection(DAYS[b]))
    return {"args": args, "hits": hits * BATCHES, "misses": misses * BATCHES,
            "stdout": f"{total * BATCHES}\n{misses * BATCHES}\n{bad}\n"}


def probes(name):
    # Check every distinct request alone too, so offsetting errors cannot hide in a sum.
    requests = {pair for args in TRACES[name].values() for pair in zip(*args, strict=True)}
    if name == "shifts":
        requests.add(("/", "8"))
    return [expected(name, list(request)) for request in sorted(requests)]
