"""Materialize the shared constant corpus and check it with the native seed."""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
from const import verify as corpus


def prepare(folder, seed, host):
    folder.mkdir()
    programs = []
    for source, expected in corpus.programs(folder):
        exe = folder / source.stem
        corpus.build([seed], source, exe, host)
        output = corpus.run([exe]).stdout
        assert output == expected, source
        paths = [source]
        if source == corpus.HERE / "protocol/main.oil":
            # Wasm takes explicit inputs. Supply each dependency once,
            # retaining the original declaration order and line numbers.
            paths = []
            for name in ["units", "frame", "checksum", "main"]:
                part = source.with_name(name + ".oil")
                path = folder / part.name
                path.write_text(re.sub(r"^use \w+;$", "", part.read_text(), flags=re.M))
                paths.append(path)
        programs.append(dict(paths=list(map(str, paths)), output=output.decode()))

    # Also materializes the equivalent named.oil and plain.oil sources.
    corpus.erasure([seed], host, folder)
    rejected = []
    for marked, message, code in corpus.invalid():
        text = marked + corpus.MAIN
        corpus.reject([seed], [host], folder, text, message, code)
        rejected.append(dict(marked=text, message=message))
    return dict(programs=programs, rejected=rejected)


if __name__ == "__main__":
    json.dump(prepare(Path(sys.argv[1]) / "const", *sys.argv[2:]), sys.stdout)
