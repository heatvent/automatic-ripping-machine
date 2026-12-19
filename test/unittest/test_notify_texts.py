"""Wording of outbound notifications and the error page."""
import os
import unittest
from types import SimpleNamespace

from jinja2 import Environment, FileSystemLoader

from arm.config.makemkv_select import format_playlist_error, format_playlist_notice
from arm.ripper import utils

TEMPLATES = os.path.join(os.path.dirname(__file__), "..", "..", "arm", "ui", "templates")


def _job(**kwargs):
    values = {"disctype": "bluray", "title": "Inception", "label": "INCEPTION", "year": "2010"}
    values.update(kwargs)
    return SimpleNamespace(**values)


class TestNotifyName(unittest.TestCase):
    def test_movie_with_year(self):
        self.assertEqual(utils.notify_name(_job()), "Inception (2010)")

    def test_movie_without_year_never_shows_none(self):
        for year in (None, "", "None", "0000"):
            self.assertEqual(utils.notify_name(_job(year=year)), "Inception")

    def test_falls_back_to_label_then_unknown(self):
        self.assertEqual(utils.notify_name(_job(title=None, year=None)), "INCEPTION")
        self.assertEqual(utils.notify_name(_job(title=None, label=None, year=None)), "Unknown Disc")

    def test_music_placeholder(self):
        job = _job(disctype="music", title="not identified", label="not identified")
        self.assertEqual(utils.notify_name(job), "Unknown Album")
        job = _job(disctype="music", title="The Beatles / Abbey Road")
        self.assertEqual(utils.notify_name(job), "The Beatles / Abbey Road")

    def test_data_disc(self):
        self.assertEqual(utils.notify_name(_job(disctype="data", label="BACKUP")), "BACKUP")
        self.assertEqual(utils.notify_name(_job(disctype="data", label=None)), "Data Disc")

    def test_disc_type_names(self):
        self.assertEqual(utils.disc_type_name("bluray"), "Blu-ray")
        self.assertEqual(utils.disc_type_name("dvd"), "DVD")
        self.assertEqual(utils.disc_type_name("music"), "Audio CD")
        self.assertEqual(utils.disc_type_name("data"), "Data Disc")

    def test_notified_exception_is_marked(self):
        error = utils.notified_exception("Duplicate rips are disabled")
        self.assertIsInstance(error, utils.RipperException)
        self.assertTrue(error.user_notified)


class TestPlaylistTexts(unittest.TestCase):
    def test_short_texts(self):
        similar = [object(), object(), object()]
        self.assertEqual(format_playlist_error(similar), "This Blu-ray repeats the movie on 3 titles.")
        notice = format_playlist_notice(similar, "Inception (2010)")
        self.assertTrue(notice.startswith("Inception (2010) repeats the movie on 3 titles."))
        self.assertIn("Home page", notice)


class TestErrorPage(unittest.TestCase):
    def setUp(self):
        self.env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=True)

    def test_not_found(self):
        html = self.env.get_template("simple_error.html").render(code=404, error="<b>raw</b>")
        self.assertIn("Page Not Found", html)
        self.assertIn("Back to Home", html)
        self.assertNotIn("raw", html)

    def test_other_errors_hide_details(self):
        html = self.env.get_template("simple_error.html").render(error="Traceback: boom")
        self.assertIn("Something Went Wrong", html)
        self.assertNotIn("boom", html)
        self.assertNotIn("SORRY", html)


if __name__ == "__main__":
    unittest.main()
