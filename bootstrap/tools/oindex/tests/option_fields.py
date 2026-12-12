"""Follow an optional field through nested updates and a two-file rewrite."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

index, context, rewrite, compiler, *runner = sys.argv[1:]


def run(tool, *args, status=0):
    proc = subprocess.run([*runner, tool, *map(str, args)], capture_output=True, timeout=15)
    assert proc.returncode == status and not proc.stderr, (args, proc.returncode, proc.stdout[:500])
    return proc.stdout


def query(tool, *args):
    doc = json.loads(run(tool, *args))
    assert doc["ok"], doc
    return doc


def position(loc):
    return loc["file"], loc["line"], loc["column"]


# Only the occurrences marked with @ belong to Parcel. Both constructors
# override note. The payload bindings, Other.note and the string stay put.
definitions = b"""const CODE:u64=7;
record Parcel(@note: option <bytes>, code:u8, paid:option<bool>, delta:i64);
record Other(note:option<bytes>);
enum Shipment{Ready(Parcel),Other(Other)}"""
application = b"""fn read(input:result<Shipment,Shipment>)->option<bytes>{
    let event=match input{ok(e){e}err(e){e}};
    match event{
        Shipment.Ready(p) if match p.paid{some(on){on}none{false}}{
            Parcel(@note:match p.@note{some(note){some(note)}none{none}},
                   ..Parcel(@note:none,..p)).@note
        }
        Shipment.Ready(p){p.@note}
        Shipment.Other(o){o.note}
    }
}
fn main()->unit needs{stdout}{
    let p=Parcel(some("note"),CODE,some(true),-2);
    match read(ok(Shipment.Ready(p))){some(note){print(note)}none{print("-")}}
}"""
originals = [s.replace(b"@", b"") for s in (definitions, application)]
expected = [s.replace(b"@note", b"message") for s in (definitions, application)]

with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    files = [root / "types.oil", root / "main.oil"]
    for path, data in zip(files, originals):
        path.write_bytes(data)

    doc = query(index, "--calls", "--arguments", *files)
    code, parcel, other, shipment, read, main = doc["declarations"]
    assert [f["type"] for f in parcel["fields"]] == ["option<bytes>", "u8", "option<bool>", "i64"]
    assert [(c["name"], c["target"]) for c in shipment["calls"]] == [("Parcel", 1), ("Other", 2)]
    assert main["calls"][1]["kind"] == "const" and main["calls"][1]["target"] == code["id"]
    assert len(main["calls"][0]["arguments"]) == 4
    constructors = [c for c in read["calls"] if c["kind"] == "call"]
    assert [len(c["arguments"]) for c in constructors] == [2, 2]
    combined = b"\n".join(originals)
    a, b = constructors[0]["arguments"][1]
    assert combined[a:b] == b"..Parcel(note:none,..p)"

    caller, = query(index, "--refs", "note", *files)["declarations"]
    refs = caller["calls"]
    assert [s["target"] for s in refs] == [parcel["id"]] * 5 + [other["id"]]
    assert all(s["kind"] == "field" for s in refs)
    locations = [parcel["fields"][0]["location"], *(s["location"] for s in refs[:-1])]
    for loc in locations:
        hit = query(index, "--position", *position(loc), *files)
        assert hit["declarations"][0]["id"] == parcel["id"]
        plan = query(index, "--rename-position", *position(loc), "message", *files)["rename"]
        assert plan["kind"] == "field" and [e["location"] for e in plan["edits"]] == locations
    nested = position(locations[3])
    impact = query(context, "--impact", "--position", *nested, *files)
    assert [d["name"] for d in impact["declarations"]] == ["Parcel", "Shipment", "read", "main"]

    result = run(rewrite, "--rename-position", *nested, "message", *files)
    assert result.split(b"\0") == [bytes(files[0]), expected[0], bytes(files[1]), expected[1], b"", b""]
    assert [path.read_bytes() for path in files] == originals
    images = []
    for version, sources in enumerate((originals, expected)):
        for path, data in zip(files, sources):
            path.write_bytes(data)
        image = root / f"program-{version}"
        run(compiler, "build", *files, "-o", image)
        assert run(image) == b"note\n"
        images.append(image.read_bytes())
    assert images[0] == images[1]

    # An existing field, a duplicate outer override or an unknown label
    # that would become valid must fail before any binary output is emitted.
    files[0].write_bytes(originals[0])
    for new, extra in [("paid", b""), ("message", b"note:none,"), ("message", b"message:none,")]:
        draft = originals[1].replace(b"..Parcel", extra + b"..Parcel")
        files[1].write_bytes(draft)
        for tool in (index, rewrite):
            error = json.loads(run(tool, "--rename-position", *position(locations[0]), new, *files, status=2))
            assert error["error"]["code"] == "rename_conflict" and "rename" not in error, error
        assert [path.read_bytes() for path in files] == [originals[0], draft]

print("Verified optional field references, nested overrides and atomic rewrites")
