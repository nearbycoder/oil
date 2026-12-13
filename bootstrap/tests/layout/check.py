"""Check byte ranges of the native compiler and its shared-source adapters."""
import argparse
import json
from pathlib import Path
import re
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from layout import (CELL, FRONTEND, QUOTED, ROOT, WORKSPACE, Compiler,
                    Layout, LayoutError, Source, require)


def native(c, target):
    s = c.source
    m = Layout(target)
    c.tables(m)
    # read_input probes one extra byte before rejecting oversized input.
    m.packed("source and overflow probe", c.text, c.limit + 1, m.mapped)
    s.expect("compile", "runtime()", "set(29, cell(6))", "load_imports()", "declarations(true)")
    m.packed("runtime before imports", c.image, 32768, "load")
    temp = s.number("finish_module", "put(#, cell(84), entry)")
    s.expect("load_imports", f"getn({temp}, i)")
    s.expect("group_prefixes", f"put({temp}, cell(103),", f"getn({temp}, i)")
    m.cells("import and prefix token copies", temp, c.tokens, "load")
    modules = s.number("dependency", "sub(id, cell(80)) < #,")
    s.expect("main", f"if count <= {modules} {{")
    # File IDs include argv flags. Reserve eight leading IDs (command, flags
    # and map path), plus the trial descriptor built even when the table is full.
    m.cells("module descriptors and candidate", s.number("module_slot", "add(#, mul(file, 9))"),
            (8 + modules + 1) * 9, m.mapped + (" copy sign" if target == "macos-arm64" else ""))
    m.cells("module buckets", s.number("module_bucket", "add(#, mul(hash & 2047, 2))"),
            2048 * 2, FRONTEND)
    path = s.number("dependency", "module_length(child) <= #,")
    s.expect("source_path", "put(4155000, i,", "bytes_from_cells(4155000, length)")
    m.cells("import path", 4155000, path, FRONTEND)
    s.expect("check_module_file", "file_info(path, 4159100, false)", "cell(4159100)")
    m.cells("file metadata", 4159100, 16, "load")
    s.expect("copy_module_arg", f"bytes_to_cells(path, 4155000, {path})")
    s.expect("mark_prefix", "put(4176384, cell(100),")
    m.cells("module prefixes", 4176384, modules, "load")
    if target != "macos-x64":
        # Module paths, function rows and LF masks are flushed sequentially.
        fn, writer = ("write_map", s) if target == "linux" else ("darwin_map", c.maps)
        s.expect("map_word", f"set({c.image // CELL}, value)", f"write_span({c.image}, 8)")
        writer.expect(fn, f"packed_set(add({c.image}, j), module_byte(d, j))",
                      "add(length, 63) / 64", f"put({c.image // CELL}, i, packed_mask(add({c.text}, p)")
        batch = 0
        if target == "linux":
            s.expect(fn, f"with p = {c.image} {{", "packed_put_word(add(p, 16), size(name))",
                     "let text = add(p, 24)", "write_span(mul(token(add(cell(4), 1)), 8)")
            batch = c.limit + 24 * c.functions
        m.packed("map output buffer", c.image, max(path, batch, ((c.limit + 63) // 64) * CELL), "map")
    return m


def linux(c):
    m = native(c, "linux")
    s = c.source
    start = s.number("sim_hooks", "set(23, #)")
    end = s.number("sim_byte", "must(cell(23) < #,")
    s.expect("compile", f"lex_span({start}, cell(23))", f"add(cell(4), cell(85)) <= {c.tokens},")
    m.packed("model driver", start, end - start)
    s.expect("main", f"write_span({c.image}, pc())", "write_map()")
    m.packed("ELF", c.image, c.image_size)
    return m


def mac_backups(m, c, flat, limit, rounding, linkedit):
    s = c.maps
    s.expect("preserve_cells", "if saving { start } else { backup }",
             "if saving { backup } else { start }", "packed_copy(mul(dest, 8), mul(src, 8), mul(n, 8))")
    s.expect("mapped_build", "darwin_compile()", "let bound = add(add(pc(), cell(50)),",
             "if overlaps { preserve_source(bound, true) }", "darwin_image()", "save_image(output)",
             "if overlaps { preserve_source(mach_pos(), false) }", "darwin_map(hash)")
    pad = s.number("mapped_build", "cell(50)), add(#,")
    extra = s.number("mapped_build", f"cell(50)), add({pad}, #))")
    require(pad >= rounding - 1 and extra >= linkedit, "Mac backup bound misses padding or signature")
    source_skip = s.number("mapped_build", "let overlaps = cell(3) > # ||")
    row_skip = s.number("mapped_build", "|| bound > #;")
    require(c.text + source_skip - 1 <= flat * CELL and flat + row_skip <= c.token_base + 1,
            "Mac skipped backup could overwrite source or tokens")
    split = s.number("preserve_source", "if n < # { n }")
    low = s.number("preserve_source", f"preserve_cells({flat}, #, if n < {split}")
    high = s.number("preserve_source", f"preserve_cells({flat + split}, #, sub(n, {split}), saving)")
    s.expect("preserve_source", f"else {{ {split} }}, saving)", f"if n > {split} {{")
    m.cells("first map backup", low, split, "save copy sign")
    m.cells("second map backup", high, limit + pad + extra - split, "save copy sign")


def darwin_limits(c, prep, limit):
    prep.expect("main", "darwin_guards(elf)", "include_declarations(1024, elf)")
    prep.expect("replace_guard", "byte_or(text, i, 32)", "fault(marker, cell(2))")
    changes = re.findall(r'\breplace_guard\((' + QUOTED + r'),\s*(' + QUOTED + r')\)', prep.clean)
    replacements = {json.loads(a): json.loads(b) for a, b in changes}
    for condition, operand, replacement in [
        (f"p >= {c.image_size}", "p", f"p < {limit}"),
        (f"end > {c.image_size}", c.image_size, f"end <= {limit}"),
        (f"p > {c.image_size - 2}", c.image_size, f"p <= {limit - 2}"),
        (f"p > {c.image_size - 4}", c.image_size, f"p <= {limit - 4}"),
    ]:
        marker = f'if {condition} {{ stop("output too large", {operand}) }}'
        require(marker in c.source.clean and
                replacements.get(marker) == f'must({replacement}, "macOS code too large")',
                f"macOS: missing emission guard {replacement}")


def intel_alignment(special):
    changes = re.findall(r'\breplace\((' + QUOTED + r'),\s*(' + QUOTED + r')\)', special.clean)
    replacements = {json.loads(a): json.loads(b) for a, b in changes}
    require(replacements.get("wrap_add(end, 16383) / 16384, 16384") ==
            "wrap_add(end, 4095) / 4096, 4096", "macos-x64: unexpected image alignment")


def mac(c, root, arm):
    m = native(c, "macos-arm64" if arm else "macos-x64")
    image = Source(root, "targets/macos/image.oil")
    literals = Source(root, "targets/macos/literals.oil")
    sha = Source(root, "targets/macos/sha256.oil")
    driver = Source(root, "targets/macos/macho.oil" if arm else "targets/macos-x64/x64.oil")
    reloc = literals if arm else driver
    driver.expect("darwin_compile", "set(1, 1024)", "darwin_runtime()", "set(29, cell(6))", "load_imports()",
                  "constant_byte(0)", "declarations(true)", "resolve_literals()")
    # Both Darwin generators substitute their own literal decoder. The
    # shared operand reader needs the decoded size before the trailing NUL.
    length = m.regions["decoded literal length"].start // CELL
    literals.expect("literal", "literal_address()", "let start = cell(50)", "constant_byte(c)",
                    f"if cell(1718784) != 0 {{ set({length}, sub(cell(50), start)) }}; constant_byte(0)")
    pool = literals.number("constant_byte", "put(#, cell(50), c)")
    max_pool = literals.number("constant_byte", "must(cell(50) < #,")
    m.cells("literal pool", pool, max_pool, "order emit copy sign" + (" save" if arm else ""))
    count = reloc.number("literal_address", "must(cell(51) < #,")
    sites = reloc.number("literal_address", "put(#, cell(51), pc())")
    offsets = reloc.number("literal_address", "put(#, cell(51), cell(50))")
    reloc.expect("resolve_literals", f"getn({sites}, i)", f"getn({offsets}, i)")
    m.cells("literal sites", sites, count, FRONTEND)
    m.cells("literal offsets", offsets, count, FRONTEND)
    limit = literals.number("resolve_literals", "must(add(pc(), cell(50)) <= #,")
    darwin_limits(c, Source(root, "targets/macos/prepare.oil"), limit)
    flat = image.number("octet", "put_cell(wrap_add(#, mach_pos()),")
    image.expect("image", f"code_size <= {limit} && constants <= {max_pool}",
                 "wrap_add(wrap_add(1024, code_size), constants)",
                 "wrap_add(end, 16383) / 16384, 16384", "wrap_add(text / 4096, 1)",
                 "wrap_add(128, wrap_mul(pages, 32))", f"put_cell({flat} + i, 0)")
    image.expect("exports", "mach_pos() == wrap_add(base, 112)")
    image.expect("sign", f"sha256(wrap_add({flat}, start), count, wrap_add({flat}, mach_pos()))",
                 "advance(32)", f"identify(wrap_add({flat + 128}, limit), pages)")
    image.expect("save_image", f"write_cells(wrap_add({flat}, offset)")
    if arm:
        driver.expect("darwin_image", f"getn({c.image // CELL}, start / 8)", f"add({flat}, start)")
        end, page = limit, 16384
    else:
        intel_alignment(Source(root, "targets/macos-x64/specialize.oil"))
        driver.expect("darwin_image", f"put({flat + 1024}, i, packed_get(add({c.image + 1024}, i)))")
        end, page = limit + max_pool, 4096
    driver.expect("darwin_image", f"put(add({flat}, pc()), i, getn({pool}, i))",
                  "image(sub(pc(), 1024), cell(50))")
    # x64 copies code first. Its subsequent constant copy and signing may
    # overwrite packed code, but must never overwrite the literal pool.
    m.packed("packed Mach-O code", c.image, limit, "order emit copy" + (" save" if arm else ""))
    m.cells("flat code copy", flat, limit, "copy")
    padded = ((end + page - 1) // page) * page
    linkedit = 112 + 128 + (padded // 4096 + 1) * 32
    m.cells("signed image", flat, padded + linkedit, "sign")
    sha.expect("sha_reset", *(f"sha_words({i}," for i in range(128, 200, 8)))
    sha.expect("sha256", "put_cell(200 + i, word)", "range(48)", "put_cell(216 + i,",
               "range(8) { sha_set(264 + i,")
    m.cells("SHA-256 scratch", 128, 144, "sign")
    digest = image.number("identify", "sha256(hashes, wrap_mul(pages, 32), #)")
    image.expect("identify", f"cell({digest} + i)")
    uuid = m.cells("UUID digest", digest, 32, "sign")
    if arm:
        require(uuid.end <= c.text, "Mac UUID digest must stay below packed input")
        mac_backups(m, c, flat, limit, page, linkedit)
    return m


def check_reset(c, m, s):
    # These are separate writes into *dead* tables. The one-row lookahead
    # after the last signature may also clear the first dead range pair.
    def base(name):
        return m.regions[name].start // CELL

    def size(name):
        row = m.regions[name]
        return (row.end - row.start) // CELL

    spans = [
        f"{c.text // CELL}, wrap_add(cell(3), 7) / 8", "RETRY, 3",
        f"{base('nominal descriptors')}, wrap_mul(cell(97), 34)",
        f"{base('indexed parameters') - 1}, wrap_add(cell(98), 1)",
        f"{base('nominal widths')}, cell(97)", f"{base('type parameter counts')}, cell(97)",
        f"{base('field bounds')}, {size('field bounds')}",
        f"wrap_add({c.token_base + 1}, builtins), wrap_sub(cell(4), builtins)",
        "fnbase(builtins), wrap_mul(wrap_sub(cell(6), builtins), 7)",
        f"{base('borrow state')}, {size('borrow state')}",
        f"{base('last integer')}, {base('last local read frame') + 1 - base('last integer')}",
        "1718800, 596", f"1719528, {size('local outcomes')}",
        f"{base('true exclusions')}, {size('true exclusions') + size('false exclusions')}",
        "1720000, 10000", "1730000, wrap_mul(cell(22), 68)",
        f"{base('call loans')}, {size('call loans') + size('arm paths')}",
        # code() overwrites its input, even for templates longer than 1024.
        f"{c.scratch}, 1024", f"{base('pending name initials')}, 256",
        f"{base('callback masks')}, cell(6)", f"{base('callback bits')}, wrap_add(cell(4), 63) / 64",
        *(f"{base(name)}, {size(name)}" for name in m.regions
          if name.startswith("callback ") and name.endswith(" stack")),
        "4097152, wrap_add(cell(6), 1)",
        "4113536, wrap_mul(cell(72), 2)", "4160000, cell(94)", "1719400, 128",
        "4188192, wrap_add(1024, wrap_mul(cell(119), 2))",
    ]
    s.expect("clear_request", *(f"clear_slots({span})" for span in spans))
    require(s.body("clear_request").count("clear_slots(") == len(spans),
            "ocheck: unexpected reset span")


def stream(c, root):
    s = Source(root, "tools/ocheck/checker.oil")
    single = Source(root, "tools/ocheck/single.oil")
    reuse = Source(root, "tools/ocheck/reuse.oil")
    builder = Source(root, "tools/ocheck/builder.oil")
    local = Source(root, "tools/olsp/checker-layout.oil")
    limits = Source(root, "tools/olsp/check-limits.oil")
    listener = Source(root, "tools/olsp/listener.oil")
    m = Layout("ocheck+olsp")
    c.tables(m, single=True)
    # clear_request stops before the first summary descriptor, the current
    # span and the local span table. The summary descriptor must remain
    # zero in the ordinary stream, including when a body is reused.
    # In ordinary mode bind clears every readable slot, and header resets
    # the loan count even when a cached body skips the statement checker.
    # Both adapters enter strict mode through start_session. They restart
    # after each reply, before either adapter can use the selective reset.
    for adapter in (s, single, reuse, listener):
        calls = re.findall(r"\bdriver_options?\s*\(", adapter.code)
        require(len(calls) == (1 if adapter is s else 0) and not re.search(
                r"\b(?:set|inc|dec|put|put_cell)\s*\(\s*(?:1718784|1718788|171879[789]|195019[3-9])\b",
                adapter.code),
                f"{adapter.path}: review strict scratch reuse")
    require(re.search(r'\bif\s+equal\(arg\(first\),\s*"--checked"\)\s*\{\s*wrap_add\(first,\s*1\)\s*\}'
                      r'\s*else\s*\{\s*first\s*\}', single.clean),
            "ocheck: review strict session option")
    require(re.search(r'\blet\s+strict\s*=\s*argc\(\)\s*==\s*add\(option,\s*1\)\s*&&\s*'
                      r'\(equal\(arg\(option\),\s*"--strict-borrows"\)\s*\|\|\s*'
                      r'equal\(arg\(option\),\s*"--checked"\)\)\s*;', listener.clean),
            "olsp: review strict session option")
    c.source.expect("driver_option", "inc(1718784)")
    single.expect("stream_label", "let first = if show_stats() { 1 } else { 0 }")
    s.expect("start_session", "if strict { driver_options(option, false, false, false);"
             "set(NONSCALAR, 1) }; remember_runtime()")
    reuse.expect("compile_body", "if cell(NONSCALAR) != 0 { fresh_compile_body(limit) }")
    single.expect("single_source", "group_prefixes(cursor())", "check_declarations()")
    reuse.expect("check_declarations", "let supported = cell(119) == 0 && fold i in range(cell(97))",
                 "record_arity(record_slot(i)) != 0", "if supported { if compatible_program() { set(RETRY, cell(3)) };"
                 "set(OLD_FIRST, cursor()) } else { set(NONSCALAR, 1) }", "declarations(true)")
    image = m.packed("ELF", c.image, c.image_size)
    frame = s.number("request", "if size > # {")
    s.expect("request", f"packed_read(wrap_add({c.text}, pos),", "check_frame(size, strict)")
    s.expect("check_frame", "set(117, 1)", "set(3, wrap_add(size, 1))", f"packed_find({c.text}, size, 0)",
             "single_source(); if !strict { remember_program() }; check_report(); if strict { restart_check() }")
    # Include cell rounding of the reset span, including the sentinel.
    live = m.packed("request", c.text, ((frame + CELL) // CELL) * CELL, FRONTEND)
    retry = m.cells("retry length", reuse.constant("RETRY"))
    reused = m.cells("reused count", reuse.constant("REUSED"))
    other = m.cells("non-scalar flag", reuse.constant("NONSCALAR"))
    require(reused.start == retry.end and other.start == reused.end, "ocheck RETRY clear must cover 3 cells")
    require(reuse.constant("BODY_ROOT") == c.root, "ocheck: stale body frame root")
    for name in ("OLD_LENGTH", "OLD_SLOTS", "OLD_COUNT", "SPLICE", "SOURCE_CURSOR", "RESIZES", "OLD_FIRST"):
        m.cells(name, reuse.constant(name))
    old = reuse.constant("OLD_TEXT", r"\s*\*\s*8") * CELL
    m.packed("cached text", old, frame)
    require(f"constTEXT_SHIFT:u64=OLD_TEXT-{c.text};" in "".join(reuse.code.split()),
            "ocheck: cached text shift")
    # One token per source byte plus the builtins and EOF. Token IDs start at 1.
    m.cells("cached tokens", reuse.constant("OLD_TOKENS") + 1, frame + len(c.builtins) + 1)
    m.cells("cached declarations", reuse.constant("OLD_ROWS"), c.functions * 7)
    # Declaration indices are token IDs, including the builtin prefix.
    # A relocated row stores its start and end as two 21-bit token IDs.
    max_token = frame + len(c.builtins) + 1
    require(max_token < 2097152, "ocheck: relocated token index too wide")
    m.cells("cached source order", reuse.constant("SOURCE_ROWS") + 1, max_token)
    reuse.expect("compatible_program", "let first = cursor()", "cell(OLD_LENGTH) != 0 && first == cell(OLD_FIRST) &&"
                 f"cell(token(first)) == getn(OLD_TOKENS, first) && same_source({c.text}, pos(first))",
                 "compatible_row(cached_row(add(cell(29), i)))", "relocate_program(first)")
    reuse.expect("relocate_program", "put(SOURCE_ROWS, cell(row), row)", "set(SOURCE_CURSOR, first)",
                 "let row = getn(SOURCE_ROWS, old)",
                 "put(SOURCE_ROWS, old, start | mul(end, 2097152))",
                 "let bounds = getn(SOURCE_ROWS, cell(row))", "bounds % 2097152", "bounds / 2097152")
    reuse.expect("cached_row", "wrap_add(OLD_ROWS, wrap_mul(id, 7))")
    reuse.expect("remember_program", f"packed_copy(OLD_TEXT, {c.text}, sub(cell(3), 1))",
                 "let first = cell(OLD_FIRST)", "let count = add(sub(cell(4), first), 1)",
                 "packed_copy(mul(add(OLD_TOKENS, first), 8), mul(token(first), 8), mul(count, 8))")
    reuse.expect("reuse_body", "header()", f"end > {c.image_size} {{", "set(8, 0)")
    reuse.expect("compatible_row", "put(row, 6, 0)", "put(row, 6, 1)")
    # Both restart implementations preserve the initial 128 KiB. Pin the
    # address and length instructions, including the private string arena.
    require(re.search(r'ins\("bf00000210be08007e02[0-9a-f]+",\s*"4000a2d2010180d2c14fa0f2',
                      builder.clean), "ocheck: review changed restart span on x64/ARM64")
    preserved = 128 * 1024
    peer = m.cells("olsp peer", local.constant("PEER"))
    require(max(live.end, peer.end, retry.end) <= preserved <= reused.start,
            "ocheck: frame, PEER and RETRY must survive restart, counters must not")
    # Only transfer before the check or after emission. The listener can
    # reuse abandoned image bytes, beyond the diagnostic coordinate table.
    require(limits.constant("CHECK_LIMIT") == frame, "olsp: request limit differs from ocheck")
    require("constCHECK_REPLY_LIMIT:u64=CHECK_LIMIT*2+32768;" in "".join(limits.code.split()),
            "olsp: review capture bound")
    reply = frame * 2 + 32768
    chunk = limits.constant("CHECK_CHUNK")
    require(0 < chunk <= reply, "olsp: invalid transfer chunk")
    c.source.expect("diagnostic_checkpoint", f"add({c.image // CELL}, mul(off / 256, 4))")
    c.source.expect("index_locations", "range(add(cell(3), 255) / 256)", "let off = mul(i, 256)",
                    "let row = diagnostic_checkpoint(off)", "for k in range(4)")
    m.cells("cycle coordinates", c.image // CELL, (frame // 256 + 1) * 4, "transport")
    transfer = m.cells("olsp transfer", local.constant("TRANSFER"), reply, "transport")
    require(image.start <= transfer.start and transfer.end <= image.end,
            "olsp: transfer must fit in unused image")
    m.cells("olsp progress", local.constant("PROGRESS"), phases="order emit transport")
    require(min(area.start for area in m.regions.values()
                if area.name.startswith(("cached ", "OLD_", "olsp transfer", "olsp progress"))) >= preserved,
            "ocheck: cache and transfer cells must be discarded by restart")
    for name in ("first loan summary descriptor", "parser frames", "argument origins", "loan pairs"):
        require(m.regions[name].start >= preserved, f"olsp: restart must discard {name}")
    reset = f"clear_slots(0, if pending == 0 {{ {preserved // CELL} }} else {{ {c.text // CELL} }})"
    s.expect("main", "let option = if show_stats() { 1 } else { 0 }", "let label = stream_label()",
             "let strict = label != option", "let pending = cell(RETRY)", reset, "set(RETRY, 0)",
             "start_session(option, strict)", "if pending != 0 { check_frame(sub(pending, 1), strict);",
             "while request(strict) { clear_request() }")
    listener.expect("main", "let option = add(label, 2)", "let strict =", "let restarting = cell(117) != 0",
                    "let peer = if restarting { cell(PEER) }", "let pending = cell(RETRY)", "if restarting {",
                    "finish_capture(peer, pending != 0)", reset, "set(PEER, peer)", "set(RETRY, 0)",
                    "start_session(option, strict)", "if pending != 0 { check_one(peer, sub(pending, 1), strict) }",
                    f"packed_word({c.text})", "if size > CHECK_LIMIT {",
                    "receive(peer, size, false)", "check_one(peer, size, strict)")
    listener.expect("receive", "local_read(peer, TRANSFER, if left < CHECK_CHUNK { left } else { CHECK_CHUNK })",
                    f"packed_set(add(add({c.text}, pos), j)")
    listener.expect("check_one", "capture_begin(TRANSFER, CHECK_REPLY_LIMIT)",
                    "check_frame(n, strict); finish_capture(peer, false)",
                    "clear_request()")
    s.expect("diagnostic", "if cell(RETRY) != 0 { restart_check() }", "fresh_diagnostic(message, off)")
    s.expect("diagnostic_end", "if cell(117) == 1 { restart_check() }")
    listener.expect("finish_capture", "capture_end()", "if retry { if n != 0 { process_exit(2) } } else {",
                    "if left < CHECK_CHUNK { left } else { CHECK_CHUNK }",
                    "local_write(peer, add(TRANSFER, pos), count)")
    # The streaming checker counts emitted bytes and restores the header.
    # Function buckets roll back in reverse registration order.
    s.expect("code", f"if size > {c.capacity}", f"if end > {c.image_size}", "put_cell(1, end)")
    dest = s.number("remember_runtime", f"let header = packed_copy(wrap_mul(#, 8), 0, {c.names})")
    m.packed("saved header", dest * CELL, c.names, FRONTEND)
    s.expect("clear_request", "let d = fnbase(wrap_sub(last, i))", "let bucket = name_bucket(cell(d))",
             "put(bucket, 1, getn(d, 6))", "dec(bucket)", f"packed_copy(0, wrap_mul({dest}, 8), {c.names})")
    m.cells("response", reuse.constant("REPORT"), 256, FRONTEND)
    require("constREPORT_END:u64=REPORT+256;" in "".join(reuse.code.split()), "ocheck: report limit")
    s.expect("report_text", "bytes_to_cells(text, at, wrap_sub(REPORT_END, at))")
    s.expect("report_value", "if start > REPORT_END - 20")
    s.expect("check_report", "report_value(REPORT,", "write_cells(REPORT, sub(end, REPORT))")
    blank = s.number("clear_slots", "wrap_mul(#, 8), wrap_mul(count, 8)")
    chunk = s.number("clear_slots", "let j = wrap_mul(i, #)")
    s.expect("clear_slots", f"wrap_add(n, {chunk - 1}) / {chunk}",
             f"if left < {chunk} {{ left }} else {{ {chunk} }}")
    m.cells("zero source", blank, chunk, FRONTEND)
    check_reset(c, m, s)
    require(frame <= 64 * 1024, "ocheck: review frame budget")
    return m


def arrays(c, root):
    s = Source(root, "tools/oarray/main.oil")
    a = Source(root, "tools/oarray/arrays.oil")
    e = Source(root, "tools/oarray/emit.oil")
    m = Layout("oarray discovery")
    start = e.constant("Templates")
    stop = s.number("discover", "set(OutLimit, #)")
    limit = s.number("discover", "sub(cell(4), first) <= #,")
    # Edits are enabled only after the user token limit is checked. Bound
    # generated tokens by one per template byte, even for malformed input.
    s.expect("discover", "lex()", f"sub(cell(4), first) <= {limit},", "set(117, 1)", "render(first)")
    bound = len(c.builtins) + (stop - start) + limit + 1
    require(bound <= c.tokens, "oarray discovery exceeds token budget")
    c.tables(m, single=True, token_limit=bound)
    m.packed("input", c.text, c.limit + 1, FRONTEND + " render")
    m.packed("array templates", start, stop - start)
    m.packed("discovery image", c.image, c.image_size)
    live = "order emit render"
    m.cells("read prefixes", a.number("read_slot", "add(#, t)") + 1, bound, live)
    m.cells("token edits", a.number("edit_slot", "add(#, t)") + 1, bound, live)
    # Record arrays use two cells per shape, indexed beyond all scalar,
    # option and boxed templates. IDs share the nine-bit edit payload.
    scale = a.constant("OpScale")
    records = c.source.number("nominal_declaration", "require(cell(97) < #,")
    shapes = a.constant("ShapeCount") + 4 + records
    code = "".join(a.code.split())
    require(scale == 512 and shapes <= scale and "constSignedPayload:u64=ShapeCount;" in code
            and "constTemplateCount:u64=ShapeCount+4;" in code
            and "constEndScale:u64=OpScale*32;" in code, "oarray: shape or edit bit width")
    m.cells("record shapes", a.number("shape_row", "add(#, mul(shape, 2))"), shapes * 2, live)
    frames = (m.regions["parser frames"].end - m.regions["parser frames"].start) // (16 * CELL)
    m.cells("expression starts", a.number("expression_start", f"add(#, sub(cell(8), {c.root}) / 16)"),
            frames, live)
    ops = a.constant("ReadRecord") + c.source.number("record_declaration", "require(n < #,")
    require(a.constant("RemoveIndex") <= ops <= 32, "oarray: invalid op width")
    m.cells("used shapes", a.number("used_slot", "add(#, add(mul(OpScale, op), shape))"),
            ops * scale, live)
    slots = c.source.number("bind", "if add(index, type_width(t)) > # {")
    m.cells("constant aliases", a.number("alias_slot", "add(#, mul(i, 2))"), slots * 2, live)
    for name in ("FirstBox", "RecordShapes", "UserLimit"):
        m.cells(name, a.constant(name), 1, live)
    for name in ("OutPos", "OutLimit", "CopiedTo"):
        m.cells(name, e.constant(name), 1, "order emit render")
    m.cells("recheck flag", s.constant("Rechecking"), 1, "order emit recheck")
    # No edits survive the reset. The second lexer can fill the token table.
    m.cells("recheck tokens", c.token_base + 1, c.tokens, "recheck")
    s.expect("stop", "len(message) < 1024", "put(4155000, i,", "put(4155000, add(len(label), i),")
    require('let label = "lowered Oil: ";' in s.clean, "review oarray diagnostic label length")
    m.cells("lowering diagnostic", 4155000, 1023 + len("lowered Oil: "), "recheck")
    s.expect("clear", "if left < 20000 { left } else { 20000 }", "mul(4131000, 8), mul(n, 8)")
    m.cells("zero source", 4131000, 20000, "order emit render")
    s.expect("recheck", f"packed_copy({c.text}, Output, n)", f"packed_set(add({c.text}, n), 0)",
             f"clear(0, {c.text // CELL})", "clear(530000, 4131000)",
             f"clear(4151000, {WORKSPACE // CELL})", "set(Rechecking, 1)", "single_source()")
    output = e.constant("Output")
    length = e.number("render", "set(OutLimit, add(Output, #))")
    require(c.image <= output and output + length <= c.image + c.image_size and length <= c.limit,
            "oarray rendered source must fit dead image and recheck input")
    m.packed("lowered source", output, length, "render")
    return m


def check(root=ROOT):
    c = Compiler(root)
    for path in ["tools/ocheck/prepare.oil", "targets/macos/prepare.oil"]:
        prep = Source(root, path)
        if path.startswith("tools"):
            prep.expect("main", "put_cell(2, 1024)", "while cell(2) < 1049600", "if end >= 1049600")
            prep.expect("main", "include(1024, paths)", "include(prefixes, imports)", "include(bodies, driver)")
        else:
            prep.expect("read_source", "file_read(path, 1024, 1048576)")
            prep.expect("main", "include_declarations(1024, elf)", "include_declarations(declarations, driver)")
        require(len(c.source.raw.encode()) < 1048576, f"{path}: compiler source too large")
    for path in ["targets/macos/runtime.oil", "targets/macos/stat.oil", "targets/macos/redirect.oil",
                 "targets/macos/literals.oil", "targets/macos-x64/runtime.oil", "targets/macos-x64/x64.oil",
                 "tools/ocheck/single.oil", "tools/ocheck/builder.oil"]:
        capacity = min(c.capacity, c.strict_capacity) if path.startswith("targets/") else c.capacity
        require(Source(root, path).templates() <= capacity, f"{path}: template exceeds decoder capacity")
    arm = mac(c, root, True)
    layouts = [linux(c), arm, mac(c, root, False), stream(c, root), arrays(c, root)]
    return layouts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", action="store_true", help="show half-open byte ranges and lifetimes")
    args = parser.parse_args()
    try:
        layouts = check()
    except (LayoutError, OSError) as exc:
        sys.exit(f"layout error: {exc}")
    for m in layouts:
        print(f"{m.target}: {len(m.regions)} regions")
        if args.list:
            for r in sorted(m.regions.values(), key=lambda r: r.start):
                print(f"  {str(r):56} {' '.join(sorted(r.phases))}")


if __name__ == "__main__":
    main()
