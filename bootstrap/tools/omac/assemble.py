"""Assemble trusted sources for omac. Project files are read only by Oil."""
import hashlib
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "odriver"))
sys.path.insert(0, str(HERE.parents[1] / "targets/macos/appkit"))
import bindings
from prepare import before, read, remove, replace_once, sources

TEMPLATE = HERE / "mac-app"
APPKIT = HERE.parents[1] / "targets/macos/appkit"


def text(value):
    return json.dumps(value, ensure_ascii=False)


def locked(files, target):
    name = target + ".pack"
    sources = [name] + [line.split()[1] for line in files[name].splitlines()
                        if line.startswith("  source ")]
    files[target + ".lock"] = "".join(
        f"{hashlib.sha256(files[path].encode()).hexdigest()}  {path}\n" for path in sources)


def install(name, files):
    body = [f"private fn install_{name}(dir: bytes) -> unit needs {{ native, fs, stderr }} {{"]
    for path, contents in files.items():
        body.append(f"    stage_text(0, {text(contents)});")
        body.append(f'    publish(dir, "{path}", {len(contents.encode())});')
    return "\n".join(body + ["}"]) + "\n"


def mac_starter():
    def load(path):
        return (TEMPLATE / path).read_text(encoding="utf-8")

    common = {path: load(path) for path in (
        "Oil.pack", "src/timer.oil", "src/main.oil", "mac/window.oil", "Info.plist",
        "AppIcon.icon/icon.json", "AppIcon.icon/Assets/Dial.svg", "START.md")}
    common[".gitignore"] = load("gitignore")
    common[".gitattributes"] = load("gitattributes")
    locked(common, "Oil")
    result = install("mac", common)
    for crude in (False, True):
        files = dict(common)
        files["App.pack"] = load("crude/App.pack" if crude else "App.pack")
        files["mac/progress.oil"] = load("crude/progress.oil" if crude else "mac/progress.oil")
        if crude:
            # Crude 0e61360fae4a4cb845b005137bd0601c4970cc6f, vendored for offline use.
            for path, sha in (
                ("surface.oil", "7807a385da19fa09ca7dd95391924fde39ca08c6aa3185c7368797b3dd9906cd"),
                ("LICENSE.txt", "e871d1f857e39b5d41c117583232c7863cd007be45dc8ef7ad53bf14c6711d6e"),
            ):
                value = load("crude/" + path)
                if hashlib.sha256(value.encode()).hexdigest() != sha:
                    raise ValueError("unexpected Crude source or license at " + path)
                files["vendor/crude/" + path] = value
        extra = {k: v for k, v in files.items() if k not in common}
        kind = "crude" if crude else "controls"
        result += install(kind, extra)
        for menu in (False, True):
            files["mac/accessories.oil"] = load("menu.oil" if menu else "mac/accessories.oil")
            locked(files, "App")
            name = kind + ("_menu" if menu else "_plain")
            result += install(name, {"App.lock": files["App.lock"]})
    result += install("menu", {"mac/accessories.oil": load("menu.oil")})
    result += install("plain", {"mac/accessories.oil": load("mac/accessories.oil")})
    return result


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
    # App.pack is a second, independently locked target in the same root.
    # Keep the headless Oil.pack consumable by the other drivers.
    pack = read("tools/odriver/pack.oil").replace('note("odriver:', 'note("omac:')
    pack = pack.replace('"Oil.pack"', "manifest").replace('"Oil.lock"', "pin")
    pack = replace_once(pack, 'dev: bool)', 'dev: bool, app: bool)')
    pack = replace_once(pack, "    project_dir(dir);", """    project_dir(dir);
    set(27, if app { 1 } else { 0 });
    let manifest = if app { "App.pack" } else { "Oil.pack" };
    let pin = if app { "App.lock" } else { "Oil.lock" };""")
    # Slot 27 is free until transfer clears the resolver. Select the
    # diagnostic as well as the file, including inside opack's helpers.
    source = private(source).replace('note("opack:', 'note("omac:') + "\n" + pack
    return re.sub(r'"[^"\n]*Oil\.(?:pack|lock)[^"\n]*"',
                  lambda m: 'if cell(27) == 1 { ' + m[0].replace("Oil.", "App.") +
                            ' } else { ' + m[0] + ' }', source)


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
    # Reuse the Darwin image writer. A relocatable object is a data
    # file (mode 2), a linked executable uses mode 1.
    image = replace_once(read(mac + "image.oil"), "save_image(path: bytes)",
                         "save_image(path: bytes, mode: u64)")
    parts.append(replace_once(image, "redirect(path, 1)", "redirect(path, mode)"))
    parts.extend(read(mac + name + ".oil") for name in ("stat", "redirect", "runtime"))
    parts.append(before(read(mac + "macho.oil"), "darwin_compile"))
    parts.extend((read(mac + "object.oil"), bindings.compiler()))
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
fn driver_new(dir: bytes, template: bytes, crude: bool, menu: bool) -> unit needs { native, fs, stderr } {
    if len(dir) == 0 || len(dir) > 4064 { abort_new("invalid project directory", "") };
    make_directory(dir);
    make_directory(path_in(dir, "src"));
    if equal(template, "mac-app") {
        make_directory(path_in(dir, "mac"));
        make_directory(path_in(dir, "AppIcon.icon"));
        make_directory(path_in(dir, "AppIcon.icon/Assets"));
        install_mac(dir);
        if menu { install_menu(dir) } else { install_plain(dir) };
        if crude {
            make_directory(path_in(dir, "vendor"));
            make_directory(path_in(dir, "vendor/crude"));
            install_crude(dir);
            if menu { install_crude_menu(dir) } else { install_crude_plain(dir) }
        } else {
            install_controls(dir);
            if menu { install_controls_menu(dir) } else { install_controls_plain(dir) }
        }
    } else { if equal(template, "cli") { install_cli(dir) } else { install_peek(dir) } }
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
        source += install(template, files)
    return source + mac_starter()


def sdk(cross):
    host = bindings.header() + "".join((APPKIT / name).read_text(encoding="utf-8")
                                       for name in ("runtime.m", "profile.m"))
    result = 'fn omac_runtime() -> unit needs { stdout } { write(' + text(host) + ') }\n'
    result += 'fn omac_api() -> unit needs { stdout } { print(' + text(bindings.manifest()) + ') }\n'
    if not cross:
        helper = (HERE / "app.py").read_text(encoding="utf-8")
        result += "private fn app_tools() -> bytes { " + text(helper) + " }\n"
    return result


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
        ("entry", starter() + "\n" + sdk(cross) + read(f"tools/omac/{module}.oil")),
    ]:
        with (tmp / (name + ".oil")).open("x", encoding="utf-8") as stream:
            stream.write(contents)


if __name__ == "__main__":
    assemble(Path(sys.argv[1]), sys.argv[2:] == ["--cross"])
