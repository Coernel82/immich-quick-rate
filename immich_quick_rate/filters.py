"""Filters: validation of the user's choices and translation into Immich's search filter (``POST /search/metadata``).

The choices ("criteria") are a small dict, see ``DEFAULTS``. Everything that Immich can filter itself is sent to Immich
(Immich 3.2 or newer, the ``filter`` object of the search API); the rating status is evaluated by the app, because a
rating changes while you work and the photo must not vanish from the folder the moment it is rated.
"""
import re
from datetime import date, datetime, timedelta

from .immich import AppError, UUID_RE, like_escape

MEDIA = ("photo", "video", "both")
RATED = ("1", "2", "3", "4", "5", "rejected")      # the choices of the revision; any combination of them is allowed
STATUSES = ("unrated", "all") + RATED
MB = 1024 * 1024
MAX_ITEMS = 100

DEFAULTS = {
    "media": "photo",          # photo | video | both  (default = what the app always did: photos only)
    "status": "unrated",       # unrated | all | revision: any combination of 1..5 / rejected, e.g. "4,5"
                               # (default = the classic "next unrated photo")
    "size_min": None,          # megabytes
    "size_max": None,
    "date_from": "",           # YYYY-MM-DD, capture time (UTC)
    "date_to": "",
    "make": "", "model": "", "country": "", "city": "",
    "people": [], "albums": [], "tags": [],     # [{id, name, u: [user ids whose library knows it]}]
    "favorite": False,
    "name": "",                # file name contains ...
    "trash": False,            # special filter: the photos this app moved to Immich's trash (from the protocol); all other criteria rest
    "exclude": [],             # folders to leave out: terms / wildcard patterns matched against the folder path (see excluded());
                               # kept per Immich user on the server (they survive signing out), not only in the session
}
MAX_EXCLUDES = 50

# Criteria that need a search in Immich (without any of them the folder view alone is enough)
_SEARCH_KEYS = ("size_min", "size_max", "date_from", "date_to", "make", "model", "country", "city",
                "people", "albums", "tags", "favorite", "name")


def bad(msg):
    return AppError(400, msg, "bad_request")


def _text(d, key, limit=200, strip=True):
    v = d.get(key, "")
    if v is None:
        return ""
    if not isinstance(v, str):
        raise bad(f"{key} must be a string")
    v = v.strip() if strip or not v.strip() else v     # values copied from Immich's suggestions are kept as they are
    if len(v) > limit:
        raise bad(f"{key} is too long")
    return v


def _size(d, key):
    v = d.get(key)
    if v is None or v == "":
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or not 0 <= v <= 10_000_000:
        raise bad(f"{key} must be a number of megabytes")
    return v


def _day(d, key):
    v = _text(d, key, 10)
    if not v:
        return ""
    try:
        datetime.strptime(v, "%Y-%m-%d")
    except ValueError:
        raise bad(f"{key} must look like 2024-06-30")
    return v


def _items(d, key):
    raw = d.get(key) or []
    if not isinstance(raw, list) or len(raw) > MAX_ITEMS:
        raise bad(f"{key} must be a list of at most {MAX_ITEMS} entries")
    out, seen = [], set()
    for x in raw:
        if not isinstance(x, dict) or not isinstance(x.get("id"), str) or not UUID_RE.match(x["id"]):
            raise bad(f"{key}: entries need a valid id")
        if x["id"] in seen:
            continue
        seen.add(x["id"])
        users = x.get("u") or []
        if not isinstance(users, list) or len(users) > 50 or not all(isinstance(u, str) and UUID_RE.match(u) for u in users):
            raise bad(f"{key}: invalid user list")
        name = x.get("name")
        out.append({"id": x["id"], "name": name[:200] if isinstance(name, str) else "", "u": list(users)})
    return out


def _status(v):
    """'unrated', 'all' or the revision set as text in a fixed order ("1,2,rejected"); a list or a comma-separated text is accepted."""
    if isinstance(v, int) and not isinstance(v, bool):
        v = str(v)
    if isinstance(v, str):
        parts = v.split(",")
    elif isinstance(v, list) and len(v) <= len(RATED):
        parts = [str(x) if isinstance(x, int) and not isinstance(x, bool) else x for x in v]
    else:
        raise bad("status must be unrated, all or a combination of 1-5 and rejected")
    if not all(isinstance(x, str) for x in parts):
        raise bad("status must be unrated, all or a combination of 1-5 and rejected")
    parts = [x.strip() for x in parts]
    if len(parts) == 1 and parts[0] in ("unrated", "all"):
        return parts[0]
    if not parts or not all(x in RATED for x in parts):
        raise bad("status must be one of: " + ", ".join(STATUSES) + " (1-5 and rejected can be combined, e.g. 4,5)")
    return ",".join(x for x in RATED if x in parts)


def ratings_of(status):
    """The Immich rating values a revision status stands for (rejected = -1), or None for 'unrated' / 'all'."""
    if status in ("unrated", "all"):
        return None
    return [-1 if x == "rejected" else int(x) for x in status.split(",")]


def normalize(d):
    """Validated copy of the criteria with all keys present (unknown keys are ignored); raises AppError 400."""
    if not isinstance(d, dict):
        raise bad("filters must be an object")
    f = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULTS.items()}
    media = d.get("media", f["media"])
    if media not in MEDIA:
        raise bad("media must be photo, video or both")
    f["media"], f["status"] = media, _status(d.get("status", f["status"]))
    f["size_min"], f["size_max"] = _size(d, "size_min"), _size(d, "size_max")
    if f["size_min"] is not None and f["size_max"] is not None and f["size_min"] > f["size_max"]:
        raise bad("size_min must not be larger than size_max")
    f["date_from"], f["date_to"] = _day(d, "date_from"), _day(d, "date_to")
    if f["date_from"] and f["date_to"] and f["date_from"] > f["date_to"]:
        raise bad("date_from must not be after date_to")
    for k in ("make", "model", "country", "city"):         # exact values (EXIF texts can end in a blank)
        f[k] = _text(d, k, strip=False)
    f["name"] = _text(d, "name")
    for k in ("people", "albums", "tags"):
        f[k] = _items(d, k)
    fav = d.get("favorite", False)
    if not isinstance(fav, bool):
        raise bad("favorite must be true or false")
    f["favorite"] = fav
    f["exclude"] = _patterns(d.get("exclude"))
    trash = d.get("trash", False)
    if not isinstance(trash, bool):
        raise bad("trash must be true or false")
    f["trash"] = trash
    return f


def _patterns(raw):
    """Exclusion patterns: texts of 1-200 characters, at most MAX_EXCLUDES, duplicates (ignoring case) dropped."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_EXCLUDES:
        raise bad(f"exclude must be a list of at most {MAX_EXCLUDES} patterns")
    out, seen = [], set()
    for p in raw:
        if not isinstance(p, str):
            raise bad("exclude: patterns must be strings")
        p = p.strip()
        if len(p) > 200:
            raise bad("exclude: a pattern is too long")
        if not p.strip("*?/ ") or p.casefold() in seen:
            continue                     # empty, nothing but wildcards (would hide everything) or a duplicate
        seen.add(p.casefold())
        out.append(p)
    return out


def _pattern_re(p):
    """A pattern as a regular expression: * = any characters (also /), ? = one character, everything else literal; no case."""
    return re.compile("".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in p), re.IGNORECASE | re.DOTALL)


def excluder(patterns):
    """Function path -> True if the folder is excluded: a pattern matches anywhere in the folder path (a term without
    wildcards is a plain 'contains'; "*/WhatsApp/*" leaves out the subfolders of every WhatsApp folder). None if no patterns."""
    if not patterns:
        return None
    rx = [_pattern_re(p) for p in patterns]
    return lambda path: any(r.search(path) for r in rx)


def is_default(f):
    return f == DEFAULTS


def needs_search(f):
    """True if matching photos must be looked up with Immich's search (otherwise the folder view is enough).
    The trash view never is: it is read from the protocol."""
    if f["trash"]:
        return False
    return f["media"] == "video" or f["status"] not in ("unrated", "all") or any(f[k] for k in _SEARCH_KEYS)


def types(f):
    return {"photo": ["IMAGE"], "video": ["VIDEO"], "both": ["IMAGE", "VIDEO"]}[f["media"]]


def status_ok(status, rating):
    """Does a photo with this rating belong to the status choice?"""
    if status == "unrated":
        return rating is None
    if status == "all":
        return True
    if rating is None:
        return False
    return (-1 if rating < 0 else rating) in ratings_of(status)


def uses_rating_query(f):
    """A revision (1-5 / rejected, alone or combined) is asked from Immich directly (a small set); unrated / all need all photos
    of the other criteria, so the app can show 'x of y rated'."""
    return f["status"] not in ("unrated", "all")


def build_filter(f, uid):
    """Immich ``SearchFilter`` for one user, or None if this user cannot have matches
    (a chosen person / album / tag is unknown to the user)."""
    flt = {"visibility": {"eq": "timeline"}, "trashedAt": {"eq": None}}
    t = types(f)
    flt["type"] = {"eq": t[0]} if len(t) == 1 else {"in": t}
    wanted = ratings_of(f["status"])
    if wanted:
        flt["rating"] = {"eq": wanted[0]} if len(wanted) == 1 else {"in": sorted(wanted)}
    size = {}
    if f["size_min"] is not None:
        size["gte"] = int(f["size_min"] * MB)
    if f["size_max"] is not None:
        size["lte"] = int(f["size_max"] * MB)
    if size:
        flt["fileSizeInBytes"] = size
    taken = {}
    if f["date_from"]:
        taken["gte"] = f["date_from"] + "T00:00:00.000Z"
    if f["date_to"]:
        nxt = date.fromisoformat(f["date_to"]) + timedelta(days=1)
        taken["lt"] = nxt.isoformat() + "T00:00:00.000Z"
    if taken:
        flt["takenAt"] = taken
    for key in ("make", "model", "country", "city"):
        if f[key]:
            flt[key] = {"eq": f[key]}
    if f["favorite"]:
        flt["isFavorite"] = {"eq": True}
    if f["name"]:
        flt["originalFileName"] = {"like": "%" + like_escape(f["name"]) + "%"}
    for key, field, mode in (("people", "personIds", "all"), ("albums", "albumIds", "any"), ("tags", "tagIds", "all")):
        if f[key]:
            ids = [x["id"] for x in f[key] if uid in x["u"]]
            if not ids:
                return None
            flt[field] = {mode: ids}
    return flt


def folder_of(path):
    """Directory part of an Immich ``originalPath``."""
    return path.rsplit("/", 1)[0] if "/" in path else ""


_DURATION = re.compile(r"^(\d+):(\d\d):(\d\d)(?:\.(\d+))?$")


def duration_seconds(value):
    """Immich reports a video's duration as milliseconds (newer) or as 'h:mm:ss.ffffff' text (older)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value / 1000) if value >= 0 else None
    m = _DURATION.match(value or "") if isinstance(value, str) else None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) if m else None
