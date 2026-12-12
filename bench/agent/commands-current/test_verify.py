"""Offline regression tests for the saved reports and the local Blood gate."""

import json
import unittest
from copy import deepcopy
from unittest.mock import MagicMock

from . import collect, verify


class Evidence(unittest.TestCase):
    def setUp(self):
        self.studies = [json.loads((verify.HERE / f"run-{n}.json").read_bytes()) for n in (1, 2)]

    def test_results(self):
        rendered = "\n".join(verify.markdown(self.studies)) + "\n"
        self.assertEqual(rendered, (verify.HERE / "results.md").read_text())

    def test_reject_same_size_unverified_blood(self):
        directory = MagicMock()
        tool = self.studies[0]["results"]["count"]["tools"]["bgrep"]
        directory.__truediv__.return_value.read_bytes.return_value = bytes(tool["executable_bytes"])
        with self.assertRaisesRegex(ValueError, "bgrep"):
            collect.verified_images(directory)

    def test_reject_duplicate_and_overlap(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            verify.verify([self.studies[0]] * 2)
        self.studies[1]["collection"]["start"] = self.studies[0]["collection"]["start"]
        with self.assertRaisesRegex(ValueError, "overlapping"):
            verify.verify(self.studies)

    def test_reject_changes_shared_by_both_runs(self):
        for path, value in [
            (("environment", "core"), 6),
            (("environment", "inputs", "csv", "bytes"), 1),
            (("environment", "compiler_sha256"), "0" * 64),
            (("results", "find", "sha256"), "0" * 64),
            (("results", "count", "tools", "oil", "samples"), []),
        ]:
            with self.subTest(path=path):
                studies = deepcopy(self.studies)
                for study in studies:
                    obj = study
                    for key in path[:-1]:
                        obj = obj[key]
                    obj[path[-1]] = value
                with self.assertRaises(ValueError):
                    verify.verify(studies)

    def test_reject_consistent_replacement_of_either_peer(self):
        for key in ("rg", "bgrep"):
            with self.subTest(peer=key):
                studies = deepcopy(self.studies)
                for study in studies:
                    for task in ("count", "dense", "numbered"):
                        study["results"][task]["tools"][key]["executable_sha256"] = "0" * 64
                with self.assertRaisesRegex(ValueError, "output or executable"):
                    verify.verify(studies)


if __name__ == "__main__":
    unittest.main()
