"""Build both Linux targets, check Oil rows and optionally run private socket-only servers."""
import json
import os
import select
from pathlib import Path
import subprocess
import sys
import tempfile

TOOL = Path(__file__).resolve().parents[1]
WEB = TOOL.parents[1] / "lib/web"
sys.path.insert(0, str(WEB / "tests"))
from verify import RUNNERS, build
import sql

COMMON = [WEB.parent / "http/core.oil", WEB / "sql.oil", WEB / "postgres.oil", WEB / "mysql.oil"]


def generate(work, name, manifest, reject=False):
    source, output = work / (name + ".json"), work / name
    source.write_text(manifest if isinstance(manifest, str) else json.dumps(manifest), encoding="utf8")
    proc = subprocess.run([TOOL / "oschema", source, "-o", output], capture_output=True, timeout=10)
    if reject:
        assert proc.returncode == 2 and b"error:" in proc.stderr and not output.exists(), proc
    else:
        assert not proc.returncode and not proc.stderr, proc
    return output


def generator(work):
    original = (TOOL / "examples/tasks.json").read_text()
    spec = json.loads(original)
    output = generate(work, "generated", original)
    repeat = generate(work, "repeat", spec)
    for name in ("schema.oil", "plan.json"):
        assert (output / name).read_bytes() == (repeat / name).read_bytes()
    plan = json.loads((output / "plan.json").read_bytes())
    assert plan["format"] == "oil.schema.v1"
    for db in ("pg", "mysql"):
        a, b = [step[db] for step in plan["versions"]]
        assert a["up"].startswith("CREATE TABLE") and a["down"].startswith("DROP TABLE")
        assert "ADD COLUMN" in b["up"] and "DROP COLUMN" in b["down"]
    first = generate(work, "first", {**spec, "versions": spec["versions"][:1]})
    assert json.loads((first / "plan.json").read_bytes())["versions"] == plan["versions"][:1]
    refused = subprocess.run([TOOL / "oschema", TOOL / "examples/tasks.json", "-o", output],
                             timeout=10, capture_output=True)
    assert refused.returncode == 2
    for i, bad in enumerate([
        original.replace('"model":', '"model":"Other","model":'),
        original.replace('"version": 2', '"version": 3'),
        original.replace('"tasks"', '"x; DROP TABLE tasks"'),
        original.replace('"option<u64>"', '"u64"'),
        original.replace('"title"', '"id"'),
        original.replace('"id"', '"key"'),
        original.replace('"bool"', '"integer"'),
        {**spec, "extra": True},
        {**spec, "versions": [*spec["versions"],
                              {"version": 3, "add": {"name": "a", "type": "option<bool>"}},
                              {"version": 4, "add": {"name": "b", "type": "option<text>"}}]},
    ]):
        generate(work, f"bad{i}", bad, True)
    full = {"model": "Reading", "table": "readings", "versions": [
        {"version": 1, "create": [{"name": "id", "type": "u64"}]},
        {"version": 2, "add": {"name": "a", "type": "option<u64>"}},
        {"version": 3, "add": {"name": "b", "type": "option<bool>"}},
        {"version": 4, "add": {"name": "c", "type": "option<text>"}},
    ]}
    extra = generate(work, "maximum", full)
    seven = generate(work, "seven", {**spec, "versions": [{"version": 1, "create": [
        {"name": "id", "type": "u64"}, *({"name": f"f{i}", "type": "text"} for i in range(6))
    ]}]})
    return output, first, extra, seven, plan


def run(program, *args, output="", error=None):
    result = subprocess.run([*program, *args], timeout=20, capture_output=True)
    if error is not None:
        assert result.returncode and result.stderr.strip() == error.encode(), result
    else:
        assert not result.returncode and not result.stderr and result.stdout == output.encode(), result


def live(database, cli, previous, tasks, query, hold, plan):
    def step(action, expected, binary=cli):
        run(binary, *database, action, output=f"{expected}\n")

    def statement(text, expected="command\n"):
        run(query, *database, text, output=expected)

    def refused(action, code, binary=cli):
        run(binary, *database, action, error=f"migration failed {code}")

    with subprocess.Popen([*hold, *database], stdin=subprocess.PIPE, stdout=subprocess.PIPE) as owner:
        try:
            assert select.select([owner.stdout], [], [], 10)[0]
            assert owner.stdout.readline() == b"held\n"
            refused("up", 2005)
            owner.communicate(b"!", timeout=10)
            assert owner.returncode == 0
        finally:
            if owner.poll() is None:
                owner.kill()
    step("status", 0)
    step("down", 0)
    step("up", 1, previous)
    run(tasks, *database, "list", error="tasks failed 2001")
    statement("INSERT INTO tasks (id, title, done) VALUES (0, 'old', 0)")
    refused("down", 2003)
    # Force the history write to fail *after* the column was added.
    statement("ALTER TABLE oil_history_tasks ADD CONSTRAINT reject_v2 CHECK (version < 2)")
    if database[0] == "pg":
        refused("up", 74)
        step("status", 1)  # PostgreSQL rolled back the ALTER too.
        statement("ALTER TABLE oil_history_tasks DROP CONSTRAINT reject_v2")
    else:
        refused("up", 103819)
        refused("status", 2002)  # MySQL committed the ALTER independently.
        refused("up", 2002)
        statement("SELECT priority FROM tasks WHERE id = 0", "null\n")
        statement("ALTER TABLE tasks DROP COLUMN priority")
        statement("ALTER TABLE oil_history_tasks DROP CHECK reject_v2")
        step("status", 1)
    step("up", 2)
    step("up", 2)
    refused("status", 2001, previous)
    run(tasks, *database, "list", output="0 open - old\n")
    run(tasks, *database, "add", "18446744073709551615", "Oil's ✓ ?", "1", "0")
    run(tasks, *database, "add", "1", "", "0", "-")
    run(tasks, *database, "find", "18446744073709551615", output="18446744073709551615 done 0 Oil's ✓ ?\n")
    run(tasks, *database, "find", "18446744073709551614", error="tasks failed 2")
    run(tasks, *database, "list", output="0 open - old\n1 open - \n18446744073709551615 done 0 Oil's ✓ ?\n")
    refused("down", 2003)
    step("status", 2)
    statement("UPDATE tasks SET priority = NULL")
    step("down", 1)
    step("status", 1, previous)
    statement("SELECT title FROM tasks WHERE id = 0", "old")
    statement("SELECT COUNT(*) FROM tasks", "3")
    step("up", 2)
    statement("SELECT priority FROM tasks WHERE id = 0", "null\n")
    statement("UPDATE oil_history_tasks SET digest = 'changed' WHERE version = 1")
    refused("down", 2001)
    digest = plan["versions"][0]["sha256"]
    statement(f"UPDATE oil_history_tasks SET digest = '{digest}' WHERE version = 1")
    statement("ALTER TABLE tasks ADD COLUMN extra TEXT")
    refused("up", 2002)
    statement("ALTER TABLE tasks DROP COLUMN extra")
    statement("ALTER TABLE tasks RENAME COLUMN title TO label")
    refused("status", 2002)
    statement("ALTER TABLE tasks RENAME COLUMN label TO title")
    pg = database[0] == "pg"
    statement("ALTER TABLE tasks DROP CONSTRAINT tasks_pkey" if pg else "ALTER TABLE tasks DROP PRIMARY KEY")
    refused("status", 2002)
    statement("ALTER TABLE tasks ADD PRIMARY KEY (id)")
    statement("ALTER TABLE tasks ALTER COLUMN title DROP NOT NULL" if pg else "ALTER TABLE tasks MODIFY title TEXT NULL")
    refused("down", 2002)
    statement("ALTER TABLE tasks ALTER COLUMN title SET NOT NULL" if pg else "ALTER TABLE tasks MODIFY title TEXT NOT NULL")
    step("down", 1)
    refused("down", 2003)
    statement("DELETE FROM tasks")
    step("down", 0)
    step("status", 0)


def verify(work):
    generated, first, extra, seven, plan = generator(work)

    def compile_program(name, folder, entry):
        sources = [*COMMON, TOOL / "runtime.oil", folder / "schema.oil", TOOL / entry]
        return build(work, name, sources)

    for binary in compile_program("rows", generated, "tests/rows.oil").values():
        run(binary, output="typed rows passed\n")
    migrate = compile_program("migrate", generated, "migrate.oil")
    hold = compile_program("hold", generated, "tests/hold.oil")
    previous = compile_program("v1", first, "migrate.oil")
    tasks = compile_program("tasks", generated, "examples/tasks.oil")
    compile_program("maximum-model", extra, "migrate.oil")
    compile_program("seven-columns", seven, "migrate.oil")
    query = build(work, "query", [*COMMON, WEB / "examples/query.oil"])
    for cpu in RUNNERS:
        run(migrate[cpu], "bad", error="migration failed 22")
        run(tasks[cpu], error="tasks failed 22")
    for var, engine in (("OIL_TEST_POSTGRES", sql.postgres), ("OIL_TEST_MYSQL", sql.mysql)):
        if not os.environ.get(var):
            print(var, "unset, skipping live tests")
            continue
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp, engine(Path(os.environ[var]).resolve(), Path(tmp)) as db:
            for cpu in RUNNERS:
                live(db, migrate[cpu], previous[cpu], tasks[cpu], query[cpu], hold[cpu], plan)
                print(cpu, db[0], "lock, failed history write, upgrade, bound rows, drift and rollback passed", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("enable assertions")
    with tempfile.TemporaryDirectory() as tmp:
        verify(Path(tmp).resolve())
    print("oschema passed on", ", ".join(RUNNERS))
