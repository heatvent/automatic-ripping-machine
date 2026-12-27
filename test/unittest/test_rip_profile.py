"""Settings → Rip Profile: mapping both ways and the /rip_profile route."""
import os
import re
import sys
import unittest
from unittest.mock import patch

import yaml
from flask import g, has_app_context

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

from arm.ui import app  # noqa: E402
from arm.ui import routes  # noqa: E402,F401  (registers app error handlers)
from arm.ui.settings import rip_profile as rp  # noqa: E402

BASE_CONFIG = {
    "MAINFEATURE": True,
    "MKV_LANG": "eng",
    "MKV_AUDIO": "best",
    "MKV_SUBTITLES": "one_plus_forced",
    "MKV_EXCLUDE_COMMENTARY": True,
}

FULL_FORM = {
    "scope": "main",
    "audio": "best",
    "lang": "eng",
    "checkboxes_present": "1",
    "subs_forced": "1",
    "subs_full": "1",
}


class TestProfileFromConfig(unittest.TestCase):
    def test_reads_owner_profile(self):
        profile = rp.profile_from_config(BASE_CONFIG)
        self.assertTrue(profile["main_feature"])
        self.assertEqual(profile["audio"], "best")
        self.assertEqual(profile["lang"], "eng")
        self.assertTrue(profile["subs_forced"])
        self.assertTrue(profile["subs_full"])
        self.assertFalse(profile["subs_advanced"])
        self.assertFalse(profile["keep_commentary"])

    def test_subtitle_values_to_checkboxes(self):
        cases = {
            "one_plus_forced": (True, True, False),
            "forced": (True, False, False),
            "one": (False, True, False),
            "none": (False, False, False),
            "all": (True, True, True),
        }
        for value, (forced, full, advanced) in cases.items():
            profile = rp.profile_from_config(dict(BASE_CONFIG, MKV_SUBTITLES=value))
            self.assertEqual((profile["subs_forced"], profile["subs_full"], profile["subs_advanced"]),
                             (forced, full, advanced), value)

    def test_string_booleans_and_missing_keys(self):
        profile = rp.profile_from_config({"MAINFEATURE": "false"})
        self.assertFalse(profile["main_feature"])
        self.assertEqual(profile["lang"], "eng")
        self.assertEqual(profile["audio"], "best")
        self.assertEqual(profile["subtitles"], "one_plus_forced")
        self.assertFalse(profile["keep_commentary"])

    def test_commentary_inverted(self):
        profile = rp.profile_from_config(dict(BASE_CONFIG, MKV_EXCLUDE_COMMENTARY=False))
        self.assertTrue(profile["keep_commentary"])

    def test_summary(self):
        summary = rp.profile_summary(rp.profile_from_config(BASE_CONFIG))
        self.assertEqual(
            summary,
            "Lossless MKV · Main Movie · Best English Lossless Audio · English Forced + Full Subtitles",
        )
        whole = rp.profile_summary(rp.profile_from_config(dict(
            BASE_CONFIG, MAINFEATURE=False, MKV_AUDIO="all",
            MKV_SUBTITLES="forced", MKV_EXCLUDE_COMMENTARY=False)))
        self.assertTrue(whole.startswith("Lossless MKV · Whole Disc (Extras to Extras Folder)"))
        self.assertIn("All English Audio Tracks", whole)
        self.assertIn("English Forced Subtitles Only", whole)
        self.assertIn("Commentary Kept", whole)
        # Old transcode settings no longer change the summary
        self.assertEqual(rp.profile_summary(rp.profile_from_config(dict(BASE_CONFIG, SKIP_TRANSCODE=False))),
                         summary)

    def test_summary_plain_words(self):
        odd = rp.profile_summary(rp.profile_from_config(dict(
            BASE_CONFIG, MKV_AUDIO="besttrack", MKV_SUBTITLES="one_plus_forced_sdh")))
        self.assertIn("English Audio (Custom Setting)", odd)
        self.assertIn("Custom Subtitle Setting", odd)
        self.assertNotIn("besttrack", odd)
        self.assertNotIn("one_plus_forced", odd)
        all_subs = rp.profile_summary(rp.profile_from_config(dict(
            BASE_CONFIG, MKV_AUDIO="none", MKV_SUBTITLES="all")))
        self.assertIn("No Audio", all_subs)
        self.assertIn("All English Subtitle Tracks", all_subs)


class TestUpdatesFromForm(unittest.TestCase):
    def updates(self, form, config=None):
        return rp.updates_from_form(form, config or BASE_CONFIG)

    def test_full_form_maps_to_keys(self):
        updates, errors = self.updates(FULL_FORM)
        self.assertEqual(errors, {})
        self.assertNotIn("SKIP_TRANSCODE", updates)
        self.assertEqual(updates["MAINFEATURE"], "true")
        self.assertEqual(updates["MKV_AUDIO"], "best")
        self.assertEqual(updates["MKV_LANG"], "eng")
        self.assertEqual(updates["MKV_EXCLUDE_COMMENTARY"], "true")
        # subtitles unchanged → not rewritten
        self.assertNotIn("MKV_SUBTITLES", updates)

    def test_subtitle_checkboxes_to_values(self):
        cases = {
            (True, True): "one_plus_forced",
            (True, False): "forced",
            (False, True): "one",
            (False, False): "none",
        }
        for (forced, full), value in cases.items():
            form = dict(FULL_FORM)
            form.pop("subs_forced")
            form.pop("subs_full")
            if forced:
                form["subs_forced"] = "1"
            if full:
                form["subs_full"] = "1"
            # start from a value that differs from every combination
            updates, errors = self.updates(form, dict(BASE_CONFIG, MKV_SUBTITLES="all"))
            self.assertEqual(errors, {})
            if (forced, full) == (True, True):
                self.assertNotIn("MKV_SUBTITLES", updates, "all stays when boxes unchanged")
            else:
                self.assertEqual(updates["MKV_SUBTITLES"], value)
            updates, _ = self.updates(form, dict(BASE_CONFIG, MKV_SUBTITLES="none" if forced or full else "one"))
            self.assertEqual(updates["MKV_SUBTITLES"], value)

    def test_whole_disc_all_audio_keep_commentary(self):
        form = dict(FULL_FORM, scope="whole", audio="all", lang="fre", keep_commentary="1",
                    video="compressed", preset_dvd="Fast 1080p30")
        updates, errors = self.updates(form)
        self.assertEqual(errors, {})
        self.assertEqual(updates["MAINFEATURE"], "false")
        self.assertEqual(updates["MKV_AUDIO"], "all")
        self.assertEqual(updates["MKV_LANG"], "fre")
        # Old video/preset fields are ignored
        for key in ("SKIP_TRANSCODE", "HB_PRESET_DVD"):
            self.assertNotIn(key, updates)
        self.assertEqual(updates["MKV_EXCLUDE_COMMENTARY"], "false")

    def test_bad_values_rejected(self):
        form = dict(FULL_FORM, scope="y", audio="none", lang="e n")
        updates, errors = self.updates(form)
        self.assertEqual(set(errors), {"scope", "audio", "lang"})
        for key in ("MAINFEATURE", "MKV_AUDIO", "MKV_LANG"):
            self.assertNotIn(key, updates)

    def test_missing_sections_leave_keys_alone(self):
        updates, errors = self.updates({})
        self.assertEqual((updates, errors), ({}, {}))


class TestRipProfileRoute(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self._saved = {key: app.config.get(key) for key in ("WTF_CSRF_ENABLED", "LOGIN_DISABLED")}
        app.config["WTF_CSRF_ENABLED"] = True
        app.config["LOGIN_DISABLED"] = True
        # An app context stays pushed between tests, so Flask-WTF's per-context
        # token cache (g.csrf_token) would leak from one test client to the next.
        if has_app_context():
            g.pop("csrf_token", None)

    def tearDown(self):
        for key, value in self._saved.items():
            app.config[key] = value

    def _token(self):
        response = self.client.get("/rip_profile")
        self.assertEqual(response.status_code, 200)
        match = re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', response.get_data(as_text=True))
        if not match:
            match = re.search(r'id="csrf_token" name="csrf_token"[^>]*value="([^"]+)"',
                              response.get_data(as_text=True))
        self.assertIsNotNone(match)
        return match.group(1)

    def test_get_renders(self):
        response = self.client.get("/rip_profile")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("Rip Profile", html)
        self.assertNotIn('name="video"', html)
        self.assertNotIn("preset_dvd", html)
        self.assertIn('name="subs_forced"', html)
        self.assertIn("Rip Profile:", html)
        self.assertIn('aria-label="Settings pages"', html)  # Rip Profile | System switch
        self.assertIn('id="audio-cds"', html)
        self.assertIn('id="abcdeSettings"', html)

    def test_settings_page_links_to_profile(self):
        path = os.path.join(os.path.dirname(__file__),
                            "../../arm/ui/settings/templates/settings/settings.html")
        with open(os.path.abspath(path), encoding="utf-8") as handle:
            self.assertIn("route_settings.rip_profile", handle.read())

    def test_template_has_no_safe_filter(self):
        path = os.path.join(os.path.dirname(__file__),
                            "../../arm/ui/settings/templates/settings/rip_profile.html")
        with open(os.path.abspath(path), encoding="utf-8") as handle:
            self.assertNotIn("|safe", handle.read().replace(" ", ""))

    @patch("arm.ui.utils.write_arm_yaml")
    def test_post_without_csrf_rejected(self, write):
        response = self.client.post("/rip_profile", data=dict(FULL_FORM, scope="whole"))
        self.assertEqual(response.status_code, 400)
        write.assert_not_called()

    @patch("arm.ui.settings.settings.apply_default_selection", return_value="sel")
    @patch("arm.ui.settings.settings.is_read_only", return_value=False)
    @patch("arm.ui.utils.write_arm_yaml")
    def test_post_writes_keys(self, write, _ro, apply_sel):
        token = self._token()
        form = dict(FULL_FORM, csrf_token=token, scope="whole",
                    audio="all", lang="ger", keep_commentary="1")
        form.pop("subs_full")
        response = self.client.post("/rip_profile", data=form)
        self.assertEqual(response.status_code, 302, response.get_data(as_text=True)[:500])
        write.assert_called_once()
        written = yaml.safe_load(write.call_args[0][0])
        self.assertIs(written["MAINFEATURE"], False)
        self.assertEqual(written["MKV_AUDIO"], "all")
        self.assertEqual(written["MKV_LANG"], "ger")
        self.assertEqual(written["MKV_SUBTITLES"], "forced")
        self.assertIs(written["MKV_EXCLUDE_COMMENTARY"], False)
        self.assertNotIn("HB_PRESET_DVD", written)
        self.assertNotIn("csrf_token", written)
        self.assertNotIn("checkboxes_present", written)
        apply_sel.assert_called_once()

    @patch("arm.ui.settings.settings.is_read_only", return_value=False)
    @patch("arm.ui.utils.write_arm_yaml")
    def test_post_bad_value_not_written(self, write, _ro):
        token = self._token()
        form = dict(FULL_FORM, csrf_token=token, audio="--evil")
        response = self.client.post("/rip_profile", data=form)
        self.assertEqual(response.status_code, 302)
        write.assert_not_called()


if __name__ == '__main__':
    unittest.main()
