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

# The only occurrence of Box's parameter in a field is inside option<T>.
# Keep its file-local position separate from both the combined offset and
# the same name in the preceding file. Compact locals close with >=.
with tempfile.TemporaryDirectory() as folder:
    files = [Path(folder, name) for name in ("other.oil", "boxes.oil")]
    other = b"record Other<T>(value:T);"
    boxes = Path("tools/oindex/examples/optional-box.oil").read_bytes()
    boxes = boxes.replace(b"> = ", b">=").replace(b"option<T>", b"option < // T\n T >")
    files[0].write_bytes(other)
    files[1].write_bytes(boxes)
    doc = query(index, "--arguments", *files)
    _, box, count, enable, show, main = doc["declarations"]
    assert position(box["fields"][0]["location"]) == (1, 1, 15)
    assert not any(edge["from"] == box["id"] for edge in query(index, "--graph", *files)["edges"])
    payload, = box["calls"]
    assert (payload["kind"], payload["name"], payload["target"]) == ("typeParameter", "T", box["id"])
    loc = payload["location"]
    assert position(loc) == (1, 2, 2) and loc["byte"] == boxes.index(b"T >")
    assert loc["combinedByte"] == len(other) + 1 + loc["byte"]
    hit = query(index, "--position", *position(loc), *files)
    assert hit["cursor"]["kind"] == "reference" and hit["declarations"][0]["id"] == box["id"]
    result = run(rewrite, "--rename-position", *position(loc), "Value", *files)
    renamed = boxes.replace(b"Box<T>", b"Box<Value>").replace(b"T >", b"Value >")
    assert result.split(b"\0")[1:-2:2] == [other, renamed]

    # Each update has its own label and base. All three instantiations
    # share one field, distinct from Count.item and the some(item) binding.
    combined = other + b"\n" + boxes
    outer, inner = [s for s in enable["calls"] if s["kind"] == "call"]
    assert [combined[a:b] for a, b in outer["arguments"]] == [b"item: some(true)", b"..Box(item: old.item, ..old)"]
    assert [combined[a:b] for a, b in inner["arguments"]] == [b"item: old.item", b"..old"]
    assert [s["kind"] for s in main["calls"] if s["target"] == box["id"]] == [
        "type", "call", "field", "type", "call", "type", "call"]
    refs = [s for row in (enable, show, main) for s in row["calls"] if s["kind"] == "field"]
    owners = [box, box, box, count, box, box, box, count, box]
    assert [(s["name"], s["target"]) for s in refs] == [("item", owner["id"]) for owner in owners]
    plan = query(index, "--rename-position", *position(refs[1]["location"]), "value", *files)["rename"]
    assert plan["kind"] == "field"
    assert [e["location"] for e in plan["edits"]] == [
        box["fields"][0]["location"], *(s["location"] for s in refs if s["target"] == box["id"])]

print("Verified concrete and generic optional fields, nested overrides and atomic rewrites")
