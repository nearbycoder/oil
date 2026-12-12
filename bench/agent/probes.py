"""Print the observed outcomes of selected agent review probes on Linux x64."""
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SEED = ROOT / "bootstrap/seeds/oil-linux-x64"
REFERENCE = ROOT / "target/release/oil"
PROJECT = ROOT / "bootstrap/tools/oproject/oproject"


def run(directory, *args, data=b""):
    return subprocess.run(args, cwd=directory, input=data, capture_output=True, timeout=5)


def probe(directory, compiler, source, *flags):
    (directory / "main.oil").write_text(source)
    result = run(directory, compiler, "check", "main.oil", "--json", *flags)
    report = json.loads(result.stdout)
    return {"status": result.returncode, "diagnostics": report["diagnostics"]}


def execute(directory, name, data=b"", libraries=()):
    run(directory, SEED, "build", *libraries, "main.oil", "-o", name).check_returncode()
    result = run(directory, directory / name, data=data)
    result.check_returncode()
    return result.stdout.decode().strip()


def reference_calls(tmp):
    result = run(tmp, REFERENCE, "describe")
    result.check_returncode()
    description = json.loads(result.stdout)
    if description["profile"] != "reference" or description["guide"] != (ROOT / "llms-reference.txt").read_text():
        raise ValueError("unexpected reference profile")
    scalars = {"bool", "u64", "bytes"}
    accepted, rejected = [], []
    for row in description["builtins"]:
        if set(row["args"]) - scalars or row["returns"] not in scalars | {"result"}:
            continue
        params = ",".join(f"p{i}:{t}" for i, t in enumerate(row["args"]))
        args = ",".join(f"p{i}" for i in range(len(row["args"])))
        effects = " needs {" + ",".join(row["needs"]) + "}" if row["needs"] else ""
        source = (f'fn test_call({params})->{row["returns"]}{effects}'
                  f'{{{row["name"]}({args})}} fn main()->unit{{}}')
        report = probe(tmp, REFERENCE, source)
        if report["status"]:
            raise ValueError((source, report))
        report = probe(tmp, SEED, source)
        (rejected if report["status"] else accepted).append(row["name"])
    return {"accepted_by_both": accepted, "reference_only": rejected}


def collect(tmp):
    out = {"reference_calls": reference_calls(tmp)}
    for tool in [SEED, REFERENCE]:
        calls = "fn limit(n:u64,flag:bool)->u64{n}\nfn main()->unit { let n=limit"
        (tmp / "price.oil").write_text("fn price(x:u64)->u64{x")
        out[tool.name] = {key: probe(tmp, tool, source) for key, source in {
            "missing": calls + "(5); }",
            "wrong": calls + '(5,"yes"); }',
            "unicode": 'fn main()->unit { let s="😀é"; let x=missing; }',
            "boundary": 'use price;\nfn main()->unit needs{stdout}{print(price(5))}',
        }.items()}

    out["call_detail"] = {
        "missing": probe(tmp, SEED, calls + "(5); }", "--detail"),
        "wrong": probe(tmp, SEED, calls + '(5,"yes"); }', "--detail"),
    }

    app = ROOT / "bootstrap/examples/telemetry"
    (tmp / "main.oil").write_bytes((app / "main.oil").read_bytes())
    original = (app / "events.oil").read_text()
    fields = "time: u64, elapsed: u64"
    changed = original.replace(fields, "elapsed: u64, time: u64", 1)
    if changed == original:
        raise ValueError("update telemetry fixture")
    positional = changed.replace("Sample(time: time, elapsed: elapsed, success: success)",
                                 "Sample(time, elapsed, success)")
    if positional == changed:
        raise ValueError("update labeled constructor fixture")
    for label, text in [("original", original), ("reordered", changed),
                        ("reordered_positional", positional)]:
        (tmp / "events.oil").write_text(text)
        out[label] = execute(tmp, label, b"R,100,14,1\nH,101\n")

    for label, source in {
        "alias": """fn main()->unit needs{native,stdout}{
            let s=packed_slice(0,1); borrow v=s;
            match slice_get(v,0){ok(n){print(n)}err(e){print(e)}};
            let changed=slice_put(s,0,42);
            match slice_get(v,0){ok(n){print(n)}err(e){print(e)}}
        }""",
        "dropped": """fn main()->unit needs{native,stdout}{
            let failed=slice_put(packed_slice(0,1),0,256); print("saved")
        }""",
    }.items():
        (tmp / "main.oil").write_text(source)
        out[label] = execute(tmp, label)

    (tmp / "main.oil").write_text("""fn update(t:u64,h:u64)->result needs{native}{
        let w=try own_borrow_mut(t,h);
        let written=try own_set(t,w,1,42);
        own_end(t,w)
    }
    fn report(r:result)->unit needs{stdout}{
        match r{ok(n){write("ok ");print(n)}err(e){write("err ");print(e)}}
    }
    fn demo()->result needs{native,stdout}{
        let t=try own_new(0,17,2);
        let h=try own_alloc(t,1);
        report(update(t,h));
        own_release(t,h)
    }
    fn main()->unit needs{native,stdout}{report(demo())}""")
    owned = ROOT / "bootstrap/lib/owned"
    out["early_return"] = execute(tmp, "owner", libraries=[owned / "table.oil", owned / "owner.oil"])

    source = tmp / "main.oil"
    text = source.read_text().replace("let written=try own_set(t,w,1,42);\n        own_end(t,w)",
                                     "own_finish(t,w,own_set(t,w,1,42))")
    if "own_finish" not in text:
        raise ValueError("update loan fixture")
    source.write_text(text)
    out["finished"] = execute(tmp, "finished", libraries=[owned / "table.oil", owned / "owner.oil"])

    project = shutil.copytree(ROOT / "bootstrap/examples/project", tmp / "project")
    main = project / "src/main.oil"
    for label in ("discovered", "renamed"):
        if label == "renamed":
            text = main.read_text()
            if "test_remaining(" not in text:
                raise ValueError("update project fixture")
            main.write_text(text.replace("test_remaining(", "remaining("))
            lock = run(tmp, PROJECT, "lock", project)
            lock.check_returncode()
            (project / "Oil.lock").write_bytes(lock.stdout)
        tests = run(tmp, PROJECT, "test", project, "--timeout", "2")
        tests.check_returncode()
        out[label] = [t["name"] for t in json.loads(tests.stdout)["suite"]["tests"]]
        if label == "discovered":
            (tmp / "before.json").write_bytes(tests.stdout)
    guarded = run(tmp, PROJECT, "test", project, "--timeout", "2", "--baseline", "before.json")
    out["guarded"] = {"status": guarded.returncode, "baseline": json.loads(guarded.stdout)["baseline"]}
    return out


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as scratch:
        print(json.dumps(collect(Path(scratch)), indent=2, ensure_ascii=False))
