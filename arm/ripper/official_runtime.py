"""Look up a movie's official runtime (minutes) from OMDb or TMDb.

Used by the Main Feature title pick. Every call is short (timeout) and never
raises: any failure returns None and the rip falls back to the old heuristic.
"""
import logging
import re

import requests

from arm.config.makemkv_select import parse_runtime_minutes

LOOKUP_TIMEOUT = 8  # seconds per HTTP request
IMDB_ID_RE = re.compile(r"^tt\d{5,10}$")
OMDB_URL = "https://www.omdbapi.com/"
TMDB_FIND_URL = "https://api.themoviedb.org/3/find/{imdb_id}"
TMDB_MOVIE_URL = "https://api.themoviedb.org/3/movie/{tmdb_id}"


def _clean_key(value):
    key = str(value or "").strip()
    return key if key and key.lower() not in ("none", "null") else ""


def omdb_runtime_minutes(imdb_id, api_key, timeout=LOOKUP_TIMEOUT):
    """OMDb ``Runtime`` ("148 min") in minutes, or None."""
    api_key = _clean_key(api_key)
    if not api_key:
        return None
    try:
        response = requests.get(
            OMDB_URL, params={"i": imdb_id, "apikey": api_key}, timeout=timeout,
        )
        if response.status_code != 200:
            return None
        data = response.json()
        if str(data.get("Response", "")).lower() != "true":
            return None
        return parse_runtime_minutes(data.get("Runtime"))
    except Exception as error:  # noqa: BLE001 - lookup must never break a rip
        logging.debug(f"OMDb runtime lookup failed: {error}")
        return None


def tmdb_runtime_minutes(imdb_id, api_key, timeout=LOOKUP_TIMEOUT):
    """TMDb movie ``runtime`` (find by IMDb id, then movie details), or None."""
    api_key = _clean_key(api_key)
    if not api_key:
        return None
    try:
        response = requests.get(
            TMDB_FIND_URL.format(imdb_id=imdb_id),
            params={"api_key": api_key, "external_source": "imdb_id"},
            timeout=timeout,
        )
        if response.status_code != 200:
            return None
        results = response.json().get("movie_results") or []
        if not results or not results[0].get("id"):
            return None
        details = requests.get(
            TMDB_MOVIE_URL.format(tmdb_id=int(results[0]["id"])),
            params={"api_key": api_key},
            timeout=timeout,
        )
        if details.status_code != 200:
            return None
        return parse_runtime_minutes(details.json().get("runtime"))
    except Exception as error:  # noqa: BLE001 - lookup must never break a rip
        logging.debug(f"TMDb runtime lookup failed: {error}")
        return None


def lookup_runtime_minutes(imdb_id, config, timeout=LOOKUP_TIMEOUT):
    """Official runtime in minutes for an IMDb id, or None.

    Tries the configured METADATA_PROVIDER first, then the other provider when
    it has a key.
    """
    try:
        imdb_id = str(imdb_id or "").strip()
        if not IMDB_ID_RE.match(imdb_id):
            return None
        config = config or {}
        provider = str(config.get("METADATA_PROVIDER") or "omdb").strip().lower()
        lookups = [
            ("omdb", omdb_runtime_minutes, config.get("OMDB_API_KEY")),
            ("tmdb", tmdb_runtime_minutes, config.get("TMDB_API_KEY")),
        ]
        if provider == "tmdb":
            lookups.reverse()
        for name, func, key in lookups:
            minutes = func(imdb_id, key, timeout=timeout)
            if minutes:
                logging.info(f"Official runtime for {imdb_id} from {name}: {minutes} min")
                return minutes
        logging.info(f"No official runtime found for {imdb_id}")
        return None
    except Exception as error:  # noqa: BLE001
        logging.debug(f"Runtime lookup failed: {error}")
        return None
