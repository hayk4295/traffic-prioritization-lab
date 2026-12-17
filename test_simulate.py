"""Subprocess tests for the public CLI."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
HEADER = "packet_id,arrival_ms,traffic_class,size_bytes\n"


class CompareCLI(unittest.TestCase):
    def run_trace(self, *args, rows=None):
        with tempfile.TemporaryDirectory() as directory:
            path = ROOT / "traffic.example.csv"
            if rows is not None:
                path = Path(directory) / "test.csv"
                path.write_text(HEADER + rows, encoding="utf-8")
            return subprocess.run(
                [sys.executable, "-B", str(ROOT / "simulate.py"), str(path), *args],
                cwd=directory, capture_output=True, text=True, timeout=5,
            )

    def report(self, *args, rows=None):
        result = self.run_trace("--format", "json", "--timeline", *args, rows=rows)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["policies"]

    def test_example_reports_wait_tradeoff(self):
        p = self.report()
        self.assertEqual([p[n]["traffic_classes"]["voice"]["p95_wait_ms"] for n in p], [36, 12, 24])
        self.assertEqual([p[n]["traffic_classes"]["bulk"]["average_wait_ms"] for n in p], [11, 16.33, 15])
        self.assertTrue(all(result["elapsed_ms"] == result["busy_ms"] == 44 for result in p.values()))

    def test_nonpreemptive_even_when_voice_is_waiting(self):
        p = self.report()
        for report in p.values():
            first = report["timeline"][0]
            self.assertEqual((first["packet_id"], first["start_ms"], first["finish_ms"]), ("bulk-a", 0, 12))
            self.assertGreaterEqual(next(x["start_ms"] for x in report["timeline"] if x["packet_id"] == "voice-a"), 12)

    def test_burst_of_one_alternates_if_both_backlogged(self):
        p = self.report("--max-burst", "1")
        self.assertEqual([x["packet_id"] for x in p["bounded"]["timeline"]][:5],
                         ["bulk-a", "voice-a", "bulk-b", "voice-b", "bulk-c"])

    def test_burst_only_accumulates_while_bulk_waits(self):
        rows = "v1,0,voice,250\nv2,1,voice,250\nb1,3,bulk,250\nv3,3,voice,250\nb2,4,bulk,250\nv4,4,voice,250\n"
        p = self.report("--max-burst", "1", rows=rows)
        self.assertEqual([x["packet_id"] for x in p["bounded"]["timeline"]],
                         ["v1", "v2", "v3", "b1", "v4", "b2"])

    def test_fifo_orders_unsorted_arrivals_and_keeps_input_ties(self):
        rows = "later,10,bulk,250\nfirst,0,bulk,250\nsecond,0,voice,250\n"
        p = self.report(rows=rows)
        self.assertEqual([x["packet_id"] for x in p["fifo"]["timeline"]], ["first", "second", "later"])
        self.assertEqual(p["fifo"]["busy_ms"], 6)
        self.assertEqual(p["fifo"]["elapsed_ms"], 12)
        self.assertEqual(p["fifo"]["utilization_pct"], 50)

    def test_service_rounds_up_and_empty_class_has_null_metrics(self):
        p = self.report("--rate-kbps", "7", rows="one,100,voice,1\n")
        for report in p.values():
            self.assertEqual(report["timeline"][0]["finish_ms"], 102)
            self.assertEqual(report["traffic_classes"]["bulk"],
                             dict(count=0, average_wait_ms=None, p95_wait_ms=None, max_wait_ms=None))

    def test_nearest_rank_p95_excludes_single_highest_of_twenty(self):
        p = self.report(rows="".join(f"v{i},0,voice,125\n" for i in range(20)))
        self.assertEqual(p["fifo"]["traffic_classes"]["voice"]["p95_wait_ms"], 18)
        self.assertEqual(p["fifo"]["traffic_classes"]["voice"]["max_wait_ms"], 19)

    def test_text_and_json_summary_hide_timeline_by_default(self):
        text_output = self.run_trace()
        self.assertEqual(text_output.returncode, 0, text_output.stderr)
        self.assertIn("priority", text_output.stdout)
        self.assertNotIn("bulk-a", text_output.stdout)
        js = json.loads(self.run_trace("--format", "json").stdout)
        self.assertTrue(all("timeline" not in p for p in js["policies"].values()))

    def test_bad_trace_inputs_reject_entire_report(self):
        for rows in ("", "v,-1,voice,1\n", "v,1,other,1\n", "v,1,bulk,0\n",
                     "v,1,bulk,1\nv,2,voice,2\n", "v,1,bulk\n",
                     "bad id,1,bulk,1\n", 'broken,1,bulk,"42\n'):
            with self.subTest(rows=rows):
                result = self.run_trace("--format", "json", rows=rows)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertIn("error:", result.stderr)

    def test_invalid_simulation_parameters(self):
        for flag in ("--rate-kbps", "--max-burst"):
            with self.subTest(flag=flag):
                result = self.run_trace(flag, "0")
                self.assertEqual(result.returncode, 2)
                self.assertIn(flag, result.stderr)


if __name__ == "__main__":
    unittest.main()
