"""Help page: matches the simpler ARM (five steps, no removed features)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../..")))

from arm.ui import app  # noqa: E402
from arm.ui import routes  # noqa: E402,F401
from arm.ui.workflow import STEPS  # noqa: E402


class TestHelpPage(unittest.TestCase):
    def setUp(self):
        self._login = app.config.get("LOGIN_DISABLED")
        app.config["LOGIN_DISABLED"] = True

    def tearDown(self):
        app.config["LOGIN_DISABLED"] = self._login

    def html(self):
        response = app.test_client().get("/help")
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def test_lists_the_five_steps(self):
        html = self.html()
        for step in STEPS:
            self.assertIn(f"<strong>{step}</strong>", html)

    def test_sections_have_contents_links(self):
        html = self.html()
        for section in ("how-it-works", "setup", "movies", "audio-cds", "pages", "drives",
                        "notifications", "problems"):
            self.assertIn(f'id="{section}"', html)
            self.assertIn(f'href="#{section}"', html)

    def test_no_removed_features(self):
        html = self.html().lower()
        for gone in ("emby", "transcod", "handbrake", "manual wait", "pushbullet", "ifttt",
                     "pushover", "fix permissions", "minimum length", "rip method"):
            self.assertNotIn(gone, html)


if __name__ == "__main__":
    unittest.main()
