"""Plain-words helpers for Home, History and the job page."""
import datetime
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from arm.ui.jobs.jobs import format_size, job_type_label, title_with_year, technical_rows  # noqa: E402
from arm.ui.json_api import (  # noqa: E402
    calc_process_time, clock_time, display_stage, eta_text, handbrake_eta_seconds, makemkv_step_label,
)


class TestSizes(unittest.TestCase):
    def test_units(self):
        self.assertEqual(format_size(37987 * 1024 ** 2), "37.1 GB")
        self.assertEqual(format_size(1500 * 1024 ** 3), "1,500.0 GB")
        self.assertEqual(format_size(512 * 1024 ** 2), "512 MB")
        self.assertEqual(format_size(300 * 1024), "300 KB")
        self.assertEqual(format_size(None), "—")


class TestTitles(unittest.TestCase):
    def test_title_with_year(self):
        self.assertEqual(title_with_year("Inception", "2010"), "Inception (2010)")
        self.assertEqual(title_with_year("Inception", "None"), "Inception")
        self.assertEqual(title_with_year(None, None), "Unknown Title")

    def test_type_label(self):
        job = SimpleNamespace(video_type="movie", disctype="bluray")
        self.assertEqual(job_type_label(job), "Movie · Blu-ray")
        job = SimpleNamespace(video_type="Music", disctype="music")
        self.assertEqual(job_type_label(job), "Audio CD")

    def test_technical_rows_dates_and_none(self):
        job = SimpleNamespace(start_time=datetime.datetime(2026, 12, 19, 15, 4, 5, 123456),
                              stop_time=None, config=None)
        rows = dict(technical_rows(job, "%m-%d-%Y %I:%M %p"))
        self.assertEqual(rows["start_time"], "12-19-2026 03:04 PM")
        self.assertEqual(rows["stop_time"], "—")


class TestProgressText(unittest.TestCase):
    def test_eta(self):
        self.assertEqual(eta_text(750), "12:30 Left")
        self.assertEqual(eta_text(3723), "1:02:03 Left")
        self.assertEqual(eta_text(None), "")
        self.assertEqual(handbrake_eta_seconds("00h12m30s"), 750)
        self.assertIsNone(handbrake_eta_seconds(""))

    def test_stage(self):
        self.assertEqual(display_stage("179771688216"), "")
        self.assertEqual(display_stage("Title 1 of 3"), "Title 1 of 3")
        self.assertEqual(makemkv_step_label("Saving to MKV file"), "Saving")
        self.assertEqual(makemkv_step_label("Something odd"), "")

    @patch("arm.ui.json_api.cfg")
    def test_clock_follows_setting(self, mock_cfg):
        moment = datetime.datetime(2026, 12, 19, 15, 45)
        mock_cfg.arm_config = {"DATE_FORMAT": "%m-%d-%Y %H:%M:%S", "CLOCK_FORMAT": "12h"}
        self.assertEqual(clock_time(moment), "3:45 PM")
        mock_cfg.arm_config = {"DATE_FORMAT": "%m-%d-%Y %H:%M:%S", "CLOCK_FORMAT": "24h"}
        self.assertEqual(clock_time(moment), "15:45")

    @patch("arm.ui.json_api.cfg")
    def test_cd_eta_text(self, mock_cfg):
        mock_cfg.arm_config = {"DATE_FORMAT": "%m-%d-%Y %H:%M:%S", "CLOCK_FORMAT": "12h"}
        start = datetime.datetime.now() - datetime.timedelta(seconds=60)
        self.assertRegex(calc_process_time(start, 1, 2), r"^\d+:\d\d Left \(Done at \d{1,2}:\d\d [AP]M\)$")


if __name__ == "__main__":
    unittest.main()
