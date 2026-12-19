"""Small security helpers shared by the ARM web UI.

Kept free of Flask app imports so they can be unit tested on their own.
"""
import hashlib
import hmac
import json
import os
import re
import shutil
import tempfile
import threading
import time
from urllib.parse import urlparse

import yaml

# Shown in place of any stored secret. Never derived from the secret itself.
SECRET_PLACEHOLDER = "********"

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_YEAR_RE = re.compile(r"^\d{4}$")
_BARE_COMMAND_RE = re.compile(r"^[A-Za-z0-9._+-]+$")
_SAFE_PATH_RE = re.compile(r"^/[A-Za-z0-9._+/-]+$")
_YAML_KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")

# arm.yaml settings that are run as programs by the UI or the ripper.
COMMAND_SETTING_KEYS = frozenset({
    "HANDBRAKE_CLI", "HANDBRAKE_LOCAL", "FFMPEG_CLI", "FFMPEG_LOCAL",
})
# arm.yaml settings that name a script run by the ripper (empty = off).
SCRIPT_SETTING_KEYS = frozenset({"BASH_SCRIPT"})

DEFAULT_CONFIG_DIR = "/etc/arm/config"


# ---------------------------------------------------------------- secrets
def mask_secret(value):
    """Placeholder for a stored secret, or "" when nothing is stored."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return SECRET_PLACEHOLDER
    text = str(value)
    return SECRET_PLACEHOLDER if text.strip() else ""


def restore_secret(submitted, current):
    """Keep the stored secret when the form posted the placeholder or nothing."""
    text = "" if submitted is None else str(submitted).strip()
    if text in ("", SECRET_PLACEHOLDER):
        return "" if current is None else current
    return text


# ---------------------------------------------------------------- job titles
def strip_control_chars(value):
    """Remove control characters (incl. newlines and NUL) from user text."""
    return _CONTROL_CHARS_RE.sub("", "" if value is None else str(value)).strip()


def clean_year(value):
    """Four digit year, or "" for anything else."""
    text = strip_control_chars(value)
    return text if _YEAR_RE.match(text) else ""


def year_is_valid(value):
    text = "" if value is None else str(value).strip()
    return text == "" or bool(_YEAR_RE.match(text))


def clean_poster_url(value):
    """Return an http(s) URL with a host, else ""."""
    text = strip_control_chars(value)
    if not text or any(ch in text for ch in ' "\'<>`\\'):
        return ""
    try:
        parsed = urlparse(text)
    except ValueError:
        return ""
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return ""
    return text


# ---------------------------------------------------------------- commands
def command_setting_error(value, check_exists=True):
    """None if value is a bare command name or an existing executable path."""
    text = "" if value is None else str(value).strip()
    if not text:
        return "Enter a program name or path."
    if text.startswith("/"):
        if not _SAFE_PATH_RE.match(text) or ".." in text.split("/"):
            return "Use a plain path without spaces or shell characters."
        if check_exists and not (os.path.isfile(text) and os.access(text, os.X_OK)):
            return "No executable program at that path."
        return None
    if not _BARE_COMMAND_RE.match(text):
        return "Use a program name or full path, without spaces or shell characters."
    return None


def script_setting_error(value, check_exists=True):
    """None if empty (off) or an existing script file with a plain path."""
    text = "" if value is None else str(value).strip()
    if not text:
        return None
    if not _SAFE_PATH_RE.match(text) or ".." in text.split("/"):
        return "Use a full path without spaces or shell characters."
    if check_exists and not os.path.isfile(text):
        return "No file at that path."
    return None


def config_dirs(arm_config_path=None):
    """Directories that may hold ARM config files written by the UI."""
    dirs = [DEFAULT_CONFIG_DIR]
    if arm_config_path:
        dirs.append(os.path.dirname(os.path.abspath(arm_config_path)))
    out = []
    for item in dirs:
        real = os.path.realpath(item)
        if real not in out:
            out.append(real)
    return out


def abcde_path_error(path, arm_config_path=None):
    """None if path is a .conf file inside the ARM config directory."""
    text = "" if path is None else str(path).strip()
    if not text:
        return "Enter a file path."
    if _CONTROL_CHARS_RE.search(text):
        return "The path contains invalid characters."
    if not text.startswith("/") or not text.endswith(".conf"):
        return "Use a full path ending in .conf inside the ARM config folder."
    real = os.path.realpath(text)
    for base in config_dirs(arm_config_path):
        try:
            if os.path.commonpath([real, base]) == base and real != base:
                return None
        except ValueError:
            continue
    return "The abcde config file must be inside the ARM config folder (" + DEFAULT_CONFIG_DIR + ")."


# ---------------------------------------------------------------- yaml
def yaml_key_ok(key):
    return bool(_YAML_KEY_RE.match(str(key or "")))


def yaml_scalar(value):
    """Render a single YAML scalar safely (bool, int or JSON-quoted string)."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    text = "" if value is None else str(value).strip()
    if text.lower() in ("true", "false"):
        return text.lower()
    if re.fullmatch(r"-?\d{1,18}", text):
        return str(int(text))
    # JSON strings are valid YAML double-quoted scalars; ensure_ascii keeps
    # unicode line separators from breaking the line.
    return json.dumps(text, ensure_ascii=True)


def safe_write_yaml(path, content, required_keys=()):
    """Validate content as a YAML mapping, keep a .bak, then atomically replace path.

    Raises ValueError for invalid content (path untouched) and OSError when
    the file cannot be written.
    """
    try:
        loaded = yaml.safe_load(content)
    except yaml.YAMLError as err:
        raise ValueError(f"Generated YAML is invalid: {err}") from err
    if loaded is None:
        loaded = {}
    if not isinstance(loaded, dict):
        raise ValueError("Generated YAML is not a mapping.")
    missing = [key for key in required_keys if key not in loaded]
    if missing:
        raise ValueError(f"Generated YAML lost keys: {', '.join(missing[:5])}")
    directory = os.path.dirname(os.path.abspath(path)) or "."
    handle, tmp_path = tempfile.mkstemp(dir=directory, prefix=".arm-yaml-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as tmp:
            tmp.write(content)
            tmp.flush()
            os.fsync(tmp.fileno())
        if os.path.isfile(path):
            try:
                shutil.copymode(path, tmp_path)
            except OSError:
                pass
            try:
                shutil.copy2(path, path + ".bak")
            except OSError:
                pass
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise
    return loaded


# ---------------------------------------------------------------- login
class LoginThrottle:
    """Per-IP failed sign-in counter. After max_failures, block for lockout seconds."""

    def __init__(self, max_failures=5, lockout=30, clock=time.monotonic):
        self.max_failures = max_failures
        self.lockout = lockout
        self._clock = clock
        self._lock = threading.Lock()
        self._state = {}

    def seconds_left(self, key):
        with self._lock:
            entry = self._state.get(key)
            if not entry:
                return 0
            remaining = entry["until"] - self._clock()
            if remaining <= 0:
                if entry["until"]:
                    # lockout served: start counting again
                    self._state.pop(key, None)
                return 0
            return int(remaining) + 1

    def failure(self, key):
        with self._lock:
            entry = self._state.setdefault(key, {"count": 0, "until": 0})
            entry["count"] += 1
            if entry["count"] >= self.max_failures:
                entry["until"] = self._clock() + self.lockout
                entry["count"] = 0
            # keep memory bounded
            if len(self._state) > 1024:
                now = self._clock()
                for stale in [k for k, v in self._state.items() if v["until"] and v["until"] < now]:
                    self._state.pop(stale, None)

    def success(self, key):
        with self._lock:
            self._state.pop(key, None)


def password_fingerprint(stored_password, secret_key):
    """Short HMAC of the stored hash; changes whenever the password changes."""
    if stored_password is None:
        stored_password = b""
    if isinstance(stored_password, str):
        stored_password = stored_password.encode("utf-8")
    key = (secret_key or "").encode("utf-8") if isinstance(secret_key, str) else (secret_key or b"")
    return hmac.new(key, stored_password, hashlib.sha256).hexdigest()[:32]
