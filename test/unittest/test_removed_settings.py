"""Transcoding and data-disc ripping were removed: their settings must stay gone."""
import os
import sys
import unittest

import yaml

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

from arm.config.config_utils import REMOVED_SETTING_KEYS, BOOLEAN_SETTING_KEYS  # noqa: E402
from arm.ui.settings.setting_meta import SETTING_GROUPS, SETTING_LABELS  # noqa: E402

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))


class TestRemovedSettings(unittest.TestCase):
    def test_not_in_template(self):
        with open(os.path.join(ROOT, "setup/arm.yaml"), encoding="utf-8") as handle:
            template = yaml.safe_load(handle)
        self.assertFalse(REMOVED_SETTING_KEYS & set(template))

    def test_not_on_settings_pages(self):
        grouped = {key for _, _, keys in SETTING_GROUPS for key in keys}
        self.assertFalse(REMOVED_SETTING_KEYS & grouped)
        self.assertFalse(REMOVED_SETTING_KEYS & set(SETTING_LABELS))
        self.assertFalse(REMOVED_SETTING_KEYS & BOOLEAN_SETTING_KEYS)

    def test_no_transcoder_modules(self):
        for name in ("handbrake.py", "ffmpeg.py"):
            self.assertFalse(os.path.exists(os.path.join(ROOT, "arm/ripper", name)), name)

    def test_comments_have_no_removed_keys(self):
        import json
        with open(os.path.join(ROOT, "arm/ui/comments.json"), encoding="utf-8") as handle:
            comments = json.load(handle)
        self.assertFalse(REMOVED_SETTING_KEYS & set(comments))


if __name__ == "__main__":
    unittest.main()
