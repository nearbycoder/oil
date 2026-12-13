"""Assemble trusted sources for omac. Project files are read only by Oil."""
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "odriver"))
from prepare import before, read, remove, replace_once, sources


def private(source):
    # Keep opack's and the compiler's helper names local to each file.
    return re.sub(r"^(?:export )?fn ", "private fn ", source, flags=re.M)


def package():
    source = read("lib/ascii.oil") + "\n" + sources("opack", "manifest order imports")
    source += "\n" + before(sources("opack", "main"), "snapshot")
    # odriver's shared snapshot adapter tracks the current package and
    # clears the largest file's staging space before compiler initialization.
    for marker in ("let path = text(source_token(id));", "let child = next_import(id);"):
        source = replace_once(source, marker, "set(23, id);\n        " + marker)
    marker = "let start = wrap_add(4194304, cell(16));"
    source = replace_once(source, marker, "if n > cell(24) { set(24, n) };\n        " + marker)
    source = source.replace('note("opack: ");', "package_prefix();")
    source = re.sub(r"let (\w+) = (bytes_to_cells|write_error)\(",
                    r"let _discard_\1 = \2(", source)
    return (private(source).replace('note("opack:', 'note("omac:') + "\n" +
            read("tools/odriver/pack.oil").replace('note("odriver:', 'note("omac:'))


def compiler(tmp):
    # prepare.oil selects the same declarations and size guards as the seed.
    # Remove all filesystem module lookup. Only opack's verified snapshot
    # enters the checker, including the original file and import boundaries.
    first = (tmp / "before.oil").read_text(encoding="utf-8")
    first = remove(first, "module_arg", "diagnostic_location")
    last = (tmp / "after.oil").read_text(encoding="utf-8")
    last = remove(last, "module_bucket", "module_prefix")
    last = remove(last, "visit_module", "attempt_body")
    last = before(last, "driver_option")
    mac = "targets/macos/"
    parts = [first, read(mac + "literals.oil"), last]
    parts.extend(read(mac + name + ".oil") for name in ("image", "stat", "redirect", "runtime"))
    parts.append(before(read(mac + "macho.oil"), "darwin_compile"))
    # Test source generation shares the bounded scratch writers and the
    # checked descriptor walk. No model driver or Linux emitter is included.
    shared = read("oil.oil")
    parts.append(shared[shared.index("\nfn sim_byte("):shared.index("\nfn sim_number(")])
    adapter = read("tools/odriver/compiler.oil")
    parts.append(replace_once(adapter[:adapter.index("\nprivate fn finish_image(")],
                              "write(pc());", "write(mach_pos());"))
    # Keep driver flags, module IDs and the high scratch transfer in sync.
    init = adapter[adapter.index("    set(26, 1);"):adapter.index("    elf();")]
    body = replace_once(read("tools/omac/compiler.oil"), "    // Initialize snapshot.\n", init)
    return private("\n".join(parts)) + "\n" + body


def starter():
    source = before(read("tools/odriver/new.oil"), "driver_new")
    source = source.replace('write_error("odriver: ', 'write_error("omac: ')
    source = replace_once(source, "odriver_mkdir(path)", "omac_mkdir(path)")
    source += """
fn driver_new(dir: bytes, template: bytes) -> unit needs { native, fs, stderr } {
    if len(dir) == 0 || len(dir) > 4064 { abort_new("invalid project directory", "") };
    make_directory(dir);
    make_directory(path_in(dir, "src"));
    if equal(template, "cli") { install_cli(dir) } else { install_peek(dir) }
}
"""
    cli = {
        "Oil.pack": "root app\npackage app\n  source src/main.oil\n",
        "src/main.oil": read("tools/odriver/templates/cli.oil").replace("odriver run", "omac run"),
    }
    peek = {name: read("tools/omac/peek/" + name)
            for name in ("Oil.pack", "src/input.oil", "src/main.oil")}
    for template, files in [("cli", cli), ("peek", peek)]:
        files["Oil.lock"] = "".join(f"{hashlib.sha256(text.encode()).hexdigest()}  {name}\n"
                                    for name, text in files.items())
        if template == "peek" and files["Oil.lock"] != read("tools/omac/peek/Oil.lock"):
            raise ValueError("stale Peek example lock")
        source += f"\nprivate fn install_{template}(dir: bytes) -> unit needs {{ native, fs, stderr }} {{\n"
        for path, text in files.items():
            source += f'    stage_text(0, {json.dumps(text, ensure_ascii=False)});\n'
            source += f'    publish(dir, "{path}", {len(text.encode())});\n'
        source += "}\n"
    return source


def builder_runtime(cross):
    if cross:
        # A Linux host only needs odriver's exclusive mkdir for new.
        launcher = read("tools/odriver/launcher.oil")
        start = launcher.index('    builtin("odriver_mkdir",')
        mkdir = launcher[start:launcher.index(";", start) + 1]
        marker = "fn runtime() -> unit needs { native, args, stdout } {\n"
        return replace_once(read("oil.oil"), marker,
                            marker + mkdir.replace("odriver_mkdir", "omac_mkdir") + "\n")
    return replace_once(read("targets/macos/runtime.oil"), "    darwin_entry();",
                        "    darwin_entry();\n    omac_register();")


def assemble(tmp, cross=False):
    module = "cross" if cross else "native"
    for name, contents in [
        ("builder-runtime", builder_runtime(cross)),
        ("pack", package()),
        ("snapshot", before(read("tools/odriver/main.oil"), "main")),
        ("compiler", compiler(tmp)),
        ("entry", starter() + "\n" + read(f"tools/omac/{module}.oil")),
    ]:
        with (tmp / (name + ".oil")).open("x", encoding="utf-8") as stream:
            stream.write(contents)


if __name__ == "__main__":
    assemble(Path(sys.argv[1]), sys.argv[2:] == ["--cross"])
