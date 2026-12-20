"""Trim subtitle tracks of a lossless MakeMKV rip to the ARM subtitle choice.

MakeMKV cannot pick "the first English subtitle": its selection rule has no
working "Nth track" token. So the rule keeps every subtitle in the chosen
language (full, SDH and the forced-only track MakeMKV builds) and this module
removes the extras afterwards with mkvmerge (a lossless remux). Nothing is
re-encoded, and a file that already matches is left alone.

Some discs carry the foreign-dialogue lines as a second, much smaller subtitle
track in the same language without marking anything forced (X-Men: First
Class). Such a track counts as the forced track: it is kept, named
"Foreign Audio" and flagged forced. Track sizes come from mkvmerge's
statistics tags; MakeMKV's raw rips have none, so they are estimated by
sampling the file (mkv_sample).
"""

import json
import logging
import os
import shutil
import subprocess

from arm.config.makemkv_select import SELECTION_DEFAULTS, selection_language
from arm.ripper import mkv_sample

# ISO 639-2 has two codes for some languages (B and T); mkvmerge may report either.
_LANG_ALIASES = {
    "ger": "deu", "fre": "fra", "dut": "nld", "cze": "ces", "gre": "ell",
    "chi": "zho", "per": "fas", "rum": "ron", "slo": "slk", "ice": "isl",
    "alb": "sqi", "arm": "hye", "baq": "eus", "bur": "mya", "geo": "kat",
    "mac": "mkd", "mao": "mri", "may": "msa", "tib": "bod", "wel": "cym",
}
SUBTITLE_MODES = ("one_plus_forced", "one", "forced", "all", "none")
MKVMERGE_TIMEOUT = 4 * 3600
# A same-language track with under this share of the largest one's pictures
# holds only the foreign-dialogue lines.
SMALL_TRACK_SHARE = 0.25
# With sampled counts, the largest track must show at least this many events
# before the comparison counts (too few means the sample says nothing).
MIN_SAMPLED_EVENTS = 20
FOREIGN_NAME = "Foreign Audio"


def _norm_lang(code):
    code = str(code or "").strip().lower()
    return _LANG_ALIASES.get(code, code)


def subtitle_mode(config):
    """The MKV_SUBTITLES setting, normalised (unknown values mean the default)."""
    mode = str((config or {}).get("MKV_SUBTITLES") or SELECTION_DEFAULTS["MKV_SUBTITLES"])
    mode = mode.strip().lower()
    return mode if mode in SUBTITLE_MODES else SELECTION_DEFAULTS["MKV_SUBTITLES"]


def is_forced_only(track):
    """True for a forced-only subtitle (foreign/alien dialogue only)."""
    props = track.get("properties") or {}
    if props.get("forced_track"):
        return True
    name = str(props.get("track_name") or "").lower()
    return "forced" in name or "foreign" in name


def _pictures(track):
    """Subtitle picture count from mkvmerge's statistics tags, or None."""
    props = track.get("properties") or {}
    for key in ("tag_number_of_frames", "tag_number_of_bytes"):
        try:
            value = int(props.get(key))
        except (TypeError, ValueError):
            continue
        if value > 0:
            return value
    return None


def _sampled(track, counts):
    """Sampled block count for ``track`` (by Matroska track number), or None."""
    if not counts:
        return None
    number = (track.get("properties") or {}).get("number")
    if number is None:
        return None
    return counts.get(int(number), 0)


def small_foreign_track(full, counts=None):
    """The small foreign-dialogue track among ``full`` tracks, or None.

    Needs at least two tracks with sizes: mkvmerge's statistics, else the
    sampled block ``counts``. The smallest counts when it has under
    SMALL_TRACK_SHARE of the largest one's pictures.
    """
    sized = [(t, _pictures(t)) for t in full]
    if len(sized) < 2:
        return None
    if any(count is None for _, count in sized):
        sized = [(t, _sampled(t, counts)) for t in full]
        if any(count is None for _, count in sized):
            return None
        if max(count for _, count in sized) < MIN_SAMPLED_EVENTS:
            return None
    smallest = min(sized, key=lambda item: item[1])
    largest = max(count for _, count in sized)
    if smallest[1] < largest * SMALL_TRACK_SHARE:
        return smallest[0]
    return None


def needs_foreign_name(track):
    """True when a kept forced track has no forced/foreign in its name."""
    name = str((track.get("properties") or {}).get("track_name") or "").lower()
    return "forced" not in name and "foreign" not in name


def needs_sampling(tracks, mode, lang):
    """True when only a size sample can tell whether a small foreign track exists."""
    if mode not in ("forced", "one_plus_forced"):
        return False
    want = _norm_lang(lang)
    in_lang = [t for t in tracks if t.get("type") == "subtitles"
               and _norm_lang((t.get("properties") or {}).get("language")) == want]
    if any(is_forced_only(t) for t in in_lang) or len(in_lang) < 2:
        return False
    return any(_pictures(t) is None for t in in_lang)


def plan_subtitles(tracks, mode, lang, counts=None):
    """Decide which subtitle tracks to keep.

    :param tracks: mkvmerge -J "tracks" list
    :param mode: one of SUBTITLE_MODES
    :param lang: 3-letter language code
    :param counts: sampled blocks per track number (mkv_sample), for files
        without statistics
    :return: (keep_ids, forced_ids) - subtitle track ids to keep, in file
        order, and which of them are forced-only
    """
    want = _norm_lang(lang)
    subs = [t for t in tracks if t.get("type") == "subtitles"]
    in_lang = [t for t in subs if _norm_lang((t.get("properties") or {}).get("language")) == want]
    full = [t for t in in_lang if not is_forced_only(t)]
    forced = [t for t in in_lang if is_forced_only(t)]
    if not forced:
        small = small_foreign_track(full, counts)
        if small is not None:
            forced = [small]
            full = [t for t in full if t is not small]
    if mode == "none":
        chosen = []
    elif mode == "all":
        chosen = in_lang
    elif mode == "forced":
        chosen = forced[:1]
    elif mode == "one":
        chosen = full[:1]
    else:  # one_plus_forced
        chosen = full[:1] + forced[:1]
    chosen_ids = {t["id"] for t in chosen}
    keep = [t["id"] for t in subs if t["id"] in chosen_ids]
    forced_ids = [t["id"] for t in forced if t["id"] in chosen_ids]
    return keep, forced_ids


def identify(path):
    """mkvmerge -J for ``path`` (dict), or None if it can't be read."""
    try:
        out = subprocess.run(["mkvmerge", "-J", path], capture_output=True, text=True,
                             timeout=300, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        logging.warning(f"mkvmerge could not read {path}: {error}")
        return None
    if out.returncode not in (0, 1):
        detail = (out.stderr or out.stdout or "").strip()[:300]
        logging.warning(f"mkvmerge could not read {path}: {detail}")
        return None
    try:
        return json.loads(out.stdout)
    except ValueError:
        logging.warning(f"mkvmerge gave unreadable output for {path}")
        return None


def _set_forced_flags(path, tracks):
    """Set the forced flag in place (no remux). True on success."""
    name = os.path.basename(path)
    cmd = ["mkvpropedit", path]
    for track in tracks:
        uid = (track.get("properties") or {}).get("uid")
        if uid is None:
            logging.info(f"Could not set the forced flag in {name}: track uid unknown.")
            return False
        cmd += ["--edit", f"track:={uid}", "--set", "flag-forced=1"]
        if needs_foreign_name(track):
            cmd += ["--set", f"name={FOREIGN_NAME}"]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=600, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        logging.warning(f"mkvpropedit failed on {name}: {error}")
        return False
    if result.returncode not in (0, 1):
        logging.warning(f"mkvpropedit failed on {name}: {(result.stdout or result.stderr).strip()[:300]}")
        return False
    logging.info(f"Set the forced flag on {len(tracks)} subtitle track(s) in {name}.")
    return True


def trim_file(path, config):
    """Trim one MKV in place. Returns True if the file was changed."""
    info = identify(path)
    if not info:
        return False
    tracks = info.get("tracks") or []
    subs = [t["id"] for t in tracks if t.get("type") == "subtitles"]
    mode = subtitle_mode(config)
    lang = selection_language(config)
    counts = mkv_sample.track_block_counts(path) if needs_sampling(tracks, mode, lang) else None
    keep, forced_ids = plan_subtitles(tracks, mode, lang, counts)
    by_id = {t["id"]: t for t in tracks}
    flags_wrong = [by_id[i] for i in forced_ids
                   if not (by_id[i].get("properties") or {}).get("forced_track")
                   or needs_foreign_name(by_id[i])]
    name = os.path.basename(path)
    if keep == subs:
        if not flags_wrong:
            logging.info(f"Subtitles in {name} already match \"{mode}\" ({len(keep)} kept); no remux needed.")
            return False
        return _set_forced_flags(path, flags_wrong)

    size = os.path.getsize(path)
    free = shutil.disk_usage(os.path.dirname(path) or ".").free
    if free < size * 1.05:
        logging.warning(f"Not trimming subtitles in {name}: needs {size // 2**30} GB free, "
                        f"have {free // 2**30} GB. The file keeps all {len(subs)} subtitle tracks.")
        return False
    tmp = path + ".trim.tmp"
    cmd = ["mkvmerge", "-q", "-o", tmp]
    if keep:
        cmd += ["--subtitle-tracks", ",".join(str(i) for i in keep)]
        for track_id in forced_ids:
            cmd += ["--forced-display-flag", f"{track_id}:1"]
            if needs_foreign_name(by_id[track_id]):
                cmd += ["--track-name", f"{track_id}:{FOREIGN_NAME}"]
    else:
        cmd += ["--no-subtitles"]
    cmd.append(path)
    logging.info(f"Trimming subtitles in {name} to \"{mode}\": keeping {len(keep)}, "
                 f"removing {len(subs) - len(keep)} (lossless remux).")
    try:
        result = subprocess.run(cmd, capture_output=True, text=True,
                                timeout=MKVMERGE_TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        logging.warning(f"Subtitle trim of {name} failed: {error}. Keeping the original file.")
        _remove(tmp)
        return False
    # mkvmerge: 0 = ok, 1 = ok with warnings, 2 = error
    if result.returncode not in (0, 1) or not os.path.isfile(tmp) or os.path.getsize(tmp) < size * 0.5:
        detail = (result.stdout or result.stderr or "").strip()[:500]
        logging.warning(f"Subtitle trim of {name} failed ({result.returncode}): {detail}. "
                        "Keeping the original file.")
        _remove(tmp)
        return False
    os.replace(tmp, path)
    logging.info(f"Subtitle trim of {name} done.")
    return True


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def trim_folder(folder, config):
    """Trim every .mkv in ``folder``. Never raises; returns how many changed."""
    if not folder or not os.path.isdir(folder):
        return 0
    if shutil.which("mkvmerge") is None:
        logging.warning("mkvmerge is not installed; subtitles are not trimmed.")
        return 0
    changed = 0
    for name in sorted(os.listdir(folder)):
        if not name.lower().endswith(".mkv"):
            continue
        try:
            if trim_file(os.path.join(folder, name), config):
                changed += 1
        except Exception as error:  # noqa: BLE001 - never fail a finished rip
            logging.warning(f"Subtitle trim of {name} failed: {error}")
    return changed
