"""Demo backend: a fake Immich with generated placeholder pictures and two made-up users (Alex and Sam).

Used by ``--demo`` for trying out the app and for the automated tests. No real photos, no network.
"""
import colorsys
import io
import json
import os
import re
import threading
import zlib
from datetime import datetime, timedelta

from .immich import OPTIONAL_PERMISSIONS, REQUIRED_PERMISSIONS, AppError

MB = 1024 * 1024
FULL = list(REQUIRED_PERMISSIONS) + list(OPTIONAL_PERMISSIONS)
# 4 s, 320x180 VP8 clip of a colour field (about 8 KB), made with:
#   ffmpeg -f lavfi -i "color=c=0x2a6f97:s=320x180:r=12:d=4,hue=H=2*PI*t/4,drawbox=x=120:y=60:w=80:h=60:color=white@0.85:t=fill"
#          -c:v libvpx -b:v 40k -crf 40 -an -pix_fmt yuv420p demo_video.webm
DEMO_VIDEO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo_video.webm")

ALEX = "00000000-aaaa-4000-8000-000000000001"
SAM = "00000000-aaaa-4000-8000-000000000002"

# "API keys" of the demo: the login page shows the first two; the third one is valid but lacks permissions
# (so the error message for missing rights can be tried out and tested)
DEMO_KEYS = {"demo-alex": (ALEX, "Alex", FULL), "demo-sam": (SAM, "Sam", FULL),
             "demo-all": (ALEX, "Alex", ["all"]),            # a key with every right: the app can reduce it (not shown on the login page)
             "demo-limited": ("00000000-aaaa-4000-8000-000000000003", "Limited", ["user.read", "asset.view"])}
DEMO_LOGIN_KEYS = ("demo-alex", "demo-sam")

# (owner, library root, folder, number of images, {index: rating}, number of videos at the end[, seconds after the start of the day per
# photo]); without the last item the photos are 17 minutes apart. Shots at most BURST_GAP seconds apart form a "scene" (a burst): the
# demo's smart search finds the photos of a scene similar to each other, and their pictures share one colour.
_ROOT_A = "/photos/alex/"
_ROOT_B = "/photos/sam/"
PLAN = [
    (ALEX, _ROOT_A, "2019/2019-07-xx Beach holiday", 14, {2: 5, 3: 1, 9: 4}, 0),
    (ALEX, _ROOT_A, "2019/2019-12-31 New Year's Eve", 3, {}, 0),
    (ALEX, _ROOT_A, "2020/2020-06-xx Garden", 9, {i: 3 for i in range(9)}, 0),   # fully rated -> skipped
    (ALEX, _ROOT_A, "2021/2021-08-14 Wedding", 22, {0: 5, 1: 5, 7: 2}, 1),
    (ALEX, _ROOT_A, "2022/2022-01-02 Single shot", 1, {0: 3}, 0),             # a folder with one photo (rated)
    (ALEX, _ROOT_A, "2022/2022-03-xx Ski trip", 11, {4: 1, 5: -1}, 2),
    (ALEX, _ROOT_A, "2023/2023-05-xx City break", 8, {}, 0, [0, 2, 4, 7, 900, 1800, 1802, 1805]),   # scenes 1-4, 5, 6-8
    (SAM, _ROOT_B, "2026/2026-07-06", 12, {1: 4}, 0),
    (SAM, _ROOT_B, "2026/2026-09-28", 7, {}, 1),
    (SAM, _ROOT_A, "2022/2022-03-xx Ski trip", 5, {}, 0),      # a folder holding photos of both users
]

BURST_GAP = 10

# Made-up metadata so that every filter has something to find
CAMERAS = {ALEX: [("Apple", "iPhone 13"), ("Canon", "EOS R6")], SAM: [("Google", "Pixel 7"), ("Apple", "iPhone 13")]}
PLACES = {"Beach holiday": ("Portugal", "Lagos"), "New Year": ("Germany", "Hamburg"), "Garden": ("Germany", "Bremen"),
          "Wedding": ("Italy", "Verona"), "Ski trip": ("Austria", "Innsbruck"), "City break": ("Spain", "Barcelona"),
          "2026-07-06": ("Germany", "Berlin"), "2026-09-28": ("Denmark", "Aarhus")}
# (id, name) per user; a person belongs to the library of one user
PEOPLE = {ALEX: [("00000000-bbbb-4000-8000-0000000000a1", "Anna"), ("00000000-bbbb-4000-8000-0000000000a2", "Ben"),
                  ("00000000-bbbb-4000-8000-0000000000a3", "Carla")],
          SAM: [("00000000-bbbb-4000-8000-0000000000b1", "Ben"), ("00000000-bbbb-4000-8000-0000000000b2", "Dora")]}
ALBUM_BEST, ALBUM_FAMILY = "00000000-cccc-4000-8000-000000000001", "00000000-cccc-4000-8000-000000000002"
ALBUMS = [(ALBUM_BEST, "Best of the wedding", [ALEX]), (ALBUM_FAMILY, "Family (shared)", [ALEX, SAM])]
TAG_HOLIDAY, TAG_PEOPLE = "00000000-dddd-4000-8000-000000000001", "00000000-dddd-4000-8000-000000000002"
TAGS = [(TAG_HOLIDAY, "holiday"), (TAG_PEOPLE, "people/family")]


def _place(rel):
    for key, v in PLACES.items():
        if key in rel:
            return v
    return None, None


def _like_regex(pattern):
    """SQL LIKE pattern (% and _ wildcards, backslash escapes) -> case-insensitive regular expression."""
    out, i = [], 0
    while i < len(pattern):
        c = pattern[i]
        if c == "\\" and i + 1 < len(pattern):
            out.append(re.escape(pattern[i + 1]))
            i += 1
        else:
            out.append(".*" if c == "%" else "." if c == "_" else re.escape(c))
        i += 1
    return re.compile("^" + "".join(out) + "$", re.IGNORECASE | re.DOTALL)


def _compare(cond, value, nullable=False):
    """Evaluate an Immich scalar filter ({eq, ne, gt, gte, lt, lte, in, notIn, like, startsWith, ...}) against a value."""
    for op, arg in cond.items():
        if op == "eq" and value != arg:
            return False
        if op == "ne" and value == arg:
            return False
        if op == "in" and value not in arg:
            return False
        if op == "notIn" and value in arg:
            return False
        if op in ("gt", "gte", "lt", "lte"):
            if value is None or not (value > arg if op == "gt" else value >= arg if op == "gte" else value < arg if op == "lt" else value <= arg):
                return False
        if op == "like" and not (isinstance(value, str) and _like_regex(arg).match(value)):
            return False
        if op not in ("eq", "ne", "in", "notIn", "gt", "gte", "lt", "lte", "like"):
            raise AppError(400, f"Demo backend does not understand the filter operator {op!r}", "immich_400")
    return True


def _ids(cond, have):
    for op, arg in cond.items():
        if op == "all" and not all(i in have for i in arg):
            return False
        if op == "any" and not any(i in have for i in arg):
            return False
        if op == "none" and any(i in have for i in arg):
            return False
    return True


class DemoBackend:
    exact_counts = True      # count() already returns only the user's own photos
    version = (3, 4, 2)

    def __init__(self):
        self.clip = True                              # False: smart search answers like an Immich without machine learning (tests the fallback)
        self.lock = threading.Lock()
        self.key_perms = {k: list(v[2]) for k, v in DEMO_KEYS.items()}      # what each key may do now (narrow_key changes it)
        self.assets = {}                              # id -> dict
        self.folder_map = {ALEX: {}, SAM: {}}        # uid -> path -> [asset]
        n = 0
        for uid, root, rel, count, ratings, videos, *timing in PLAN:
            path = root + rel
            lst = self.folder_map[uid].setdefault(path, [])
            day = datetime(int(rel[:4]), 1, 1, 9, 0, 0) + timedelta(days=(zlib.crc32(rel.encode()) % 300))
            scene = prev = None                            # index of the first photo of the current scene
            for i in range(count):
                n += 1
                when = timedelta(seconds=timing[0][i]) if timing else timedelta(minutes=17 * i + (5 if uid == SAM else 0))
                if not timing or prev is None or when - prev > timedelta(seconds=BURST_GAP):
                    scene = i                              # without own timing every photo is a scene of its own
                prev = when
                aid = "00000000-0000-4000-8000-%012d" % n
                kind = "VIDEO" if i >= count - videos else "IMAGE"
                # (the 5 minutes of Sam's photos make the owners interleave inside a shared folder)
                make, model = CAMERAS[uid][(n + (1 if "Wedding" in rel else 0)) % 2]
                country, city = _place(rel)
                size = [38, 142, 260, 87, 410][n % 5] * MB + n * 1013 if kind == "VIDEO" else 400_000 + ((n * 7919) % 13_000) * 1000
                person = PEOPLE[uid][(n // 3) % len(PEOPLE[uid])][0] if n % 3 else None
                albums = ([ALBUM_BEST] if "Wedding" in rel and i < 6 else []) + ([ALBUM_FAMILY] if "Ski trip" in rel else [])
                tags = ([TAG_HOLIDAY] if any(k in rel for k in ("Beach", "Ski", "City")) else []) + ([TAG_PEOPLE] if i % 4 == 0 else [])
                stamp = (day + when).strftime("%Y-%m-%dT%H:%M:%S.000Z")
                a = {"id": aid, "type": kind, "originalFileName": f"IMG_{1000 + i * 7}.{'MP4' if kind == 'VIDEO' else 'JPG'}",
                     "originalPath": f"{path}/IMG_{1000 + i * 7}.JPG", "ownerId": uid,
                     "localDateTime": stamp, "fileCreatedAt": stamp, "isFavorite": n % 11 == 0,
                     "duration": 15_000 + (n * 3_100) % 90_000 if kind == "VIDEO" else None,
                     "exifInfo": {"rating": ratings.get(i), "fileSizeInByte": size, "make": make, "model": model,
                                  "country": country, "city": city},
                     "_nr": i + 1, "_scene": (uid, path, scene), "_hue": scene + 1, "_folder": rel, "_people": [person] if person else [], "_albums": albums, "_tags": tags}
                self._dimensions(a, kind == "VIDEO", (i + 1) % 4 == 0 and kind != "VIDEO")
                self.assets[aid] = a
                lst.append(a)

    @staticmethod
    def _dimensions(a, video, portrait):
        """Like a phone / camera library: every fourth photo is portrait, videos are 16:9 landscape. Portrait photos alternate between
        the two ways Immich can say so: its own width / height, or EXIF size 1200x800 plus orientation 6 (rotated a quarter turn)."""
        if video:
            a["width"], a["height"] = 1920, 1080
        elif not portrait:
            a["width"], a["height"] = 1200, 800
        elif a["_nr"] % 8 == 0:
            a["width"] = a["height"] = None
            a["exifInfo"].update(exifImageWidth=1200, exifImageHeight=800, orientation="6")
        else:
            a["width"], a["height"] = 800, 1200

    def connect(self, wait=0, log=lambda *a: None):
        return []

    def identify(self, key):
        """Like ImmichBackend.identify: the demo knows the keys of DEMO_KEYS only."""
        known = DEMO_KEYS.get(key) if isinstance(key, str) else None
        if not known:
            raise AppError(401, "Immich does not accept this API key", "bad_key")
        uid, name, _ = known
        perms = self.key_perms[key]
        missing = [p for p in REQUIRED_PERMISSIONS if p not in perms and "all" not in perms]
        if missing:
            raise AppError(403, "The API key lacks permissions: " + ", ".join(missing), "missing_permissions", missing=missing)
        return {"id": uid, "name": name, "perms": perms}

    def narrow_key(self, key):
        """Like ImmichBackend.narrow_key: a key with ``all`` is reduced to the required permissions."""
        if key not in self.key_perms or "all" not in self.key_perms[key]:
            raise AppError(403, "Immich refused: Missing required permission: apiKey.update (demo)", "immich_403")
        self.key_perms[key] = list(REQUIRED_PERMISSIONS) + list(OPTIONAL_PERMISSIONS)
        return list(self.key_perms[key])

    @staticmethod
    def _uid(acct):
        """The demo user a key belongs to (the key decides, not the account's id) - like Immich, which knows the key only."""
        known = DEMO_KEYS.get(acct.get("key")) if acct else None
        if not known:
            raise AppError(502, "Immich refused access (HTTP 401; the API key is no longer valid or lacks a permission) (demo)", "immich_401")
        return known[0]

    def folders(self, acct):
        return sorted(self.folder_map.get(self._uid(acct), {}))

    def folder_assets(self, acct, path):
        uid = self._uid(acct)
        if path not in self.folder_map.get(uid, {}):
            return []
        with self.lock:
            return json.loads(json.dumps([a for a in self.folder_map[uid][path] if not a.get("_trashed")]))

    def set_rating(self, acct, asset_id, rating):
        uid = self._uid(acct)
        with self.lock:
            a = self.assets.get(asset_id)
            if not a or a["ownerId"] != uid:
                raise AppError(400, "Immich error HTTP 400: Not found or no asset.update access (demo)", "immich_400")
            a["exifInfo"]["rating"] = rating

    def set_favorite(self, acct, asset_id, favorite):
        uid = self._uid(acct)
        with self.lock:
            a = self.assets.get(asset_id)
            if not a or a["ownerId"] != uid:
                raise AppError(400, "Immich error HTTP 400: Not found or no asset.update access (demo)", "immich_400")
            a["isFavorite"] = bool(favorite)

    def _trash_flag(self, acct, asset_id, on):
        uid = self._uid(acct)
        with self.lock:
            a = self.assets.get(asset_id)
            if not a or a["ownerId"] != uid:
                raise AppError(400, "Immich error HTTP 400: Not found or no asset.delete access (demo)", "immich_400")
            a["_trashed"] = on

    def trash(self, acct, asset_id):
        self._trash_flag(acct, asset_id, True)

    def restore(self, acct, asset_id):
        self._trash_flag(acct, asset_id, False)

    def image(self, acct, asset_id, size):
        uid = self._uid(acct)
        a = self.assets.get(asset_id)
        if not a or a["ownerId"] != uid:
            raise AppError(400, "Not found or no asset.view access (demo)", "immich_400")
        large = size == "preview"
        portrait = a["_nr"] % 4 == 0 and a["type"] != "VIDEO"      # the picture is portrait exactly when _dimensions says so
        w, h = (1200, 800) if large else (300, 200)
        if portrait:
            w, h = h, w
        # photos of one scene (burst) look alike: the colour of the scene's first photo, a few degrees off per photo
        hue = (a["_hue"] * 37 + len(a["_folder"]) * 11 + (90 if uid == SAM else 0) + 4 * (a["_nr"] - a["_hue"])) % 360

        def rgb(hh, s, v):
            return "#%02x%02x%02x" % tuple(int(255 * x) for x in colorsys.hsv_to_rgb((hh % 360) / 360, s, v))
        sky1, sky2, hill1, hill2 = rgb(hue, .45, .85), rgb(hue + 40, .35, .98), rgb(hue + 160, .55, .42), rgb(hue + 200, .6, .28)
        sun_x = int(w * (0.2 + 0.6 * ((a["_nr"] * 53) % 100) / 100))
        big = h // 3 if large else h // 2
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">'
            f'<defs><linearGradient id="s" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{sky1}"/>'
            f'<stop offset="1" stop-color="{sky2}"/></linearGradient></defs>'
            f'<rect width="{w}" height="{h}" fill="url(#s)"/>'
            f'<circle cx="{sun_x}" cy="{int(h * .28)}" r="{int(min(w, h) * .09)}" fill="#fff6c8" fill-opacity=".9"/>'
            f'<path d="M0 {int(h * .78)} L{int(w * .22)} {int(h * .5)} L{int(w * .42)} {int(h * .72)} L{int(w * .63)} {int(h * .42)} '
            f'L{int(w * .85)} {int(h * .7)} L{w} {int(h * .58)} L{w} {h} L0 {h} Z" fill="{hill1}"/>'
            f'<path d="M0 {int(h * .88)} Q{int(w * .3)} {int(h * .68)} {int(w * .55)} {int(h * .85)} T{w} {int(h * .8)} '
            f'L{w} {h} L0 {h} Z" fill="{hill2}"/>'
            f'<text x="{w // 2}" y="{int(h * .6) + big // 3}" font-family="sans-serif" font-size="{big}" fill="#fff" '
            f'fill-opacity=".9" text-anchor="middle">{a["_nr"]}</text>'
            f'<text x="{w // 2}" y="{h - h // 14}" font-family="sans-serif" font-size="{max(12, h // 28)}" fill="#fff" '
            f'fill-opacity=".75" text-anchor="middle">demo {a["originalFileName"]}</text></svg>')
        return svg.encode("utf-8"), "image/svg+xml"

    def similar_ids(self, acct, asset_id, pool):
        """Smart search of the tiny demo library: the photo itself, then the other photos of its scene (a burst), nothing else.
        Same shape as ImmichBackend.similar_ids: [(id, folder, local time)], most similar (= nearest in time) first."""
        uid = self._uid(acct)
        if not self.clip:
            raise AppError(400, "Immich error HTTP 400: Smart search is not enabled (demo)", "immich_400")
        a = self.assets.get(asset_id)
        if not a or a["ownerId"] != uid:
            raise AppError(400, "Not found or no asset.read access (demo)", "immich_400")
        with self.lock:
            same = [b for b in self.assets.values() if b["_scene"] == a["_scene"] and b["type"] == "IMAGE" and b["id"] != a["id"]
                    and not b.get("_trashed")]
        same.sort(key=lambda b: abs(b["_nr"] - a["_nr"]))
        return [(b["id"], b["originalPath"].rsplit("/", 1)[0], b["localDateTime"][:19])
                for b in ([a] if a["type"] == "IMAGE" else []) + same][:pool]

    def video(self, acct, asset_id, range_header=None):
        """The same tiny generated clip for every demo video, with HTTP range support like Immich."""
        uid = self._uid(acct)
        a = self.assets.get(asset_id)
        if not a or a["ownerId"] != uid or a["type"] != "VIDEO":
            raise AppError(400, "Not found or no asset.view access (demo)", "immich_400")
        with open(DEMO_VIDEO, "rb") as f:
            data = f.read()
        size = len(data)
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", (range_header or "").strip())
        headers = {"Content-Type": "video/webm", "Accept-Ranges": "bytes"}
        if not m or not (m.group(1) or m.group(2)):
            headers["Content-Length"] = str(size)
            return 200, headers, io.BytesIO(data)
        if m.group(1):
            start, end = int(m.group(1)), min(int(m.group(2) or size - 1), size - 1)
        else:                                          # suffix range: the last N bytes
            start, end = max(0, size - int(m.group(2))), size - 1
        if start >= size or start > end:
            raise AppError(416, "Range not satisfiable", "immich_416")
        headers["Content-Length"] = str(end - start + 1)
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
        return 206, headers, io.BytesIO(data[start:end + 1])

    def non_primary(self, acct):
        return set()

    def count(self, acct, foreign_prefixes=(), types=("IMAGE",)):
        uid = self._uid(acct)
        with self.lock:
            cut = tuple(x.rstrip("/") + "/" for x in foreign_prefixes)     # like Immich's originalPath LIKE 'prefix/%'
            images = [a for a in self.assets.values() if a["type"] in types and a["ownerId"] == uid and not a["originalPath"].startswith(cut)
                      and not a.get("_trashed")]
            return len(images), sum(1 for a in images if a["exifInfo"].get("rating") is None)

    # --- Filters: the same search filter language as Immich 3.2+, evaluated here
    @staticmethod
    def _matches(a, flt):
        e = a["exifInfo"]
        fields = {"type": a["type"], "rating": e.get("rating"), "fileSizeInBytes": e["fileSizeInByte"], "takenAt": a["fileCreatedAt"],
                  "make": e["make"], "model": e["model"], "country": e["country"], "city": e["city"],
                  "isFavorite": a["isFavorite"], "originalFileName": a["originalFileName"],
                  "visibility": "timeline", "trashedAt": None}
        for key, cond in flt.items():
            if key in fields:
                if not _compare(cond, fields[key]):
                    return False
            elif key in ("personIds", "albumIds", "tagIds"):
                if not _ids(cond, a["_" + {"personIds": "people", "albumIds": "albums", "tagIds": "tags"}[key]]):
                    return False
            else:
                raise AppError(400, f"Demo backend does not understand the filter {key!r}", "immich_400")
        return True

    def search_assets(self, acct, flt, limit=0):
        uid = self._uid(acct)
        with self.lock:
            return [(a["id"], a["originalPath"].rsplit("/", 1)[0], a["exifInfo"].get("rating"), a["type"])
                    for a in self.assets.values() if a["ownerId"] == uid and not a.get("_trashed") and self._matches(a, flt)], False

    def suggestions(self, acct, kind, **params):
        uid = self._uid(acct)
        with self.lock:
            mine = [a["exifInfo"] for a in self.assets.values() if a["ownerId"] == uid]
        if kind == "camera-make":
            vals = [e["make"] for e in mine]
        elif kind == "camera-model":
            vals = [e["model"] for e in mine if not params.get("make") or e["make"] == params["make"]]
        elif kind == "country":
            vals = [e["country"] for e in mine]
        elif kind == "city":
            vals = [e["city"] for e in mine if not params.get("country") or e["country"] == params["country"]]
        else:
            vals = []
        return sorted({v for v in vals if v})

    def people(self, acct):
        uid = self._uid(acct)
        return [{"id": i, "name": n} for i, n in PEOPLE[uid]]

    def albums(self, acct):
        uid = self._uid(acct)
        with self.lock:
            return [{"id": i, "name": n, "n": sum(1 for a in self.assets.values() if i in a["_albums"] and a["ownerId"] == uid)}
                    for i, n, users in ALBUMS if uid in users]

    def tags(self, acct):
        self._uid(acct)
        return [{"id": i, "name": n} for i, n in TAGS]

    def can(self, acct, perm):
        return True

    def capabilities(self, accts):
        return {"search": True, "reason": "", "people": True, "albums": True, "tags": True, "trash": [a["id"] for a in accts]}

    def ping(self):
        pass
