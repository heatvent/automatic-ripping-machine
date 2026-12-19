"""Rip Profile: a checkbox/dropdown view of the common ripping choices.

Maps a small set of plain-English choices to existing arm.yaml keys:

    Video         SKIP_TRANSCODE          lossless = true, compressed = false
    Presets       HB_PRESET_DVD / _BD     only used when compressed
    What to rip   MAINFEATURE             main movie = true, whole disc = false
    Audio         MKV_AUDIO               "best" / "all"
    Language      MKV_LANG                3-letter code
    Subtitles     MKV_SUBTITLES           (forced, full) checkboxes
    Commentary    MKV_EXCLUDE_COMMENTARY  keep commentary = false

Nothing here writes files; settings.py saves through the normal arm.yaml path.
"""
import re
import shlex
import time

from arm.config.config_utils import ENUM_SETTING_CHOICES, yaml_is_true

# Same defaults the MakeMKV selection rule uses when a key is missing.
PROFILE_DEFAULTS = {
    "MKV_LANG": "eng",
    "MKV_AUDIO": "best",
    "MKV_SUBTITLES": "one_plus_forced",
    "MKV_EXCLUDE_COMMENTARY": True,
}

PROFILE_KEYS = (
    "SKIP_TRANSCODE", "HB_PRESET_DVD", "HB_PRESET_BD", "MAINFEATURE",
    "MKV_AUDIO", "MKV_LANG", "MKV_SUBTITLES", "MKV_EXCLUDE_COMMENTARY",
)

# (forced, full) -> MKV_SUBTITLES
SUBTITLE_VALUES = {
    (True, True): "one_plus_forced",
    (True, False): "forced",
    (False, True): "one",
    (False, False): "none",
}
SUBTITLE_FLAGS = {value: flags for flags, value in SUBTITLE_VALUES.items()}
SUBTITLE_FLAGS["all"] = (True, True)

LANG_RE = re.compile(r"^[a-z]{3}$")

# Used when HandBrakeCLI cannot be asked for its list.
STATIC_PRESETS = (
    ("General", (
        "Very Fast 1080p30", "Very Fast 720p30", "Very Fast 480p30",
        "Fast 2160p60 4K HEVC", "Fast 1080p30", "Fast 720p30", "Fast 480p30",
        "HQ 2160p60 4K HEVC Surround", "HQ 1080p30 Surround",
        "HQ 720p30 Surround", "HQ 576p25 Surround", "HQ 480p30 Surround",
        "Super HQ 2160p60 4K HEVC Surround", "Super HQ 1080p30 Surround",
        "Super HQ 720p30 Surround", "Super HQ 480p30 Surround",
    )),
    ("Matroska", (
        "H.265 MKV 2160p60 4K", "H.265 MKV 1080p30", "H.265 MKV 720p30",
        "H.265 MKV 480p30", "H.264 MKV 2160p60 4K", "H.264 MKV 1080p30",
        "H.264 MKV 720p30", "H.264 MKV 480p30",
    )),
)

_PRESET_CACHE = {"ts": 0.0, "groups": None}
_PRESET_CACHE_TTL = 3600


def language_choices():
    """[(code, name)] for the language dropdown."""
    return list(ENUM_SETTING_CHOICES.get("MKV_LANG", (("eng", "English"),)))


def language_name(code):
    names = dict(language_choices())
    return names.get(code, code)


def parse_preset_list(output):
    """Parse ``HandBrakeCLI --preset-list`` output into [(group, [names])]."""
    groups = []
    current = None
    for line in str(output or "").splitlines():
        if not line.strip():
            continue
        if not line.startswith(" ") and line.rstrip().endswith("/"):
            current = (line.strip().rstrip("/"), [])
            groups.append(current)
        elif current is not None and line.startswith("    ") and not line.startswith("     "):
            name = line.strip()
            if name:
                current[1].append(name)
    return [(title, names) for title, names in groups if names]


def handbrake_presets(handbrake_cli, runner, command_error=None):
    """Preset groups from HandBrakeCLI (cached for an hour), else a static list.

    ``runner(cmd)`` returns the combined output; ``command_error(value)``
    returns a message when the HANDBRAKE_CLI setting is not a plain program.
    """
    now = time.time()
    cached = _PRESET_CACHE["groups"]
    if cached is not None and (now - _PRESET_CACHE["ts"]) < _PRESET_CACHE_TTL:
        return cached
    groups = None
    handbrake = str(handbrake_cli or "HandBrakeCLI")
    if command_error is None or command_error(handbrake) is None:
        try:
            cmd = shlex.split(handbrake) + ["--preset-list"]
        except ValueError:
            cmd = [handbrake, "--preset-list"]
        try:
            groups = parse_preset_list(runner(cmd))
        except Exception:  # noqa: BLE001 - any failure falls back to the static list
            groups = None
    if not groups:
        groups = [(title, list(names)) for title, names in STATIC_PRESETS]
    _PRESET_CACHE["groups"] = groups
    _PRESET_CACHE["ts"] = now
    return groups


def preset_names(groups):
    return {name for _, names in groups for name in names}


def profile_from_config(config):
    """Read the profile choices from an arm.yaml dict."""
    config = config or {}
    audio = str(config.get("MKV_AUDIO") or PROFILE_DEFAULTS["MKV_AUDIO"]).strip().lower()
    subs = str(config.get("MKV_SUBTITLES") or PROFILE_DEFAULTS["MKV_SUBTITLES"]).strip().lower()
    lang = str(config.get("MKV_LANG") or PROFILE_DEFAULTS["MKV_LANG"]).strip().lower()
    if "MKV_EXCLUDE_COMMENTARY" in config:
        exclude_commentary = yaml_is_true(config.get("MKV_EXCLUDE_COMMENTARY"))
    else:
        exclude_commentary = PROFILE_DEFAULTS["MKV_EXCLUDE_COMMENTARY"]
    forced, full = SUBTITLE_FLAGS.get(subs, (True, True))
    return {
        "lossless": yaml_is_true(config.get("SKIP_TRANSCODE")),
        "preset_dvd": str(config.get("HB_PRESET_DVD") or ""),
        "preset_bd": str(config.get("HB_PRESET_BD") or ""),
        "main_feature": yaml_is_true(config.get("MAINFEATURE")),
        "audio": audio,
        "lang": lang,
        "subtitles": subs,
        "subs_forced": forced,
        "subs_full": full,
        "subs_advanced": subs not in SUBTITLE_VALUES.values(),
        "keep_commentary": not exclude_commentary,
    }


def compressed_label(preset_dvd, preset_bd):
    """"Compressed (HQ 1080p30 Surround)", or both presets when they differ."""
    dvd = preset_dvd or "Default Preset"
    bd = preset_bd or "Default Preset"
    if dvd == bd:
        return f"Compressed ({dvd})"
    return f"Compressed (DVD: {dvd}, Blu-ray: {bd})"


def advanced_audio_label(audio, lang):
    """Plain words for an audio setting the Rip Profile radios do not cover."""
    if audio == "none":
        return "No Audio"
    return f"{lang} Audio (Custom Setting)"


def advanced_subtitle_label(subs, lang):
    """Plain words for a subtitle setting the Rip Profile boxes do not cover."""
    if subs == "all":
        return f"All {lang} Subtitle Tracks"
    return "Custom Subtitle Setting"


def profile_summary(profile):
    """One line describing what the profile produces."""
    lang = language_name(profile["lang"])
    parts = []
    if profile["lossless"]:
        parts.append("Lossless MKV")
    else:
        parts.append(compressed_label(profile["preset_dvd"], profile["preset_bd"]))
    parts.append("Main Movie" if profile["main_feature"] else "Whole Disc (Extras to Extras Folder)")
    if profile["audio"] == "best":
        parts.append(f"Best {lang} Lossless Audio")
    elif profile["audio"] == "all":
        parts.append(f"All {lang} Audio Tracks")
    else:
        parts.append(advanced_audio_label(profile["audio"], lang))
    subs = profile["subtitles"]
    if subs not in SUBTITLE_FLAGS or subs == "all":
        parts.append(advanced_subtitle_label(subs, lang))
    elif subs in SUBTITLE_FLAGS:
        forced, full = SUBTITLE_FLAGS[subs]
        if forced and full:
            parts.append(f"{lang} Forced + Full Subtitles")
        elif forced:
            parts.append(f"{lang} Forced Subtitles Only")
        elif full:
            parts.append(f"{lang} Full Subtitles")
        else:
            parts.append("No Subtitles")
    if profile["keep_commentary"]:
        parts.append("Commentary Kept")
    return " · ".join(parts)


def updates_from_form(form, config, presets):
    """Turn a submitted profile form into ({arm.yaml key: value}, {field: error}).

    Only choices present in the form are written. Subtitles keep their
    current value (e.g. "all") unless a subtitle checkbox changed.
    """
    current = profile_from_config(config)
    updates = {}
    errors = {}

    video = form.get("video")
    if video is not None:
        if video not in ("lossless", "compressed"):
            errors["video"] = "Choose Lossless or Compressed."
        else:
            updates["SKIP_TRANSCODE"] = "true" if video == "lossless" else "false"

    for field, key, cur in (("preset_dvd", "HB_PRESET_DVD", current["preset_dvd"]),
                            ("preset_bd", "HB_PRESET_BD", current["preset_bd"])):
        value = form.get(field)
        if value is None:
            continue
        value = str(value).strip()
        if value == cur:
            continue
        if value not in presets:
            errors[field] = "Choose a preset from the list."
        else:
            updates[key] = value

    scope = form.get("scope")
    if scope is not None:
        if scope not in ("main", "whole"):
            errors["scope"] = "Choose Main Movie Only or Whole Disc."
        else:
            updates["MAINFEATURE"] = "true" if scope == "main" else "false"

    audio = form.get("audio")
    if audio is not None:
        if audio not in ("best", "all"):
            errors["audio"] = "Choose an audio option."
        else:
            updates["MKV_AUDIO"] = audio

    lang = form.get("lang")
    if lang is not None:
        lang = str(lang).strip().lower()
        if not LANG_RE.fullmatch(lang):
            errors["lang"] = "Choose a language."
        else:
            updates["MKV_LANG"] = lang

    # Checkboxes: absent = off. The form always sends checkboxes_present so a
    # request without the checkbox section leaves those keys alone.
    if form.get("checkboxes_present") is not None:
        flags = (form.get("subs_forced") is not None, form.get("subs_full") is not None)
        if flags != (current["subs_forced"], current["subs_full"]):
            updates["MKV_SUBTITLES"] = SUBTITLE_VALUES[flags]
        keep = form.get("keep_commentary") is not None
        updates["MKV_EXCLUDE_COMMENTARY"] = "false" if keep else "true"

    return updates, errors
