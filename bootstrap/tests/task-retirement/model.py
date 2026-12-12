"""Public scheduler contract for two jobs. No Oil code or trace is read here."""
from dataclasses import dataclass, field

MAX = (1 << 63) - 1
TRACKED = ("loan", "owner", "view")
HANDLES = (*TRACKED, "pin", "replacement")
FIELDS = ("return", "count", "budget", "deadline", "head",
          "tag0", "outcome0", "next0", "tag1", "outcome1", "next1", "input",
          *(name + str(j) for j in range(2) for name in HANDLES), "polls")
REFILL = ("cancelled", "release2", "release3", "join2", "join3",
          "end1", "end2", "free", "count")


class Invalid(ValueError):
    """Action outside the test grammar, e.g. pinning a missing owner."""


def need(condition):
    if not condition:
        raise Invalid("missing prerequisite")


@dataclass
class Job:
    tag: int
    timeout: int
    order: int
    cancel: int = MAX + 1
    outcome: str = ""
    joined: bool = False
    detached: bool = False
    issued: set = field(default_factory=set)
    live: set = field(default_factory=set)
    pending: set = field(default_factory=set)

    @property
    def cutoff(self):
        return min(self.timeout, self.cancel)

    def acquire(self, *names):
        for name in names:
            need(name not in self.issued)
            self.issued.add(name)
            self.live.add(name)
            if name in TRACKED:
                self.pending.add(name)

    def setup(self, mode, other):
        need(not self.outcome and not self.issued and mode in range(5))
        if mode == 1:
            # Require a conflicting reader, even during reduction.
            need("loan" in other.live)
            return "!6"
        self.acquire("loan")
        if mode == 2:  # input already occupies one of the three words
            return "!3"
        self.acquire("owner")
        if mode == 3:  # cannot upgrade while our own shared loan is live
            return "!6"
        self.acquire("view")
        return "!11" if mode == 4 else 0

    def release(self):
        if not self.outcome:
            return "!115"
        # Describe the releasable set directly. The internal view can
        # always end before its owner. Only an outside reader can block it.
        blocked = {"owner"} if "pin" in self.live else set()
        stale = self.pending - self.live
        self.live -= self.pending - blocked
        self.pending &= blocked
        if "view" in stale:
            return "!4"
        if blocked:
            return "!6"
        if "loan" in stale:
            return "!4"
        self.detached = True
        return 0

    def handle(self, name):
        if name not in self.issued:
            return "-"
        if name not in self.live:
            return "!4"
        return 41 if name in ("loan", "replacement") else 70 + self.tag


class Model:
    def __init__(self, header):
        wake_a, timeout_a, wake_b, timeout_b = header
        need(all(0 <= n <= MAX for n in header))
        self.jobs = [Job(0, timeout_a, 0), Job(1, timeout_b, 1)]
        self.now = self.budget = self.polls = 0
        self.ready = []
        self.sleepers = {}
        self.running = None
        self.completed = []
        self.reused = False
        for j, wake in enumerate((wake_a, wake_b)):
            self.enqueue(j, wake)

    def enqueue(self, j, wake):
        if wake <= self.now:
            self.ready.append(j)
        else:
            self.sleepers[j] = wake

    def active(self):
        return sorted((j for j, job in enumerate(self.jobs) if not job.outcome),
                      key=lambda j: (self.jobs[j].cutoff, self.jobs[j].order))

    def deadline(self):
        if self.running is not None:
            return "!16"
        active = self.active()
        if not active:
            return "!11"
        if self.ready:
            return self.now
        return max(self.now, min(self.jobs[active[0]].cutoff, *self.sleepers.values()))

    def finish(self, j, outcome):
        if self.running == j:
            self.running = None
        elif j in self.ready:
            self.ready.remove(j)
        else:
            del self.sleepers[j]
        self.jobs[j].outcome = outcome
        self.completed.append(j)

    def stop(self, j, request):
        job = self.jobs[j]
        reason = 125 if min(request, job.cancel) <= job.timeout else 110
        self.finish(j, f"stopped={reason}")

    def poll(self):
        self.polls += 1
        if self.running is not None:
            return "!16"
        if not self.budget:
            return f"exhausted={self.now}"
        active = self.active()
        if not active or self.deadline() > self.now:
            return f"idle={self.now}"
        self.budget -= 1
        if self.jobs[active[0]].cutoff <= self.now:
            self.stop(active[0], MAX + 1)
            return f"stop={active[0]}"
        if self.sleepers and min(self.sleepers.values()) <= self.now:
            # min keeps the first inserted sleeper on equal wake ticks.
            j = min(self.sleepers, key=self.sleepers.get)
            del self.sleepers[j]
            self.ready.append(j)
            return f"ready={j}"
        self.running = self.ready.pop(0)
        return f"run={self.running}"

    def act(self, op, x, y, index):
        need(not self.reused)
        if op == "begin":
            if max(x, y) > MAX:
                return "!75"
            if x < self.now:
                return "!22"
            if self.running is not None:
                return "!16"
            self.now, self.budget = x, y
            return y
        if op == "poll":
            return self.poll()
        if op == "all":
            active = self.active()
            for j in active:
                self.stop(j, self.now)
            return len(active)
        if op == "reuse":
            need(all(job.joined and not job.live for job in self.jobs))
            self.reused = True
            return "!3"  # extra loan after occupying the entire table

        need(x in (0, 1))
        job = self.jobs[x]
        if op == "setup":
            return job.setup(y, self.jobs[1 - x])
        if op == "pin":
            need("owner" in job.live)
            job.acquire("pin")
            return 0
        if op == "replace":
            need(y in (0, 2) and TRACKED[y] in job.live)
            job.live.remove(TRACKED[y])
            job.acquire("replacement")
            return 0
        if op in ("drop", "unpin"):
            handle = "pin" if op == "unpin" else "replacement"
            need(handle in job.live)
            job.live.remove(handle)
            return 0
        if op in ("success", "failure", "sleep") and y > MAX:
            return "!75"
        if job.joined:
            return "!116"
        if op in ("cancel", "at"):
            at = self.now if op == "cancel" else y
            if at > MAX:
                return "!75"
            if at < self.now:
                return "!22"
            if job.outcome:
                return 0
            if at == self.now:
                self.stop(x, at)
                return 1
            if at > job.timeout or at >= job.cancel:
                return 0
            if at < job.cutoff:
                job.order = index + 2
            job.cancel = at
            return 1
        if op == "release":
            return job.release()
        if op == "join":
            if not job.outcome:
                return "!115"
            if not job.detached:
                return "!16"
            self.completed.remove(x)
            job.joined = True
            return job.outcome
        if op == "read":
            need("loan" in job.live)
            op, y = ("success", 42) if y == 0 else ("failure", 5)
        if self.running != x:
            return "!16"
        if op == "sleep":
            self.running = None
            self.enqueue(x, y)
        else:
            self.finish(x, f"{op}={y}")
        return 0

    def row(self, result):
        count = sum(not job.joined for job in self.jobs)
        head = self.completed[0] if self.completed else "!11"
        state = [result, 2 if self.reused else count, self.budget,
                 self.now if self.reused else self.deadline(), head]
        for j, job in enumerate(self.jobs):
            if job.joined:
                state.extend(["!116"] * 3)
            elif not job.outcome:
                state.extend([j, "!115", "!115"])
            else:
                pos = self.completed.index(j)
                state.extend([j, job.outcome, (self.completed + ["!11"])[pos + 1]])
        state.append("!4" if self.reused else 41)
        state.extend(job.handle(h) for job in self.jobs for h in HANDLES)
        state.append(self.polls)
        return tuple(map(str, state))


def predict(header, actions):
    model = Model(header)
    steps = []
    rows = [model.row("new")]

    def step(op, x=0, y=0):
        result = model.act(op, x, y, len(steps))
        steps.append((op, x, y))
        rows.append(model.row(result))

    for op, x, y in actions:
        if op != "retry":
            step(op, x, y)
            continue
        if x not in (0, 1) or not 0 <= y <= 64:
            raise Invalid("retry requires job 0 or 1 and a poll limit of 0 to 64")
        need(not model.reused)
        for _ in range(y):
            step("poll")
            step("cancel", x)
            step("release", x)
            step("join", x)
            if model.jobs[x].joined:
                break
    if model.reused:
        # Two new jobs at their exclusive deadline, both cancelled now.
        rows.append(("2", "0", "0", "stopped=125", "stopped=125", "0", "0", "0", "0"))
    return steps, rows
