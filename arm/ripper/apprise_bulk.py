"""Notifications through Apprise: one list of service URLs.

The notification services file (apprise.yaml) holds a single key, URLS: a
list of Apprise URLs such as ``ntfys://ntfy.sh/my-topic`` or
``pover://user@token``. Files in the old format (one key per service token)
are read and turned into URLs, and are written in the new format the next
time Notifications is saved.
"""
import logging
from collections import defaultdict

import apprise

URLS_KEY = "URLS"
FILE_HEADER = (
    "# ARM notification services: one Apprise URL per entry.\n"
    "# Edit them on Settings > System > Notifications.\n"
    "# URL formats: https://github.com/caronc/apprise/wiki\n"
)


def service_urls(apprise_cfg):
    """Apprise URLs from the loaded notification services file (either format)."""
    if not isinstance(apprise_cfg, dict):
        return []
    if URLS_KEY in apprise_cfg:
        urls = apprise_cfg.get(URLS_KEY) or []
        if isinstance(urls, str):
            urls = [urls]
        return [str(url).strip() for url in urls if str(url or "").strip()]
    return legacy_urls(apprise_cfg)


def legacy_urls(apprise_cfg):
    """URLs for the services filled in an old-format apprise.yaml."""
    cfg = defaultdict(str, {key: ("" if value is None else str(value)) for key, value in apprise_cfg.items()})
    urls = [url for key, url in _legacy_service_map(cfg).items() if cfg[key].strip()]
    ntfy = _legacy_ntfy_url(cfg)
    if ntfy:
        urls.append(ntfy)
    return urls


def url_error(url):
    """None if Apprise understands ``url``, else a short message."""
    text = str(url or "").strip()
    if not text:
        return "Enter an Apprise URL."
    if any(char.isspace() for char in text):
        return "An Apprise URL has no spaces."
    if not apprise.Apprise().add(text):
        return "Apprise doesn't recognise this URL. Check its format on the Apprise wiki."
    return None


def mask_url(url):
    """Service URL with its secrets hidden, for display: scheme and last 4 characters."""
    text = str(url or "").strip()
    scheme, sep, rest = text.partition("://")
    if not sep:
        return "\u2026" + text[-4:] if len(text) > 4 else "\u2026"
    return f"{scheme}://\u2026{rest[-4:]}" if len(rest) > 8 else f"{scheme}://\u2026"


def file_text(urls):
    """Contents of the notification services file for ``urls``."""
    import yaml
    return FILE_HEADER + yaml.safe_dump({URLS_KEY: list(urls)}, default_flow_style=False, sort_keys=False)


def send(apprise_cfg, title, body):
    """Send to every configured service. True if at least one accepted it."""
    urls = service_urls(apprise_cfg)
    if not urls:
        logging.debug("No notification services are set up; nothing sent.")
        return False
    apobj = apprise.Apprise()
    for url in urls:
        if not apobj.add(url):
            logging.warning(f"Skipping a notification service Apprise doesn't recognise ({mask_url(url)}).")
    if not len(apobj):
        return False
    try:
        sent = bool(apobj.notify(body, title=title))
    except Exception as error:  # noqa: BLE001 - never fail a rip over a notification
        logging.error(f"Sending notifications failed: {error}")
        return False
    if not sent:
        logging.warning("No notification service accepted the message.")
    return sent


def _legacy_ntfy_url(cfg):
    """ntfy URL from the old NTFY_* keys, or ''."""
    topic = cfg["NTFY_TOPIC"].strip()
    if not topic:
        return ""
    scheme, host = "ntfy://", cfg["NTFY_URL"].strip()
    if host.startswith("https://"):
        scheme, host = "ntfys://", host[len("https://"):]
    elif host.startswith("http://"):
        host = host[len("http://"):]
    host = host.rstrip("/")
    user, password = cfg["NTFY_USER"].strip(), cfg["NTFY_PASS"].strip()
    if not host:
        return scheme + topic
    auth = f"{user}:{password}@" if user and password else (f"{user}@" if user else "")
    port = cfg["NTFY_PORT"].strip()
    return f"{scheme}{auth}{host}{':' + port if port else ''}/{topic}"


def _legacy_service_map(cfg):
    """{old apprise.yaml key: Apprise URL} built from the old per-service keys."""
    apprise_dict = {
        'BOXCAR_KEY': 'boxcar://' + str(cfg['BOXCAR_KEY']) + "/" + str(cfg['BOXCAR_SECRET']),
        'DISCORD_WEBHOOK_ID': 'discord://' + str(cfg['DISCORD_WEBHOOK_ID']) + "/" + str(cfg['DISCORD_TOKEN']),
        'FAAST_TOKEN': 'faast://' + str(cfg['FAAST_TOKEN']),
        'FLOCK_TOKEN': 'flock://' + str(cfg['FLOCK_TOKEN']),
        'GITTER_TOKEN': 'gitter://' + str(cfg['GITTER_TOKEN']) + "/" + str(cfg['GITTER_ROOM']),
        'GOTIFY_TOKEN': str(cfg['GOTIFY_HOST']) + "/" + str(cfg['GOTIFY_TOKEN']),
        'KUMULOS_API': 'kumulos://' + str(cfg['KUMULOS_API']) + "/" + str(cfg['KUMULOS_SERVERKEY']),
        'MAILGUN_DOMAIN': 'mailgun://' + str(cfg['MAILGUN_USER']) + "@" + str(cfg['MAILGUN_DOMAIN']) + "/"
                          + str(cfg['MAILGUN_APIKEY']),
        'MSTEAMS_TOKENA': 'msteams://' + str(cfg['MSTEAMS_TOKENA']) + "/" + str(cfg['MSTEAMS_TOKENB']) + "/" + str(
            cfg['MSTEAMS_TOKENC']) + "/",
        'NEXTCLOUD_HOST': 'nclouds://' + str(cfg['NEXTCLOUD_ADMINUSER']) + ":" + str(cfg['NEXTCLOUD_ADMINPASS'])
                          + "@" + str(cfg['NEXTCLOUD_HOST']) + "/" + str(cfg['NEXTCLOUD_NOTIFY_USER']),
        'NOTICA_TOKEN': 'notica://' + str(cfg['NOTICA_TOKEN']),
        'NOTIFICO_PROJECTID': 'notifico://' + str(cfg['NOTIFICO_PROJECTID'])
                              + "/" + str(cfg['NOTIFICO_MESSAGEHOOK']),
        'OFFICE365_TENANTID': 'o365://' + str(cfg['OFFICE365_TENANTID'])
                              + ":" + str(cfg['OFFICE365_ACCOUNTEMAIL']) + "/"
                              + str(cfg['OFFICE365_CLIENT_ID'])
                              + "/" + str(cfg['OFFICE365_CLIENT_SECRET']),
        'PUSHJET_HOST': 'pjet://' + str(cfg['PUSHJET_HOST']),
        'PUSH_API': 'push://' + str(cfg['PUSH_API']),
        'PUSHED_APP_KEY': 'pushed://' + str(cfg['PUSHED_APP_KEY']) + "/" + str(cfg['PUSHED_APP_SECRET']),
        'PUSHSAFER_KEY': 'psafers://' + str(cfg['PUSHSAFER_KEY']),
        'ROCKETCHAT_HOST': 'rocket://' + str(cfg['ROCKETCHAT_WEBHOOK']) + "@" + str(cfg['ROCKETCHAT_HOST']),
        'RYVER_ORG': 'ryver://' + str(cfg['RYVER_ORG']) + "/" + str(cfg['RYVER_TOKEN']) + "/",
        'SENDGRID_API': 'sendgrid://' + str(cfg['SENDGRID_API']) + ":" + str(cfg['SENDGRID_FROMMAIL']),
        'SIMPLEPUSH_API': 'spush://' + str(cfg['SIMPLEPUSH_API']),
        'SLACK_TOKENA': 'slack://' + str(cfg['SLACK_TOKENA']) + "/" + str(cfg['SLACK_TOKENB']) + "/" + str(
            cfg['SLACK_TOKENC']) + "/" + str(cfg['SLACK_CHANNEL']),
        'SPARKPOST_API': 'sparkpost://' + str(cfg['SPARKPOST_USER']) + "@" + str(cfg['SPARKPOST_HOST']) + "/" + str(
            cfg['SPARKPOST_API']) + "/" + str(cfg['SPARKPOST_EMAIL']),
        'SPONTIT_API': 'spontit://' + str(cfg['SPONTIT_USER_ID']) + "@" + str(cfg['SPONTIT_API']),
        'TELEGRAM_BOT_TOKEN': 'tgram://' + str(cfg['TELEGRAM_BOT_TOKEN']) + "/" + str(cfg['TELEGRAM_CHAT_ID']),
        'TWIST_EMAIL': 'twist://' + str(cfg['TWIST_EMAIL']) + "/" + str(cfg['TWIST_PASS']),
        'WEBEX_TEAMS_TOKEN': 'wxteams://' + str(cfg['WEBEX_TEAMS_TOKEN']),
        'ZILUP_CHAT_TOKEN': 'zulip://' + str(cfg['ZILUP_CHAT_BOTNAME']) + "@" + str(cfg['ZILUP_CHAT_ORG']) + "/" + str(
            cfg['ZILUP_CHAT_TOKEN']),
        'GROWL_HOST': 'growl://' + str(cfg['GROWL_HOST']),
        'GROWL_PASS': 'growl://' + str(cfg['GROWL_PASS']) + "@" + str(cfg['GROWL_HOST']),
        'JOIN_API': 'join://' + str(cfg['JOIN_API']),
        'JOIN_DEVICE': 'join://' + str(cfg['JOIN_API']) + "/" + str(cfg['JOIN_DEVICE']),
        'MATRIX_HOST': 'matrixs://' + str(cfg['MATRIX_USER']) + ":" + str(cfg['MATRIX_PASS']) + "@" + str(
            cfg['MATRIX_HOST']),  # MATRIX_TOKEN
        'MATRIX_TOKEN': 'matrix://' + str(cfg['MATRIX_TOKEN']),  # MATRIX_TOKEN
        'PROWL_API': 'prowl://' + str(cfg['PROWL_API']),
        'PROWL_PROVIDERKEY': 'prowl://' + str(cfg['PROWL_API']) + "/" + str(cfg['PROWL_PROVIDERKEY']),
        'XBMC_HOST': 'xbmc://' + str(cfg['XBMC_HOST']) + ":" + str(cfg['XBMC_PORT']),
        'XBMC_USER': 'xbmc://' + str(cfg['XBMC_USER']) + ":" + str(cfg['XBMC_PASS']) + "@" + str(
            cfg['XBMC_HOST']) + ":" + str(cfg['XBMC_PORT']),
        #######################################################
        # Very special cases, may need to be triggered manually
        #######################################################
        'KODI_HOST': 'kodi://{0}/{1}',
        'LAMETRIC_MODE': 'lametric://{0}/{1}',
        'POPCORN_API': 'popcorn://{0}/{1}',

    }
    return apprise_dict
