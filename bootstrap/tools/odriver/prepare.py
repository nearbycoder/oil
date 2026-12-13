"""Join trusted Oil sources at build time. Never read project inputs here."""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


def sources(directory, names):
    return "\n".join(read(f"tools/{directory}/{name}.oil") for name in names.split())


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"expected one occurrence of {old!r}")
    return source.replace(old, new)


def remove(source, first, after):
    begin = source.index("\nfn " + first + "(")
    end = source.index("\nfn " + after + "(", begin)
    return source[:begin] + source[end:]


def before(source, name):
    return source[:source.index("\nfn " + name + "(")]


def component(directory, name, source):
    # Each tool owns one file. Oil's private functions isolate names such as
    # token(), set() and scan() without rewriting calls or string literals.
    source = re.sub(r"^(?:export )?fn ", "private fn ", source, flags=re.M)
    adapter = read(f"tools/odriver/{name}.oil")
    (directory / f"{name}.oil").write_text(source + "\n" + adapter, encoding="utf-8")


def prepare(directory):
    oil = read("oil.oil")
    runtime = "fn runtime() -> unit needs { native, args, stdout } {\n"
    builder = replace_once(oil, runtime, runtime + "    odriver_add_launcher();\n")
    (directory / "builder.oil").write_text(builder, encoding="utf-8")

    # Keep module boundaries, diagnostics, model validation and both emitters.
    # Eliminate the filesystem loader altogether. The adapter consumes only
    # opack's resolved order, with no opportunity to discover another file.
    compiler = before(oil, "main")
    compiler = remove(compiler, "module_arg", "diagnostic_location")
    compiler = remove(compiler, "module_bucket", "module_prefix")
    compiler = remove(compiler, "visit_module", "attempt_body")
    compiler = remove(compiler, "driver_option", "write_span")
    compiler = before(compiler, "map_word")
    component(directory, "compiler", compiler)

    pack = read("lib/ascii.oil") + "\n" + read("targets/macos/sha256.oil")
    pack += "\n" + sources("opack", "manifest order imports")
    pack += "\n" + before(sources("opack", "main"), "snapshot")
    # Track the active owner for diagnostics and the high-water mark of
    # file_read's unpacked scratch for reuse by the next component.
    pack = replace_once(pack, "let path = text(source_token(id));",
                        "set(23, id);\n        let path = text(source_token(id));")
    pack = replace_once(pack, "let start = wrap_add(4194304, cell(16));",
                        "if n > cell(24) { set(24, n) };\n"
                        "        let start = wrap_add(4194304, cell(16));")
    pack = replace_once(pack, "let child = next_import(id);",
                        "set(23, id);\n            let child = next_import(id);")
    pack = pack.replace('note("opack: ");', "package_prefix();")
    pack = pack.replace('note("opack:', 'note("odriver:')
    # opack uses validated lengths for these copies and exits after emitting
    # diagnostics. Explicitly mark those discards for --must-use.
    pack = re.sub(r"let (\w+) = (bytes_to_cells|write_error)\(",
                  r"let _discard_\1 = \2(", pack)
    component(directory, "pack", pack)

    # layout's constants must precede every function in this file.
    component(directory, "format", sources("ofmt", "layout io lex groups"))
    doc = read("lib/utf8/codec.oil") + "\n" + read("lib/utf8/packed.oil")
    doc += "\n" + before(sources("oindex", "scan"), "inputs")
    doc += "\n" + sources("oindex", "declarations links query buffer json")
    doc += "\n" + sources("odoc", "search options comments render markdown")
    doc = doc.replace("arg(wrap_add(cell(6), i))", "driver_path(wrap_add(i, 1))")
    component(directory, "doc", doc)


if __name__ == "__main__":
    prepare(Path(sys.argv[1]))
