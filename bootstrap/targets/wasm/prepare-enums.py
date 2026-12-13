"""Compare native generic enum fixtures with the same concrete layouts."""
import json
from pathlib import Path
import sys

TESTS = Path(__file__).resolve().parents[2] / "tests"
sys.path[:0] = [str(TESTS / "native-enums"), str(TESTS)]
import verify as native


def fixtures(folder):
    # The explicit fixture has the same imports, supplied as separate files.
    for name, paths, expected in native.fixtures(folder):
        if name != "main":
            yield name, paths, expected
    # Split the full table for the 64 KiB standalone source limit.
    for start, end in [(0, 128), (128, 255)]:
        for generic, kind in [(True, "generic"), (False, "concrete")]:
            source, expected = native.matrix(generic, start, end)
            path = folder / f"{kind}-part-{start}.oil"
            path.write_text(source)
            assert path.stat().st_size < 65536
            yield path.stem, [path], expected


def prepare(folder, compiler):
    folder.mkdir()
    programs = {}
    for name, paths, expected in fixtures(folder):
        exe = folder / name
        native.run([compiler, "build", "--checked", *paths, "-o", exe])
        assert native.run([exe]).stdout == expected, paths
        programs[name] = dict(paths=list(map(str, paths)), output=expected.decode())

    rejected = []
    for path, message, before in native.rejections(folder):
        issue = native.check([compiler], [path], error=True)
        assert message in issue["message"] and len(before) == issue["byte"], issue
        rejected.append(dict(path=str(path), message=message, offset=len(before)))
    return dict(programs=programs, rejected=rejected)


if __name__ == "__main__":
    json.dump(prepare(Path(sys.argv[1]) / "enums", sys.argv[2]), sys.stdout)
