"""Interleaved UTF-16 checks and navigation for optional result successes."""
from verify import outline, point, span, uri


def relay(item):
    ty = f"result<option<{item}>,u64>"
    return f"private fn relay(r:{ty})->{ty} {{r}}"


def program(item, value, read):
    ty = f"result<option<{item}>,u64>"
    arms = "some(x){" + read + "}none{" + item + "}"
    # The constant shares the success type's spelling. Only the none arm
    # reads it. Both the call to relay and its definition follow emoji.
    return (f'const {item}:u64=0;\r\nfn main()->unit needs{{native}}{{\r'
            f'let s="α🌱";let row:{ty}=relay(lookup());'
            'let n=match row{ok(opt){match opt{' + arms + '}}err(e){e}};}\n'
            f'private fn lookup()->{ty} needs{{native}} {{let s="λ🍋";let r:{ty}=ok(some(payload()));'
            'let item=try r;ok(item)} '
            f'{relay(item)}\rprivate fn payload()->{item} {{{value}}}')


def probes(path, text, indexed):
    # Build ranges from the fixture's declaration boundaries, independently
    # of the indexer. A bad annotation invalidates even the earlier names.
    item = text[len("const "):text.index(":")]
    starts = {item: 0, "main": text.index("fn main")}
    for name in ("lookup", "relay", "payload"):
        start = text.find("private fn " + name)
        if start >= 0:
            starts[name] = start
    symbols = []
    ends = list(starts.values())[1:] + [len(text)]
    for (name, start), end in zip(starts.items(), ends):
        symbols.append(dict(name=name, kind=14 if name == item else 12,
                            selectionRange=span(text, name, start),
                            range=span(text, text[start:end].rstrip(), start)))
    yield path, outline, None, symbols if indexed else None

    sites = [("relay", text.index("relay(")), ("lookup", text.index("lookup(")),
             (item, text.index("none{") + len("none{"))]
    if "some(payload())" in text:
        sites.append(("payload", text.index("payload()")))
    for name, offset in sites:
        target = hover = None
        if indexed and name in starts:
            start = starts[name]
            end = text.index(";", start) + 1 if name == item else text.index(" {", start)
            target = dict(uri=path, range=span(text, name, start))
            hover = dict(contents=dict(kind="plaintext", value=text[start:end]),
                         range=span(text, name, offset))
        yield path, "definition", point(text, offset), target
        yield path, "hover", point(text, offset), hover

    # Type tokens, match bindings and the option extracted by try are not
    # references to declarations, even when a constant has the same name.
    for offset in (text.index("option<") + len("option<"), text.index(",u64") + 1,
                   text.index("match opt") + len("match "), text.index("item=try"),
                   text.index("none{")):
        yield path, "definition", point(text, offset), None
        yield path, "hover", point(text, offset), None


def option_result_edits(strict):
    peer = uri.replace("🌱", "🌲")
    word = program("u64", "0", "x")
    flag = program("bool", "false", "if x{1}else{0}")
    string = program("bytes", '""', "len(x)")
    edits, navigation, documents = [], {}, {}
    versions = {uri: 0, peer: 0}

    def change(path, text, result=0, *, indexed=True):
        versions[path] += 1
        version = versions[path]
        edits.append((path, version, text, result))
        documents[path] = list(probes(path, text.replace("@", ""), indexed))
        # Revisit the untouched buffer too, including while its peer fails
        # to parse or has lost a private helper.
        navigation[path, version] = [request for group in documents.values() for request in group]

    change(uri, word)
    change(peer, flag)
    change(uri, word.replace(">=relay", ">@>=relay"), "=", indexed=False)
    change(peer, flag.replace(">=relay", "> = relay"))
    change(uri, word.replace(">=relay", "@=relay"), ">", indexed=False)
    change(uri, word)
    change(peer, flag.replace("bool>,u64>=relay", "bool>,u64>=@;relay"),
           "expected expression", indexed=False)
    change(peer, flag)
    change(uri, word.replace("u64>,u64>=relay(lookup())", "bool>,u64>=relay(lookup())@"),
           "binding type mismatch")
    change(uri, flag)
    change(peer, string)
    change(uri, flag.replace("some(payload())", "@some(7)"), "result payload type mismatch")
    change(peer, string.replace("ok(some(payload()))", "err(@some(payload()))"),
           "result payload type mismatch")
    change(uri, flag.replace("ok(some(payload()))", "err(18446744073709551615)"))
    change(peer, string.replace("let r:result<option<bytes>,u64>=ok(some(payload()))", "let r=ok(@none)"),
           "cannot infer option payload")
    change(peer, string.replace("some(payload())", "none"))

    # The peer's payload must never satisfy this unresolved call.
    missing = flag.split("private fn payload")[0].replace("payload()", "@payload()")
    change(uri, missing, "unknown function")
    change(uri, flag)
    wrong = word.replace(relay("u64"), relay("bool"))
    change(peer, wrong.replace("=relay(", "=@relay("), "result argument mismatch")
    change(peer, word)
    change(uri, flag.replace("option<bool>,u64> needs", "@option<bool>,bool> needs"),
           "invalid result payload type", indexed=False)
    change(peer, word.replace("option<u64>,u64>=ok", "option<@slice>,u64>=ok"),
           "invalid option payload type", indexed=False)
    change(uri, string)
    change(peer, word.replace("option<u64>,u64>=ok", "option<@option<u64>>,u64>=ok"),
           "invalid option payload type", indexed=False)
    change(peer, word)
    change(uri, string.replace("ok(opt)", "@some(opt)"), "expected ok or err")
    change(peer, word.replace("some(x)", "@ok(x)"), "expected some or none")
    change(peer, word.replace("try r;", "try r;let n=@try item;"), "try expects result")
    wrong_error = word.replace("result<option<u64>,u64> needs", "result<u64,bool> needs")
    change(peer, wrong_error.replace("try r;ok(item)", "@try r;ok(0)"), "try error type mismatch")
    change(peer, word)
    scalar = string.replace("some(payload())", "@🍋")
    change(uri, scalar, "expected expression")
    change(uri, scalar, "expected expression")
    change(uri, string)

    # try unwraps just the result. Switching the inner tag changes which
    # byte is borrowed, so the same write can fail or repair a strict edit.
    def store(path, text, byte, overlaps):
        check = ('let src=match item{some(n){packed_slice(9,1)}none{packed_slice(7,1)}};'
                 f'borrow v=src;let a=packed_set({byte},1);ok(item)')
        source = text.replace("ok(item)", check)
        if strict and overlaps:
            change(path, source.replace("packed_set", "@packed_set"), "write overlaps borrowed slice")
        else:
            change(path, source)

    absent = string.replace("some(payload())", "none")
    store(uri, string, 9, True)
    store(peer, word, 7, False)
    store(uri, absent, 9, False)
    store(peer, word, 9, True)
    store(uri, absent, 7, True)
    store(peer, flag, 9, True)
    store(peer, flag, 7, False)
    store(uri, string, 7, False)
    return edits, navigation
