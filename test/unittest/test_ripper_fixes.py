"""Tests for the ripper hardening fixes (manual wait, music naming, drive
release, file moves, abcde clean-up, quoting, filenames, migrations)."""
import datetime
import importlib.util
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

import arm.config.config as cfg  # noqa: E402
from arm.models.job import JobState, lsdvd_disc_title  # noqa: E402
from arm.ripper import music_brainz, utils  # noqa: E402
from arm.title_format import clean_for_filename  # noqa: E402


def _music_job(**kwargs):
    base = dict(
        devpath="/dev/sr0",
        hasnicetitle=True,
        title="Billy Joel Piano Man",
        title_auto="Billy Joel / Piano Man",
        title_manual=None,
        year="1973",
        no_of_titles=2,
        crc_id=None,
        tracks=[],
    )
    base.update(kwargs)
    return SimpleNamespace(**base)


class TestAlbumPick(unittest.TestCase):
    @patch("arm.ripper.utils.database_updater")
    @patch("arm.ripper.utils.db")
    @patch("arm.ripper.utils.time.sleep")
    def test_waits_a_minute_until_timeout(self, mock_sleep, mock_db, mock_updater):
        job = SimpleNamespace(title_manual=None, hasnicetitle=False, disctype="music")
        utils.wait_for_album_pick(job)
        self.assertEqual(mock_sleep.call_count, utils.ALBUM_PICK_SECONDS // 5)
        statuses = [c.args[0].get("status") for c in mock_updater.call_args_list]
        self.assertEqual(statuses[0], JobState.MANUAL_WAIT_STARTED.value)
        self.assertEqual(statuses[-1], JobState.IDLE.value)

    @patch("arm.ripper.utils.database_updater")
    @patch("arm.ripper.utils.db")
    @patch("arm.ripper.utils.time.sleep")
    def test_stops_when_title_picked(self, mock_sleep, mock_db, mock_updater):
        job = SimpleNamespace(title_manual=None, hasnicetitle=False, updated=False, disctype="music")

        def _refresh(obj):
            obj.title_manual = "Picked"
        mock_db.session.refresh.side_effect = _refresh
        utils.wait_for_album_pick(job)
        self.assertEqual(mock_sleep.call_count, 1)
        self.assertTrue(job.hasnicetitle)


class TestMusicIdentity(unittest.TestCase):
    def test_placeholder_title_is_not_identity(self):
        job = _music_job(hasnicetitle=False, title="not identified", title_auto=None)
        self.assertIsNone(utils.music_identity(job))

    def test_unknown_artist_is_not_identity(self):
        job = _music_job(title_auto="Unknown Artist / Piano Man")
        self.assertIsNone(utils.music_identity(job))

    def test_real_identification(self):
        self.assertEqual(utils.music_identity(_music_job()), ("Billy Joel", "Piano Man"))

    def test_manual_pick_wins(self):
        job = _music_job(title_manual="Billy Joel / The Stranger")
        self.assertEqual(utils.music_artist_album(job), ("Billy Joel", "The Stranger"))

    def test_manual_display_title_uses_release(self):
        job = _music_job(title_manual="Billy Joel The Stranger",
                         crc_id="11111111-2222-3333-4444-555555555555")
        with patch("arm.ripper.music_brainz.release_details_for_ui",
                   return_value={"artist": "Billy Joel", "album": "The Stranger"}):
            self.assertEqual(utils.music_artist_album(job), ("Billy Joel", "The Stranger"))

    def test_manual_matching_title_auto_needs_no_lookup(self):
        job = _music_job(title_manual="Billy Joel Piano Man",
                         crc_id="11111111-2222-3333-4444-555555555555")
        with patch("arm.ripper.music_brainz.release_details_for_ui") as details:
            self.assertEqual(utils.music_artist_album(job), ("Billy Joel", "Piano Man"))
        details.assert_not_called()

    @patch("discid.read")
    def test_prepare_skips_cddb_without_identity(self, mock_read):
        mock_read.return_value = SimpleNamespace(freedb_id="a00a3c0a", last_track_num=2)
        job = _music_job(hasnicetitle=False, title="not identified", title_auto=None)
        conf, work = utils.prepare_abcde_names(job, "/etc/arm/config/abcde.conf", disc_ids=["a00a3c0a"])
        self.assertEqual(conf, "/etc/arm/config/abcde.conf")
        self.assertIsNone(work)

    @patch("discid.read")
    def test_prepare_writes_every_disc_id(self, mock_read):
        mock_read.return_value = SimpleNamespace(freedb_id="a00a3c0a", last_track_num=2)
        conf, work = utils.prepare_abcde_names(_music_job(), None, disc_ids=["A00A3C0A", "a00a3c0b"])
        try:
            self.assertTrue(os.path.isfile(os.path.join(work, "a00a3c0a")))
            self.assertTrue(os.path.isfile(os.path.join(work, "a00a3c0b")))
            with open(conf, encoding="utf-8") as handle:
                self.assertIn("CDDBUSELOCAL=y", handle.read())
        finally:
            import shutil
            shutil.rmtree(work, ignore_errors=True)

    def _cover_response(self, body):
        response = MagicMock()
        response.__enter__.return_value = response
        response.iter_content.return_value = [body]
        return response

    @patch("discid.read")
    @patch("arm.ripper.utils.requests.get")
    def test_prepare_hands_arm_cover_to_abcde(self, mock_get, mock_read):
        import shutil
        import subprocess
        mock_read.return_value = SimpleNamespace(last_track_num=2)
        image = b"\xff\xd8\xff" + b"x" * 2000
        mock_get.return_value = self._cover_response(image)
        job = _music_job(poster_url="http://coverartarchive.org/release/abc/1-500.jpg")
        conf, work = utils.prepare_abcde_names(job, None, disc_ids=["a00a3c0a"])
        try:
            self.assertTrue(mock_get.call_args[0][0].startswith("https://coverartarchive.org/"))
            command = os.path.join(work, "arm-glyrc")
            with open(conf, encoding="utf-8") as handle:
                self.assertIn(f"GLYRC={command}", handle.read())
            target = os.path.join(work, "cover.jpg")
            subprocess.run([command, "cover", "--artist", "A B", "--album", "C", "--write", target], check=True)
            with open(target, "rb") as handle:
                self.assertEqual(handle.read(), image)
        finally:
            shutil.rmtree(work, ignore_errors=True)

    @patch("discid.read")
    @patch("arm.ripper.utils.requests.get")
    def test_bad_or_missing_cover_never_stops_the_rip(self, mock_get, mock_read):
        import shutil
        mock_read.return_value = SimpleNamespace(last_track_num=2)
        failures = [
            (None, None),
            ("file:///etc/passwd", None),
            ("https://coverartarchive.org/x", self._cover_response(b"<html>")),
            ("https://coverartarchive.org/x", utils.requests.ConnectionError("down")),
        ]
        for url, result in failures:
            mock_get.side_effect = [result]
            conf, work = utils.prepare_abcde_names(_music_job(poster_url=url), None, disc_ids=["a00a3c0a"])
            try:
                with open(conf, encoding="utf-8") as handle:
                    self.assertNotIn("GLYRC", handle.read())
            finally:
                shutil.rmtree(work, ignore_errors=True)

    def test_cddb_titles_are_sanitized(self):
        job = _music_job(tracks=[
            SimpleNamespace(track_number="1", filename="Song / Other\nLine"),
            SimpleNamespace(track_number="2", filename="Second"),
        ])
        text = utils.build_abcde_cddb(job, "a00a3c0a", 3)
        self.assertIn("TTITLE0=Song - Other Line", text)
        self.assertIn("TTITLE1=Second", text)
        self.assertIn("TTITLE2=Track 3", text)
        self.assertIn("DTITLE=Billy Joel / Piano Man", text)


class TestMusicBrainzRetry(unittest.TestCase):
    def test_needs_identification(self):
        self.assertTrue(music_brainz.needs_identification(_music_job(hasnicetitle=False)))
        self.assertTrue(music_brainz.needs_identification(_music_job(title="not identified")))
        self.assertFalse(music_brainz.needs_identification(_music_job()))
        self.assertFalse(music_brainz.needs_identification(
            _music_job(hasnicetitle=False, title_manual="Picked")))

    @patch("arm.ripper.music_brainz.u.database_updater")
    @patch("arm.ripper.music_brainz.time.sleep")
    @patch("arm.ripper.music_brainz.main", side_effect=["", "Billy Joel Piano Man"])
    def test_retry_until_identified(self, mock_main, mock_sleep, mock_updater):
        with patch.dict(cfg.arm_config, {"GET_AUDIO_TITLE": "musicbrainz"}):
            result = music_brainz.identify_with_retry(_music_job(), delays=(5, 15))
        self.assertEqual(result, "Billy Joel Piano Man")
        self.assertEqual(mock_main.call_count, 2)
        mock_sleep.assert_called_once_with(5)
        mock_updater.assert_called_once()

    @patch("arm.ripper.music_brainz.time.sleep")
    @patch("arm.ripper.music_brainz.main", return_value="")
    def test_retry_gives_up(self, mock_main, mock_sleep):
        with patch.dict(cfg.arm_config, {"GET_AUDIO_TITLE": "musicbrainz"}):
            self.assertEqual(music_brainz.identify_with_retry(_music_job(), delays=(1, 2)), "")
        self.assertEqual(mock_main.call_count, 3)

    def test_placeholder_names(self):
        for name in ("not identified", "Unknown Artist", " unknown  album ", "", None):
            self.assertTrue(music_brainz.is_placeholder_title(name), name)
        self.assertFalse(music_brainz.is_placeholder_title("Various Artists"))


class TestApplyRelease(unittest.TestCase):
    RELEASE = {
        "id": "11111111-2222-3333-4444-555555555555",
        "title": "The Stranger",
        "date": "1977-09-29",
        "artist-credit": [{"artist": {"name": "Billy Joel"}}],
        "medium-list": [{"format": "CD", "track-list": [
            {"number": "1", "recording": {"title": "Movin' Out", "length": "210000"}},
            {"number": "2", "recording": {"title": "The Stranger", "length": "300000"}},
        ]}],
    }

    @patch("arm.ripper.music_brainz.get_cd_art", return_value=False)
    @patch("arm.ripper.music_brainz.resolve_cover_url", return_value="http://x/cover.jpg")
    @patch("arm.ripper.music_brainz.u.database_updater")
    @patch("arm.ripper.music_brainz.u.put_track")
    @patch("arm.ripper.music_brainz.u.delete_job_tracks")
    @patch("arm.ripper.music_brainz.fetch_release")
    def test_replaces_tracks_and_names(self, mock_fetch, mock_delete, mock_put, mock_updater, *_):
        mock_fetch.return_value = self.RELEASE
        job = _music_job(job_id=7, arm_version="x")
        title = music_brainz.apply_release(job, self.RELEASE["id"])
        self.assertEqual(title, "Billy Joel The Stranger")
        mock_delete.assert_called_once_with(job)
        self.assertEqual([c.args[7] for c in mock_put.call_args_list], ["Movin' Out", "The Stranger"])
        args = mock_updater.call_args.args[0]
        self.assertEqual(args["title_auto"], "Billy Joel / The Stranger")
        self.assertEqual(args["title_manual"], "Billy Joel The Stranger")
        self.assertEqual(args["crc_id"], self.RELEASE["id"])

    @patch("arm.ripper.music_brainz.u.delete_job_tracks")
    @patch("arm.ripper.music_brainz.fetch_release", return_value=None)
    def test_lookup_failure_leaves_job(self, _fetch, mock_delete):
        self.assertEqual(music_brainz.apply_release(_music_job(), self.RELEASE["id"]), "")
        mock_delete.assert_not_called()

    @patch("arm.ripper.music_brainz.apply_release", return_value="x")
    def test_manual_pick_applied_once(self, mock_apply):
        mbid = self.RELEASE["id"]
        self.assertTrue(music_brainz.apply_manual_pick(
            _music_job(title_manual="Billy Joel The Stranger", crc_id=mbid)))
        self.assertFalse(music_brainz.apply_manual_pick(
            _music_job(title_manual="Billy Joel Piano Man", crc_id=mbid)))
        self.assertFalse(music_brainz.apply_manual_pick(_music_job()))
        self.assertEqual(mock_apply.call_count, 1)


class TestDeadJobReleasesDrive(unittest.TestCase):
    def _job(self, **kwargs):
        base = dict(job_id=5, pid=4242, pid_hash=None, status="ripping", ejected=False,
                    start_time=datetime.datetime.now() - datetime.timedelta(minutes=1))
        base.update(kwargs)
        job = MagicMock(**base)
        job.run_time = 60
        return job

    @patch("arm.ripper.utils.psutil.Process", side_effect=__import__("psutil").NoSuchProcess(4242))
    def test_dead_pid_is_not_alive(self, _proc):
        self.assertFalse(utils.job_process_alive(self._job()))

    @patch("arm.ripper.utils.psutil.Process")
    def test_reused_pid_is_not_alive(self, mock_proc):
        proc = mock_proc.return_value
        proc.status.return_value = "running"
        proc.create_time.return_value = datetime.datetime.now().timestamp()
        job = self._job(start_time=datetime.datetime.now() - datetime.timedelta(hours=2), pid_hash=123)
        self.assertFalse(utils.job_process_alive(job))

    @patch("arm.ripper.utils.psutil.Process")
    def test_own_process_is_alive(self, mock_proc):
        proc = mock_proc.return_value
        proc.status.return_value = "running"
        proc.create_time.return_value = (datetime.datetime.now() - datetime.timedelta(hours=1)).timestamp()
        self.assertTrue(utils.job_process_alive(self._job()))

    def test_run_time_without_start(self):
        from arm.models.job import Job
        self.assertEqual(Job.run_time.fget(SimpleNamespace(start_time=None)), 0)

    @patch("arm.ripper.utils.fail_dead_job")
    @patch("arm.ripper.utils.job_process_alive", return_value=False)
    @patch("arm.ripper.utils.SystemDrives")
    @patch("arm.ripper.utils.db")
    def test_crashed_job_does_not_block(self, mock_db, mock_drives, _alive, mock_fail):
        stale = self._job()
        mock_db.session.query.return_value.filter.return_value.all.return_value = [stale]
        drive = MagicMock(processing=True, job_current=stale)
        mock_drives.query.filter_by.return_value.first.return_value = drive
        utils.duplicate_run_check("/dev/sr0")  # must not raise
        self.assertTrue(mock_fail.called)

    @patch("arm.ripper.utils.job_process_alive", return_value=True)
    @patch("arm.ripper.utils.SystemDrives")
    @patch("arm.ripper.utils.db")
    def test_live_job_still_blocks(self, mock_db, mock_drives, _alive):
        live = self._job(start_time=None)
        mock_db.session.query.return_value.filter.return_value.all.return_value = []
        mock_drives.query.filter_by.return_value.first.return_value = MagicMock(processing=True, job_current=live)
        with self.assertRaises(utils.RipperException):
            utils.duplicate_run_check("/dev/sr0")

    @patch("arm.ripper.utils.release_job_drive")
    @patch("arm.ripper.utils.time.sleep")
    @patch("arm.ripper.utils.db")
    def test_finalize_retries_and_releases(self, mock_db, _sleep, mock_release):
        mock_db.session.commit.side_effect = [Exception("database is locked"), None]
        job = SimpleNamespace(job_id=3, start_time=None, eject=MagicMock(), status="ripping")
        self.assertTrue(utils.finalize_job(job, JobState.FAILURE.value, errors="boom"))
        self.assertEqual(job.status, "fail")
        self.assertEqual(job.errors, "boom")
        mock_release.assert_called_once_with(job)
        job.eject.assert_called_once()

    @patch("arm.ripper.utils.release_job_drive")
    @patch("arm.ripper.utils.time.sleep")
    @patch("arm.ripper.utils.db")
    def test_finalize_never_raises(self, mock_db, _sleep, mock_release):
        mock_db.session.commit.side_effect = Exception("disk I/O error")
        mock_db.engine.begin.side_effect = Exception("still broken")
        job = SimpleNamespace(job_id=3, start_time=None, eject=MagicMock(side_effect=OSError("x")))
        self.assertFalse(utils.finalize_job(job, JobState.SUCCESS.value))
        mock_release.assert_called_once_with(job)


class TestMovesKeepRawFiles(unittest.TestCase):
    def test_case_insensitive_clash_counts_as_existing(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "Movie (2010)"))
            self.assertTrue(utils.path_exists_ci(os.path.join(tmp, "movie (2010)")))
            self.assertFalse(utils.path_exists_ci(os.path.join(tmp, "Other")))

    def test_move_into_existing_name_fails_and_keeps_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "a.mkv")
            dst = os.path.join(tmp, "out", "Movie.mkv")
            os.makedirs(os.path.dirname(dst))
            open(src, "w").close()
            open(os.path.join(tmp, "out", "MOVIE.mkv"), "w").close()
            self.assertFalse(utils.move_files_main(src, dst, tmp))
            self.assertTrue(os.path.isfile(src))

    @patch("arm.ripper.utils.database_updater")
    def test_skipped_move_blocks_raw_deletion(self, _updater):
        with tempfile.TemporaryDirectory() as tmp:
            raw = os.path.join(tmp, "raw")
            os.makedirs(raw)
            job = SimpleNamespace(errors=None)
            utils.record_move_problem(job, "title_t00.mkv was not moved")
            with patch.dict(cfg.arm_config, {"DELRAWFILES": True}):
                utils.delete_raw_files([raw], job=job)
            self.assertTrue(os.path.isdir(raw))
            with patch.dict(cfg.arm_config, {"DELRAWFILES": True}):
                utils.delete_raw_files([raw], job=SimpleNamespace())
            self.assertFalse(os.path.isdir(raw))

    def test_unique_output_dir_and_relocate(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.path.join(tmp, "Old Title")
            os.makedirs(old)
            open(os.path.join(old, "poster.png"), "w").close()
            os.makedirs(os.path.join(tmp, "new title"))
            job = SimpleNamespace(stage="123")
            new = utils.unique_output_dir(os.path.join(tmp, "New Title"), job)
            self.assertEqual(os.path.basename(new), "New Title_123")
            utils.relocate_dir_contents(old, new)
            self.assertTrue(os.path.isfile(os.path.join(new, "poster.png")))
            self.assertFalse(os.path.exists(old))

    def test_relocate_keeps_non_empty_old_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.path.join(tmp, "Old")
            new = os.path.join(tmp, "New")
            os.makedirs(old)
            os.makedirs(new)
            open(os.path.join(old, "poster.png"), "w").close()
            open(os.path.join(new, "POSTER.png"), "w").close()
            utils.relocate_dir_contents(old, new)
            self.assertTrue(os.path.isfile(os.path.join(old, "poster.png")))


class TestQuoting(unittest.TestCase):
    @patch("arm.models.job.subprocess.run")
    def test_lsdvd_title_without_shell(self, mock_run):
        mock_run.return_value = SimpleNamespace(stdout=b"Disc Title: MY_MOVIE\nTitle: 01\n")
        self.assertEqual(lsdvd_disc_title("/dev/sr0"), "MY_MOVIE")
        self.assertEqual(mock_run.call_args.args[0], ["lsdvd", "/dev/sr0"])

    @patch("arm.models.job.subprocess.run", side_effect=OSError("no lsdvd"))
    def test_lsdvd_failure_is_blank(self, _run):
        self.assertEqual(lsdvd_disc_title("/dev/sr0"), "")


class TestFilenames(unittest.TestCase):
    def test_trailing_dots_and_spaces(self):
        self.assertEqual(clean_for_filename("Movie."), "Movie")
        self.assertEqual(clean_for_filename("Movie . "), "Movie")

    def test_dot_names_fall_back(self):
        for value in ("", ".", "..", "...", " . "):
            self.assertEqual(clean_for_filename(value), "untitled", value)

    def test_illegal_and_control_chars(self):
        self.assertEqual(clean_for_filename('a<b>c"d|e?f*g\x07h'), "abcdefgh")

    def test_reserved_names(self):
        self.assertEqual(clean_for_filename("CON"), "CON disc")
        self.assertEqual(clean_for_filename("nul."), "nul disc")

    def test_long_name_never_ends_in_dot(self):
        name = clean_for_filename(("word. " * 60), max_length=50)
        self.assertFalse(name.endswith((".", " ")))

    def test_blank_fallback_kept(self):
        self.assertEqual(clean_for_filename("...", fallback=""), "")


class TestDropNotificationsMigration(unittest.TestCase):
    def test_upgrade_without_table(self):
        import sqlalchemy as sa
        from alembic.operations import Operations
        from alembic.runtime.migration import MigrationContext
        path = os.path.abspath(os.path.join(
            os.path.dirname(__file__), "../../arm/migrations/versions/c8f4e1a90b21_drop_notifications.py"))
        spec = importlib.util.spec_from_file_location("mig_c8f4", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        engine = sa.create_engine("sqlite://")
        with engine.begin() as conn:
            with Operations.context(MigrationContext.configure(conn)):
                module.upgrade()  # no table: must not raise
            conn.execute(sa.text("CREATE TABLE notifications (id INTEGER PRIMARY KEY)"))
            with Operations.context(MigrationContext.configure(conn)):
                module.upgrade()
            self.assertFalse(sa.inspect(conn).has_table("notifications"))


if __name__ == '__main__':
    unittest.main()
