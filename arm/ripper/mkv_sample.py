"""Estimate how many blocks (subtitle events) each track of an MKV holds.

mkvmerge writes per-track statistics into the files it creates, but MakeMKV's
raw rips have none, so the subtitle trim can't tell a small foreign-dialogue
track from a full one. Reading every block header of a 30 GB rip over a
network share takes too long, so this reads a few hundred clusters spread
evenly through the file (found through the Cues index) and counts the blocks
per track in them. A track with a tenth of another's events shows a tenth of
its blocks in the sample too.
"""

import logging
import os

EBML_HEADER = 0x1A45DFA3
SEGMENT = 0x18538067
SEEKHEAD, SEEK, SEEK_ID, SEEK_POSITION = 0x114D9B74, 0x4DBB, 0x53AB, 0x53AC
CUES, CUE_POINT, CUE_TRACK_POSITIONS, CUE_CLUSTER_POSITION = 0x1C53BB6B, 0xBB, 0xB7, 0xF1
CLUSTER, BLOCK_GROUP, BLOCK, SIMPLE_BLOCK = 0x1F43B675, 0xA0, 0xA1, 0xA3
UNKNOWN = -1
SAMPLE_CLUSTERS = 200
MAX_ELEMENT = 64 << 20


def _vint(data, pos, keep_marker):
    """(value, next position) of the EBML variable-length integer at ``pos``."""
    if pos >= len(data):
        return None, pos
    byte = data[pos]
    length, mask = 1, 0x80
    while length <= 8 and not byte & mask:
        mask >>= 1
        length += 1
    if length > 8 or pos + length > len(data):
        return None, pos
    value = byte if keep_marker else byte & (mask - 1)
    for extra in data[pos + 1:pos + length]:
        value = (value << 8) | extra
    if not keep_marker and value == (1 << (7 * length)) - 1:
        value = UNKNOWN
    return value, pos + length


def _children(data, pos, end):
    """(id, data start, data end) of each element between ``pos`` and ``end``."""
    while pos < end:
        elem_id, nxt = _vint(data, pos, True)
        if elem_id is None:
            return
        size, nxt = _vint(data, nxt, False)
        if size is None or size == UNKNOWN:
            return
        yield elem_id, nxt, nxt + size
        pos = nxt + size


def _uint(data, start, end):
    value = 0
    for byte in data[start:end]:
        value = (value << 8) | byte
    return value


def _header(handle, at):
    """(id, size, header length) of the element at file offset ``at``."""
    handle.seek(at)
    head = handle.read(12)
    elem_id, pos = _vint(head, 0, True)
    if elem_id is None:
        return None, None, 0
    size, pos = _vint(head, pos, False)
    if size is None:
        return None, None, 0
    return elem_id, size, pos


def _read_element(handle, at, want):
    """Data of element ``want`` at offset ``at`` (bytes), or None."""
    elem_id, size, head = _header(handle, at)
    if elem_id != want or size in (None, UNKNOWN) or size > MAX_ELEMENT:
        return None
    handle.seek(at + head)
    data = handle.read(size)
    return data if len(data) == size else None


def cluster_positions(handle):
    """File offsets of the clusters listed in the Cues index ([] if none)."""
    elem_id, size, head = _header(handle, 0)
    if elem_id != EBML_HEADER or size in (None, UNKNOWN):
        return []
    segment_at = head + size
    elem_id, _size, head = _header(handle, segment_at)
    if elem_id != SEGMENT:
        return []
    segment_data = segment_at + head
    seekhead = _read_element(handle, segment_data, SEEKHEAD)
    if seekhead is None:
        return []
    cues_at = None
    for elem_id, start, end in _children(seekhead, 0, len(seekhead)):
        if elem_id != SEEK:
            continue
        values = {cid: _uint(seekhead, cs, ce) for cid, cs, ce in _children(seekhead, start, end)}
        if values.get(SEEK_ID) == CUES and SEEK_POSITION in values:
            cues_at = segment_data + values[SEEK_POSITION]
    if cues_at is None:
        return []
    cues = _read_element(handle, cues_at, CUES)
    if cues is None:
        return []
    positions = set()
    for elem_id, start, end in _children(cues, 0, len(cues)):
        if elem_id != CUE_POINT:
            continue
        for cid, cs, ce in _children(cues, start, end):
            if cid != CUE_TRACK_POSITIONS:
                continue
            for tid, ts, te in _children(cues, cs, ce):
                if tid == CUE_CLUSTER_POSITION:
                    positions.add(segment_data + _uint(cues, ts, te))
    return sorted(positions)


def _count_cluster(handle, at, counts):
    data = _read_element(handle, at, CLUSTER)
    if data is None:
        return False
    for elem_id, start, end in _children(data, 0, len(data)):
        if elem_id == SIMPLE_BLOCK:
            track, _ = _vint(data, start, False)
        elif elem_id == BLOCK_GROUP:
            track = None
            for cid, cs, _ce in _children(data, start, end):
                if cid == BLOCK:
                    track, _ = _vint(data, cs, False)
        else:
            continue
        if track is not None:
            counts[track] = counts.get(track, 0) + 1
    return True


def track_block_counts(path, samples=SAMPLE_CLUSTERS):
    """{track number: blocks seen} from sampled clusters, or None if unreadable."""
    counts = {}
    try:
        with open(path, "rb") as handle:
            clusters = cluster_positions(handle)
            if not clusters:
                logging.info(f"{os.path.basename(path)} has no cluster index; can't sample its tracks.")
                return None
            step = max(1.0, len(clusters) / samples)
            picks = sorted({clusters[int(index * step)] for index in range(min(samples, len(clusters)))})
            read = sum(1 for at in picks if _count_cluster(handle, at, counts))
    except OSError as error:
        logging.warning(f"Could not sample the tracks of {os.path.basename(path)}: {error}")
        return None
    if not read:
        return None
    logging.info(f"Sampled {read} of {len(clusters)} clusters in {os.path.basename(path)}: "
                 f"blocks per track {dict(sorted(counts.items()))}")
    return counts
