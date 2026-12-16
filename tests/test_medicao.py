"""Valida o benchmark sem instalar pytest ou tiktoken nem executar a suíte novamente."""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import medir


class MeasurementTests(unittest.TestCase):
    def test_runner_count_and_skips(self):
        summaries = [
            "Ran 117 tests in 0.01s\nOK (skipped=1)\n",
            "==== 116 passed, 1 skipped, 4 subtests passed in 0.08s ====\n",
        ]
        with patch.object(medir, "run_suite", side_effect=summaries):
            results = list(medir.real_cases())
        self.assertIn("116 passed", results[1][2][0])

    def test_mismatched_collections(self):
        with patch.object(
            medir,
            "run_suite",
            side_effect=["Ran 16 tests in 0.01s\nOK\n", "==== 116 passed in 0.08s ====\n"],
        ):
            with self.assertRaises(RuntimeError):
                list(medir.real_cases())

    def test_zero_tests(self):
        with patch.object(
            medir,
            "run_suite",
            side_effect=["Ran 0 tests in 0.01s\nOK\n", "==== no tests ran in 0.08s ====\n"],
        ):
            with self.assertRaises(RuntimeError):
                list(medir.real_cases())
