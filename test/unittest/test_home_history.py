"""Home (five steps, drives, recent) and History (filters, search, short dates)."""
import datetime
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from flask import render_template  # noqa: E402

from arm.ui import app  # noqa: E402
from arm.ui import routes  # noqa: E402,F401
from arm.ui.jobs import jobs as jobs_view  # noqa: E402
from arm.ui.workflow import job_step, job_steps, STEPS, MUSIC_STEPS  # noqa: E402
from arm.models.job import JobState, JOB_STATUS_RIPPING  # noqa: E402

HERE = os.path.dirname(__file__)


def _job(**kw):
    base = dict(job_id=7, status="success", disctype="bluray", video_type="movie", title="Inception",
                title_manual=None, year="2010", label="INCEPTION", poster_url="", crc_id="",
                start_time=datetime.datetime(2026, 12, 20, 1, 32), job_length="2:11:42",
                logfile="INCEPTION_1.log", finished=True)
    base.update(kw)
    return SimpleNamespace(**base)


class TestSteps(unittest.TestCase):
    def test_status_to_step(self):
        cases = {"active": 1, "info": 1, "waiting": 1, "waiting_playlist": 2, "waiting_manual": 2,
                 "ripping": 3, "finishing": 4, "transcoding": 4, "success": 5, "fail": 0, "": 0}
        for status, step in cases.items():
            self.assertEqual(job_step(_job(status=status)), step, status)
        self.assertEqual(job_step(None), 0)

    def test_step_names(self):
        self.assertEqual(job_steps(_job()), STEPS)
        self.assertEqual(job_steps(_job(disctype="music", video_type="Music")), MUSIC_STEPS)
        self.assertEqual(len(STEPS), 5)

    def test_finishing_is_a_running_state(self):
        self.assertEqual(JobState("finishing"), JobState.FINISHING)
        self.assertIn(JobState.FINISHING, JOB_STATUS_RIPPING)

    def test_ripper_sets_finishing_after_eject(self):
        with open(os.path.join(HERE, "../../arm/ripper/arm_ripper.py"), encoding="utf-8") as handle:
            source = handle.read()
        eject = source.index("job.eject()")
        finishing = source.index("JobState.FINISHING.value")
        trim = source.index("mkv_trim.trim_folder")
        self.assertTrue(eject < finishing < trim)


class TestHistoryWhen(unittest.TestCase):
    NOW = datetime.datetime(2026, 12, 20, 11, 0)

    def when(self, moment, clock="12h"):
        with patch.dict("arm.config.config.arm_config", {"DATE_FORMAT": "%m-%d-%Y %H:%M:%S", "CLOCK_FORMAT": clock}):
            return jobs_view.history_when(moment, now=self.NOW)

    def test_today_yesterday_and_older(self):
        self.assertEqual(self.when(datetime.datetime(2026, 12, 20, 1, 32)), "Today, 1:32 AM")
        self.assertEqual(self.when(datetime.datetime(2026, 12, 19, 20, 20)), "Yesterday, 8:20 PM")
        self.assertEqual(self.when(datetime.datetime(2026, 12, 18, 15, 48)), "Dec 18, 3:48 PM")
        self.assertEqual(self.when(datetime.datetime(2025, 3, 2, 9, 0)), "Mar 2, 2025")
        self.assertEqual(self.when(None), "")

    def test_24_hour_clock(self):
        self.assertEqual(self.when(datetime.datetime(2026, 12, 19, 20, 20), clock="24h"),
                         "Yesterday, 20:20")


class FakePages:
    page, pages, has_prev, has_next, prev_num, next_num = 1, 3, False, True, None, 2


class TestHistoryPage(unittest.TestCase):
    def render(self, jobs, status="", query_text=""):
        with app.test_request_context("/jobs"):
            return render_template("jobs.html", jobs=jobs, pages=FakePages(), status=status,
                                   query_text=query_text, filters=jobs_view.HISTORY_FILTERS,
                                   other_logs=[["arm.log", "", "Dec 20", "1 KB"]],
                                   job_title=jobs_view.job_title, job_type_label=jobs_view.job_type_label,
                                   history_when=jobs_view.history_when)

    def test_rows(self):
        html = self.render([_job(), _job(job_id=8, status="ripping", finished=False)])
        self.assertIn("Inception (2010)", html)
        self.assertIn("Movie · Blu-ray", html)
        self.assertEqual(html.count("Took 2:11:42"), 1)  # not for the running job
        self.assertIn('href="logs?logfile=INCEPTION_1.log&mode=full"', html)
        self.assertEqual(html.count('data-type="delete"'), 1)  # not for the running job
        self.assertIn("Other Log Files (1)", html)
        self.assertIn("Older", html)

    def test_filters_keep_the_search(self):
        html = self.render([_job()], status="success", query_text="incep")
        self.assertIn('href="/jobs?status=fail&amp;q=incep"', html)
        self.assertIn('href="/jobs?q=incep"', html)
        self.assertIn('name="status" value="success"', html)

    def test_empty(self):
        self.assertIn("No Jobs Match", self.render([], status="fail"))
        self.assertIn("No Rips Yet", self.render([]))

    def test_route_filters_and_searches(self):
        query = MagicMock()
        query.filter.return_value = query
        query.order_by.return_value = query
        query.paginate.return_value = SimpleNamespace(items=[], page=1, pages=0)
        app.config["LOGIN_DISABLED"] = True
        try:
            with patch.object(jobs_view, "Job") as job_model, \
                    patch.object(jobs_view, "db"), \
                    patch.object(jobs_view.os.path, "isfile", return_value=True), \
                    patch.object(jobs_view.ui_utils, "arm_db_cfg", return_value=SimpleNamespace(database_limit=20)), \
                    patch.object(jobs_view, "render_template", return_value="ok") as render:
                job_model.query = query
                app.test_client().get("/jobs?status=fail&q=%20x-men%20")
                app.test_client().get("/jobs?status=bogus")
        finally:
            app.config["LOGIN_DISABLED"] = False
        first, second = render.call_args_list
        self.assertEqual(first.kwargs["status"], "fail")
        self.assertEqual(first.kwargs["query_text"], "x-men")
        self.assertEqual(first.kwargs["other_logs"], [])
        self.assertEqual(second.kwargs["status"], "")
        self.assertEqual(query.filter.call_count, 2)  # status + search on the first request only


class TestHomePage(unittest.TestCase):
    def test_recent_and_drives(self):
        with app.test_request_context("/"):
            html = render_template("index.html", authenticated=True, armui_cfg={"index_refresh": 2000},
                                   recent=[_job(), _job(job_id=6, status="fail")],
                                   job_title=jobs_view.job_title, history_when=jobs_view.history_when)
        self.assertIn("Ready for a Disc", html)
        self.assertIn('id="home-drives"', html)
        self.assertIn("See All History", html)
        self.assertEqual(html.count("home-recent-item"), 2)
        self.assertIn("static/js/home.js", html)

    def test_home_js_draws_five_steps(self):
        with open(os.path.join(HERE, "../../arm/ui/static/js/home.js"), encoding="utf-8") as handle:
            source = handle.read()
        self.assertIn("step-track", source)
        self.assertIn('aria-current="step"', source)
        self.assertNotIn("innerHTML = html;\n        el.dataset.sig = html", source)


class TestJoblistPayload(unittest.TestCase):
    def test_drive_titles(self):
        from arm.ui import json_api
        self.assertEqual(json_api.job_title_text(SimpleNamespace(title_manual=None, title="Up", label="", year="2009")),
                         "Up (2009)")
        self.assertEqual(json_api.job_title_text(SimpleNamespace(title_manual="Fixed", title="x", label="", year="0000")),
                         "Fixed")
        self.assertEqual(json_api.job_title_text(SimpleNamespace(title_manual=None, title=None, label=None, year=None)),
                         "Unknown Title")


if __name__ == "__main__":
    unittest.main()
