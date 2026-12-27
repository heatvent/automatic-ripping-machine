"""Rip Profile: a checkbox/dropdown view of the common ripping choices.

Maps a small set of plain-English choices to existing arm.yaml keys:

    What to rip   MAINFEATURE             main movie = true, whole disc = false
    Audio         MKV_AUDIO               "best" / "all"
    Language      MKV_LANG                3-letter code
    Subtitles     MKV_SUBTITLES           (forced, full) checkboxes
    Commentary    MKV_EXCLUDE_COMMENTARY  keep commentary = false

Video is always the lossless MKV from MakeMKV (ARM does not transcode).

Nothing here writes files; settings.py saves through the normal arm.yaml path.
"""
import re

from arm.config.config_utils import ENUM_SETTING_CHOICES, yaml_is_true

# Same defaults the MakeMKV selection rule uses when a key is missing.
PROFILE_DEFAULTS = {
    "MKV_LANG": "eng",
    "MKV_AUDIO": "best",
    "MKV_SUBTITLES": "one_plus_forced",
    "MKV_EXCLUDE_COMMENTARY": True,
}

PROFILE_KEYS = (
    "MAINFEATURE",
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


def language_choices():
    """[(code, name)] for the language dropdown."""
    return list(ENUM_SETTING_CHOICES.get("MKV_LANG", (("eng", "English"),)))


def language_name(code):
    names = dict(language_choices())
    return names.get(code, code)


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
        "main_feature": yaml_is_true(config.get("MAINFEATURE")),
        "audio": audio,
        "lang": lang,
        "subtitles": subs,
        "subs_forced": forced,
        "subs_full": full,
        "subs_advanced": subs not in SUBTITLE_VALUES.values(),
        "keep_commentary": not exclude_commentary,
    }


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
    parts = ["Lossless MKV"]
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


def updates_from_form(form, config):
    """Turn a submitted profile form into ({arm.yaml key: value}, {field: error}).

    Only choices present in the form are written. Subtitles keep their
    current value (e.g. "all") unless a subtitle checkbox changed.
    """
    current = profile_from_config(config)
    updates = {}
    errors = {}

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
