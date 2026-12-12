"""Paired program sources, negative mutations and exact byte oracles."""
from pathlib import Path

HERE = Path(__file__).resolve().parent
GAUGE = "bootstrap/examples/gauge-log/main.oil"
DROP = "discarded result (use it on every path or bind with let _discard_REASON)"


def edit(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"expected a unique occurrence of {old!r}")
    return text.replace(old, new)


def gauge_pair(gauge):
    # Preserve the complete filter and its I/O driver. Wrap only the successful values.
    source = gauge.read_text()
    record = "record Reading(item: option<u64>);\n\n" + source
    record = record.replace("result<option<u64>,", "result<Reading,")
    for payload in ("none", "some(wrap_add(wrap_mul(n, 10), digit))"):
        record = edit(record, f"ok({payload})", f"ok(Reading(item: {payload}))")
    for name in ("previous", "sample"):
        record = edit(record, f"match {name} ", f"match {name}.item ")
    return {"R": record, "D": source}


def programs(gauge, study):
    if study == "base":
        yield "gauge", gauge_pair(gauge)

    source = (HERE / "alerts.oil").read_text()
    record = "record Flag(item: option<bool>);\nrecord Note(item: option<bytes>);\n\n" + source
    record = record.replace("result<option<bool>,", "result<Flag,")
    record = record.replace("result<option<bytes>,", "result<Note,")
    for value in ("true", "false"):
        record = edit(record, f"ok(some({value}))", f"ok(Flag(item: some({value})))")
    record = edit(record, '"-") { ok(none)', '"-") { ok(Flag(item: none))')
    record = edit(record, "ok(none)", "ok(Note(item: none))")
    record = edit(record, "ok(some(subject))", "ok(Note(item: some(subject)))")
    record = edit(record, "match choice ", "match choice.item ")
    record = edit(record, "match message ", "match message.item ")
    yield "alerts", {"R": record, "D": source}
    if study != "base":
        yield study, {"R": reorder(record, study), "D": reorder(source, study)}


def reorder(source, order):
    pref, deliver, main = (source.index("fn " + name + "(") for name in ("preference", "deliver", "main"))
    if order == "first":
        return source[:pref] + source[main:] + "\n" + source[pref:main].rstrip() + "\n"
    if order == "swap":
        return source[:pref] + source[deliver:main] + source[pref:deliver] + source[main:]
    raise ValueError(order)


def rejections(name, source):
    # The marked byte moves with each wrapper. Both forms must fail for the same reason.
    if name == "gauge":
        yield "error", edit(source, "err(at)\n", "err(@some(at))\n"), "result payload type mismatch"
        yield "outer", edit(source, "match reading {", "match reading { @none {}"), "expected ok or err"
        yield "inner", edit(source, "some(value) { print", "@ok(value) { print"), "expected some or none"
    else:
        choice = "choice.item" if "match choice.item " in source else "choice"
        retry = edit(source, "try setting;", f"try setting; let x = @try {choice};")
        yield "retry", retry, "try expects result"
        yield "discard", edit(source, "let setting =", "let @lost = preference(arg(at), at); let setting ="), DROP
        yield "wrong-flag", edit(source, "match deliver(setting,",
                                 "match @deliver(deliver(setting, false, \"\", at),"), "result argument mismatch"


def inputs(study, probes=False):
    if study == "base":
        rows = (b"\n0\n17\n?\n12x3\n0042\n18446744073709551615\n18446744073709551616\n"
                b"000000000000000000000\n7\n")
        result = (b"missing\n0\n17\ninvalid at byte 0\ninvalid at byte 2\n42\n18446744073709551615\n"
                  b"invalid at byte 19\ninvalid at byte 20\n7\n")
        yield "gauge/mixed", [], rows * 2048, result * 2048
        if probes:
            yield "gauge/empty", [], b"", b""
            yield "gauge/zero", [], b"0", b"0\n"
            yield "gauge/recover", [], b"x" * 8193 + b"\n\n1\x002\n09", (
                b"invalid at byte 0\nmissing\ninvalid at byte 1\n9\n")
    for form in (["alerts"] if study == "base" else ["alerts", study]):
        yield f"{form}/on", *alerts("true")
        yield f"{form}/off", *alerts("false")
        if probes:
            yield f"{form}/empty", ["false"], b"", b"0\n0\n0\n0\n"


def alerts(default):
    pairs = [
        ("-", "news"), ("false", "hidden"), ("true", ""), ("bad", "error"),
        ("true", "back"), ("-", ""), ("true", "π" * 8), ("true", "π" * 8 + "!"),
        ("false", "x" * 17), ("true", "0"), ("", "bad"), ("-", "x" * 17),
        ("true", "ok"), ("false", ""), ("true", "-"), ("-", "end"),
    ]
    args, output = [default], []
    sent = size = skipped = invalid = 0
    for flag, subject in pairs:
        at = len(args)
        args.extend((flag, subject))
        enabled = {"-": default == "true", "true": True, "false": False}.get(flag)
        length = len(subject.encode())
        if enabled is None or (enabled and length > 16):
            output.append(f"bad {at if enabled is None else at + 1}")
            invalid += 1
        elif enabled:
            output.append("send " + subject)
            sent += 1
            size += length
        else:
            output.append("skip")
            skipped += 1
    output.extend(str(n * 32768) for n in (sent, size, skipped, invalid))
    return args, b"", ("\n".join(output) + "\n").encode()
