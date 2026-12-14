"""Thin client for the Immich API. Every call is made with the API key of an account of the requesting session
(``acct`` = ``{"id", "name", "key", "perms"}``); this class keeps no keys and no users of its own."""
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from .auth import valid_key_format

# The permissions an API key needs. This is the single list: the login page and the README show exactly these.
# Verified against the Immich server code (controller decorators, Permission enum).
REQUIRED_PERMISSIONS = {
    "user.read": "identify the key's user (GET /users/me)",
    "folder.read": "list folders and the photos in them (GET /view/folder, /view/folder/unique-paths)",
    "asset.view": "show thumbnails and previews, play videos (GET /assets/{id}/thumbnail, /assets/{id}/video/playback)",
    "asset.update": "write the rating and the favorite heart (PUT /assets/{id})",
    "asset.statistics": "overall progress numbers (POST /search/statistics)",
    "stack.read": "hide non-primary stack members (GET /stacks)",
    "asset.read": "filters and compare mode: search photos (POST /search/metadata, /search/smart) and camera / place suggestions",
    "person.read": "filters: choose people",
    "album.read": "filters: choose albums",
    "tag.read": "filters: choose tags",
}
# Rights the app can use but does not insist on: without them the feature is just not offered. A key with ``all`` keeps them when the
# app reduces it (narrow_key), so "Select all" gives the full app.
OPTIONAL_PERMISSIONS = {
    "asset.delete": "trash button: move a photo to Immich's trash and restore it on undo (DELETE /assets, POST /trash/restore/assets)",
}
FILTER_MIN_VERSION = (3, 2, 0)      # Immich introduced the ``filter`` object of the search API in 3.2
SEARCH_PAGE = 1000                  # photos per search request (Immich's maximum)
SEARCH_LIMIT = 300_000              # safety net: never collect more matches than this

UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
# Error codes meaning "this key may not access / does not see this asset" -> try the next owner
NO_ACCESS = ("immich_400", "immich_403", "immich_404")


class AppError(Exception):
    """An error that is reported to the browser as ``{error, code}`` with the given HTTP status."""

    def __init__(self, status, text, code="error", **extra):
        super().__init__(text)
        self.status, self.text, self.code = status, text, code
        self.extra = extra          # additional JSON fields for the browser (never a key)


def clean_rating(v):
    """A rating as the app uses it: 1-5, -1 (rejected) or None (unrated). Immich before v3 also accepted 0, which means 'no rating'
    (Immich itself reads an EXIF rating of 0 as none); anything else unexpected counts as unrated, too."""
    return v if isinstance(v, int) and not isinstance(v, bool) and (v == -1 or 1 <= v <= 5) else None


def like_escape(s):
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class ImmichBackend:
    """All photo/folder methods take the account (``acct``) whose key is used."""

    def __init__(self, base_url, verify_tls=True):
        self.base = base_url.rstrip("/")
        self.version = None          # Immich server version as a tuple, None if unknown
        self._ctx = None
        if not verify_tls:
            self._ctx = ssl.create_default_context()
            self._ctx.check_hostname = False
            self._ctx.verify_mode = ssl.CERT_NONE

    # --- HTTP
    def _request(self, token, method, path, body=None, timeout=25):
        data, headers = None, {"Accept": "application/json"}
        if token:
            headers["x-api-key"] = token
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=self._ctx) as r:
                return r.status, r.headers.get("Content-Type", ""), r.read()
        except urllib.error.HTTPError as e:
            raise self._http_error(e)
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
            raise AppError(503, f"Immich not reachable ({getattr(e, 'reason', e)})", "offline")

    @staticmethod
    def _http_error(e):
        raw = e.read()
        try:
            j = json.loads(raw.decode("utf-8", "replace"))
            text = j.get("message") or ""
            if isinstance(text, list):
                text = "; ".join(str(x) for x in text)
        except Exception:
            text = raw[:200].decode("utf-8", "replace")
        if e.code in (401, 403):
            return AppError(502, f"Immich refused access (HTTP {e.code}; the API key is no longer valid or lacks a permission): {text}",
                            f"immich_{e.code}")
        return AppError(502 if e.code >= 500 else e.code, f"Immich error HTTP {e.code}: {text}", f"immich_{e.code}")

    def _json_raw(self, token, method, path, body=None, timeout=25):
        _, _, raw = self._request(token, method, path, body, timeout)
        if not raw:
            return None
        try:
            return json.loads(raw.decode("utf-8"))
        except ValueError:
            raise AppError(502, "Immich returned an invalid JSON response", "immich_response")

    def _json(self, acct, method, path, body=None, timeout=25):
        return self._json_raw(self._token(acct), method, path, body, timeout)

    # --- Startup check and sign-in
    def connect(self, wait=60, log=lambda *a: None):
        """Wait until Immich answers (up to ``wait`` seconds, e.g. while both containers are starting) and read its version.
        Raises AppError if Immich cannot be reached."""
        deadline = time.time() + wait
        while True:
            try:
                self._json_raw(None, "GET", "/server/ping", timeout=8)
                break
            except AppError as e:
                if e.code != "offline" or time.time() >= deadline:
                    raise
                log(f"Waiting for Immich ({e.text}) ...")
                time.sleep(3)
        try:
            v = self._json_raw(None, "GET", "/server/version", timeout=8) or {}
            self.version = (int(v["major"]), int(v["minor"]), int(v["patch"]))
        except (AppError, KeyError, TypeError, ValueError):
            self.version = None
        return []

    def identify(self, key):
        """Check an API key that a user pasted: ``{"id", "name", "perms"}`` (perms: list of permissions, or None if this Immich
        cannot tell). Raises AppError: code ``bad_key`` (401: Immich does not know the key), ``missing_permissions`` (403, with
        the names of the missing ones in ``missing``), ``offline`` (503) or an Immich error."""
        if not valid_key_format(key):
            raise AppError(401, "That is not an API key", "bad_key")
        perms = None
        try:        # GET /api-keys/me needs no permission and tells what the key may do (Immich 1.9x - 3.x)
            info = self._json_raw(key, "GET", "/api-keys/me", timeout=15) or {}
            if isinstance(info.get("permissions"), list):
                perms = [p for p in info["permissions"] if isinstance(p, str)]
        except AppError as e:
            if e.code == "immich_401":
                raise AppError(401, "Immich does not accept this API key", "bad_key")
            if e.code not in ("immich_403", "immich_404", "immich_400"):
                raise
        if perms is not None and "all" not in perms:
            missing = [p for p in REQUIRED_PERMISSIONS if p not in perms]
            if missing:
                raise AppError(403, "The API key lacks permissions: " + ", ".join(missing), "missing_permissions", missing=missing)
        try:
            me = self._json_raw(key, "GET", "/users/me", timeout=15) or {}
        except AppError as e:
            if e.code == "immich_401":
                raise AppError(401, "Immich does not accept this API key", "bad_key")
            if e.code == "immich_403":
                raise AppError(403, "The API key lacks permissions: user.read", "missing_permissions", missing=["user.read"])
            raise
        uid = me.get("id")
        if not isinstance(uid, str) or not uid:
            raise AppError(502, "Immich did not return a user id", "immich_response")
        name = me.get("name") if isinstance(me.get("name"), str) and me["name"].strip() else me.get("email")
        return {"id": uid, "name": str(name or "user")[:100], "perms": perms}

    def narrow_key(self, key):
        """Reduce a key that has the permission ``all`` to exactly REQUIRED_PERMISSIONS + OPTIONAL_PERMISSIONS (PUT /api-keys/{id}, made with the key itself:
        ``all`` includes apiKey.update). The key itself, its secret and its name stay the same; a key can never widen itself again.
        Returns the new permission list. Raises AppError."""
        info = self._json_raw(key, "GET", "/api-keys/me", timeout=15) or {}
        kid = info.get("id")
        if not isinstance(kid, str) or not kid:
            raise AppError(502, "Immich did not return the key's id", "immich_response")
        body = {"permissions": list(REQUIRED_PERMISSIONS) + list(OPTIONAL_PERMISSIONS)}
        if isinstance(info.get("name"), str) and info["name"]:
            body["name"] = info["name"]
        out = self._json_raw(key, "PUT", "/api-keys/" + urllib.parse.quote(kid, safe=""), body, timeout=15) or {}
        perms = out.get("permissions")
        return [p for p in perms if isinstance(p, str)] if isinstance(perms, list) else body["permissions"]

    @staticmethod
    def can(acct, perm):
        """Does the account's key have the permission? (Unknown = assume yes; a refusal is reported when used.)"""
        perms = acct.get("perms")
        return True if perms is None else ("all" in perms or perm in perms)

    def capabilities(self, accts):
        """What the filter feature can do with these accounts and this Immich version."""
        search = bool(accts) and all(self.can(a, "asset.read") for a in accts)
        reason = ""
        if self.version is not None and self.version < FILTER_MIN_VERSION:
            search, reason = False, "version"
        elif not search:
            reason = "permission"
        return {"search": search, "reason": reason,
                "people": search and all(self.can(a, "person.read") for a in accts),
                "albums": search and all(self.can(a, "album.read") for a in accts),
                "tags": search and all(self.can(a, "tag.read") for a in accts),
                "trash": [a["id"] for a in accts if self.can(a, "asset.delete")]}

    @staticmethod
    def _token(acct):
        key = acct.get("key") if acct else None
        if not key:
            raise AppError(400, "Unknown user", "bad_request")
        return key

    # --- API used by the app (same interface as DemoBackend)
    def folders(self, acct):
        return self._json(acct, "GET", "/view/folder/unique-paths", timeout=60)

    def folder_assets(self, acct, path):
        return self._json(acct, "GET", "/view/folder?path=" + urllib.parse.quote(path, safe=""), timeout=60)

    def set_rating(self, acct, asset_id, rating):
        self._json(acct, "PUT", "/assets/" + urllib.parse.quote(asset_id, safe=""), {"rating": rating})

    def set_favorite(self, acct, asset_id, favorite):
        self._json(acct, "PUT", "/assets/" + urllib.parse.quote(asset_id, safe=""), {"isFavorite": bool(favorite)})

    def trash(self, acct, asset_id):
        """Move the asset to Immich's trash (not deleted for good: Immich empties the trash after its own delay)."""
        self._json(acct, "DELETE", "/assets", {"ids": [asset_id], "force": False})

    def restore(self, acct, asset_id):
        """Take the asset out of Immich's trash again (undo of ``trash``)."""
        self._json(acct, "POST", "/trash/restore/assets", {"ids": [asset_id]})

    def image(self, acct, asset_id, size):
        _, ctype, raw = self._request(
            self._token(acct), "GET", f"/assets/{urllib.parse.quote(asset_id, safe='')}/thumbnail?size={size}", timeout=40)
        return raw, ctype or "image/jpeg"

    def video(self, acct, asset_id, range_header=None):
        """Open the playable (transcoded) version of a video for streaming: (status, headers, response). The caller reads the
        response in blocks and closes it. A Range header is passed on, so Immich answers 206 with the requested part."""
        headers = {"Accept": "*/*", "x-api-key": self._token(acct)}
        if range_header:
            headers["Range"] = range_header
        req = urllib.request.Request(self.base + f"/assets/{urllib.parse.quote(asset_id, safe='')}/video/playback", headers=headers)
        try:
            r = urllib.request.urlopen(req, timeout=30, context=self._ctx)
        except urllib.error.HTTPError as e:
            raise self._http_error(e)
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
            raise AppError(503, f"Immich not reachable ({getattr(e, 'reason', e)})", "offline")
        keep = ("Content-Type", "Content-Length", "Content-Range", "Accept-Ranges")
        return r.status, {k: r.headers[k] for k in keep if r.headers.get(k)}, r

    def non_primary(self, acct):
        """The account's stack members that are not the stack's primary image: {id: (folder, rating)} (Immich lists them with their
        path and EXIF data, without trashed or archived ones)."""
        out, uid = {}, acct["id"]
        for s in self._json(acct, "GET", "/stacks") or []:
            primary = s.get("primaryAssetId")
            for a in s.get("assets") or []:
                if a.get("id") and a["id"] != primary and a.get("type") == "IMAGE" and a.get("ownerId", uid) == uid:
                    path = a.get("originalPath") or ""
                    out[a["id"]] = (path.rsplit("/", 1)[0] if "/" in path else "", clean_rating((a.get("exifInfo") or {}).get("rating")))
        return out

    def count(self, acct, foreign_prefixes=(), types=("IMAGE",)):
        """(total, unrated) photos (``types``) of the user (visibility timeline, not trashed). The statistics endpoint
        also counts partners' photos; ``foreign_prefixes`` (path prefixes holding only other users' photos) are subtracted."""
        common = {"type": {"eq": types[0]} if len(types) == 1 else {"in": list(types)},
                  "visibility": {"eq": "timeline"}, "trashedAt": {"eq": None}}

        def number(extra):
            return self._json(acct, "POST", "/search/statistics", {"filter": dict(common, **extra)})["total"]
        try:
            total = number({})
            unrated = number({"rating": {"eq": None}})
            for p in foreign_prefixes:
                like = {"originalPath": {"like": like_escape(p.rstrip("/")) + "/%"}}
                total -= number(like)
                unrated -= number(dict(like, rating={"eq": None}))
            return total, unrated
        except AppError as e:
            if e.code not in ("immich_400", "immich_404", "immich_422"):
                raise
        old = {"type": types[0], "visibility": "timeline"}     # older Immich: flat filter, no subtraction (photos only)
        total = self._json(acct, "POST", "/search/statistics", old)["total"]
        unrated = self._json(acct, "POST", "/search/statistics", dict(old, rating=None))["total"]
        return total, unrated

    # --- Filters (Immich 3.2+): search, suggestions, people, albums, tags
    def search_assets(self, acct, flt, limit=SEARCH_LIMIT):
        """All photos of the account matching the Immich ``SearchFilter`` ``flt`` (paginated by cursor):
        ([(id, folder, rating, type)], truncated). The search also returns photos of partners; only own photos are kept."""
        rows, cursor, uid = [], None, acct["id"]
        while True:
            body = {"filter": flt, "size": SEARCH_PAGE, "withExif": True}
            if cursor:
                body["cursor"] = cursor
            page = (self._json(acct, "POST", "/search/metadata", body, timeout=90) or {}).get("assets") or {}
            for a in page.get("items") or []:
                if a.get("ownerId", uid) != uid or not a.get("id"):
                    continue
                path = a.get("originalPath") or ""
                rows.append((a["id"], path.rsplit("/", 1)[0] if "/" in path else "", clean_rating((a.get("exifInfo") or {}).get("rating")),
                             a.get("type")))
            cursor = page.get("nextCursor")
            if not cursor or not page.get("items"):
                return rows, False
            if len(rows) >= limit:
                return rows, True

    def similar_ids(self, acct, asset_id, pool):
        """Photos that CLIP (Immich's smart search) finds most similar to ``asset_id``: [(id, folder, local time)], most similar first,
        the photo itself included. Immich returns no distance, so the only threshold is the pool: a photo counts as similar if it is among
        the ``pool`` most similar photos of the WHOLE library (hence no time filter in the query - it would turn the pool into 'the nearest
        photos of that day' and make everything similar). The caller adds the time window. The search also returns partners' photos; only
        own photos are kept."""
        body = {"queryAssetId": asset_id, "size": pool}
        if self.version is None or self.version >= FILTER_MIN_VERSION:
            body["filter"] = {"type": {"eq": "IMAGE"}, "visibility": {"eq": "timeline"}, "trashedAt": {"eq": None}}
        else:
            body.update(type="IMAGE", visibility="timeline")
        page = (self._json(acct, "POST", "/search/smart", body, timeout=60) or {}).get("assets") or {}
        out, uid = [], acct["id"]
        for a in page.get("items") or []:
            if a.get("ownerId", uid) != uid or not a.get("id") or a.get("type") != "IMAGE":
                continue
            path = a.get("originalPath") or ""
            out.append((a["id"], path.rsplit("/", 1)[0] if "/" in path else "", (a.get("localDateTime") or "")[:19]))
        return out

    def suggestions(self, acct, kind, **params):
        """Suggestion values: kind = country | state | city | camera-make | camera-model | camera-lens-model."""
        q = urllib.parse.urlencode(dict({"type": kind}, **{k: v for k, v in params.items() if v}))
        return [x for x in (self._json(acct, "GET", "/search/suggestions?" + q) or []) if isinstance(x, str) and x]

    def people(self, acct, max_pages=6):
        """Named people (Immich lists the named ones first); [{id, name}]."""
        out = []
        for page in range(1, max_pages + 1):
            r = self._json(acct, "GET", f"/people?size=500&page={page}") or {}
            batch = r.get("people") or []
            out.extend({"id": p["id"], "name": p["name"]} for p in batch if p.get("name"))
            if not r.get("hasNextPage") or (batch and not batch[-1].get("name")):
                break
        return out

    def albums(self, acct):
        return [{"id": a["id"], "name": a.get("albumName") or "", "n": a.get("assetCount")}
                for a in self._json(acct, "GET", "/albums") or []]

    def tags(self, acct):
        return [{"id": t["id"], "name": t.get("value") or t.get("name") or ""} for t in self._json(acct, "GET", "/tags") or []]

    def ping(self):
        self._json_raw(None, "GET", "/server/ping", timeout=8)
