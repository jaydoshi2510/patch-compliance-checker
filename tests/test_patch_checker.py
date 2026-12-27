import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from patch_checker import check, load_devices, main, summary, to_json

SAMPLE = Path(__file__).resolve().parent.parent / "data" / "sample_devices.csv"
AS_OF = date(2026, 12, 27)
HEADER = ("hostname,owner,os,last_patch_date,pending_critical,"
          "pending_total,reboot_pending,last_seen\n")


def write_csv(text):
    fh = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False)
    fh.write(text)
    fh.close()
    return fh.name


class TestLoad(unittest.TestCase):
    def test_loads_sample(self):
        devices = load_devices(SAMPLE)
        self.assertEqual(len(devices), 8)
        self.assertEqual(devices[0].hostname, "LT-1001")
        self.assertEqual(devices[0].last_patch_date, date(2026, 12, 20))

    def test_missing_column_raises(self):
        path = write_csv("hostname,owner\nLT-1,priya\n")
        with self.assertRaises(ValueError):
            load_devices(path)

    def test_bad_count_raises_with_line(self):
        path = write_csv(HEADER + "LT-1,priya,Windows 11,2026-12-20,"
                                  "two,2,no,2026-12-27\n")
        with self.assertRaises(ValueError) as ctx:
            load_devices(path)
        self.assertIn("pending_critical", str(ctx.exception))

    def test_negative_count_raises(self):
        path = write_csv(HEADER + "LT-1,priya,Windows 11,2026-12-20,"
                                  "-1,2,no,2026-12-27\n")
        with self.assertRaises(ValueError):
            load_devices(path)

    def test_blank_hostname_raises(self):
        path = write_csv(HEADER + ",priya,Windows 11,2026-12-20,"
                                  "0,0,no,2026-12-27\n")
        with self.assertRaises(ValueError):
            load_devices(path)

    def test_reboot_values_parsed(self):
        path = write_csv(HEADER
                         + "LT-1,priya,Windows 11,2026-12-20,0,0,yes,2026-12-27\n"
                         + "LT-2,sam,Windows 11,2026-12-20,0,0,maybe,2026-12-27\n")
        devices = load_devices(path)
        self.assertTrue(devices[0].reboot_pending)
        self.assertIsNone(devices[1].reboot_pending)


class TestCheck(unittest.TestCase):
    def setUp(self):
        self.devices = load_devices(SAMPLE)
        self.findings = check(self.devices, as_of=AS_OF)

    def issues_for(self, host):
        return [f.issue for f in self.findings if f.hostname == host]

    def test_compliant_device_has_no_findings(self):
        self.assertEqual(self.issues_for("LT-1001"), [])

    def test_critical_pending_is_critical(self):
        hits = [f for f in self.findings
                if f.hostname == "LT-1002" and "critical patch" in f.issue]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].severity, "critical")

    def test_very_old_patch_is_critical(self):
        hits = [f for f in self.findings
                if f.hostname == "LT-1003" and "last patched" in f.issue]
        self.assertEqual(hits[0].severity, "critical")

    def test_missing_owner_and_reboot_flagged(self):
        text = " ".join(self.issues_for("LT-1003"))
        self.assertIn("no owner assigned", text)
        self.assertIn("reboot pending", text)
        self.assertIn("not seen in 26 days", text)

    def test_no_patch_date_is_critical(self):
        hits = [f for f in self.findings if f.hostname == "LT-1005"]
        self.assertEqual(hits[0].severity, "critical")

    def test_duplicate_hostname_flagged(self):
        path = write_csv(HEADER
                         + "LT-1,priya,Windows 11,2026-12-20,0,0,no,2026-12-27\n"
                         + "lt-1,sam,Windows 11,2026-12-20,0,0,no,2026-12-27\n")
        findings = check(load_devices(path), as_of=AS_OF)
        self.assertEqual(
            len([f for f in findings if "duplicate" in f.issue]), 2)

    def test_future_patch_date_flagged(self):
        path = write_csv(HEADER + "LT-1,priya,Windows 11,2027-01-10,"
                                  "0,0,no,2026-12-27\n")
        findings = check(load_devices(path), as_of=AS_OF)
        self.assertIn("in the future", findings[0].issue)

    def test_summary_counts(self):
        stats = summary(self.devices, self.findings)
        self.assertEqual(stats["devices"], 8)
        self.assertEqual(stats["compliant"], 4)
        self.assertGreaterEqual(stats["critical"], 4)

    def test_tighter_window_catches_more(self):
        loose = check(self.devices, as_of=AS_OF, max_patch_days=120)
        tight = check(self.devices, as_of=AS_OF, max_patch_days=7)
        self.assertGreater(len(tight), len(loose))


class TestCli(unittest.TestCase):
    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_sample_exits_1_with_report(self):
        code, out, _ = self.run_main([str(SAMPLE), "--as-of", "2026-12-27"])
        self.assertEqual(code, 1)
        self.assertIn("Patch compliance check", out)
        self.assertIn("LT-1003", out)

    def test_json_output_parses(self):
        code, out, _ = self.run_main(
            [str(SAMPLE), "--as-of", "2026-12-27", "--json"])
        self.assertEqual(code, 1)
        payload = json.loads(out)
        self.assertEqual(payload["summary"]["devices"], 8)
        self.assertTrue(payload["findings"])

    def test_clean_fleet_exits_0(self):
        path = write_csv(HEADER + "LT-1,priya,Windows 11,2026-12-20,"
                                  "0,0,no,2026-12-27\n")
        code, out, _ = self.run_main([path, "--as-of", "2026-12-27"])
        self.assertEqual(code, 0)
        self.assertIn("All devices are patched", out)

    def test_bad_file_and_bad_date_exit_2(self):
        self.assertEqual(self.run_main(["/nonexistent/devices.csv"])[0], 2)
        self.assertEqual(
            self.run_main([str(SAMPLE), "--as-of", "27-12-2026"])[0], 2)


if __name__ == "__main__":
    unittest.main()
