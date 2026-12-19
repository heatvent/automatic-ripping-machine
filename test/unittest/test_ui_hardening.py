"""Tests for the web UI hardening (XSS, CSRF/POST-only, auth, config writers)."""
import datetime
import os
import sqlite3
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import psutil
import yaml

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

from arm.ui import app, security  # noqa: E402
from arm.ui import routes  # noqa: E402  (registers app error handlers before any request)
from arm.ui.settings.abcde_utils import (  # noqa: E402
    apply_abcde_updates,
    format_abcde_value,
    parse_abcde_values,
    validate_abcde_form,
)

UI_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../arm/ui'))


class TestFlashEscaping(unittest.TestCase):
    def test_no_safe_filter_on_flash_messages(self):
        for rel in ("templates/base.html", "database/templates/support/base_simple.html"):
            with open(os.path.join(UI_DIR, rel), encoding="utf-8") as handle:
                text = handle.read()
            self.assertNotIn("message|safe", text.replace(" ", ""), rel)

    def test_flash_is_escaped_when_rendered(self):
        from flask import flash, render_template_string
        with app.test_request_context("/"):
            flash("<script>alert(1)</script>", "danger")
            html = render_template_string(
                "{% for c, message in get_flashed_messages(with_categories=true) %}"
                "<p>{{ message }}</p>{% endfor %}"
            )
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)


class TestPostOnlyAndCsrf(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self._csrf = app.config.get("WTF_CSRF_ENABLED", True)
        app.config["WTF_CSRF_ENABLED"] = True

    def tearDown(self):
        app.config["WTF_CSRF_ENABLED"] = self._csrf

    def test_state_changing_routes_reject_get(self):
        for path in ("/systemdrivescan", "/testapprise", "/updatesysinfo", "/logout",
                     "/drive/eject/1", "/drive/open/1", "/drive/close/1",
                     "/drive/remove/1", "/drive/manual/1", "/updatetitle"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 405, path)

    @patch("arm.ui.utils.authenticated_state", return_value=True)
    def test_json_write_modes_reject_get(self, _auth):
        for mode in ("delete", "abandon", "restart", "select_playlist", "fixperms", "send_item"):
            response = self.client.get(f"/json?mode={mode}&job=1")
            self.assertEqual(response.status_code, 405, mode)
            self.assertFalse(response.get_json()["success"])

    def test_post_without_csrf_token_is_rejected(self):
        for path in ("/json?mode=restart", "/logout", "/systemdrivescan", "/updatesysinfo"):
            response = self.client.post(path)
            self.assertEqual(response.status_code, 400, path)

    def test_session_cookie_flags(self):
        self.assertTrue(app.config["SESSION_COOKIE_HTTPONLY"])
        self.assertIn(app.config["SESSION_COOKIE_SAMESITE"], ("Lax", "Strict"))
        self.assertGreater(app.config["MAX_CONTENT_LENGTH"], 0)

    def test_csrf_meta_in_head(self):
        with open(os.path.join(UI_DIR, "templates/head.html"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn('name="csrf-token"', text)
        self.assertIn("X-CSRFToken", text)


class TestLoginRequired(unittest.TestCase):
    def test_settings_actions_require_login(self):
        from arm.ui.settings import settings
        for func in (settings.system_drive_scan, settings.testapprise, settings.update_sysinfo):
            # flask_login.login_required wraps the view; the original is kept on __wrapped__
            self.assertTrue(hasattr(func, "__wrapped__"), func.__name__)


class TestAbcdeQuoting(unittest.TestCase):
    def test_values_are_single_quoted(self):
        self.assertEqual(format_abcde_value("flac"), "'flac'")
        self.assertEqual(format_abcde_value(""), "''")
        self.assertEqual(format_abcde_value("it's"), "'it'\\''s'")
        self.assertEqual(format_abcde_value("$(reboot)"), "'$(reboot)'")

    def test_line_breaks_rejected(self):
        for bad in ("a\nb", "a\rb", "a\x00b"):
            with self.assertRaises(ValueError):
                format_abcde_value(bad)

    def test_injection_round_trips_as_literal(self):
        conf = "CDDBMETHOD=musicbrainz\n"
        updated = apply_abcde_updates(conf, {"CDDBMETHOD": "x'; touch /tmp/pwn; '"})
        values, _active = parse_abcde_values(updated)
        self.assertEqual(values["CDDBMETHOD"], "x'; touch /tmp/pwn; '")
        self.assertNotIn("\n'", updated)

    def test_unchanged_values_keep_original_line(self):
        conf = 'OUTPUTDIR="$HOME/music"\nMAXPROCS=2\n'
        updated = apply_abcde_updates(conf, {"MAXPROCS": "2"})
        self.assertEqual(updated, conf)

    def test_form_validation(self):
        errors = validate_abcde_form({
            "ACTIONS": "read,encode;reboot",
            "OUTPUTTYPE": "flac mp3",
            "MAXPROCS": "4 ",
        })
        self.assertIn("ACTIONS", errors)
        self.assertIn("OUTPUTTYPE", errors)
        self.assertNotIn("MAXPROCS", errors)
        self.assertIn("MAXPROCS", validate_abcde_form({"MAXPROCS": "\u0664"}))
        self.assertEqual(validate_abcde_form({"ACTIONS": "read,encode,tag", "OUTPUTTYPE": "flac,mp3"}), {})


class TestYamlWriter(unittest.TestCase):
    def test_yaml_scalar(self):
        self.assertEqual(security.yaml_scalar(True), "true")
        self.assertEqual(security.yaml_scalar("False"), "false")
        self.assertEqual(security.yaml_scalar("42"), "42")
        dumped = security.yaml_scalar("a\nINJECTED: 1")
        self.assertEqual(yaml.safe_load(f"KEY: {dumped}"), {"KEY": "a\nINJECTED: 1"})

    def test_yaml_key_ok(self):
        self.assertTrue(security.yaml_key_ok("OMDB_API_KEY"))
        self.assertFalse(security.yaml_key_ok("A: b"))
        self.assertFalse(security.yaml_key_ok(""))

    def test_bad_content_leaves_file_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "arm.yaml")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("RIPMETHOD: mkv\n")
            for bad in ("RIPMETHOD: [unclosed\n", "- a list\n", "OTHER: 1\n"):
                with self.assertRaises(ValueError):
                    security.safe_write_yaml(path, bad, required_keys={"RIPMETHOD"})
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "RIPMETHOD: mkv\n")

    def test_good_content_replaced_with_backup(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "arm.yaml")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("RIPMETHOD: mkv\n")
            security.safe_write_yaml(path, "RIPMETHOD: backup\n", required_keys={"RIPMETHOD"})
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(yaml.safe_load(handle), {"RIPMETHOD": "backup"})
            with open(path + ".bak", encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "RIPMETHOD: mkv\n")


class TestSecretPlaceholder(unittest.TestCase):
    def test_mask_never_leaks(self):
        self.assertEqual(security.mask_secret("1a2b3c4d"), security.SECRET_PLACEHOLDER)
        self.assertNotIn("7", security.mask_secret("1a2b3c4d"))
        self.assertEqual(security.mask_secret(""), "")

    def test_restore_keeps_stored_secret(self):
        self.assertEqual(security.restore_secret(security.SECRET_PLACEHOLDER, "abc"), "abc")
        self.assertEqual(security.restore_secret("", "abc"), "abc")
        self.assertEqual(security.restore_secret("new", "abc"), "new")


class TestTitleInput(unittest.TestCase):
    def test_year(self):
        self.assertTrue(security.year_is_valid("2011"))
        self.assertTrue(security.year_is_valid(""))
        self.assertFalse(security.year_is_valid("20111"))
        self.assertFalse(security.year_is_valid("<b>"))

    def test_poster(self):
        self.assertEqual(security.clean_poster_url("https://example.com/a.jpg"), "https://example.com/a.jpg")
        self.assertEqual(security.clean_poster_url("javascript:alert(1)"), "")
        self.assertEqual(security.clean_poster_url('https://x/"onerror="a'), "")

    def test_control_chars(self):
        self.assertEqual(security.strip_control_chars("A\x00B\nC\x1b"), "ABC")


class TestProgramSettings(unittest.TestCase):
    def test_command_setting(self):
        self.assertIsNone(security.command_setting_error("HandBrakeCLI"))
        self.assertIsNotNone(security.command_setting_error("HandBrakeCLI; rm -rf /"))
        self.assertIsNotNone(security.command_setting_error("$(id)"))
        self.assertIsNotNone(security.command_setting_error("/no/such/binary"))
        self.assertIsNone(security.command_setting_error("/bin/sh"))

    def test_abcde_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            arm_yaml = os.path.join(tmp, "arm.yaml")
            self.assertIsNone(security.abcde_path_error(os.path.join(tmp, "abcde.conf"), arm_yaml))
            self.assertIsNotNone(security.abcde_path_error("/etc/passwd", arm_yaml))
            self.assertIsNotNone(security.abcde_path_error(os.path.join(tmp, "x.sh"), arm_yaml))
            self.assertIsNotNone(security.abcde_path_error(os.path.join(tmp, "../evil.conf"), arm_yaml))


class TestLoginThrottle(unittest.TestCase):
    def test_lockout_after_five_failures(self):
        now = [1000.0]
        throttle = security.LoginThrottle(max_failures=5, lockout=30, clock=lambda: now[0])
        for _ in range(4):
            throttle.failure("1.2.3.4")
        self.assertEqual(throttle.seconds_left("1.2.3.4"), 0)
        throttle.failure("1.2.3.4")
        self.assertGreater(throttle.seconds_left("1.2.3.4"), 0)
        self.assertEqual(throttle.seconds_left("5.6.7.8"), 0)
        now[0] += 31
        self.assertEqual(throttle.seconds_left("1.2.3.4"), 0)

    def test_fingerprint_changes_with_password(self):
        a = security.password_fingerprint(b"hash-a", "key")
        b = security.password_fingerprint(b"hash-b", "key")
        self.assertNotEqual(a, b)
        self.assertEqual(a, security.password_fingerprint(b"hash-a", "key"))


class TestAbandonPidCheck(unittest.TestCase):
    def _job(self, **kw):
        base = dict(pid=4242, pid_hash=None, start_time=datetime.datetime.now())
        base.update(kw)
        return SimpleNamespace(**base)

    def _proc(self, cmdline, created):
        proc = MagicMock()
        proc.cmdline.return_value = cmdline
        proc.create_time.return_value = created
        return proc

    def test_kills_only_matching_ripper(self):
        from arm.ui import json_api
        job = self._job()
        started = job.start_time.timestamp()
        with patch("arm.ui.json_api.psutil.Process",
                   return_value=self._proc(["python3", "/opt/arm/arm/ripper/main.py", "-d", "sr0"], started - 2)):
            self.assertTrue(json_api.verify_job_process(job)[0])
        with patch("arm.ui.json_api.psutil.Process",
                   return_value=self._proc(["/usr/sbin/sshd"], started - 2)):
            self.assertFalse(json_api.verify_job_process(job)[0])
        with patch("arm.ui.json_api.psutil.Process",
                   return_value=self._proc(["python3", "/opt/arm/arm/ripper/main.py"], started + 86400)):
            self.assertFalse(json_api.verify_job_process(job)[0])
        with patch("arm.ui.json_api.psutil.Process", side_effect=psutil.NoSuchProcess(4242)):
            self.assertFalse(json_api.verify_job_process(job)[0])
        self.assertFalse(json_api.verify_job_process(self._job(pid=None))[0])

    def test_abandon_does_not_kill_unverified_pid(self):
        from arm.ui import json_api
        job = MagicMock(job_id=1, pid=4242, status="video_ripping", pid_hash=None,
                        start_time=datetime.datetime.now(), disctype="dvd", video_type="movie")
        with patch.object(json_api.Job, "query") as query, \
                patch("arm.ui.json_api.verify_job_process", return_value=(False, "not ours")), \
                patch("arm.ui.json_api.terminate_process") as kill, \
                patch("arm.ui.json_api.db"):
            query.get.return_value = job
            result = json_api.abandon_job("1")
        kill.assert_not_called()
        self.assertTrue(result["success"])
        self.assertEqual(job.status, "fail")

    def test_abandon_refuses_finished_job(self):
        from arm.ui import json_api
        job = MagicMock(job_id=1, pid=4242, status="success")
        with patch.object(json_api.Job, "query") as query, \
                patch("arm.ui.json_api.terminate_process") as kill, \
                patch("arm.ui.json_api.db"):
            query.get.return_value = job
            result = json_api.abandon_job("1")
        kill.assert_not_called()
        self.assertFalse(result["success"])


class TestRestoreValidation(unittest.TestCase):
    def test_rejects_non_arm_database(self):
        from arm.ui.settings import maintenance
        from arm.ui.settings.backup_zip import BackupError
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "arm.db")
            conn = sqlite3.connect(path)
            conn.execute("CREATE TABLE other (x INTEGER)")
            conn.commit()
            conn.close()
            with self.assertRaises(BackupError):
                maintenance._validate_db_member(path)
            conn = sqlite3.connect(path)
            conn.execute("CREATE TABLE job (job_id INTEGER)")
            conn.execute("CREATE TABLE user (user_id INTEGER)")
            conn.commit()
            conn.close()
            maintenance._validate_db_member(path)

    def test_rejects_bad_yaml(self):
        from arm.ui.settings import maintenance
        from arm.ui.settings.backup_zip import BackupError
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "arm.yaml")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("RIPMETHOD: [\n")
            with self.assertRaises(BackupError):
                maintenance._validate_yaml_member(path, "arm.yaml")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("HANDBRAKE_CLI: 'nice; reboot'\n")
            with self.assertRaises(BackupError):
                maintenance._validate_arm_yaml(path)


class TestJsonErrorHandler(unittest.TestCase):
    def test_json_error_is_500_and_generic(self):
        with app.test_request_context("/json?mode=x"):
            response = routes.handle_exception(RuntimeError("secret detail /etc/arm"))
        self.assertEqual(response.status_code, 500)
        self.assertNotIn(b"secret detail", response.get_data())


if __name__ == '__main__':
    unittest.main()
