from pathlib import Path
from runpy import run_path
from unittest import TestCase

benchmark = run_path(str(Path(__file__).resolve().parents[1] / "scripts/check-windows-golden.py"))


class GoldenBenchmarkTests(TestCase):
    def setUp(self):
        self.series = [
            {"atMs": i * 5000, "decoded": i * 300, "presented": i * 280, "freezes": 0}
            for i in range(121)
        ]

    def test_stability_requires_all_ten_minutes(self):
        self.assertEqual(benchmark["stability"](self.series)["decoded_fps"], 60)
        with self.assertRaisesRegex(ValueError, "120 gameplay windows"):
            benchmark["stability"](self.series[:-1])

    def test_stability_rejects_a_frozen_sampling_window(self):
        self.series[50]["decoded"] = self.series[49]["decoded"]
        with self.assertRaisesRegex(ValueError, "Stalled or reset"):
            benchmark["stability"](self.series)

    def test_latency_rejects_insufficient_exact_matches(self):
        report = {"reaction_correlation": {"matched_local_frames": 24, "matched_presentations": 7},
                  "first_presented_reaction_latency": {"samples": 24, "p50_ms": 96, "p95_ms": 105}}
        with self.assertRaisesRegex(ValueError, "Insufficient"):
            benchmark["latency_summary"](report)
