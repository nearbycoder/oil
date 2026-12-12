"""Finite input domains and independent families of generated Oil functions."""
from itertools import product

from model import (Break, Continue, Exit, Node, attempt, bind, block, call, counted, fold,
                   guarded, literal, read, repeat, select, transfer)


HEADER = """\
const Empty:u64=2-2;
const Twice:u64=1+1;
record Pair<T>(r:T,other:T);
record Row(r:u64[0..=2]);
enum Event{A(bool),B(bool)}
fn use<T,E>(v:result<T,E>)->unit{match v{ok(x){}err(e){}}}
fn valid(v:result)->bool{match v{ok(x){true}err(e){false}}}
fn first(v:result,n:u64)->unit{use(v)}
fn last(n:u64,v:result)->unit{use(v)}
fn fetch()->result{err(1)}
fn break()->unit{}
fn continue()->unit{}
"""

TAGS = (False, True)
R = ("r", "result", TAGS)
B = ("b", "bool", TAGS)
C = ("c", "bool", TAGS)
DATA = ("data", "slice", (None,))
EVENT = ("event", "Event", ("A", "B"))
FLAG = Node("b", lambda s: s.inputs["b"])
OK = literal("ok(1)", True)
ERR = literal("err(1)", False)
TRUE = literal("true", True)
FALSE = literal("false", False)
UNKNOWN = select(Node("c", lambda s: s.inputs["c"]), block(tail=OK), block(tail=ERR))
SKIP = Node("")
BREAK = transfer("break", Break)
CONTINUE = transfer("continue", Continue)
EXIT = transfer("process_exit(0)", Exit)
RESULT = ("ok(x)", "err(e)")
OPTION = ("some(x)", "none")
LIMITS = (
    (literal("Empty", 0), ()),
    (literal("1", 1), ()),
    (literal("Twice", 2), ()),
    (Node("n", lambda s: s.inputs["n"]), (("n", "u64[0..=2]", (0, 1, 2)),)),
    (Node("m", lambda s: s.inputs["m"]), (("m", "u64[1..=2]", (1, 2)),)),
)


def use(name):
    return call("use", read(name))


def actions(a, b):
    return SKIP, use(a), use(b), Node(f"use({a});use({b})", lambda s: (s.read(a), s.read(b)))


def propagation():
    # Failure leaves only the selected arm. The caller may still handle
    # the result in the err arm, including errors produced by try.
    for source, inputs in [(OK, ()), (ERR, ()), (UNKNOWN, (C,))]:
        for before, after, other, success, failure in product((SKIP, use("r")), repeat=5):
            expr = select(FLAG, block(before, attempt(source), after, tail=OK),
                          block(other, tail=ERR))
            yield (R, B, *inputs), block(select(expr, block(success), block(failure), RESULT))

        # An immutable copy keeps a known tag. A second copy of r has
        # its own obligation even when the original is always read.
        for before, after in product(actions("copy", "other"), repeat=2):
            yield (R, *inputs), block(bind("status", source), bind("alias", read("status")),
                                      bind("copy", read("r")), bind("other", OK), before,
                                      attempt(read("alias")), after, tail=OK), "result"


def decisions():
    # The arm and its boolean outcome remain correlated through the if.
    subjects = [
        (literal("some(1)", True), OPTION, ()),
        (Node("opt", lambda s: s.inputs["opt"]), OPTION, (("opt", "option<u64>", TAGS),)),
        (OK, RESULT, ()), (ERR, RESULT, ()),
        (read("other"), RESULT, (("other", "result", TAGS),)),
    ]
    for subject, pattern, args in subjects:
        for left, right, yes, no in product((SKIP, use("r")), repeat=4):
            test = select(subject, block(left, tail=FALSE), block(right, tail=TRUE), pattern)
            yield (R, *args), block(select(test, block(yes), block(no)))


def loops():
    # Local belongs to the iteration. The loan and its read are legal
    # with or without strict borrows. Outer r survives either loop jump.
    headers = [(counted, limit, args) for limit, args in LIMITS]
    limit = select(read("r"), block(tail=literal("1", 1)), block(tail=literal("2", 2)), RESULT)
    headers += [(counted, limit, ()), (repeat, TRUE, ()), (repeat, FALSE, ()),
                (repeat, Node("c", lambda s: s.inputs["c"]), (C,)),
                (repeat, read("r", "valid(r)"), ()),
                (repeat, Node("c||valid(r)", lambda s: s.inputs["c"] or s.read("r")), (C,))]
    choices = actions("r", "local")
    for (loop, test, args), jump, before, after, done in product(
            headers, (BREAK, CONTINUE, EXIT), choices, choices, (SKIP, use("r"))):
        body = block(Node("borrow view=data"), bind("local", Node("slice_get(view,0)")),
                     select(FLAG, block(before, jump), block()), after)
        yield (R, B, DATA, *args), block(loop(test, body), done)


def bounds():
    # The projection row.r does not read r. Evaluate the actual field on
    # each input, without asking which intervals the compiler inferred.
    field = Node("row.r", lambda s: s.inputs["row"])
    tests = [Node("row.r>0", lambda s: field.run(s) > 0),
             Node("0!=row.r", lambda s: 0 != field.run(s)),
             Node("row.r==0", lambda s: field.run(s) == 0),
             Node("1>row.r", lambda s: 1 > field.run(s))]
    choices = (SKIP, use("r"))
    for test, body, other, after in product(tests, (*choices, bind("local", OK)), choices, choices):
        yes = block(counted(field, block(body)))
        yield (R, ("row", "Row", (0, 1, 2))), block(select(test, yes, block(other)), after)


def guards():
    # Guard failure resumes on the matching tag even when a different
    # variant's guard intervenes. Jumps can also originate in the guard.
    valid = read("item", "valid(item)")
    tests = (TRUE, FALSE, FLAG, valid,
             Node("b&&valid(item)", lambda s: s.inputs["b"] and s.read("item")),
             Node("!(b||valid(item))", lambda s: not (s.inputs["b"] or s.read("item"))),
             select(FLAG, block(CONTINUE, tail=FALSE), block(tail=TRUE)),
             select(FLAG, block(BREAK, tail=TRUE), block(tail=valid)))
    for test, second, reads in product(tests, (TRUE, FALSE, valid),
                                      product((SKIP, use("item")), repeat=4)):
        a, b, c, d = reads
        match = guarded([("A", test, block(a, BREAK)), ("B", second, block(b, CONTINUE)),
                         ("A", None, block(c)), ("B", None, block(d))])
        inner = counted(literal("Twice", 2), block(bind("item", read("r")), match), "j")
        outer = block(bind("saved", OK), inner, use("saved"))
        yield (R, B, EVENT), block(counted(literal("1", 1), outer))


def folds():
    choices = actions("acc", "r")
    for (limit, args), (source, inputs), before, after, done in product(
            LIMITS, ((OK, ()), (ERR, ()), (UNKNOWN, (C,)), (read("acc"), ())),
            choices, choices, (SKIP, use("r"))):
        body = block(before, attempt(source), after, tail=OK)
        expr = fold(limit, read("start"), body)
        yield (R, ("start", "result", TAGS), *args, *inputs), block(
            bind("answer", expr), done, tail=read("answer")), "result"


def loans():
    # Choosing the source of a loan can itself read a typed result.
    # A read through the resulting view creates an independent result.
    source = select(read("packet"), block(tail=Node("x")), block(tail=Node("data")), RESULT)
    params = (("packet", "result<slice,u64>", TAGS), DATA, B, R)
    inspect = read("packet", "match packet{ok(z){}err(why){}}")
    for left, right, fallback, before, after in product(
            (source, Node("data")), (source, Node("data")), (SKIP, inspect),
            actions("byte", "r"), actions("byte", "r")):
        chosen = select(FLAG, block(tail=left), block(tail=right))
        loan = Node("borrow view=" + chosen.text, chosen.run)
        body = block(loan, bind("byte", Node("slice_get(view,0)")), fallback,
                     before, attempt(read("gate")), after, tail=OK)
        yield (*params, ("gate", "result", TAGS)), body, "result"


def calls():
    # The second argument may never run. An earlier argument has already
    # read r even if control never reaches the callee.
    stops = ('fault("error",0)', 'fault_status("error",0,2)')
    for name, stop, after in product(("first", "last"), stops, (SKIP, use("r"))):
        arg = select(FLAG, block(tail=transfer(stop, Exit)), block(tail=literal("0", 0)))
        invoke = call(name, read("r"), arg) if name == "first" else call(name, arg, read("r"))
        yield (R, B), block(invoke, after)

    # Only the variable reference counts. Field names, labels, a
    # same-named function, constructors and control words don't.
    for name, distractor in [
        ("r", "let p=Pair(r:1,other:2);let q=Pair(r:3,..p);let x=q.r"),
        ("fetch", "let _discard_example=fetch()"),
        ("some", "let opt=some(1)"),
        ("none", "match some(1){some(x){}none{}}"),
        ("borrow", "borrow view=packed_slice(0,1)"),
        ("continue", "for i in range(1){continue()}"),
        ("break", "for i in range(1){break()}"),
    ]:
        for yes, no in product((SKIP, use(name)), repeat=2):
            yield ((name, "result", TAGS), B), block(Node(distractor),
                                                     select(FLAG, block(yes), block(no)))

    for callback, before, after in product((False, True), (SKIP, use("r")), (SKIP, use("r"))):
        extra = (("process_exit", "fn(u64)->unit", (None,)),) if callback else ()
        invoke = Node("process_exit(0)") if callback else EXIT
        yield (R, *extra), block(before, invoke, after)


FAMILIES = (propagation, decisions, loops, bounds, guards, folds, loans, calls)
