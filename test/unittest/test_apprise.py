"""Notifications: one list of Apprise URLs (old per-service files still read)."""
import os
import sys
import unittest
from unittest.mock import patch

import yaml

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from arm.ripper import apprise_bulk  # noqa: E402


class TestServiceUrls(unittest.TestCase):
    def test_new_format(self):
        cfg = {"URLS": [" ntfys://ntfy.sh/arm ", "", None, "pover://u@t"]}
        self.assertEqual(apprise_bulk.service_urls(cfg), ["ntfys://ntfy.sh/arm", "pover://u@t"])

    def test_empty_and_missing(self):
        self.assertEqual(apprise_bulk.service_urls({"URLS": None}), [])
        self.assertEqual(apprise_bulk.service_urls({}), [])
        self.assertEqual(apprise_bulk.service_urls(None), [])

    def test_single_string(self):
        self.assertEqual(apprise_bulk.service_urls({"URLS": "tgram://bot/chat"}), ["tgram://bot/chat"])

    def test_old_format_only_filled_services(self):
        old = {"DISCORD_WEBHOOK_ID": "123", "DISCORD_TOKEN": "abc", "PROWL_API": "",
               "NTFY_TOPIC": "arm", "NTFY_URL": "https://ntfy.example.com", "NTFY_USER": "",
               "NTFY_PASS": "", "NTFY_PORT": ""}
        self.assertEqual(apprise_bulk.service_urls(old),
                         ["discord://123/abc", "ntfys://ntfy.example.com/arm"])

    def test_old_format_all_empty(self):
        self.assertEqual(apprise_bulk.service_urls({"DISCORD_WEBHOOK_ID": "", "NTFY_TOPIC": ""}), [])

    def test_ntfy_topic_only(self):
        self.assertEqual(apprise_bulk.service_urls({"NTFY_TOPIC": "arm"}), ["ntfy://arm"])


class TestUrlCheck(unittest.TestCase):
    def test_known_url(self):
        self.assertIsNone(apprise_bulk.url_error("ntfys://ntfy.sh/my-arm-topic"))

    def test_rejects(self):
        self.assertIsNotNone(apprise_bulk.url_error(""))
        self.assertIsNotNone(apprise_bulk.url_error("ntfy://a b"))
        self.assertIsNotNone(apprise_bulk.url_error("notaservice://x"))

    def test_mask_hides_secrets(self):
        masked = apprise_bulk.mask_url("pover://userkey1234@apptoken9876")
        self.assertTrue(masked.startswith("pover://"))
        self.assertNotIn("userkey1234", masked)
        self.assertTrue(masked.endswith("9876"))
        self.assertEqual(apprise_bulk.mask_url("tgram://ab"), "tgram://\u2026")


class TestFileText(unittest.TestCase):
    def test_round_trip(self):
        text = apprise_bulk.file_text(["ntfys://ntfy.sh/arm", "mailtos://u:p@gmail.com"])
        self.assertTrue(text.startswith("#"))
        self.assertEqual(yaml.safe_load(text), {"URLS": ["ntfys://ntfy.sh/arm", "mailtos://u:p@gmail.com"]})
        self.assertEqual(yaml.safe_load(apprise_bulk.file_text([])), {"URLS": []})

    def test_setup_template_is_new_format(self):
        path = os.path.join(os.path.dirname(__file__), "../../setup/apprise.yaml")
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(yaml.safe_load(handle), {"URLS": []})


class TestSend(unittest.TestCase):
    def test_nothing_configured(self):
        with patch("arm.ripper.apprise_bulk.apprise.Apprise") as apprise_cls:
            self.assertFalse(apprise_bulk.send({"URLS": []}, "T", "B"))
            apprise_cls.assert_not_called()

    def test_sends_once_to_all(self):
        with patch("arm.ripper.apprise_bulk.apprise.Apprise") as apprise_cls:
            obj = apprise_cls.return_value
            obj.add.return_value = True
            obj.__len__.return_value = 2
            obj.notify.return_value = True
            self.assertTrue(apprise_bulk.send({"URLS": ["a://1", "b://2"]}, "Title", "Body"))
            self.assertEqual(obj.add.call_count, 2)
            obj.notify.assert_called_once_with("Body", title="Title")

    def test_failure_never_raises(self):
        with patch("arm.ripper.apprise_bulk.apprise.Apprise") as apprise_cls:
            obj = apprise_cls.return_value
            obj.add.return_value = True
            obj.__len__.return_value = 1
            obj.notify.side_effect = RuntimeError("down")
            self.assertFalse(apprise_bulk.send({"URLS": ["a://1"]}, "T", "B"))


class TestSaveServicesRoute(unittest.TestCase):
    """POST /save_apprise_cfg: remove ticked services, add new URLs."""

    def setUp(self):
        from arm.ui import app
        from arm.ui import routes  # noqa: F401
        self.app = app
        self._saved = {key: app.config.get(key) for key in ("WTF_CSRF_ENABLED", "LOGIN_DISABLED")}
        app.config["WTF_CSRF_ENABLED"] = False
        app.config["LOGIN_DISABLED"] = True
        self.client = app.test_client()

    def tearDown(self):
        for key, value in self._saved.items():
            self.app.config[key] = value

    def _post(self, current, data):
        import arm.config.config as cfg
        with patch.object(cfg, "apprise_config", current), \
                patch("arm.ui.utils.write_apprise_yaml") as write, \
                patch("arm.ui.settings.settings.importlib.reload"):
            response = self.client.post("/save_apprise_cfg", data=data)
        return response.get_json(), write

    def test_add_and_remove(self):
        body, write = self._post({"URLS": ["ntfys://ntfy.sh/old", "pover://u@t"]},
                                 {"remove": "0", "add": "ntfys://ntfy.sh/new\n\n"})
        self.assertTrue(body["success"])
        self.assertTrue(body["services_changed"])
        written = yaml.safe_load(write.call_args.args[0])
        self.assertEqual(written, {"URLS": ["pover://u@t", "ntfys://ntfy.sh/new"]})

    def test_bad_url_writes_nothing(self):
        body, write = self._post({"URLS": []}, {"add": "notaservice://x"})
        self.assertFalse(body["success"])
        self.assertIn("add", body["errors"])
        write.assert_not_called()

    def test_no_change_writes_nothing(self):
        body, write = self._post({"URLS": ["pover://u@t"]}, {"add": ""})
        self.assertTrue(body["success"])
        write.assert_not_called()

    def test_old_format_is_converted(self):
        body, write = self._post({"DISCORD_WEBHOOK_ID": "1", "DISCORD_TOKEN": "2"}, {"add": ""})
        self.assertTrue(body["services_changed"])
        self.assertEqual(yaml.safe_load(write.call_args.args[0]), {"URLS": ["discord://1/2"]})


if __name__ == "__main__":
    unittest.main()
