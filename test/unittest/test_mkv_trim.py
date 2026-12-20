import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

from arm.ripper import mkv_trim  # noqa: E402


def sub(track_id, lang="eng", name="", forced=False):
    return {"id": track_id, "type": "subtitles",
            "properties": {"language": lang, "track_name": name, "forced_track": forced,
                           "uid": 1000 + track_id}}


VIDEO = {"id": 0, "type": "video", "properties": {}}
AUDIO = {"id": 1, "type": "audio", "properties": {"language": "eng"}}
# Inception-like: full English, forced-only English, French full + forced
INCEPTION = [VIDEO, AUDIO, sub(2), sub(3, name="Foreign Audio", forced=True),
             sub(4, "fre"), sub(5, "fre", forced=True)]
# Disc with English + English SDH + forced-only (forced flag not set yet)
SDH = [VIDEO, AUDIO, sub(2), sub(3, name="English SDH"), sub(4, name="(forced only)")]


class TestPlanSubtitles(unittest.TestCase):
    def test_one_plus_forced(self):
        self.assertEqual(mkv_trim.plan_subtitles(INCEPTION, "one_plus_forced", "eng"), ([2, 3], [3]))
        self.assertEqual(mkv_trim.plan_subtitles(SDH, "one_plus_forced", "eng"), ([2, 4], [4]))

    def test_other_modes(self):
        self.assertEqual(mkv_trim.plan_subtitles(SDH, "one", "eng"), ([2], []))
        self.assertEqual(mkv_trim.plan_subtitles(SDH, "forced", "eng"), ([4], [4]))
        self.assertEqual(mkv_trim.plan_subtitles(SDH, "all", "eng"), ([2, 3, 4], [4]))
        self.assertEqual(mkv_trim.plan_subtitles(SDH, "none", "eng"), ([], []))

    def test_language_aliases(self):
        self.assertEqual(mkv_trim.plan_subtitles(INCEPTION, "one_plus_forced", "fra"), ([4, 5], [5]))

    def test_no_forced_track_on_disc(self):
        tracks = [VIDEO, AUDIO, sub(2), sub(3, name="English SDH")]
        self.assertEqual(mkv_trim.plan_subtitles(tracks, "one_plus_forced", "eng"), ([2], []))

    def test_small_second_track_is_the_forced_one(self):
        # X-Men: First Class: full English + a small English track with the
        # German lines, nothing flagged forced
        big, small = sub(2), sub(3)
        big["properties"]["tag_number_of_frames"] = 3324
        small["properties"]["tag_number_of_frames"] = 304
        tracks = [VIDEO, AUDIO, big, sub(4, "fre"), small]
        self.assertEqual(mkv_trim.plan_subtitles(tracks, "one_plus_forced", "eng"), ([2, 3], [3]))
        self.assertEqual(mkv_trim.plan_subtitles(tracks, "one", "eng"), ([2], []))
        self.assertEqual(mkv_trim.plan_subtitles(tracks, "forced", "eng"), ([3], [3]))

    def test_small_track_first_in_file(self):
        small, big = sub(2), sub(3)
        small["properties"]["tag_number_of_frames"] = 200
        big["properties"]["tag_number_of_frames"] = 3000
        self.assertEqual(mkv_trim.plan_subtitles([VIDEO, AUDIO, small, big], "one_plus_forced", "eng"),
                         ([2, 3], [2]))

    def test_sdh_of_similar_size_is_not_forced(self):
        full, sdh = sub(2), sub(3, name="English SDH")
        full["properties"]["tag_number_of_frames"] = 3000
        sdh["properties"]["tag_number_of_frames"] = 3400
        self.assertEqual(mkv_trim.plan_subtitles([VIDEO, AUDIO, full, sdh], "one_plus_forced", "eng"),
                         ([2], []))

    def test_no_statistics_no_guess(self):
        big, small = sub(2), sub(3)
        big["properties"]["tag_number_of_frames"] = 3324
        self.assertEqual(mkv_trim.plan_subtitles([VIDEO, AUDIO, big, small], "one_plus_forced", "eng"),
                         ([2], []))

    def test_raw_rip_uses_sampled_counts(self):
        # MakeMKV raw rip: no statistics; Matroska track numbers 3, 5, 6
        full, small, sdh = sub(2), sub(3), sub(4, name="SDH")
        for track, number in ((full, 3), (small, 5), (sdh, 6)):
            track["properties"]["number"] = number
        tracks = [VIDEO, AUDIO, full, small, sdh]
        self.assertTrue(mkv_trim.needs_sampling(tracks, "one_plus_forced", "eng"))
        counts = {1: 4000, 2: 16000, 3: 92, 5: 8, 6: 95}
        self.assertEqual(mkv_trim.plan_subtitles(tracks, "one_plus_forced", "eng", counts), ([2, 3], [3]))
        # Too few events in the sample: no guess
        self.assertEqual(mkv_trim.plan_subtitles(tracks, "one_plus_forced", "eng", {3: 9, 5: 1, 6: 10}),
                         ([2], []))
        self.assertFalse(mkv_trim.needs_sampling(tracks, "one", "eng"))
        self.assertFalse(mkv_trim.needs_sampling(SDH, "one_plus_forced", "eng"))

    def test_unknown_mode_means_default(self):
        self.assertEqual(mkv_trim.subtitle_mode({"MKV_SUBTITLES": "bogus"}), "one_plus_forced")
        self.assertEqual(mkv_trim.subtitle_mode({}), "one_plus_forced")


class TestTrimFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "title_t01.mkv")
        with open(self.path, "wb") as handle:
            handle.write(b"x" * 1000)
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def fake_run(self, tracks, merge_ok=True):
        def run(cmd, **_kwargs):
            self.calls.append(cmd)
            if cmd[:2] == ["mkvmerge", "-J"]:
                return SimpleNamespace(returncode=0, stdout=json.dumps({"tracks": tracks}), stderr="")
            if cmd[0] == "mkvmerge":
                if merge_ok:
                    with open(cmd[cmd.index("-o") + 1], "wb") as handle:
                        handle.write(b"y" * 900)
                return SimpleNamespace(returncode=0 if merge_ok else 2, stdout="err", stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        return run

    def test_remux_keeps_first_full_and_forced(self):
        with mock.patch("subprocess.run", side_effect=self.fake_run(SDH)):
            self.assertTrue(mkv_trim.trim_file(self.path, {"MKV_SUBTITLES": "one_plus_forced"}))
        merge = self.calls[-1]
        self.assertIn("--subtitle-tracks", merge)
        self.assertEqual(merge[merge.index("--subtitle-tracks") + 1], "2,4")
        self.assertEqual(merge[merge.index("--forced-display-flag") + 1], "4:1")
        with open(self.path, "rb") as handle:
            self.assertEqual(handle.read(), b"y" * 900)
        self.assertFalse(os.path.exists(self.path + ".trim.tmp"))

    def test_raw_rip_is_sampled_before_trimming(self):
        full, small = sub(2), sub(3)
        full["properties"]["number"] = 3
        small["properties"]["number"] = 4
        with mock.patch("subprocess.run", side_effect=self.fake_run([VIDEO, AUDIO, full, small])), \
                mock.patch("arm.ripper.mkv_sample.track_block_counts", return_value={3: 90, 4: 7}) as sampler:
            mkv_trim.trim_file(self.path, {"MKV_SUBTITLES": "one_plus_forced"})
        sampler.assert_called_once_with(self.path)
        propedit = self.calls[-1]
        self.assertEqual(propedit[0], "mkvpropedit")
        self.assertIn("name=Foreign Audio", propedit)

    def test_nothing_to_do(self):
        tracks = [VIDEO, AUDIO, sub(2), sub(3, name="Foreign Audio", forced=True)]
        with mock.patch("subprocess.run", side_effect=self.fake_run(tracks)):
            self.assertFalse(mkv_trim.trim_file(self.path, {}))
        self.assertEqual(len(self.calls), 1)

    def test_only_forced_flag_missing_uses_mkvpropedit(self):
        tracks = [VIDEO, AUDIO, sub(2), sub(3, name="(forced only)")]
        with mock.patch("subprocess.run", side_effect=self.fake_run(tracks)):
            self.assertTrue(mkv_trim.trim_file(self.path, {}))
        self.assertEqual(self.calls[-1][:2], ["mkvpropedit", self.path])
        self.assertIn("flag-forced=1", self.calls[-1])

    def test_failed_remux_keeps_original(self):
        with mock.patch("subprocess.run", side_effect=self.fake_run(SDH, merge_ok=False)):
            self.assertFalse(mkv_trim.trim_file(self.path, {}))
        with open(self.path, "rb") as handle:
            self.assertEqual(handle.read(), b"x" * 1000)
        self.assertFalse(os.path.exists(self.path + ".trim.tmp"))

    def test_not_enough_space_skips(self):
        usage = SimpleNamespace(total=0, used=0, free=10)
        with mock.patch("subprocess.run", side_effect=self.fake_run(SDH)), \
                mock.patch("shutil.disk_usage", return_value=usage):
            self.assertFalse(mkv_trim.trim_file(self.path, {}))
        self.assertEqual(len(self.calls), 1)

    def test_no_subtitles_mode(self):
        with mock.patch("subprocess.run", side_effect=self.fake_run(SDH)):
            self.assertTrue(mkv_trim.trim_file(self.path, {"MKV_SUBTITLES": "none"}))
        self.assertIn("--no-subtitles", self.calls[-1])

    def test_trim_folder_never_raises(self):
        with mock.patch("shutil.which", return_value="/usr/bin/mkvmerge"), \
                mock.patch.object(mkv_trim, "trim_file", side_effect=RuntimeError("boom")):
            self.assertEqual(mkv_trim.trim_folder(self.tmp.name, {}), 0)
        with mock.patch("shutil.which", return_value=None):
            self.assertEqual(mkv_trim.trim_folder(self.tmp.name, {}), 0)


if __name__ == "__main__":
    unittest.main()
