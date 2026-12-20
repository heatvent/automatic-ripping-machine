"""MakeMKV default selection rules and playlist-obfuscation helpers.

MakeMKV does not take ``-sel:`` on the ARM Extra Arguments line. The
selection string belongs in ``~/.MakeMKV/settings.conf`` as
``app_DefaultSelectionString``. ARM generates that string from the Movie
Ripper MakeMKV dropdowns.
"""

import os
import re
import tempfile

from arm.config.config_utils import yaml_is_true

SELECTION_DEFAULTS = {
    "MKV_LANG": "eng",
    "MKV_VIDEO": "all",
    "MKV_AUDIO": "best",
    "MKV_INCLUDE_CORE": "false",
    "MKV_EXCLUDE_COMMENTARY": "true",
    "MKV_SUBTITLES": "one_plus_forced",
}

DEFAULT_SETTINGS_CONF = "/home/arm/.MakeMKV/settings.conf"
SELECTION_LINE_RE = re.compile(
    r'^app_DefaultSelectionString\s*=\s*".*"\s*$',
    re.MULTILINE,
)
LANG_RE = re.compile(r"^[a-z]{3}$")
PLAYLIST_MIN_MATCHES = 3
# Shortest title ARM keeps. Main Movie Only skips anything under 20 minutes
# (menus, trailers, featurettes); Whole Disc and TV keep down to 2 minutes so
# extras and short episodes survive, but menu loops and logos do not.
MAIN_MOVIE_MIN_SECONDS = 1200
OTHER_MIN_SECONDS = 120
PLAYLIST_SIMILAR_RATIO = 0.02
PLAYLIST_SIMILAR_FLOOR = 90


def apply_selection_defaults(config):
    """Fill missing MakeMKV selection keys and keep them next to MKV_ARGS."""
    if not isinstance(config, dict):
        return config
    for key, value in SELECTION_DEFAULTS.items():
        config.setdefault(key, value)
    if "MKV_ARGS" not in config:
        return config
    ordered = {}
    for key, value in config.items():
        if key in SELECTION_DEFAULTS:
            continue
        if key == "MKV_ARGS":
            for sel_key in SELECTION_DEFAULTS:
                ordered[sel_key] = config[sel_key]
        ordered[key] = value
    for sel_key in SELECTION_DEFAULTS:
        if sel_key not in ordered:
            ordered[sel_key] = config[sel_key]
    config.clear()
    config.update(ordered)
    return config


def selection_language(config):
    """Return a 3-letter MakeMKV language code, defaulting to English."""
    config = config or {}
    lang = str(config.get("MKV_LANG") or SELECTION_DEFAULTS["MKV_LANG"])
    lang = lang.strip().lower()
    if not LANG_RE.fullmatch(lang):
        return SELECTION_DEFAULTS["MKV_LANG"]
    return lang


def build_selection_string(config=None):
    """Build MakeMKV ``app_DefaultSelectionString`` from ARM settings."""
    config = config or {}
    lang = selection_language(config)
    video = str(config.get("MKV_VIDEO") or SELECTION_DEFAULTS["MKV_VIDEO"]).strip().lower()
    audio = str(config.get("MKV_AUDIO") or SELECTION_DEFAULTS["MKV_AUDIO"]).strip().lower()
    subs = str(
        config.get("MKV_SUBTITLES") or SELECTION_DEFAULTS["MKV_SUBTITLES"]
    ).strip().lower()
    include_core = yaml_is_true(config.get("MKV_INCLUDE_CORE"))
    if "MKV_EXCLUDE_COMMENTARY" in config:
        exclude_commentary = yaml_is_true(config.get("MKV_EXCLUDE_COMMENTARY"))
    else:
        exclude_commentary = True

    parts = ["-sel:all"]
    if video == "lang":
        parts.append(f"+sel:video&({lang})")
    else:
        parts.append("+sel:video")
    parts.append("-sel:mvcvideo")

    if audio != "none":
        parts.append(f"+sel:audio&({lang})")
        if exclude_commentary:
            parts.append("-sel:special")
        if audio == "best":
            parts.append(f"-sel:audio&({lang}&havemulti)")
            parts.append(f"-sel:audio&({lang}&havelossless)")
            if not include_core:
                parts.append(f"-sel:audio&({lang}&core)")
            # No "drop the 2nd and later tracks" step: MakeMKV counts tracks by
            # disc position, not quality, so a disc that lists Dolby Digital
            # before TrueHD/DTS-HD would lose every track in this language.
        elif not include_core:
            parts.append(f"-sel:audio&({lang}&core)")

    # MakeMKV only gets valid tokens here: it rejects "Nth track" tokens such as
    # (eng&2) ("Profile parsing error: Invalid token"). Every English subtitle
    # (full, SDH, forced-only) is kept by MakeMKV and ARM trims the file to
    # the wanted ones afterwards (arm/ripper/mkv_trim.py).
    if subs != "none":
        parts.append(f"+sel:subtitle&({lang})")
        parts.append(f"+sel:forced&({lang})")

    return ",".join(parts)


def default_settings_path():
    """Path to MakeMKV settings.conf (ARM user home, unless overridden)."""
    override = os.environ.get("MAKEMKV_SETTINGS")
    if override:
        return override
    return DEFAULT_SETTINGS_CONF


def write_default_selection(path, selection):
    """Set ``app_DefaultSelectionString`` without touching ``app_Key``."""
    if '"' in str(selection):
        raise ValueError("MakeMKV selection string cannot contain quotes")
    line = f'app_DefaultSelectionString = "{selection}"'
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    try:
        with open(path, encoding="utf-8") as handle:
            current = handle.read()
    except FileNotFoundError:
        current = ""
    stripped = SELECTION_LINE_RE.sub("", current).strip("\n")
    if stripped:
        stripped += "\n"
    updated = stripped + line + "\n"
    if not updated.endswith("\n"):
        updated += "\n"
    fd, tmp_path = tempfile.mkstemp(prefix="settings.conf.", dir=directory or None)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(updated)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    return path


def apply_default_selection(config=None, path=None):
    """Write the generated selection string into MakeMKV settings.conf."""
    selection = build_selection_string(config)
    write_default_selection(path or default_settings_path(), selection)
    return selection


def choose_main_feature_track(tracks):
    """Pick one title: most chapters, then largest, then longest, then lowest number.

    Longest duration alone is a poor Blu-ray heuristic: some discs repeat the
    movie playlist many times at the same length. Chapter count and reported
    size usually separate the real playlist from the decoys. Duration remains
    a tie-breaker for ordinary discs.
    """
    chosen = None
    best = None
    for track in tracks or []:
        score = main_feature_sort_key(track)
        if best is None or score > best:
            best = score
            chosen = track
    return chosen


def main_feature_sort_key(track):
    """Comparable tuple for main-title guessing (higher is better)."""
    try:
        number = int(getattr(track, "track_number", 0) or 0)
    except (TypeError, ValueError):
        number = 0
    return (
        _int_attr(track, "chapters"),
        _int_attr(track, "filesize"),
        track_length_seconds(track),
        -number,
    )


def _int_attr(obj, name):
    try:
        return int(getattr(obj, name, 0) or 0)
    except (TypeError, ValueError):
        return 0


def track_length_seconds(track):
    """Best-effort integer length from a Track row or duck-typed object."""
    try:
        return int(getattr(track, "length", 0) or 0)
    except (TypeError, ValueError):
        return 0


def find_similar_movie_titles(tracks, minlength=0, min_matches=PLAYLIST_MIN_MATCHES):
    """Titles at main-feature length that look like playlist clones.

    Uses the longest title at or above ``minlength`` as the reference, then
    collects others within 2% or 90 seconds of that length. Returns [] unless
    at least ``min_matches`` titles share that duration.
    """
    try:
        floor = int(minlength or 0)
    except (TypeError, ValueError):
        floor = 0
    candidates = []
    for track in tracks or []:
        length = track_length_seconds(track)
        if length >= floor:
            candidates.append((track, length))
    if len(candidates) < min_matches:
        return []
    longest = max(length for _track, length in candidates)
    window = max(int(longest * PLAYLIST_SIMILAR_RATIO), PLAYLIST_SIMILAR_FLOOR)
    similar = [track for track, length in candidates if abs(length - longest) <= window]
    if len(similar) < min_matches:
        return []
    return similar


def format_hms(seconds):
    """Format a duration as H:MM:SS."""
    try:
        total = max(0, int(seconds))
    except (TypeError, ValueError):
        total = 0
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}"


def format_playlist_notice(similar_tracks, name="This Blu-ray"):
    """Short notification body when a disc repeats the movie playlist."""
    return (
        f"{name} repeats the movie on {len(similar_tracks)} titles. ARM picked the most "
        "likely one; check it, or pick another on the Home page."
    )


PLAYLIST_NOTE_PREFIX = "This Blu-ray repeats the movie on "


def format_playlist_error(similar_tracks):
    """One-line note saved on the job (shown on the Home card)."""
    return f"{PLAYLIST_NOTE_PREFIX}{len(similar_tracks)} titles."


def real_job_errors(errors):
    """job.errors without the repeated-movie note, which is not a problem."""
    if not errors:
        return ""
    lines = [line for line in str(errors).splitlines()
             if line.strip() and not line.strip().startswith(PLAYLIST_NOTE_PREFIX)]
    return "\n".join(lines)


def format_playlist_warning(similar_tracks, mainfeature=False):
    """Detailed log message when a disc repeats the movie playlist."""
    lengths = [track_length_seconds(track) for track in similar_tracks]
    typical = max(lengths) if lengths else 0
    numbers = []
    for track in similar_tracks:
        number = getattr(track, "track_number", None)
        if number is None:
            continue
        numbers.append(str(number))
    shown = numbers[:20]
    extra = len(numbers) - len(shown)
    track_list = ", ".join(shown)
    if extra > 0:
        track_list = f"{track_list}, … +{extra} more"
    message = (
        f"This Blu-ray has {len(similar_tracks)} titles about "
        f"{format_hms(typical)} long (main-movie length). Studios sometimes "
        "repeat the movie playlist to confuse ripping; only one of those "
        "titles is usually the real movie. ARM cannot tell which from "
        "duration alone. Check the ripped file, or use a manual-mode drive "
        "and pick titles after playing the disc on a PC to see which "
        "playlist it actually uses."
    )
    if track_list:
        message += f" Matching title numbers: {track_list}."
    if mainfeature:
        message += (
            " Main Movie Only is on, so ARM will rip one title (most "
            "chapters, then largest, then longest). Confirm that file is "
            "the movie."
        )
    else:
        message += (
            " Without Main Movie Only, ARM may rip every matching title."
        )
    return message


# --- Main-title choice by official runtime ---------------------------------

MAIN_TITLE_PICK_DEFAULT = "runtime"
MAIN_TITLE_PICK_MODES = ("runtime", "longest", "chapters")
MAIN_TITLE_ASK_DEFAULT = 600
RUNTIME_TOLERANCE_FLOOR = 240  # seconds
RUNTIME_TOLERANCE_RATIO = 0.03
VERSION_GAP_SECONDS = 240
VERSION_MIN_RATIO = 0.75
_RUNTIME_HM_RE = re.compile(r"(\d+)\s*h(?:ours?|rs?)?\.?\s*(?:(\d+)\s*m)?", re.IGNORECASE)
_RUNTIME_MIN_RE = re.compile(r"(\d+)")


def main_title_pick_mode(value):
    """Normalise the MAIN_TITLE_PICK setting (unknown values mean the default)."""
    mode = str(value or "").strip().lower()
    return mode if mode in MAIN_TITLE_PICK_MODES else MAIN_TITLE_PICK_DEFAULT


def main_title_ask_seconds(value):
    """Normalise MAIN_TITLE_ASK_SECONDS: an int >= 0, default 600."""
    if value is None or str(value).strip() == "":
        return MAIN_TITLE_ASK_DEFAULT
    try:
        return max(0, int(str(value).strip()))
    except (TypeError, ValueError):
        return MAIN_TITLE_ASK_DEFAULT


def parse_runtime_minutes(value):
    """Minutes from OMDb ("148 min"), TMDb (148) or "2h 28min"; None if unknown."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        minutes = int(value)
        return minutes if minutes > 0 else None
    text = str(value).strip()
    if not text or text.upper() == "N/A":
        return None
    match = _RUNTIME_HM_RE.search(text)
    if match:
        minutes = int(match.group(1)) * 60 + int(match.group(2) or 0)
        return minutes if minutes > 0 else None
    match = _RUNTIME_MIN_RE.search(text)
    if not match:
        return None
    minutes = int(match.group(1))
    return minutes if minutes > 0 else None


def runtime_tolerance_seconds(runtime_minutes):
    """How far a title may be from the official runtime and still match."""
    try:
        seconds = int(runtime_minutes) * 60
    except (TypeError, ValueError):
        return RUNTIME_TOLERANCE_FLOOR
    return max(RUNTIME_TOLERANCE_FLOOR, int(seconds * RUNTIME_TOLERANCE_RATIO))


def matches_runtime(track, runtime_minutes):
    """True when the title's length is within tolerance of the official runtime."""
    if not runtime_minutes:
        return False
    diff = abs(track_length_seconds(track) - int(runtime_minutes) * 60)
    return diff <= runtime_tolerance_seconds(runtime_minutes)


def _length_window(minlength, maxlength):
    try:
        low = int(minlength or 0)
    except (TypeError, ValueError):
        low = 0
    try:
        high = int(maxlength) if maxlength not in (None, "") else None
    except (TypeError, ValueError):
        high = None
    if high is not None and high <= 0:
        high = None
    return low, high


def main_title_candidates(tracks, minlength=0, maxlength=None):
    """Titles inside the minimum..maximum length window."""
    low, high = _length_window(minlength, maxlength)
    out = []
    for track in tracks or []:
        length = track_length_seconds(track)
        if length < low:
            continue
        if high is not None and length > high:
            continue
        out.append(track)
    return out


def _longest_key(track):
    try:
        number = int(getattr(track, "track_number", 0) or 0)
    except (TypeError, ValueError):
        number = 0
    return (
        track_length_seconds(track),
        _int_attr(track, "chapters"),
        _int_attr(track, "filesize"),
        -number,
    )


def pick_main_title(tracks, runtime_minutes=None, mode=MAIN_TITLE_PICK_DEFAULT,
                    minlength=0, maxlength=None):
    """Choose the main title. Returns ``(track, reason)``.

    ``runtime``: title closest to the official runtime when one is within
    tolerance. ``longest``: the longest title in the length window (extended or
    director's cut). ``chapters``, or no runtime match: the old heuristic
    (most chapters, then largest, then longest) over every title.
    """
    tracks = list(tracks or [])
    mode = main_title_pick_mode(mode)
    candidates = main_title_candidates(tracks, minlength, maxlength)
    if mode == "longest" and candidates:
        track = max(candidates, key=_longest_key)
        return track, (
            f"longest title in the length window ({format_hms(track_length_seconds(track))})"
        )
    if mode == "runtime" and runtime_minutes and candidates:
        target = int(runtime_minutes) * 60
        closest = min(
            candidates,
            key=lambda item: (abs(track_length_seconds(item) - target),
                              tuple(-part for part in main_feature_sort_key(item))),
        )
        diff = abs(track_length_seconds(closest) - target)
        tolerance = runtime_tolerance_seconds(runtime_minutes)
        if diff <= tolerance:
            return closest, (
                f"closest to the official runtime of {int(runtime_minutes)} min "
                f"({format_hms(track_length_seconds(closest))}, off by {format_hms(diff)})"
            )
        fallback = choose_main_feature_track(tracks)
        return fallback, (
            f"chapters fallback: no title within {format_hms(tolerance)} of the official "
            f"runtime of {int(runtime_minutes)} min (most chapters, then largest, then longest)"
        )
    track = choose_main_feature_track(tracks)
    if mode == "runtime" and runtime_minutes:
        why = "chapters fallback: no titles in the length window"
    elif mode == "runtime":
        why = "chapters fallback: official runtime unknown"
    elif mode == "longest":
        why = "chapters fallback: no titles in the length window"
    else:
        why = "chapters"
    return track, f"{why} (most chapters, then largest, then longest)"


def version_candidates(tracks, runtime_minutes=None, minlength=0, maxlength=None):
    """Movie-length titles that could be different cuts of the film.

    Titles in the length window that are at least 75% of the official runtime
    (or of the longest title when the runtime is unknown), so featurettes don't
    count. Sorted by title number.
    """
    window = main_title_candidates(tracks, minlength, maxlength)
    if not window:
        return []
    if runtime_minutes:
        reference = int(runtime_minutes) * 60
    else:
        reference = max(track_length_seconds(track) for track in window)
    floor = int(reference * VERSION_MIN_RATIO)
    out = [track for track in window if track_length_seconds(track) >= floor]

    def number(track):
        try:
            return int(getattr(track, "track_number", 0) or 0)
        except (TypeError, ValueError):
            return 0
    return sorted(out, key=number)


def should_ask_main_title(candidates, ask_seconds, runtime_minutes=None):
    """Ask the user when two or more candidates differ by more than 4 minutes.

    No question when exactly one candidate matches the official runtime: that
    title is the movie (the others are an extended cut, a picture-in-picture
    "extraction mode" version and the like). Ask only when no title matches
    or more than one does.
    """
    if not ask_seconds or ask_seconds <= 0:
        return False
    candidates = list(candidates or [])
    lengths = [track_length_seconds(track) for track in candidates]
    if len(lengths) < 2:
        return False
    if max(lengths) - min(lengths) <= VERSION_GAP_SECONDS:
        return False
    if runtime_minutes:
        matching = [track for track in candidates if matches_runtime(track, runtime_minutes)]
        if len(matching) == 1:
            return False
    return True


def format_filesize(value):
    """Human size like 32.5 GB."""
    try:
        size = float(value or 0)
    except (TypeError, ValueError):
        size = 0.0
    units = ("B", "KB", "MB", "GB", "TB")
    index = 0
    while size >= 1024 and index < len(units) - 1:
        size /= 1024
        index += 1
    return f"{size:.0f} {units[index]}" if index == 0 else f"{size:.1f} {units[index]}"


def format_version_choice(candidates, suggested=None, runtime_minutes=None,
                          wait_seconds=0, job_url=""):
    """Notification body listing each candidate title."""
    lines = ["This disc has more than one movie-length title (for example, "
             "theatrical and extended cuts)."]
    if runtime_minutes:
        lines.append(f"Official runtime: {int(runtime_minutes)} minutes.")
    for track in candidates:
        notes = []
        if suggested is not None and track is suggested:
            notes.append("Suggested")
        if matches_runtime(track, runtime_minutes):
            notes.append("Matches Official Runtime")
        note = f" ({' · '.join(notes)})" if notes else ""
        lines.append(
            f"Title {getattr(track, 'track_number', '?')}: "
            f"{format_hms(track_length_seconds(track))}, "
            f"{format_filesize(getattr(track, 'filesize', 0))}, "
            f"{_int_attr(track, 'chapters')} chapters{note}"
        )
    minutes = max(1, int(wait_seconds or 0) // 60)
    plural = "s" if minutes != 1 else ""
    lines.append(f"Pick one on the Home page, or ARM rips the suggested title in {minutes} minute{plural}.")
    if job_url:
        lines.append(job_url)
    return "\n".join(lines)


def min_title_seconds(job):
    """Shortest title (seconds) ARM keeps for ``job``."""
    config = getattr(job, "config", None)
    main_only = yaml_is_true(getattr(config, "MAINFEATURE", False)) if config is not None else False
    if main_only and getattr(job, "video_type", None) != "series":
        return MAIN_MOVIE_MIN_SECONDS
    return OTHER_MIN_SECONDS
