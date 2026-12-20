"""Friendly labels, grouping, and validation for ARM settings UI."""

import html as html_module

from arm.config.config_utils import (
    BOOLEAN_SETTING_KEYS,
    ENUM_SETTING_CHOICES,
    HIDDEN_SETTING_KEYS,
)

SETTING_LABELS = {
    "ARM_NAME": "Machine Name",
    "PREVENT_99": "Block DVD Title 99 Protection",
    "ARM_CHECK_UDF": "Check Data vs Video Discs",
    "GET_VIDEO_TITLE": "Look Up Video Titles",
    "DISABLE_LOGIN": "Disable Sign-In",
    "VIDEOTYPE": "Video Type",
    "DATE_FORMAT": "Date Format",
    "CLOCK_FORMAT": "Clock Format",
    "ALLOW_DUPLICATES": "Allow Duplicate Rips",
    "MAX_CONCURRENT_MAKEMKVINFO": "Max Discs Identified at Once",
    "METADATA_PROVIDER": "Metadata Provider",
    "GET_AUDIO_TITLE": "CD Title Source",
    "AUTO_EJECT": "Eject When Finished",
    "ABCDE_CONFIG_FILE": "CD Ripper Config File",
    "RAW_PATH": "Raw Rip Folder",
    "COMPLETED_PATH": "Completed Folder",
    "MOVIES_PATH": "Movie Library Share",
    "EXTRAS_SUB": "Extras Subfolder Name",
    "INSTALLPATH": "ARM Install Path",
    "LOGPATH": "Log Folder",
    "LOGLEVEL": "Log Level",
    "LOGLIFE": "Keep Logs (Days)",
    "DBFILE": "Database File",
    "WEBSERVER_IP": "UI Bind Address",
    "WEBSERVER_PORT": "UI Port",
    "UI_BASE_URL": "Public UI URL",
    "MAKEMKV_PERMA_KEY": "License Key",
    "MKV_LANG": "Language",
    "MKV_VIDEO": "Video",
    "MKV_AUDIO": "Audio",
    "MKV_INCLUDE_CORE": "Include HD Core",
    "MKV_EXCLUDE_COMMENTARY": "Exclude Commentary",
    "MKV_SUBTITLES": "Subtitles",
    "MKV_ARGS": "Extra Arguments",
    "DELRAWFILES": "Delete Temporary Rip Files",
    "MAINFEATURE": "Main Movie Only",
    "MAIN_TITLE_PICK": "Main Title Pick",
    "MAIN_TITLE_ASK_SECONDS": "Ask Which Version (Seconds)",
    "NOTIFY_RIP": "Notify When Rip Finishes",
    "NOTIFY_TRANSCODE": "Notify When Job Finishes",
    "NOTIFY_JOBID": "Include Job ID",
    "OMDB_API_KEY": "OMDb API Key",
    "TMDB_API_KEY": "TMDb API Key",
    "APPRISE": "Apprise Config File",
    "index_refresh": "Home Refresh Interval (Milliseconds)",
    "database_limit": "History per Page",
    # Unused leftover; hidden on the Web UI form. Label kept for comments.json.
    "notify_refresh": "Notification Display Time (Milliseconds)",
}

GENERAL_SETTING_GROUPS = (
    ("identity", "Identity", (
        "ARM_NAME", "DISABLE_LOGIN", "DATE_FORMAT", "CLOCK_FORMAT",
    )),
    ("logging", "Logging", (
        "LOGLEVEL", "LOGLIFE",
    )),
    ("web", "Web Server", (
        "WEBSERVER_IP", "WEBSERVER_PORT", "UI_BASE_URL",
    )),
    ("paths", "Install Paths", (
        "LOGPATH", "DBFILE", "INSTALLPATH",
    )),
)

SETTING_GROUP_INTROS = {
    "identify": (
        "Look up the disc's title before ripping starts."
    ),
    "tracks": (
        "How ARM picks the main movie and handles unusual discs. Main Movie Only or Whole Disc "
        "is chosen on the Rip Profile."
    ),
    "rip": (
        "The disc is copied losslessly to MKV files. The tray ejects when this finishes. "
        "Language, audio and subtitles are chosen on the Rip Profile."
    ),
    "copy": (
        "Where finished rips go. Movies are ripped straight into the Movie Library Share; "
        "other discs use the Raw Rip Folder first, then the Completed Folder."
    ),
}

RIPPER_SETTING_GROUPS = (
    ("identify", "Identify", (
        "GET_VIDEO_TITLE", "VIDEOTYPE", "METADATA_PROVIDER", "OMDB_API_KEY",
        "TMDB_API_KEY",
    )),
    ("copy", "Library Folders", (
        "MOVIES_PATH", "COMPLETED_PATH", "RAW_PATH", "EXTRAS_SUB", "ALLOW_DUPLICATES",
    )),
    ("tracks", "Picking Titles", (
        "MAIN_TITLE_PICK", "MAIN_TITLE_ASK_SECONDS", "PREVENT_99", "ARM_CHECK_UDF", "AUTO_EJECT",
    )),
    ("rip", "MakeMKV", (
        "MAKEMKV_PERMA_KEY", "MKV_VIDEO", "MKV_INCLUDE_CORE",
        "MKV_ARGS", "MAX_CONCURRENT_MAKEMKVINFO", "DELRAWFILES",
    )),
)

# Shown only on the Rip Profile page (never on System).
RIP_PROFILE_YAML_KEYS = frozenset({
    "MAINFEATURE", "MKV_LANG", "MKV_AUDIO", "MKV_SUBTITLES", "MKV_EXCLUDE_COMMENTARY",
})

NOTIFY_SETTING_GROUPS = (
    ("when", "When to Notify", (
        "NOTIFY_RIP", "NOTIFY_TRANSCODE", "NOTIFY_JOBID",
    )),
    ("apprise", "Apprise File", (
        "APPRISE",
    )),
)

SETTING_GROUPS = GENERAL_SETTING_GROUPS + RIPPER_SETTING_GROUPS + NOTIFY_SETTING_GROUPS
CD_RIPPER_YAML_KEYS = frozenset({"ABCDE_CONFIG_FILE", "GET_AUDIO_TITLE"})

NONEMPTY_SETTING_KEYS = frozenset({
    "DATE_FORMAT",
    "DBFILE", "LOGPATH", "INSTALLPATH", "RAW_PATH",
    "COMPLETED_PATH",
})

INTEGER_SETTING_KEYS = frozenset({
    "MAIN_TITLE_ASK_SECONDS", "MAX_CONCURRENT_MAKEMKVINFO",
    "WEBSERVER_PORT", "LOGLIFE",
})

PORT_SETTING_KEYS = frozenset({"WEBSERVER_PORT"})


# Words in generated labels (mostly notification service tokens) that read
# better in their usual spelling.
_LABEL_WORDS = {
    "Id": "ID", "Api": "API", "Apikey": "API Key", "Url": "URL", "Pass": "Password",
    "Tokena": "Token A", "Tokenb": "Token B", "Tokenc": "Token C",
    "Projectid": "Project ID", "Tenantid": "Tenant ID", "Serverkey": "Server Key",
    "Providerkey": "Provider Key", "Phoneno": "Phone Number", "Frommail": "From Email",
    "Adminuser": "Admin User", "Adminpass": "Admin Password", "Accountemail": "Account Email",
    "Messagehook": "Message Hook", "Botname": "Bot Name", "Msteams": "Microsoft Teams",
}


def setting_label(key):
    if key in SETTING_LABELS:
        return SETTING_LABELS[key]
    words = key.replace("_", " ").title().split()
    return " ".join(_LABEL_WORDS.get(word, word) for word in words)


def strip_comment_hashes(comment):
    """Remove leading yaml ``#`` prefixes from each comment line."""
    if not comment or not isinstance(comment, str):
        return ""
    lines = []
    for raw in comment.splitlines():
        line = raw.lstrip()
        if line.startswith("#"):
            line = line[1:]
            if line.startswith(" "):
                line = line[1:]
        lines.append(line.rstrip())
    return "\n".join(lines).strip()


def format_setting_help(key, comment):
    """Popover body: user-facing comment text, then a small muted config key line."""
    body = strip_comment_hashes(comment)
    if not body:
        body = "No description is available for this setting."
    safe_key = html_module.escape(str(key or ""))
    safe_body = html_module.escape(body)
    return f'{safe_body}\n<small class="text-muted">Config Key: {safe_key}</small>'


def grouped_setting_keys(settings, groups=None, leftovers=True, exclude_keys=None):
    """Return (group_id, title, keys_present) covering visible yaml keys."""
    hidden = HIDDEN_SETTING_KEYS
    exclude_keys = exclude_keys or set()
    group_list = groups if groups is not None else SETTING_GROUPS
    remaining = [
        key for key in settings
        if key not in hidden and key not in exclude_keys
    ]
    grouped = []
    used = set()
    for group_id, title, keys in group_list:
        present = [key for key in keys if key in settings and key not in hidden]
        if present:
            grouped.append((group_id, title, present))
            used.update(present)
    leftover = [key for key in remaining if key not in used]
    if leftovers and leftover:
        grouped.append(("other", "Other", leftover))
    return grouped


def page_setting_groups(settings):
    """Split visible yaml keys across General, Ripper, and Notifications tabs."""
    general_keys = {
        key for _, _, keys in GENERAL_SETTING_GROUPS for key in keys
    }
    notify_keys = {
        key for _, _, keys in NOTIFY_SETTING_GROUPS for key in keys
    }
    return {
        "general": grouped_setting_keys(
            settings, GENERAL_SETTING_GROUPS, leftovers=False
        ),
        "ripper": grouped_setting_keys(
            settings, RIPPER_SETTING_GROUPS,
            exclude_keys=general_keys | notify_keys | CD_RIPPER_YAML_KEYS | RIP_PROFILE_YAML_KEYS,
        ),
        "notify": grouped_setting_keys(
            settings, NOTIFY_SETTING_GROUPS, leftovers=False
        ),
    }


def _require_int(errors, values, key, minimum=None, maximum=None):
    """Validate one integer setting and record errors in place."""
    if key not in values:
        return
    text = values[key]
    if text == "":
        errors[key] = "Enter a number."
        return
    try:
        number = int(text)
    except ValueError:
        errors[key] = "Must be a whole number."
        return
    if minimum is not None and number < minimum:
        errors[key] = f"Must be at least {minimum}."
    if maximum is not None and number > maximum:
        errors[key] = f"Must be at most {maximum}."


def _validate_ripper_numbers(errors, values):
    for key in INTEGER_SETTING_KEYS:
        if key in PORT_SETTING_KEYS:
            _require_int(errors, values, key, 1, 65535)
        else:
            _require_int(errors, values, key, 0)


def _validate_ripper_required(errors, values):
    for key in NONEMPTY_SETTING_KEYS:
        if key in values and values[key] == "":
            errors[key] = "This field is required."


def _validate_ripper_enums(errors, values):
    for key, choices in ENUM_SETTING_CHOICES.items():
        if key not in values:
            continue
        allowed = {item[0] for item in choices}
        if values[key] not in allowed:
            errors[key] = "Choose one of the listed options."


def _validate_ripper_bools(errors, values):
    for key in BOOLEAN_SETTING_KEYS:
        if key in values and values[key].lower() not in ("true", "false"):
            errors[key] = "Choose Yes or No."


def validate_ripper_form(form_data, current_settings=None):
    """Return {key: message} for invalid submitted ripper settings."""
    errors = {}
    current_settings = current_settings or {}
    values = {}
    for key, raw in form_data.items():
        if key == "csrf_token":
            continue
        values[key] = "" if raw is None else str(raw).strip()

    _validate_ripper_numbers(errors, values)
    _validate_ripper_required(errors, values)
    _validate_ripper_enums(errors, values)
    _validate_ripper_bools(errors, values)
    return errors


def validate_ui_form(index_refresh, database_limit):
    """Return {key: message} for invalid UI settings."""
    errors = {}
    if index_refresh is None:
        errors["index_refresh"] = "Enter a number."
    elif index_refresh < 500:
        errors["index_refresh"] = "Must be at least 500 milliseconds."
    if database_limit is None:
        errors["database_limit"] = "Enter a number."
    elif database_limit < 1 or database_limit > 200:
        errors["database_limit"] = "Must be between 1 and 200."
    return errors
