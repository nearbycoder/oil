"""Keep both historical evidence and the strict build replay independently checkable."""

from unittest import TestCase

from . import replay


class CheckedCommands(TestCase):
    def test_table_and_scope(self):
        lab = replay.lab
        old = lab.protocol()
        with replay.checked_builds():
            new = lab.protocol()
            records = replay.study.read(replay.HERE)
            table = "\n".join(replay.study.markdown(records)) + "\n"
            self.assertEqual(table, (replay.HERE / "results.md").read_text())
            self.assertEqual(new["strict"], ["--must-use", "--strict-borrows"])
            self.assertEqual(new["build"]["stage1_and_rebuild"], new["build"]["seed"])
            for field in ("cases", "inputs", "versions", "meter_sha256", "archives"):
                self.assertEqual(old[field], new[field])
            for field in ("images", "sources"):
                self.assertEqual(set(old[field]), set(new[field]))
                self.assertEqual({n for n, v in new[field].items() if old[field][n] != v}, {"ogrep", "odu"})
        self.assertEqual(lab.protocol(), old)

    def test_deny_mixed_runs_or_lost_flags(self):
        original = replay.study.read(replay.lab.HERE)
        with replay.checked_builds():
            records = replay.study.read(replay.HERE)
            with self.assertRaises(ValueError):
                replay.study.verify([records[0], original[1]])
            for run in records:
                run["plan"]["strict"].pop()
            with self.assertRaises(ValueError):
                replay.study.verify(records)

    def test_deny_old_image(self):
        old = replay.lab.protocol()
        for tool in ("ogrep", "odu"):
            with self.subTest(tool=tool), replay.checked_builds():
                records = replay.study.read(replay.HERE)
                for run in records:
                    run["plan"]["images"][tool] = old["images"][tool]
                with self.assertRaises(ValueError):
                    replay.study.verify(records)
