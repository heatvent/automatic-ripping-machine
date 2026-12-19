import os
import sys
import tempfile
import unittest
from pathlib import Path

from werkzeug.routing import ValidationError

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from arm.ui.utils import (  # noqa: E402
    read_log_for_view,
    validate_logfile,
)


SAMPLE = (
    "INFO: start\n"
    "2026-09-12 ARM: Disc identified as music\n"
    "Grabbing track 01: Track 1...\n"
    "2026-09-12 ARM: abcde call successful\n"
)


class TestReadLogForView(unittest.TestCase):
    def test_missing_file_is_empty(self):
        self.assertEqual(read_log_for_view("/no/such/arm-log.log"), "")

    def test_full_and_arm_filter(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "job.log")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(SAMPLE)
            self.assertEqual(read_log_for_view(path, "full"), SAMPLE)
            arm_only = read_log_for_view(path, "armcat")
            self.assertIn("ARM:", arm_only)
            self.assertNotIn("Grabbing track", arm_only)
            self.assertEqual(arm_only.count("\n"), 2)

    def test_tail_skips_partial_first_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "job.log")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("OLD-LINE-SHOULD-DROP\nkeep-me\n")
            text = read_log_for_view(path, "tail", tail_bytes=10)
            self.assertIn("keep-me", text)
            self.assertNotIn("OLD-LINE-SHOULD-DROP", text)


class TestValidateLogfile(unittest.TestCase):
    def test_rejects_path_traversal(self):
        with self.assertRaises(ValidationError):
            validate_logfile("../arm.log", "full", Path("/tmp/../arm.log"), require_exists=False)

    def test_missing_allowed_for_live_view(self):
        validate_logfile("missing.log", "tail", Path("/tmp/no-such-arm.log"), require_exists=False)

    def test_missing_still_errors_when_required(self):
        with self.assertRaises(FileNotFoundError):
            validate_logfile("missing.log", "download", Path("/tmp/no-such-arm.log"))


if __name__ == "__main__":
    unittest.main()
