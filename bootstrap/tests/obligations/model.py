"""Small executable Oil fragments. Run a fresh interpreter for each input tuple."""
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import product
import re
from typing import Callable, Optional


class Propagate(Exception):
    """An err leaves just the current block."""


class Break(Exception):
    pass


class Continue(Exception):
    pass


class Exit(Exception):
    pass


class Diverge(Exception):
    pass


class Execution:
    def __init__(self, inputs):
        self.inputs = inputs
        self.values = {}
        self.reads = {}
        self.dropped = set()

    def bind(self, name, tag):
        assert name not in self.values
        self.values[name] = tag
        self.reads[name] = 0

    def read(self, name):
        self.reads[name] += 1
        return self.values[name]

    @contextmanager
    def scope(self):
        outer = set(self.values)
        try:
            yield
        except Diverge:
            # These scopes never exit. Completed iterations have already
            # closed their own scopes, including on a continue.
            raise
        except (Propagate, Break, Continue, Exit):
            self.leave(outer)
            raise
        else:
            self.leave(outer)

    def leave(self, outer):
        for name in self.values.keys() - outer:
            del self.values[name]
            if self.reads.pop(name) == 0:
                self.dropped.add(name)


@dataclass(frozen=True)
class Node:
    text: str
    run: Callable[[Execution], object] = lambda state: None


def literal(text, value):
    return Node(text, lambda state: value)


def read(name, text=None):
    return Node(text or name, lambda state: state.read(name))


def call(name, *args):
    def run(state):
        for arg in args:
            arg.run(state)
    return Node(name + "(" + ",".join(arg.text for arg in args) + ")", run)


def bind(name, expr):
    # @ marks *all* tracked declarations, including the ones we expect
    # to be read. Only the interpreter determines which one to report.
    return Node(f"let @{name}={expr.text}", lambda state: state.bind(name, expr.run(state)))


def transfer(text, signal):
    def run(state):
        raise signal
    return Node(text, run)


def attempt(expr):
    def run(state):
        if not expr.run(state):
            raise Propagate
    return Node(f"let value=try {expr.text}", run)


def block(*steps, tail=None):
    def run(state):
        try:
            with state.scope():
                for step in steps:
                    step.run(state)
                if tail:
                    return tail.run(state)
        except Propagate:
            return False  # err
    body = "".join(step.text + ";" for step in steps if step.text)
    return Node("{" + body + (tail.text if tail else "") + "}", run)


def select(test, yes, no, pattern=None):
    if pattern:
        a, b = pattern
        text = f"match {test.text}{{{a}{yes.text}{b}{no.text}}}"
    else:
        text = f"if {test.text}{yes.text}else{no.text}"
    return Node(text, lambda state: (yes if test.run(state) else no).run(state))


def guarded(arms):
    def run(state):
        for tag, guard, body in arms:
            if state.inputs["event"] == tag and (guard is None or guard.run(state)):
                return body.run(state)
        raise AssertionError("incomplete enum match")

    text = "".join(f"Event.{tag}(payload)" + (f" if {guard.text}" if guard else "") + body.text
                   for tag, guard, body in arms)
    return Node("match event{" + text + "}", run)


def counted(limit, body, index="i"):
    def run(state):
        for _ in range(limit.run(state)):
            try:
                body.run(state)
            except Continue:
                continue
            except Break:
                break
    return Node(f"for {index} in range({limit.text}){body.text}", run)


def repeat(test, body):
    def run(state):
        if test.run(state):
            try:
                body.run(state)
            except Continue:
                pass
            except Break:
                return
            # All generated while conditions and bodies depend solely on
            # immutable inputs. A back edge repeats the identical visit.
            raise Diverge
    return Node(f"while {test.text}{body.text}", run)


def fold(limit, initial, body):
    def run(state):
        count = limit.run(state)
        tag = initial.run(state)
        for _ in range(count):
            with state.scope():
                state.bind("acc", tag)
                tag = body.run(state)
        return tag
    return Node(f"fold i in range({limit.text}) with @acc={initial.text}{body.text}", run)


@dataclass(frozen=True)
class Case:
    source: str
    missing: dict
    offset: Optional[int] = None

    @property
    def valid(self):
        return self.offset is None


def predict(name, params, body, returns="unit"):
    results = [key for key, ty, _ in params if ty.startswith("result")]
    args = ",".join(("@" if key in results else "") + key + ":" + ty for key, ty, _ in params)
    text = f"fn {name}({args})->{returns} needs{{native}}{body.text}"
    # All fragments are ASCII and binding names are unique within a case.
    offsets = {m[1]: m.start() - i for i, m in enumerate(re.finditer(r"@(\w+)", text))}
    assert len(offsets) == text.count("@") and text.isascii(), text
    missing = {}
    names = [key for key, _, _ in params]
    for sample in product(*(domain for _, _, domain in params)):
        inputs = dict(zip(names, sample))
        state = Execution(inputs)
        try:
            with state.scope():
                for key in results:
                    state.bind(key, inputs[key])
                body.run(state)
        except (Exit, Diverge):
            pass
        for key in sorted(state.dropped):
            missing.setdefault(key, inputs)
    first = min((offsets[key] for key in missing), default=None)
    return Case(text.replace("@", ""), missing, first)
