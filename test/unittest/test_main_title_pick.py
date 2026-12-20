"""Main Feature title pick by official runtime (OMDb/TMDb)."""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

from arm.config.makemkv_select import (  # noqa: E402
    format_version_choice,
    main_title_ask_seconds,
    main_title_pick_mode,
    matches_runtime,
    parse_runtime_minutes,
    pick_main_title,
    runtime_tolerance_seconds,
    should_ask_main_title,
    version_candidates,
)
from arm.ripper import makemkv, official_runtime  # noqa: E402

GB = 1024 ** 3


def _track(number, length, chapters=15, size_gb=1.0, track_id=None):
    return SimpleNamespace(
        track_id=track_id if track_id is not None else 100 + int(number),
        track_number=str(number), length=length, chapters=chapters,
        filesize=int(size_gb * GB), process=False, main_feature=False,
    )


def _inception():
    """Title 0 = Extraction Mode 3:10:22 / 37 GB, title 1 = movie 2:28:07 / 32.5 GB."""
    return [
        _track(0, 3 * 3600 + 10 * 60 + 22, 15, 37.0),
        _track(1, 2 * 3600 + 28 * 60 + 7, 15, 32.5),
        _track(2, 14 * 60, 4, 2.0),
        _track(3, 3 * 60, 1, 0.3),
    ]


class TestParseRuntime(unittest.TestCase):
    def test_omdb_minutes(self):
        self.assertEqual(parse_runtime_minutes("148 min"), 148)

    def test_not_available(self):
        self.assertIsNone(parse_runtime_minutes("N/A"))
        self.assertIsNone(parse_runtime_minutes(""))
        self.assertIsNone(parse_runtime_minutes(None))
        self.assertIsNone(parse_runtime_minutes(0))
        self.assertIsNone(parse_runtime_minutes("unknown"))

    def test_tmdb_int_and_hours(self):
        self.assertEqual(parse_runtime_minutes(148), 148)
        self.assertEqual(parse_runtime_minutes("2h 28min"), 148)
        self.assertEqual(parse_runtime_minutes("2 h"), 120)

    def test_tolerance(self):
        self.assertEqual(runtime_tolerance_seconds(100), 240)
        self.assertEqual(runtime_tolerance_seconds(200), 360)

    def test_setting_normalisers(self):
        self.assertEqual(main_title_pick_mode("Longest"), "longest")
        self.assertEqual(main_title_pick_mode("bogus"), "runtime")
        self.assertEqual(main_title_pick_mode(None), "runtime")
        self.assertEqual(main_title_ask_seconds(None), 600)
        self.assertEqual(main_title_ask_seconds("0"), 0)
        self.assertEqual(main_title_ask_seconds("x"), 600)


class TestPickMainTitle(unittest.TestCase):
    def test_inception_runtime_picks_the_movie(self):
        track, reason = pick_main_title(_inception(), 148, "runtime", 600, 99999)
        self.assertEqual(track.track_number, "1")
        self.assertIn("official runtime", reason)

    def test_old_rule_picked_extraction_mode(self):
        track, reason = pick_main_title(_inception(), 148, "chapters", 600, 99999)
        self.assertEqual(track.track_number, "0")
        self.assertIn("chapters", reason)

    def test_no_runtime_falls_back_to_chapters(self):
        track, reason = pick_main_title(_inception(), None, "runtime", 600, 99999)
        self.assertEqual(track.track_number, "0")
        self.assertIn("unknown", reason)

    def test_tolerance_miss_falls_back(self):
        # 120 min official: closest is 2:28 (28 min off) -> chapters rule.
        track, reason = pick_main_title(_inception(), 120, "runtime", 600, 99999)
        self.assertEqual(track.track_number, "0")
        self.assertIn("fallback", reason)

    def test_within_tolerance_edge(self):
        tracks = [_track(0, 148 * 60 + 239, 10), _track(1, 100 * 60, 30)]
        track, _reason = pick_main_title(tracks, 148, "runtime", 600, 99999)
        self.assertEqual(track.track_number, "0")

    def test_longest_mode(self):
        tracks = [_track(0, 150 * 60, 30, 40), _track(1, 165 * 60, 12, 30), _track(2, 5 * 3600, 1, 5)]
        track, reason = pick_main_title(tracks, 150, "longest", 600, 4 * 3600)
        self.assertEqual(track.track_number, "1")  # 5 h title is over MAXLENGTH
        self.assertIn("longest", reason)

    def test_matches_runtime(self):
        tracks = _inception()
        self.assertTrue(matches_runtime(tracks[1], 148))
        self.assertFalse(matches_runtime(tracks[0], 148))
        self.assertFalse(matches_runtime(tracks[1], None))


class TestAskDecision(unittest.TestCase):
    def test_inception_asks(self):
        candidates = version_candidates(_inception(), 148, 600, 99999)
        self.assertEqual([t.track_number for t in candidates], ["0", "1"])
        # Unknown runtime: two versions 42 minutes apart -> ask
        self.assertTrue(should_ask_main_title(candidates, 600))
        # Title 1 alone matches the official 148 min -> rip it, no question
        self.assertFalse(should_ask_main_title(candidates, 600, 148))

    def test_ask_when_no_title_or_two_titles_match(self):
        tracks = [_track(0, 160 * 60), _track(1, 185 * 60)]
        candidates = version_candidates(tracks, 120, 600, 99999)
        self.assertTrue(should_ask_main_title(candidates, 600, 120))
        tracks = [_track(0, 148 * 60), _track(1, 149 * 60), _track(2, 190 * 60)]
        candidates = version_candidates(tracks, 148, 600, 99999)
        self.assertTrue(should_ask_main_title(candidates, 600, 148))

    def test_never_ask_when_zero(self):
        candidates = version_candidates(_inception(), 148, 600, 99999)
        self.assertFalse(should_ask_main_title(candidates, 0))

    def test_single_candidate_no_ask(self):
        tracks = [_track(0, 148 * 60), _track(1, 15 * 60)]
        candidates = version_candidates(tracks, 148, 600, 99999)
        self.assertEqual(len(candidates), 1)
        self.assertFalse(should_ask_main_title(candidates, 600))

    def test_clones_within_four_minutes_no_ask(self):
        tracks = [_track(0, 148 * 60), _track(1, 148 * 60 + 30), _track(2, 151 * 60)]
        candidates = version_candidates(tracks, 148, 600, 99999)
        self.assertEqual(len(candidates), 3)
        self.assertFalse(should_ask_main_title(candidates, 600))

    def test_featurettes_do_not_count(self):
        tracks = [_track(0, 148 * 60), _track(1, 40 * 60)]
        candidates = version_candidates(tracks, None, 600, 99999)
        self.assertEqual([t.track_number for t in candidates], ["0"])

    def test_notification_lists_titles(self):
        tracks = _inception()
        candidates = version_candidates(tracks, 148, 600, 99999)
        body = format_version_choice(candidates, tracks[1], 148, 600, "http://arm/jobdetail?job_id=7")
        self.assertIn("Title 0: 3:10:22, 37.0 GB, 15 chapters", body)
        self.assertIn("Title 1: 2:28:07, 32.5 GB, 15 chapters (Suggested · Matches Official Runtime)", body)
        self.assertIn("10 minutes", body)
        self.assertIn("jobdetail?job_id=7", body)


class TestRuntimeLookup(unittest.TestCase):
    def _resp(self, status=200, data=None):
        resp = MagicMock()
        resp.status_code = status
        resp.json.return_value = data or {}
        return resp

    @patch("arm.ripper.official_runtime.requests.get")
    def test_omdb(self, mock_get):
        mock_get.return_value = self._resp(data={"Response": "True", "Runtime": "148 min"})
        minutes = official_runtime.lookup_runtime_minutes(
            "tt1375666", {"METADATA_PROVIDER": "omdb", "OMDB_API_KEY": "k", "TMDB_API_KEY": ""})
        self.assertEqual(minutes, 148)
        self.assertLessEqual(mock_get.call_args.kwargs["timeout"], 10)

    @patch("arm.ripper.official_runtime.requests.get")
    def test_tmdb_find_then_details(self, mock_get):
        mock_get.side_effect = [
            self._resp(data={"movie_results": [{"id": 27205}]}),
            self._resp(data={"runtime": 148}),
        ]
        minutes = official_runtime.lookup_runtime_minutes(
            "tt1375666", {"METADATA_PROVIDER": "tmdb", "OMDB_API_KEY": "", "TMDB_API_KEY": "k"})
        self.assertEqual(minutes, 148)

    @patch("arm.ripper.official_runtime.requests.get")
    def test_failures_return_none(self, mock_get):
        mock_get.side_effect = OSError("network down")
        cfg = {"METADATA_PROVIDER": "omdb", "OMDB_API_KEY": "k", "TMDB_API_KEY": "k"}
        self.assertIsNone(official_runtime.lookup_runtime_minutes("tt1375666", cfg))
        mock_get.side_effect = None
        mock_get.return_value = self._resp(data={"Response": "True", "Runtime": "N/A"})
        self.assertIsNone(official_runtime.lookup_runtime_minutes(
            "tt1375666", {"OMDB_API_KEY": "k"}))
        mock_get.return_value = self._resp(status=401)
        self.assertIsNone(official_runtime.lookup_runtime_minutes("tt1375666", cfg))

    @patch("arm.ripper.official_runtime.requests.get")
    def test_bad_id_or_no_keys_skips_network(self, mock_get):
        self.assertIsNone(official_runtime.lookup_runtime_minutes("", {"OMDB_API_KEY": "k"}))
        self.assertIsNone(official_runtime.lookup_runtime_minutes("tt1375666", {}))
        self.assertIsNone(official_runtime.lookup_runtime_minutes("tt1375666", None))
        mock_get.assert_not_called()


class TestSelectMainTitle(unittest.TestCase):
    def _job(self, tracks, video_type="movie", imdb_id="tt1375666", runtime=148):
        return SimpleNamespace(
            job_id=7, tracks=tracks, video_type=video_type, imdb_id=imdb_id,
            official_runtime=runtime, status="ripping", manual_start=False,
            config=SimpleNamespace(MINLENGTH="600", MAXLENGTH="99999", WEBSERVER_PORT=8080),
        )

    @patch.dict("arm.config.config.arm_config", {"MAIN_TITLE_PICK": "runtime", "MAIN_TITLE_ASK_SECONDS": 0})
    def test_no_ask_picks_runtime_match(self):
        job = self._job(_inception())
        selected = makemkv.select_main_title(job)
        self.assertEqual([t.track_number for t in selected], ["1"])

    @patch.dict("arm.config.config.arm_config", {"MAIN_TITLE_PICK": "runtime", "MAIN_TITLE_ASK_SECONDS": 600})
    def test_series_unchanged(self):
        job = self._job(_inception(), video_type="series")
        with patch.object(makemkv, "wait_for_main_title_choice") as mock_wait, \
                patch.object(makemkv, "lookup_runtime_minutes") as mock_lookup:
            selected = makemkv.select_main_title(job)
        self.assertEqual([t.track_number for t in selected], ["0"])
        mock_wait.assert_not_called()
        mock_lookup.assert_not_called()

    @patch.dict("arm.config.config.arm_config", {"MAIN_TITLE_PICK": "runtime", "MAIN_TITLE_ASK_SECONDS": 600})
    def test_no_imdb_unchanged(self):
        job = self._job(_inception(), imdb_id=None, runtime=None)
        with patch.object(makemkv, "wait_for_main_title_choice") as mock_wait:
            selected = makemkv.select_main_title(job)
        self.assertEqual([t.track_number for t in selected], ["0"])
        mock_wait.assert_not_called()

    @patch.dict("arm.config.config.arm_config", {"MAIN_TITLE_PICK": "runtime", "MAIN_TITLE_ASK_SECONDS": 600})
    def test_runtime_match_rips_without_asking(self):
        job = self._job(_inception())
        with patch.object(makemkv, "wait_for_main_title_choice", return_value=["x"]) as mock_wait:
            selected = makemkv.select_main_title(job)
        self.assertEqual([t.track_number for t in selected], ["1"])
        mock_wait.assert_not_called()

    @patch.dict("arm.config.config.arm_config", {"MAIN_TITLE_PICK": "runtime", "MAIN_TITLE_ASK_SECONDS": 600})
    @patch.dict("arm.config.config.arm_config", {"MAIN_TITLE_PICK": "runtime", "MAIN_TITLE_ASK_SECONDS": 600})
    def test_manual_mode_always_asks(self):
        job = self._job(_inception())
        with patch.object(makemkv, "wait_for_main_title_choice", return_value=["x"]) as mock_wait:
            self.assertEqual(makemkv.select_main_title(job, always_ask=True), ["x"])
        args = mock_wait.call_args.args
        self.assertEqual(args[2].track_number, "1")
        self.assertIn("1", [t.track_number for t in args[1]])
        self.assertEqual(args[5], makemkv.MANUAL_PICK_SECONDS)

    @patch.dict("arm.config.config.arm_config", {"MAIN_TITLE_PICK": "runtime", "MAIN_TITLE_ASK_SECONDS": 0})
    def test_manual_mode_asks_without_imdb(self):
        job = self._job(_inception(), imdb_id=None, runtime=None)
        with patch.object(makemkv, "wait_for_main_title_choice", return_value=["x"]) as mock_wait:
            self.assertEqual(makemkv.select_main_title(job, always_ask=True), ["x"])
        self.assertEqual(mock_wait.call_args.args[5], makemkv.MANUAL_PICK_SECONDS)
        self.assertEqual(len(mock_wait.call_args.args[1]), 1)

    @patch.dict("arm.config.config.arm_config", {"MAIN_TITLE_PICK": "runtime", "MAIN_TITLE_ASK_SECONDS": 600})
    def test_asks_when_no_title_matches_runtime(self):
        job = self._job(_inception(), runtime=120)
        with patch.object(makemkv, "wait_for_main_title_choice", return_value=["x"]) as mock_wait:
            self.assertEqual(makemkv.select_main_title(job), ["x"])
        args = mock_wait.call_args.args
        self.assertEqual([t.track_number for t in args[1]], ["0", "1"])
        self.assertEqual(args[5], 600)

    @patch.dict("arm.config.config.arm_config", {"UI_BASE_URL": "http://arm:8080"})
    @patch("arm.ripper.makemkv.notify")
    @patch("arm.ripper.makemkv.utils.database_updater")
    @patch("arm.ripper.makemkv.db")
    @patch("arm.ripper.makemkv.sleep")
    def test_wait_times_out_to_suggested(self, mock_sleep, mock_db, mock_updater, mock_notify):
        tracks = _inception()
        job = self._job(tracks)
        selected = makemkv.wait_for_main_title_choice(
            job, tracks[:2], tracks[1], "runtime match", 148, 15)
        self.assertEqual(selected, [tracks[1]])
        self.assertEqual(mock_sleep.call_count, 3)
        self.assertTrue(tracks[1].process and tracks[1].main_feature)
        self.assertFalse(tracks[0].process or tracks[0].main_feature)
        statuses = [c.args[0].get("status") for c in mock_updater.call_args_list]
        self.assertEqual(statuses[0], "waiting_playlist")
        self.assertEqual(statuses[-1], "ripping")
        self.assertIn("jobdetail?job_id=7", mock_notify.call_args.args[2])

    @patch.dict("arm.config.config.arm_config", {"UI_BASE_URL": "http://arm:8080"})
    @patch("arm.ripper.makemkv.notify")
    @patch("arm.ripper.makemkv.utils.database_updater")
    @patch("arm.ripper.makemkv.db")
    @patch("arm.ripper.makemkv.sleep")
    def test_wait_returns_user_choice(self, mock_sleep, mock_db, mock_updater, mock_notify):
        tracks = _inception()
        job = self._job(tracks)

        def _refresh(obj):
            if obj is job:
                job.manual_start = True
        mock_db.session.refresh.side_effect = _refresh
        query = MagicMock()
        query.filter_by.return_value.all.return_value = [tracks[0]]
        with patch("arm.models.track.Track.query", query, create=True):
            selected = makemkv.wait_for_main_title_choice(
                job, tracks[:2], tracks[1], "runtime match", 148, 600)
        self.assertEqual(selected, [tracks[0]])
        self.assertEqual(mock_sleep.call_count, 1)
        # Both candidates were offered on Home.
        self.assertTrue(tracks[0].process and tracks[1].process)


class TestHomePicker(unittest.TestCase):
    def _job(self):
        tracks = _inception()
        tracks[0].process = True
        tracks[1].process = True
        tracks[1].main_feature = True
        return SimpleNamespace(job_id=7, tracks=tracks, official_runtime=148,
                               config=SimpleNamespace(MINLENGTH="600"))

    def test_versions_picker_lists_candidates(self):
        from arm.ui import json_api
        job = self._job()
        picks = json_api.playlist_picks_for_job(job)
        self.assertEqual([p["track_number"] for p in picks], ["0", "1"])
        self.assertEqual([p["suggested"] for p in picks], [False, True])
        self.assertEqual([p["runtime_match"] for p in picks], [False, True])
        self.assertEqual(json_api.playlist_pick_reason(job), "versions")

    def test_clone_disc_reason(self):
        from arm.ui import json_api
        job = SimpleNamespace(tracks=[_track(n, 7200) for n in range(4)],
                              config=SimpleNamespace(MINLENGTH="600"))
        self.assertEqual(json_api.playlist_pick_reason(job), "clones")


if __name__ == "__main__":
    unittest.main()
