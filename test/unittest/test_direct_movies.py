import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

import arm.config.config as cfg  # noqa: E402
from arm.ripper import utils  # noqa: E402


def make_job(video_type="movie", skip=True, method="mkv", completed="/completed"):
    return SimpleNamespace(video_type=video_type, stage="123",
                           config=SimpleNamespace(SKIP_TRANSCODE=skip, RIPMETHOD=method,
                                                  COMPLETED_PATH=completed))


class TestMoviesPath(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.share = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def patch(self, movies_path, fstype):
        return (mock.patch.dict(cfg.arm_config, {"MOVIES_PATH": movies_path}),
                mock.patch.object(utils, "_mount_fstype", return_value=fstype))

    def test_unset_means_completed_path(self):
        a, b = self.patch("", "cifs")
        with a, b:
            self.assertIsNone(utils.movies_path())
            self.assertEqual(utils.completed_dir(make_job().config, "movie"), "/completed/movies")
            self.assertIsNone(utils.direct_raw_base(make_job()))

    def test_mounted_share_is_used_for_movies_only(self):
        a, b = self.patch(self.share, "cifs")
        with a, b:
            self.assertEqual(utils.completed_dir(make_job().config, "movie"), self.share)
            self.assertEqual(utils.completed_dir(make_job().config, "series"), "/completed/tv")
            incoming = utils.direct_raw_base(make_job())
            self.assertEqual(incoming, os.path.join(self.share, ".arm-incoming"))
            with open(os.path.join(incoming, ".plexignore"), encoding="utf-8") as handle:
                self.assertEqual(handle.read(), "*\n")

    def test_unmounted_share_falls_back(self):
        a, b = self.patch(self.share, "ext4")
        with a, b:
            self.assertIsNone(utils.movies_path())
            self.assertEqual(utils.completed_dir(make_job().config, "movie"), "/completed/movies")
        a, b = self.patch(os.path.join(self.share, "missing"), "cifs")
        with a, b:
            self.assertIsNone(utils.movies_path())

    def test_direct_rip_only_for_lossless_mkv_movies(self):
        a, b = self.patch(self.share, "cifs")
        with a, b:
            self.assertIsNone(utils.direct_raw_base(make_job(skip=False)))
            self.assertIsNone(utils.direct_raw_base(make_job(video_type="series")))
            self.assertIsNone(utils.direct_raw_base(make_job(method="backup")))

    def test_mountinfo_parsing(self):
        data = ("1 0 0:1 / / rw - overlay overlay rw\n"
                "36 25 0:45 / /mnt/plex\\040movies rw,relatime - cifs //plex/Movies rw\n"
                "40 25 0:50 / /mnt/hgfs/completed rw - fuse.vmhgfs-fuse vmhgfs-fuse rw\n")
        with mock.patch("builtins.open", mock.mock_open(read_data=data)):
            self.assertEqual(utils._mount_fstype("/mnt/plex movies"), "cifs")
            self.assertEqual(utils._mount_fstype("/mnt/hgfs/completed/movies"), "fuse.vmhgfs-fuse")
            self.assertEqual(utils._mount_fstype("/mnt/hgfs/completedX"), "overlay")
            self.assertEqual(utils._mount_fstype("/mnt/other"), "overlay")


class TestEmptyFolderReuse(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.job = SimpleNamespace(stage="999")

    def tearDown(self):
        self.tmp.cleanup()

    def test_empty_folder_is_reused(self):
        path = os.path.join(self.tmp.name, "Inception (2010)")
        os.makedirs(path)
        open(os.path.join(path, "Thumbs.db"), "w").close()
        self.assertTrue(utils.dir_is_empty(path))
        self.assertEqual(utils.unique_output_dir(path, self.job), path)
        with mock.patch.dict(cfg.arm_config, {"ALLOW_DUPLICATES": False}):
            self.assertEqual(utils.check_for_dupe_folder(True, path, self.job), path)

    def test_folder_with_a_file_gets_a_new_name(self):
        path = os.path.join(self.tmp.name, "Inception (2010)")
        os.makedirs(path)
        open(os.path.join(path, "Inception (2010).mkv"), "w").close()
        self.assertFalse(utils.dir_is_empty(path))
        self.assertEqual(utils.unique_output_dir(path, self.job), path + "_999")


if __name__ == "__main__":
    unittest.main()
