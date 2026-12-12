"""Configuration: environment variables, optional config file, command line.

Precedence (highest first): command line > environment > config file > defaults.
There are no secrets to configure: every user signs in with his own Immich API key (kept in the server-side session).
"""
import os
import re
import urllib.parse
from dataclasses import dataclass, field

LANGUAGES = ("en", "de")

TRUE = {"1", "true", "yes", "on"}
FALSE = {"0", "false", "no", "off", ""}


class ConfigError(Exception):
    """Raised with a human-readable, multi-line message when the configuration is unusable."""


@dataclass
class Config:
    immich_url: str = ""
    immich_public_url: str = ""     # Immich as the browser reaches it (for the link to the API key page); optional
    verify_tls: bool = True
    data_dir: str = "./data"
    host: str = "127.0.0.1"
    port: int = 2290
    lang: str = "auto"              # "auto" = browser language, English as fallback; or "en" / "de"
    base_path: str = ""             # e.g. "/rate" when served below a sub-path by a reverse proxy
    trust_proxy: bool = False       # use X-Forwarded-For for the client address (login throttle)
    cookie_secure: str = "auto"     # "auto" (follow X-Forwarded-Proto), "true", "false"
    session_days: int = 365
    strip_prefixes: list = field(default_factory=list)   # path prefixes hidden in the folder display
    startup_wait: int = 60          # seconds to wait for Immich at startup
    similar_window_minutes: int = 15    # compare mode: similar photos must be taken within +- this many minutes of the reference
    similar_max: int = 8            # compare mode: largest group, the reference included
    series_gap_seconds: int = 10    # compare mode without smart search: largest gap between two shots of a burst
    demo: bool = False


def parse_bool(name, value):
    v = str(value).strip().lower()
    if v in TRUE:
        return True
    if v in FALSE:
        return False
    raise ConfigError(f"{name}: expected true or false, got {value!r}")


def read_env_file(path):
    """Parse a simple KEY=VALUE file (``#`` comments, optional quotes, optional ``export``)."""
    out = {}
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError as e:
        raise ConfigError(f"Cannot read config file {path}: {e}")
    for n, line in enumerate(lines, 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        if "=" not in line:
            raise ConfigError(f"{path}, line {n}: expected KEY=VALUE")
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        out[key] = value
    return out


def normalize_immich_url(url):
    """Accept http://host:2283, http://host:2283/ or http://host:2283/api; return the URL ending in /api."""
    url = url.strip().rstrip("/")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        raise ConfigError(f"IMMICH_URL must be an http(s) URL such as http://immich-server:2283, got {url!r}")
    if parts.query or parts.fragment:
        raise ConfigError("IMMICH_URL must not contain a query or fragment")
    path = parts.path.rstrip("/")
    if not path.endswith("/api"):
        path += "/api"
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def normalize_public_url(url):
    """Browser-side address of Immich, e.g. https://photos.example.org (a trailing /api is dropped)."""
    url = url.strip().rstrip("/")
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc or parts.query or parts.fragment:
        raise ConfigError(f"IMMICH_PUBLIC_URL must be an http(s) URL such as https://photos.example.org, got {url!r}")
    path = parts.path.rstrip("/")
    if path.endswith("/api"):
        path = path[:-4]
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, path, "", ""))


def normalize_base_path(value):
    value = (value or "").strip().strip("/")
    if not value:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9._~-]+(/[A-Za-z0-9._~-]+)*", value):
        raise ConfigError(f"BASE_PATH contains unsupported characters: {value!r}")
    return "/" + value


def load(argv_overrides=None, env=None):
    """Build a Config. ``argv_overrides`` is a dict of already-parsed command-line values (None = unset)."""
    env = dict(os.environ if env is None else env)
    cli = {k: v for k, v in (argv_overrides or {}).items() if v is not None}
    src = {}
    cfg_file = cli.get("config") or env.get("CONFIG_FILE")
    if cfg_file:
        src.update(read_env_file(cfg_file))
    src.update({k: v for k, v in env.items()})
    errors = []
    c = Config()

    c.demo = bool(cli.get("demo")) or parse_bool("DEMO", src.get("DEMO", "false"))
    c.data_dir = cli.get("data_dir") or src.get("DATA_DIR") or c.data_dir
    c.host = cli.get("host") or src.get("HOST") or c.host
    try:
        c.port = int(cli.get("port") or src.get("PORT") or c.port)
        if not 1 <= c.port <= 65535:
            raise ValueError
    except ValueError:
        errors.append("PORT must be a number between 1 and 65535.")

    lang = (src.get("APP_LANG") or "auto").strip().lower()
    if lang != "auto" and lang not in LANGUAGES:
        errors.append(f"APP_LANG must be 'auto' or one of: {', '.join(LANGUAGES)} (got {lang!r}).")
    else:
        c.lang = lang

    try:
        c.base_path = normalize_base_path(src.get("BASE_PATH"))
    except ConfigError as e:
        errors.append(str(e))

    for attr, name in (("trust_proxy", "TRUST_PROXY"),):
        try:
            setattr(c, attr, parse_bool(name, src.get(name, "false")))
        except ConfigError as e:
            errors.append(str(e))
    try:
        c.verify_tls = parse_bool("IMMICH_VERIFY_TLS", src.get("IMMICH_VERIFY_TLS", "true"))
    except ConfigError as e:
        errors.append(str(e))

    secure = (src.get("COOKIE_SECURE") or "auto").strip().lower()
    if secure not in ("auto", "true", "false"):
        errors.append("COOKIE_SECURE must be auto, true or false.")
    else:
        c.cookie_secure = secure
    for attr, name, lo, hi in (("session_days", "SESSION_DAYS", 1, 400), ("startup_wait", "STARTUP_WAIT", 0, 3600),
                               ("similar_window_minutes", "SIMILAR_WINDOW_MINUTES", 1, 1440), ("similar_max", "SIMILAR_MAX", 2, 16),
                               ("series_gap_seconds", "SERIES_GAP_SECONDS", 1, 600)):
        try:
            v = int(src.get(name) or getattr(c, attr))
            if not lo <= v <= hi:
                raise ValueError
            setattr(c, attr, v)
        except ValueError:
            errors.append(f"{name} must be a number between {lo} and {hi}.")
    c.strip_prefixes = [p for p in (x.strip() for x in (src.get("PATH_STRIP_PREFIXES") or "").split(",")) if p]

    if c.demo and not c.strip_prefixes:
        c.strip_prefixes = ["/photos/"]
    if src.get("IMMICH_PUBLIC_URL", "").strip():
        try:
            c.immich_public_url = normalize_public_url(src["IMMICH_PUBLIC_URL"])
        except ConfigError as e:
            errors.append(str(e))

    if not c.demo:
        if not src.get("IMMICH_URL"):
            errors.append("IMMICH_URL is not set (for example http://immich-server:2283).")
        else:
            try:
                c.immich_url = normalize_immich_url(src["IMMICH_URL"])
            except ConfigError as e:
                errors.append(str(e))
    if errors:
        raise ConfigError("Invalid configuration:\n  - " + "\n  - ".join(errors))
    return c
