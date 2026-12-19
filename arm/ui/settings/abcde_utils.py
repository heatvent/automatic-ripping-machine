"""Parse and update abcde.conf as named settings instead of a raw dump."""

import re

ABCDE_FIELDS = (
    {
        "key": "CDDBMETHOD",
        "label": "Album Lookup",
        "group": "jobs",
        "group_title": "CD Jobs",
        "help": (
            "Used only when ARM did not already identify the CD.\n"
            "When MusicBrainz has named the job, ARM hands the artist, album, and track names "
            "to the CD ripper so the file names match Home even if MusicBrainz is busy.\n"
            "MusicBrainz (default), CDDB, or CD-Text."
        ),
        "kind": "enum",
        "choices": (
            ("musicbrainz", "MusicBrainz"),
            ("cddb", "CDDB"),
            ("cdtext", "CD-Text"),
        ),
    },
    {
        "key": "OUTPUTTYPE",
        "label": "Output Format",
        "group": "output",
        "group_title": "Output",
        "help": (
            "Encoded audio format written for each rip.\n"
            "FLAC is lossless. MP3 is smaller. FLAC + MP3 writes both.\n"
            "Other comma-separated combinations already in the CD ripper config stay selectable."
        ),
        "kind": "enum",
        "choices": (
            ("flac", "FLAC"),
            ("mp3", "MP3"),
            ("ogg", "Ogg Vorbis"),
            ("opus", "Opus"),
            ("wav", "WAV"),
            ("m4a", "M4A / AAC"),
            ("flac,mp3", "FLAC + MP3"),
        ),
        "allow_custom": True,
    },
    {
        "key": "OUTPUTDIR",
        "label": "Output Folder",
        "group": "output",
        "group_title": "Output",
        "help": (
            "Folder where ripped CDs are written.\n"
            "Include a trailing slash. Example: /home/arm/music/"
        ),
        "kind": "text",
    },
    {
        "key": "OUTPUTFORMAT",
        "label": "File Name Pattern",
        "group": "output",
        "group_title": "Output",
        "help": (
            "Folder and file name pattern for normal albums.\n"
            "Placeholders: ${ARTISTFILE}, ${ALBUMFILE}, ${TRACKNUM}, and ${TRACKFILE}.\n"
            "Keep this value in single quotes."
        ),
        "kind": "text",
    },
    {
        "key": "VAOUTPUTFORMAT",
        "label": "Various-Artists Pattern",
        "group": "output",
        "group_title": "Output",
        "help": (
            "Folder and file name pattern used for Various Artists discs.\n"
            "Uses the same placeholders as File Name Pattern."
        ),
        "kind": "text",
    },
    {
        "key": "PADTRACKS",
        "label": "Pad Track Numbers",
        "group": "output",
        "group_title": "Output",
        "help": (
            "Write track numbers with a leading zero.\n"
            "Options: Yes or No.\n"
            "Yes writes 01, 02, 03 instead of 1, 2, 3."
        ),
        "kind": "yn",
    },
    {
        "key": "INTERACTIVE",
        "label": "Ask Questions While Ripping",
        "group": "ripping",
        "group_title": "Ripping",
        "help": (
            "Ask questions on the console while ripping.\n"
            "Options: Yes or No.\n"
            "No (recommended for ARM) rips without prompts. ARM also runs the CD ripper "
            "in unattended mode, so jobs never wait for a keyboard even if this is Yes."
        ),
        "kind": "yn",
    },
    {
        "key": "EJECTCD",
        "label": "Eject After Reading",
        "group": "ripping",
        "group_title": "Ripping",
        "help": (
            "Eject the CD after tracks have been read.\n"
            "Options: Yes or No.\n"
            "ARM also has Eject When Finished on the Movie Ripper tab; you usually only need one of these."
        ),
        "kind": "yn",
    },
    {
        "key": "KEEPWAVS",
        "label": "Keep WAV Files",
        "group": "ripping",
        "group_title": "Ripping",
        "help": (
            "Keep the temporary WAV files after encoding.\n"
            "Options: Yes or No.\n"
            "Yes uses more disk space. No deletes the WAVs after the chosen output format is written."
        ),
        "kind": "yn",
    },
    {
        "key": "MAXPROCS",
        "label": "Parallel Encoders",
        "group": "ripping",
        "group_title": "Ripping",
        "help": (
            "How many encode processes to run at once.\n"
            "Higher is faster on multi-core systems. Allowed range: 1 to 32."
        ),
        "kind": "int",
        "minimum": 1,
        "maximum": 32,
    },
    {
        "key": "ACTIONS",
        "label": "Rip Actions",
        "group": "ripping",
        "group_title": "Ripping",
        "help": (
            "Comma-separated CD ripper (abcde) steps run for each CD.\n"
            "Typical set: musicbrainz,read,encode,tag,move,clean,playlist,getalbumart,embedalbumart.\n"
            "Change this only if you know which steps you want to skip or add."
        ),
        "kind": "text",
    },
)

_ASSIGN_RE = re.compile(
    r"^(?P<comment>#\s*)?(?P<key>[A-Z][A-Z0-9_]*)=(?P<value>.*)$"
)


def strip_abcde_value(value):
    text = (value or "").strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        inner = text[1:-1]
        if text[0] == "'":
            inner = inner.replace("'\\''", "'")
        return inner
    return text


_FORBIDDEN_CHARS = ("\r", "\n", "\x00")
_LIST_RE = re.compile(r"^[a-z0-9,]+$")


def format_abcde_value(value):
    """Shell-quote a value for abcde.conf (always single quotes).

    abcde.conf is sourced by bash, so a value must never end the quoting.
    ' becomes '\'' and line breaks / NUL are refused.
    """
    text = "" if value is None else str(value)
    if any(ch in text for ch in _FORBIDDEN_CHARS):
        raise ValueError("abcde values cannot contain line breaks or NUL")
    escaped = text.replace("'", "'\\''")
    return f"'{escaped}'"


def parse_abcde_values(conf_text):
    """Return {key: value} for uncommented assignments, then commented defaults."""
    active = {}
    commented = {}
    for line in (conf_text or "").splitlines():
        match = _ASSIGN_RE.match(line.rstrip())
        if not match:
            continue
        key = match.group("key")
        value = strip_abcde_value(match.group("value"))
        if match.group("comment"):
            commented.setdefault(key, value)
        else:
            active[key] = value
    merged = dict(commented)
    merged.update(active)
    return merged, set(active)


def abcde_fields_for_ui(conf_text):
    values, active = parse_abcde_values(conf_text)
    fields = []
    for spec in ABCDE_FIELDS:
        key = spec["key"]
        item = dict(spec)
        item["value"] = values.get(key, "")
        item["active"] = key in active
        item["choice_values"] = [choice[0] for choice in spec.get("choices", ())]
        fields.append(item)
    return fields


def abcde_groups_for_ui(conf_text):
    """Group curated abcde fields for the CD Ripper tab."""
    grouped = []
    index = {}
    for field in abcde_fields_for_ui(conf_text):
        group_id = field.get("group") or "other"
        title = field.get("group_title") or "Other"
        if group_id not in index:
            index[group_id] = {"id": group_id, "title": title, "fields": []}
            grouped.append(index[group_id])
        index[group_id]["fields"].append(field)
    return grouped


def apply_abcde_updates(conf_text, form_data):
    """Write curated keys into abcde.conf, preserving comments and other lines."""
    wanted = {}
    current, active_keys = parse_abcde_values(conf_text)
    for spec in ABCDE_FIELDS:
        key = spec["key"]
        if key not in form_data:
            continue
        value = "" if form_data.get(key) is None else str(form_data.get(key)).strip()
        if spec["kind"] == "yn":
            value = normalize_abcde_yn(value)
        if key in active_keys and current.get(key) == value:
            # unchanged: leave the existing line (and its quoting) alone
            continue
        wanted[key] = value

    lines = (conf_text or "").splitlines()
    replaced = set()

    def _replace(prefer_commented):
        for index, line in enumerate(lines):
            match = _ASSIGN_RE.match(line.rstrip())
            if not match:
                continue
            key = match.group("key")
            if key not in wanted or key in replaced:
                continue
            is_comment = bool(match.group("comment"))
            if is_comment != prefer_commented:
                continue
            lines[index] = f"{key}={format_abcde_value(wanted[key])}"
            replaced.add(key)

    _replace(False)
    _replace(True)
    for key, value in wanted.items():
        if key not in replaced:
            lines.append(f"{key}={format_abcde_value(value)}")
    return "\n".join(lines) + "\n"


def validate_abcde_form(form_data):
    errors = {}
    for spec in ABCDE_FIELDS:
        key = spec["key"]
        if key not in form_data:
            continue
        value = "" if form_data.get(key) is None else str(form_data.get(key)).strip()
        kind = spec["kind"]
        if any(ch in value for ch in _FORBIDDEN_CHARS):
            errors[key] = "Line breaks are not allowed."
            continue
        if key in ("ACTIONS", "OUTPUTTYPE") and not _LIST_RE.match(value):
            errors[key] = "Use lower-case words separated by commas, e.g. flac,mp3."
            continue
        if kind == "yn":
            if value.lower() not in ("y", "n", "yes", "no", "true", "false"):
                errors[key] = "Choose Yes or No."
        elif kind == "int":
            if not re.fullmatch(r"[0-9]{1,6}", value):
                errors[key] = "Must be a whole number."
                continue
            number = int(value)
            minimum = spec.get("minimum")
            maximum = spec.get("maximum")
            if minimum is not None and number < minimum:
                errors[key] = f"Must be at least {minimum}."
            if maximum is not None and number > maximum:
                errors[key] = f"Must be at most {maximum}."
        elif kind == "enum" and not spec.get("allow_custom"):
            allowed = {choice[0] for choice in spec["choices"]}
            if value not in allowed:
                errors[key] = "Choose one of the listed options."
    return errors


def normalize_abcde_yn(value):
    text = str(value or "").strip().lower()
    if text in ("y", "yes", "true", "1", "on"):
        return "y"
    return "n"
