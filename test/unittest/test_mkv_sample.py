"""mkv_sample: count blocks per track from clusters found through the Cues."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

from arm.ripper import mkv_sample  # noqa: E402


def size_vint(n):
    for length in range(1, 9):
        if n < (1 << (7 * length)) - 1:
            return ((1 << (7 * length)) | n).to_bytes(length, "big")
    raise ValueError(n)


def element(elem_id, payload):
    raw_id = elem_id.to_bytes((elem_id.bit_length() + 7) // 8, "big")
    return raw_id + size_vint(len(payload)) + payload


def uint(elem_id, value, width=8):
    return element(elem_id, value.to_bytes(width, "big"))


def block(track, size=50):
    return element(0xA3, bytes([0x80 | track]) + b"\0\0\x80" + b"x" * size)


def subtitle(track):
    return element(0xA0, element(0xA1, bytes([0x80 | track]) + b"\0\0\0" + b"s" * 20)
                   + uint(0x9B, 1000, 2))


def build_mkv(clusters):
    """EBML header + Segment(SeekHead, clusters, Cues); clusters are lists of blocks."""
    header = element(0x1A45DFA3, uint(0x4286, 1, 1))
    seekhead_len = len(element(0x114D9B74, element(0x4DBB, uint(0x53AB, 0x1C53BB6B, 4) + uint(0x53AC, 0))))
    body, positions = b"", []
    for blocks in clusters:
        positions.append(seekhead_len + len(body))
        body += element(0x1F43B675, uint(0xE7, 0, 2) + b"".join(blocks))
    cues_at = seekhead_len + len(body)
    cues = element(0x1C53BB6B, b"".join(
        element(0xBB, uint(0xB3, index, 4) + element(0xB7, uint(0xF7, 1, 1) + uint(0xF1, pos)))
        for index, pos in enumerate(positions)))
    seekhead = element(0x114D9B74, element(0x4DBB, uint(0x53AB, 0x1C53BB6B, 4) + uint(0x53AC, cues_at)))
    assert len(seekhead) == seekhead_len
    return header + element(0x18538067, seekhead + body + cues)


class TestMkvSample(unittest.TestCase):
    def write(self, data):
        handle = tempfile.NamedTemporaryFile(suffix=".mkv", delete=False)
        handle.write(data)
        handle.close()
        self.addCleanup(os.remove, handle.name)
        return handle.name

    def test_counts_blocks_per_track(self):
        clusters = []
        for index in range(40):
            blocks = [block(1), block(2), block(2)]
            if index % 2 == 0:
                blocks.append(subtitle(3))  # full subtitle track: every other cluster
            if index == 10:
                blocks.append(subtitle(4))  # foreign lines: once
            clusters.append(blocks)
        path = self.write(build_mkv(clusters))
        counts = mkv_sample.track_block_counts(path, samples=40)
        self.assertEqual(counts, {1: 40, 2: 80, 3: 20, 4: 1})

    def test_samples_spread_through_the_file(self):
        clusters = [[block(1), subtitle(3)] for _ in range(100)]
        path = self.write(build_mkv(clusters))
        counts = mkv_sample.track_block_counts(path, samples=10)
        self.assertEqual(counts, {1: 10, 3: 10})

    def test_not_an_mkv(self):
        path = self.write(b"not a matroska file at all" * 10)
        self.assertIsNone(mkv_sample.track_block_counts(path))
        self.assertIsNone(mkv_sample.track_block_counts(path + ".missing"))


if __name__ == "__main__":
    unittest.main()
