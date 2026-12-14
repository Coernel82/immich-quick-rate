"""Application logic: folders, images, ratings, progress, protocol.

Every public method takes the requesting session (``ses``, see auth.py). What a session may see and change is decided
by its accounts alone: each Immich call is made with the key of one of ``ses.accounts``, never with another one. Caches
are shared between sessions only where they are keyed by the Immich user id, so a cached answer can only be reached
through an account of that very user."""
import bisect
import csv
import json
import os
import sys
import threading
import time
from datetime import datetime

from . import filters as flt
from .immich import AppError, NO_ACCESS, UUID_RE, clean_rating

FOLDER_TTL = 600           # seconds a cached folder listing is trusted when scanning
FOLDER_FRESH = 90          # ... and when a folder is opened for display
FOLDER_LIST_TTL = 300
STATS_TTL = 60
STACK_TTL = 600
SEARCH_TIME_BUDGET = 20.0  # seconds per /api/next call
MAX_FOREIGN_PREFIXES = 40  # count queries per user used to subtract other users' photos
MATCH_TTL = 1800           # seconds a list of filter matches is trusted (ratings are kept current while working)
MATCH_REFETCH = 5          # a forced reload within this many seconds of the last one is not repeated
MAX_MATCH_SETS = 8         # cached match lists per Immich user (one per search)
OPTIONS_TTL = 600
SIMILAR_POOL = 200         # compare mode: a photo is "similar" when Immich's smart search ranks it among this many of the whole library
SIMILAR_TTL = 600          # seconds a ranked smart search answer is trusted
CLIP_OFF_TTL = 600         # after a failed smart search the bursts fallback is used for this long (no new failing request per photo)
MAX_SIMILAR_CACHE = 300    # cached smart search answers
CONTEXT_SIDE = 3           # default number of neighbours per side beyond the ends of a folder (phones show 3; the desktop asks for as many as fit: ?n=)
TRASH_MAX = 2000            # photos the trash view lists at most (the newest ones)
CONTEXT_MAX = 40           # upper limit of that number (one request can never ask for more)
CONTEXT_FOLDERS = 8        # folders visited per side to find them; grows with n up to CONTEXT_MAX (an uncached folder costs one Immich request per account)


def log(*a):
    print(time.strftime("%F %T"), *a, file=sys.stderr, flush=True)


MAX_PATH = 2000            # longest folder path accepted from the browser
CSV_FORMULA = ("=", "+", "-", "@", "\t", "\r")    # a cell starting like this is a formula in Excel / LibreOffice


def csv_cell(v):
    """A protocol value that a spreadsheet will not run as a formula (a leading ' marks it as text)."""
    s = "" if v is None else str(v)
    return "'" + s if s.startswith(CSV_FORMULA) else s


def csv_text(s):
    """The value as it was before csv_cell."""
    return s[1:] if s.startswith("'") and s[1:].startswith(CSV_FORMULA) else s


def path_prefixes(path):
    parts = [t for t in path.split("/") if t]
    return ["/" + "/".join(parts[:k]) for k in range(1, len(parts) + 1)]


def exclusive_prefixes(mine, foreign):
    """Shortest directories that only contain folders of ``foreign`` users (never one of ``mine``).
    Returns (list, exact); exact is False if a foreign folder is shared with ``mine`` or there are too many."""
    taken = set()
    for p in mine:
        taken.update(path_prefixes(p))
    result, exact = set(), True
    for p in foreign:
        for q in path_prefixes(p):
            if q not in taken:
                result.add(q)
                break
        else:
            exact = False
    result = sorted(q for q in result if not any(r != q and q.startswith(r + "/") for r in result))
    if len(result) > MAX_FOREIGN_PREFIXES:
        result, exact = result[:MAX_FOREIGN_PREFIXES], False
    return result, exact


def _dim(v):
    """A positive number of pixels, or None (Immich sends null for unknown sizes; strings and booleans are not trusted)."""
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0 else None


def aspect_ratio(asset, exif):
    """Displayed width / height of an asset, or None if unknown. Immich's own width / height are used when present, otherwise the
    EXIF image size, swapped for the orientations that turn the picture by a quarter (5-8; the value may be a number or a string)."""
    w, h = _dim(asset.get("width")), _dim(asset.get("height"))
    if not (w and h):
        w, h = _dim(exif.get("exifImageWidth")), _dim(exif.get("exifImageHeight"))
        if not (w and h):
            return None
        try:
            if int(str(exif.get("orientation")).strip()) in (5, 6, 7, 8):
                w, h = h, w
        except ValueError:
            pass
    return round(w / h, 4)


def pixel_count(asset, exif):
    """Number of pixels of an asset (width * height, Immich's own size first, else the EXIF size), or None if unknown."""
    w, h = _dim(asset.get("width")), _dim(asset.get("height"))
    if not (w and h):
        w, h = _dim(exif.get("exifImageWidth")), _dim(exif.get("exifImageHeight"))
    return int(w * h) if w and h else None


class App:
    def __init__(self, backend, data_dir, demo=False, strip_prefixes=(), similar_window=15, similar_max=8, series_gap=10):
        self.b = backend
        self.demo = demo
        self.similar_window, self.similar_max, self.series_gap = similar_window, similar_max, series_gap   # minutes, photos, seconds
        self.strip_prefixes = sorted(strip_prefixes, key=len, reverse=True)
        os.makedirs(data_dir, exist_ok=True)
        self.csv_path = os.path.join(data_dir, "ratings.csv")
        self.excl_path = os.path.join(data_dir, "excludes.json")      # {Immich user id: [folder exclusion patterns]}
        self.excludes = self._load_excludes()
        self.lock = threading.RLock()
        self.file_lock = threading.Lock()
        # caches: all keyed by the Immich user id (never global)
        self.user_folders = {}      # uid -> (time, sorted list, set)
        self.folder_cache = {}      # (uid, path) -> (time, [image])
        self.stats = {}             # (uid, types, other uids) -> (time, total, unrated, exact)
        self.stacks = {}            # uid -> (time, {id: (folder, rating)}) non-primary stack members
        self.matches = {}           # (uid, search) -> (time, {folder: {asset id: rating}}, truncated)
        self.building = {}          # (uid, search) -> [Lock, number of requests using it]: one search at a time per key
        self.options = {}           # (kind, uid, extra) -> (time, items)
        self.similar_cache = {}     # (uid, asset id) -> (time, [(id, folder, local time)]) smart search answers, most similar first
        self.clip_off = {}          # uid -> time of the last failed smart search (the bursts fallback is used meanwhile)

    # --- Accounts of the session (Immich users = owners of the photos; the selection decides whose photos are shown)
    @staticmethod
    def selection(ses):
        """Selected accounts in session order; default and fallback = all accounts of the session."""
        accts = ses.accounts
        sel = ses.selected
        chosen = [a for a in accts if not isinstance(sel, list) or a["id"] in sel]
        return chosen or accts

    def api_users(self, ses):
        chosen = {a["id"] for a in self.selection(ses)}
        return {"users": [{"id": a["id"], "name": a["name"], "selected": a["id"] in chosen} for a in ses.accounts]}

    def api_set_users(self, ses, d):
        ids = d.get("ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise AppError(400, "ids must be a list of user ids", "bad_request")
        chosen = [a["id"] for a in ses.accounts if a["id"] in ids]
        if not chosen:
            raise AppError(400, "At least one user must be selected", "bad_request")
        ses.update(selected=chosen)
        return self.api_users(ses)

    def identify_account(self, key):
        """Check a pasted API key with Immich: the account record for a session (or AppError)."""
        ident = self.b.identify(key)
        return {"id": ident["id"], "name": ident["name"], "key": key, "perms": ident.get("perms")}

    def narrow_account(self, acct):
        """The user asked to remove the rights the app does not need: a key with ``all`` is reduced to the required ones (the account
        record is updated). Returns "ok", "failed" (Immich refused - the key stays as it is, the sign-in goes on) or None (nothing to do)."""
        perms = acct.get("perms")
        if not perms or "all" not in perms:
            return None
        try:
            acct["perms"] = self.b.narrow_key(acct["key"])
            return "ok"
        except AppError as e:
            log("Could not reduce the rights of a key:", e.text)       # never the key itself
            return "failed"

    def add_account(self, ses, key, narrow=False):
        """Check a pasted API key with Immich and add its user to the session. Returns (account, narrow result)."""
        acct = self.identify_account(key)
        if ses.account(acct["id"]):                    # a key that is not used is left as it is
            raise AppError(409, f"{acct['name']} is already signed in", "duplicate_account", name=acct["name"])
        narrowed = self.narrow_account(acct) if narrow else None
        try:
            added = ses.add_account(acct)
        except ValueError:
            raise AppError(400, "Too many accounts in this session", "too_many_accounts")
        if not added:
            raise AppError(409, f"{acct['name']} is already signed in", "duplicate_account", name=acct["name"])
        if isinstance(ses.selected, list):          # the new account takes part right away
            ses.update(selected=ses.selected + [acct["id"]])
        return acct, narrowed

    def api_remove_account(self, ses, d):
        uid = d.get("id")
        if not isinstance(uid, str) or not ses.account(uid):
            raise AppError(400, "Unknown account", "bad_request")
        if len(ses.accounts) < 2:
            raise AppError(400, "The last account cannot be removed - sign out instead", "last_account")
        ses.remove_account(uid)
        return self.api_users(ses)

    def caps(self, ses):
        return self.b.capabilities(ses.accounts)

    # --- Folder exclusions: kept per Immich user (the one who signed in), so they survive signing out
    def _load_excludes(self):
        try:
            with open(self.excl_path, encoding="utf-8") as f:
                data = json.load(f)
            return {u: flt.normalize({"exclude": p})["exclude"] for u, p in data.items() if isinstance(u, str)}
        except (OSError, ValueError, AppError, AttributeError):
            return {}

    def _excludes_of(self, ses):
        with self.lock:
            return list(self.excludes.get(ses.accounts[0]["id"], [])) if ses.accounts else []

    def _save_excludes(self, ses, patterns):
        if not ses.accounts:
            return
        with self.lock:
            uid = ses.accounts[0]["id"]
            if self.excludes.get(uid, []) == patterns:
                return
            if patterns:
                self.excludes[uid] = list(patterns)
            else:
                self.excludes.pop(uid, None)
            tmp = self.excl_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.excludes, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.excl_path)

    def _excluder(self, ses, f=None):
        return flt.excluder((f or self.current_filters(ses))["exclude"])

    # --- Folders
    def display(self, path):
        for p in self.strip_prefixes:
            if path.startswith(p):
                return path[len(p):].lstrip("/")
        return path.lstrip("/")

    def user_folder_list(self, acct, fresh=False):
        uid = acct["id"]
        with self.lock:
            e = self.user_folders.get(uid)
        if fresh or not e or time.time() - e[0] > FOLDER_LIST_TTL:
            raw = self.b.folders(acct)                  # outside the lock: a slow Immich must not block the other users
            lst = sorted({p for p in raw if p}, key=lambda p: (p.casefold(), p))
            e = (time.time(), lst, set(lst))
            with self.lock:
                self.user_folders[uid] = e
        return e

    def folder_list(self, ses, fresh=False):
        """Merged folder list of the selected accounts (same path = one folder)."""
        entries = [self.user_folder_list(a, fresh) for a in self.selection(ses)]
        if len(entries) == 1:
            out = entries[0][1]
        else:
            everything = set()
            for e in entries:
                everything |= e[2]
            out = sorted(everything, key=lambda p: (p.casefold(), p))
        hidden = self._excluder(ses)
        return [p for p in out if not hidden(p)] if hidden else out

    def _non_primary(self, acct):
        uid = acct["id"]
        with self.lock:
            when, ids = self.stacks.get(uid, (0, {}))
        if time.time() - when > STACK_TTL:
            try:
                ids = self.b.non_primary(acct)
            except AppError as e:
                if e.code == "offline":
                    raise
                log("Could not read stacks:", e.text)     # e.g. stack.read missing -> continue without the filter
                ids = {}
            with self.lock:
                self.stacks[uid] = (time.time(), ids)
        return ids

    def user_images(self, acct, path, max_age=FOLDER_TTL):
        """Photos and videos of the account's folder (cached per Immich user); callers pick the types they show."""
        uid = acct["id"]
        with self.lock:
            e = self.folder_cache.get((uid, path))
            if e and time.time() - e[0] <= max_age:
                return e[1]
        raw = self.b.folder_assets(acct, path) or []
        excluded = self._non_primary(acct)
        out = []
        for a in raw:
            if a.get("type") not in ("IMAGE", "VIDEO") or a.get("id") in excluded:
                continue
            exif = a.get("exifInfo") or {}
            x = {"id": a["id"], "uid": uid, "name": a.get("originalFileName") or "",
                 "date": (a.get("localDateTime") or "")[:19], "rating": clean_rating(exif.get("rating")),
                 "size": exif.get("fileSizeInByte")}
            if a.get("isFavorite"):
                x["fav"] = True       # Immich's favorite (heart)
            ar = aspect_ratio(a, exif)
            if ar:
                x["ar"] = ar          # shape of the displayed photo: the desktop sizes the photo column with it
            px = pixel_count(a, exif)
            if px:
                x["px"] = px          # resolution: the compare mode shows it (megapixels) next to the file size
            if a["type"] == "VIDEO":
                x["video"] = True
                x["dur"] = flt.duration_seconds(a.get("duration"))
            out.append(x)
        out.sort(key=lambda x: (x["date"], x["name"].casefold(), x["id"]))
        with self.lock:
            self.folder_cache[(uid, path)] = (time.time(), out)
        return out

    def images(self, ses, path, max_age=FOLDER_TTL):
        """Images of a folder from all selected accounts that have photos there, merged by capture time.
        Videos are included when the media filter is not 'photos only'."""
        f = self.current_filters(ses)
        hidden = flt.excluder(f["exclude"])
        if hidden and hidden(path):
            return []                                   # an excluded folder is empty, whoever asks for it
        videos = f["media"] != "photo"
        out = []
        for acct in self.selection(ses):
            if path in self.user_folder_list(acct)[2]:
                out.extend(x for x in self.user_images(acct, path, max_age) if videos or not x.get("video"))
        if len(out) > 1:
            out.sort(key=lambda x: (x["date"], x["name"].casefold(), x["id"]))
        return out

    def api_folders(self, ses):
        if self.current_filters(ses)["trash"]:
            counts = self._trash_folders(ses)
            return {"folders": [{"path": p, "display": self.display(p), "n": counts[p]} for p in sorted(counts, key=lambda p: (p.casefold(), p))]}
        if self.search_active(ses):
            counts = self.target_folders(ses)
            lst = sorted(counts, key=lambda p: (p.casefold(), p))
            return {"folders": [{"path": p, "display": self.display(p), "n": counts[p]} for p in lst]}
        return {"folders": [{"path": p, "display": self.display(p)} for p in self.folder_list(ses)]}

    def _mark(self, ses, path, lst, f):
        """Copy of the images with m = does the photo match the filters (always True without a search)."""
        if not flt.needs_search(f):
            return [dict(b, m=True) for b in lst]
        known = {}
        for acct in self.selection(ses):
            known.update(self.match_rows(acct, f).get(path, {}))
        return [dict(b, m=b["id"] in known) for b in lst]

    def api_context(self, ses, path, n=CONTEXT_SIDE):
        """The last ``n`` photos of the folders before ``path`` and the first ``n`` of the folders after it (in folder order),
        so that the neighbours stay visible at the ends of a folder - many libraries have one folder per day.
        The whole folder context is shown, whatever the filter says (non-matches are marked m=false)."""
        n = max(1, min(CONTEXT_MAX, n))
        max_folders = min(CONTEXT_MAX, max(CONTEXT_FOLDERS, n))
        f = self.current_filters(ses)
        if f["trash"]:                       # the trash view has no neighbours: the photos are not in their folders any more
            return {"path": path, "before": [], "after": []}
        lst = self.folder_list(ses)
        keys = [(p.casefold(), p) for p in lst]
        pos = bisect.bisect_left(keys, (path.casefold(), path))

        def collect(order, take):
            out, count = [], 0
            for k, folder in enumerate(order):
                if count >= n or k >= max_folders:
                    break
                try:
                    imgs = self._mark(ses, folder, self.images(ses, folder), f)
                except AppError as e:
                    if e.code == "offline":
                        raise
                    continue
                got = [dict(b, path=folder, display=self.display(folder)) for b in take(imgs, n - count)]
                out.append(got)
                count += len(got)
            return out

        before = collect(reversed(lst[:pos]), lambda imgs, k: imgs[-k:])
        after_start = pos + 1 if pos < len(lst) and lst[pos] == path else pos
        after = collect(lst[after_start:], lambda imgs, k: imgs[:k])
        return {"path": path,
                "before": [b for group in reversed(before) for b in group][-n:],
                "after": [b for group in after for b in group][:n]}

    def api_images(self, ses, path, fresh=True):
        f = self.current_filters(ses)
        if f["trash"]:                       # newest first: the photo you just threw away is the one you look for
            lst = [{k: v for k, v in x.items() if k != "path"} for x in self._trash_items(ses) if x["path"] == path]
            return {"path": path, "display": self.display(path), "images": lst, "open": len(lst), "targets": len(lst),
                    "first_open": 0 if lst else None}
        lst = self._mark(ses, path, self.images(ses, path, FOLDER_FRESH if fresh else FOLDER_TTL), f)
        hits = [b for b in lst if b["m"] and flt.status_ok(f["status"], b["rating"])]
        first = next((i for i, b in enumerate(lst) if b["m"] and flt.status_ok(f["status"], b["rating"])), None)
        return {"path": path, "display": self.display(path), "images": lst, "open": sum(1 for b in hits if b["rating"] is None),
                "targets": len(hits), "first_open": first}

    def api_next(self, ses, start, inclusive, maximum):
        """Next folder with photos to work on (unrated, or whatever the filter selects) after ``start``, wrapping around.
        Without a search the folders are checked one by one within a time budget and
        {'continue': path, 'left': n} may be answered to be called again; with a search the known matches decide at once."""
        if self.current_filters(ses)["trash"]:
            items = self._trash_items(ses)
            if not items:
                return {"done": True}
            if not start:                    # coming into the trash view: the folder of the photo that went there last
                return {"path": items[0]["path"], "display": self.display(items[0]["path"]), "checked": 1}
            lst = sorted({x["path"] for x in items}, key=lambda p: (p.casefold(), p))
            keys = [(p.casefold(), p) for p in lst]
            pos = bisect.bisect_left(keys, (start.casefold(), start)) if inclusive else bisect.bisect_right(keys, (start.casefold(), start))
            return {"path": lst[pos % len(lst)], "display": self.display(lst[pos % len(lst)]), "checked": 1}
        search = self.search_active(ses)
        lst = sorted(self.target_folders(ses), key=lambda p: (p.casefold(), p)) if search else self.folder_list(ses)
        if not lst:
            return {"done": True}
        keys = [(p.casefold(), p) for p in lst]
        if start:
            pos = bisect.bisect_left(keys, (start.casefold(), start)) if inclusive \
                else bisect.bisect_right(keys, (start.casefold(), start))
        else:
            pos = 0
        n = len(lst)
        if search:
            return {"path": lst[pos % n], "display": self.display(lst[pos % n]), "checked": 1}
        status = self.current_filters(ses)["status"]
        maximum = min(maximum or n, n)
        t0 = time.time()
        checked = 0
        while checked < maximum:
            path = lst[(pos + checked) % n]
            checked += 1
            try:
                images = self.images(ses, path)
            except AppError as e:
                if e.code == "offline":
                    raise
                log("Folder skipped:", path, e.text)
                continue
            if any(flt.status_ok(status, b["rating"]) for b in images):
                return {"path": path, "display": self.display(path), "checked": checked}
            if time.time() - t0 > SEARCH_TIME_BUDGET and checked < maximum:
                return {"continue": path, "left": maximum - checked}
        return {"done": True, "checked": checked}

    # --- Filters (kept in the session)
    def current_filters(self, ses):
        f = ses.filters
        try:
            f = flt.normalize(f or {})
        except AppError:
            f = flt.normalize({})
        if flt.needs_search(f) and not self.caps(ses)["search"]:
            f = flt.normalize({})        # keys or Immich changed since: back to the classic view
        f["exclude"] = self._excludes_of(ses)        # the stored list is the truth (it outlives the session)
        return f

    def search_active(self, ses, f=None):
        """True if the current criteria need Immich's search (instead of the plain folder view)."""
        return flt.needs_search(f or self.current_filters(ses))

    def match_rows(self, acct, f, fresh=False):
        """{folder: {asset id: rating}} of the account's photos matching the criteria (cached per Immich user, one search per key)."""
        q = flt.build_filter(f, acct["id"])
        if q is None:
            return {}
        uid = acct["id"]
        key = (uid, json.dumps(q, sort_keys=True))
        window = MATCH_REFETCH if fresh else MATCH_TTL
        with self.lock:
            e = self.matches.get(key)
            if e and time.time() - e[0] <= window:
                return e[1]
            gate = self.building.get(key)
            if gate is None:
                gate = self.building[key] = [threading.Lock(), 0]
            gate[1] += 1
        try:
            with gate[0]:
                with self.lock:
                    e = self.matches.get(key)
                    if e and time.time() - e[0] <= window:
                        return e[1]
                rows, truncated = self.b.search_assets(acct, q)
                excluded = self._non_primary(acct)
                out = {}
                for aid, folder, rating, _kind in rows:
                    if aid not in excluded:
                        out.setdefault(folder, {})[aid] = rating
                with self.lock:
                    self.matches[key] = (time.time(), out, truncated)
                    mine = sorted((k for k in self.matches if k[0] == uid), key=lambda k: self.matches[k][0])
                    for old in mine[:max(0, len(mine) - MAX_MATCH_SETS)]:
                        del self.matches[old]
                return out
        finally:
            with self.lock:                 # the last one using the gate removes it (one entry per search would pile up otherwise)
                gate[1] -= 1
                if not gate[1] and self.building.get(key) is gate:
                    del self.building[key]

    def target_folders(self, ses):
        """{folder: number of photos to work on} for the current criteria and selected accounts."""
        f = self.current_filters(ses)
        hidden = flt.excluder(f["exclude"])
        out = {}
        for acct in self.selection(ses):
            for folder, ids in self.match_rows(acct, f).items():
                if hidden and hidden(folder):
                    continue
                n = sum(1 for r in ids.values() if flt.status_ok(f["status"], r))
                if n:
                    out[folder] = out.get(folder, 0) + n
        return out

    def api_filters(self, ses):
        f = self.current_filters(ses)
        mine = {a["id"] for a in ses.accounts}
        with self.lock:
            truncated = any(e[2] for k, e in self.matches.items() if k[0] in mine)
        return {"filters": f, "defaults": flt.DEFAULTS, "caps": self.caps(ses), "search": flt.needs_search(f),
                "active": not flt.is_default(f), "truncated": truncated}

    def api_set_filters(self, ses, d):
        f = flt.normalize(d.get("filters"))
        if flt.needs_search(f) and not self.caps(ses)["search"]:
            raise AppError(400, "Filters need Immich 3.2 or newer and API keys with the 'asset.read' permission", "filters_unavailable")
        if flt.needs_search(f):                       # search first: an error leaves the old criteria in place
            for acct in self.selection(ses):
                self.match_rows(acct, f, fresh=bool(d.get("refresh")))
        self._save_excludes(ses, f["exclude"])
        ses.update(filters=f)
        return self.api_filters(ses)

    def api_count(self, ses, d):
        """How many photos the given criteria would leave to work on - without applying them (live count in the filter panel)."""
        f = flt.normalize(d.get("filters"))
        if flt.needs_search(f) and not self.caps(ses)["search"]:
            raise AppError(400, "Filters need Immich 3.2 or newer and API keys with the 'asset.read' permission", "filters_unavailable")
        hits = 0
        hidden = flt.excluder(f["exclude"])
        if f["trash"]:
            return {"hits": len(self._trash_items(ses))}
        if flt.needs_search(f):
            for acct in self.selection(ses):
                for folder, ids in self.match_rows(acct, f).items():
                    if not (hidden and hidden(folder)):
                        hits += sum(1 for r in ids.values() if flt.status_ok(f["status"], r))
        else:
            types = tuple(flt.types(f))
            for acct in self.selection(ses):
                total, unrated, _exact = self._user_numbers(ses, acct, types, f["exclude"])
                hits += unrated if f["status"] == "unrated" else total
        return {"hits": hits}

    def api_options(self, ses, kind, make="", country=""):
        """Choices for the filter panel: camera makes/models, countries/cities (Immich's suggestions), people, albums, tags."""
        caps = self.caps(ses)
        if kind in ("people", "albums", "tags"):
            if not caps[kind]:
                return {"items": [], "unavailable": True}
        elif not caps["search"]:
            return {"items": [], "unavailable": True}
        suggestion = {"makes": ("camera-make", {}), "models": ("camera-model", {"make": make}),
                      "countries": ("country", {}), "cities": ("city", {"country": country})}
        merged = {}
        for acct in self.selection(ses):
            uid = acct["id"]
            key = (kind, uid, make if kind == "models" else country if kind == "cities" else "")
            with self.lock:
                e = self.options.get(key)
            if e and time.time() - e[0] <= OPTIONS_TTL:
                items = e[1]
            else:
                if kind in suggestion:
                    items = self.b.suggestions(acct, suggestion[kind][0], **suggestion[kind][1])
                else:
                    items = getattr(self.b, kind)(acct)
                with self.lock:
                    self.options[key] = (time.time(), items)
            for it in items:
                if isinstance(it, str):
                    merged.setdefault(it, it)
                else:
                    m = merged.setdefault(it["id"], dict(it, u=[]))
                    m["u"].append(uid)
        out = list(merged.values())
        out.sort(key=(lambda x: x.casefold()) if kind in suggestion else (lambda x: (x["name"].casefold(), x["id"])))
        return {"items": out}

    # --- Progress
    def _foreign_prefixes(self, ses, acct, patterns=()):
        """Path prefixes whose photos must not be counted: those that only hold the session's other accounts' photos (the statistics
        also count partners' photos) or only the account's excluded folders."""
        mine = self.user_folder_list(acct)[1]
        hidden = flt.excluder(list(patterns))
        foreign = [p for p in mine if hidden(p)] if hidden else []
        if foreign:
            mine = [p for p in mine if not hidden(p)]
        if not getattr(self.b, "exact_counts", False):      # the demo backend counts only the user's own photos
            for other in ses.accounts:
                if other["id"] != acct["id"]:
                    foreign.extend(self.user_folder_list(other)[1])
        return exclusive_prefixes(mine, foreign) if foreign else ([], True)

    def _user_numbers(self, ses, acct, types, patterns=()):
        uid = acct["id"]
        key = (uid, types, tuple(sorted(a["id"] for a in ses.accounts if a["id"] != uid)), tuple(patterns))
        with self.lock:
            e = self.stats.get(key)
            if e and time.time() - e[0] <= STATS_TTL:
                return e[1], e[2], e[3]
        prefixes, exact = self._foreign_prefixes(ses, acct, patterns)
        total, unrated = self.b.count(acct, prefixes, types)
        # non-primary stack members do not count; those below a subtracted prefix (e.g. an excluded folder) are already out
        cut = tuple(p.rstrip("/") + "/" for p in prefixes)
        members = [r for folder, r in self._non_primary(acct).values() if not (folder + "/").startswith(cut)]
        total = max(0, total - len(members))
        unrated = max(0, unrated - sum(1 for r in members if r is None))
        with self.lock:
            self.stats[key] = (time.time(), total, unrated, exact)
        return total, unrated, exact

    def _numbers(self, ses):
        total = unrated = 0
        exact = True
        f = self.current_filters(ses)
        types = tuple(flt.types(f))
        for acct in self.selection(ses):
            g, o, x = self._user_numbers(ses, acct, types, f["exclude"])
            total, unrated, exact = total + g, unrated + o, exact and x
        return total, unrated, exact

    def _filtered_numbers(self, ses):
        """Progress within the filtered set, counted from the matches (exact): total / rated for the status choices
        'unrated' and 'all'; for a chosen rating (1-5, rejected) only the number of matching photos."""
        f = self.current_filters(ses)
        hidden = flt.excluder(f["exclude"])
        total = rated = matching = 0
        for acct in self.selection(ses):
            for folder, ids in self.match_rows(acct, f).items():
                if hidden and hidden(folder):
                    continue
                for r in ids.values():
                    total += 1
                    rated += r is not None
                    matching += flt.status_ok(f["status"], r)
        if flt.uses_rating_query(f):
            return {"mode": "filtered", "matching": matching, "total": None, "rated": None}
        return {"mode": "filtered", "matching": matching, "total": total, "rated": rated}

    def _protocol_rows(self, uids):
        """Rows of the rating protocol that belong to these Immich users (the file holds everybody's ratings;
        a session only ever sees its own accounts' rows; rows without a user id are ignored)."""
        out = []
        with self.file_lock:
            try:
                with open(self.csv_path, newline="", encoding="utf-8") as f:
                    for z in csv.reader(f):
                        if len(z) >= 6 and z[5] in uids:
                            out.append(z)
            except OSError:
                pass
        return out

    # --- Trash view (special filter): the photos this app moved to Immich's trash and that are still there, read from the protocol.
    # Immich has no list of its trash that works across versions; the protocol knows every photo that was sent there (id, folder, name,
    # the rating before). A later row for the same photo (restored, gone, rated again) takes it off the list.
    def _trash_items(self, ses):
        """[{id, uid, path, name, date (went to the trash), rating (before), trash, m}] of the selected accounts, newest first."""
        chosen = {a["id"] for a in self.selection(ses)}
        state = {}
        for z in self._protocol_rows(chosen):
            key = (z[5], z[1])
            state.pop(key, None)              # whatever happened later wins; a second trash moves the photo to the end
            if z[4] != "trash":
                continue                      # restored / gone / a rating: not in the trash (any more)
            full = csv_text(z[2])
            path, name = full.rsplit("/", 1) if "/" in full else (full, "")
            try:
                old = int(z[3]) if z[3] != "" else None
            except ValueError:
                old = None
            state[key] = {"id": z[1], "uid": z[5], "path": path, "name": name or z[1][:8], "date": z[0][:19], "rating": old,
                          "trash": True, "m": True}
        return list(reversed(list(state.values())))[:TRASH_MAX]

    def _trash_folders(self, ses):
        """{folder: number of photos in the trash view}."""
        out = {}
        for x in self._trash_items(ses):
            out[x["path"]] = out.get(x["path"], 0) + 1
        return out

    def today(self, ses):
        day = time.strftime("%Y-%m-%d")
        chosen = {a["id"] for a in self.selection(ses)}
        last = {}
        for z in self._protocol_rows({a["id"] for a in ses.accounts}):
            if z[0].startswith(day):
                last[z[1]] = (z[4], z[5])
        return sum(1 for v, u in last.values() if v not in ("", "trash", "restored", "gone") and u in chosen)     # trash rows are no rating

    def api_progress(self, ses):
        out = {"today": self.today(ses), "total": None, "rated": None}
        if self.current_filters(ses)["trash"]:
            out.update(mode="trash", matching=len(self._trash_items(ses)))
            return out
        try:
            if self.search_active(ses):
                out.update(self._filtered_numbers(ses))
            else:
                total, unrated, exact = self._numbers(ses)
                out["total"], out["rated"] = total, total - unrated
                if not exact:
                    out["approx"] = True
        except AppError as e:
            out["error"] = e.text
        return out

    # --- Rating
    def _find(self, ses, aid, path, uid):
        """(uid, image) from the folder cache, looking only at the session's accounts' folders
        (with a known uid only that account's)."""
        mine = {a["id"] for a in ses.accounts}
        with self.lock:
            for (u, p), e in self.folder_cache.items():
                if p == path and u in mine and (uid is None or u == uid):
                    for b in e[1]:
                        if b["id"] == aid:
                            return u, b
        return None, None

    def api_rate(self, ses, d):
        aid = d.get("id")
        path = d.get("path") or ""
        rating = d.get("rating")
        uid = d.get("uid") if isinstance(d.get("uid"), str) else None
        if not isinstance(aid, str) or not UUID_RE.match(aid):
            raise AppError(400, "id missing or invalid", "bad_request")
        if not isinstance(path, str) or len(path) > MAX_PATH:
            raise AppError(400, "path must be a string of at most %d characters" % MAX_PATH, "bad_request")
        if rating is not None and (not isinstance(rating, int) or isinstance(rating, bool) or not 1 <= rating <= 5):
            raise AppError(400, "rating must be 1-5 or null", "bad_request")
        if not ses.account(uid):
            uid = None
        cached_uid, image = self._find(ses, aid, path, uid)
        old = image["rating"] if image else d.get("old")
        if old is not None and (not isinstance(old, int) or isinstance(old, bool) or not 1 <= old <= 5):
            old = None            # the browser's value goes into the protocol: only a real rating is kept
        name = image["name"] if image else ""
        candidates = [ses.account(uid or cached_uid)] if (uid or cached_uid) else list(ses.accounts)
        for k, acct in enumerate(candidates):
            try:
                self.b.set_rating(acct, aid, rating)       # on error: exception, nothing is logged, the browser shows it
                uid = acct["id"]
                break
            except AppError as e:
                if k + 1 >= len(candidates) or e.code not in NO_ACCESS:
                    raise
        with self.lock:
            cached = self.folder_cache.get((uid, path))
            if cached:
                for b in cached[1]:
                    if b["id"] == aid:
                        b["rating"] = rating
            self._adjust_stats(uid, image, lambda st: (st[0], st[1], st[2] - 1 if rating is not None else st[2] + 1, st[3]),
                               (old is None) != (rating is None))
            for (u, _q), m in self.matches.items():
                if u == uid and aid in m[1].get(path, ()):
                    m[1][path][aid] = rating
        self._log_row(aid, path, name, old, rating, uid)
        out = self.api_progress(ses)
        out.update(ok=True, old=old, new=rating, uid=uid)
        return out

    # --- Favorite (Immich's heart): no protocol row, it is no rating
    def api_favorite(self, ses, d):
        aid, path, uid = self._asset_request(ses, d)
        fav = d.get("favorite")
        if not isinstance(fav, bool):
            raise AppError(400, "favorite must be true or false", "bad_request")
        cached_uid, _image = self._find(ses, aid, path, uid)
        uid = self._with_owner_key(ses, uid or cached_uid, lambda acct: self.b.set_favorite(acct, aid, fav))
        with self.lock:
            e = self.folder_cache.get((uid, path))
            for b in (e[1] if e else ()):
                if b["id"] == aid:
                    if fav:
                        b["fav"] = True
                    else:
                        b.pop("fav", None)
        return {"ok": True, "uid": uid, "favorite": fav}

    # --- Trash: move a photo to Immich's trash (needs the optional right asset.delete) and take it out again on undo
    def _asset_request(self, ses, d):
        """(id, path, uid or None) of a trash / restore request, checked."""
        aid, path = d.get("id"), d.get("path") or ""
        if not isinstance(aid, str) or not UUID_RE.match(aid):
            raise AppError(400, "id missing or invalid", "bad_request")
        if not isinstance(path, str) or len(path) > MAX_PATH:
            raise AppError(400, "path must be a string of at most %d characters" % MAX_PATH, "bad_request")
        uid = d.get("uid") if isinstance(d.get("uid"), str) and ses.account(d.get("uid")) else None
        return aid, path, uid

    def _with_owner_key(self, ses, uid, call):
        """Run ``call(acct)`` with the owner's key (the named account, else each account of the session in turn). Returns the uid used."""
        candidates = [ses.account(uid)] if uid else list(ses.accounts)
        for k, acct in enumerate(candidates):
            try:
                call(acct)
                return acct["id"]
            except AppError as e:
                if k + 1 >= len(candidates) or e.code not in NO_ACCESS:
                    raise

    def _log_row(self, aid, path, name, old, new, uid):
        # always "folder/name", also when the name is unknown ("folder/"): api_recent takes the folder from the part before the last "/"
        row = [datetime.now().astimezone().isoformat(timespec="seconds"), aid,
               csv_cell(path + "/" + (name or "")), "" if old is None else old, "" if new is None else new, uid]
        with self.file_lock:
            with open(self.csv_path, "a", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow(row)

    def api_trash(self, ses, d):
        """Move a photo to Immich's trash. It leaves the folder (and the numbers) at once; ``restore`` brings it back."""
        aid, path, uid = self._asset_request(ses, d)
        cached_uid, image = self._find(ses, aid, path, uid)
        uid = uid or cached_uid
        if uid and not self.b.can(ses.account(uid), "asset.delete"):
            raise AppError(403, "The API key lacks the permission asset.delete (needed for the trash)", "no_trash")
        uid = self._with_owner_key(ses, uid, lambda acct: self.b.trash(acct, aid))
        old = image["rating"] if image else None
        with self.lock:
            e = self.folder_cache.get((uid, path))
            if e:
                self.folder_cache[(uid, path)] = (e[0], [b for b in e[1] if b["id"] != aid])
            self._adjust_stats(uid, image, lambda st: (st[0], st[1] - 1, st[2] - (1 if old is None else 0), st[3]))
            for (u, _q), m in self.matches.items():
                if u == uid and aid in m[1].get(path, ()):
                    del m[1][path][aid]
            self._forget_similar(uid)
        self._log_row(aid, path, image["name"] if image else "", old, "trash", uid)
        out = self.api_progress(ses)
        out.update(ok=True, uid=uid, old=old)
        return out

    def api_restore(self, ses, d):
        """Take a photo out of Immich's trash again (undo of the trash button)."""
        aid, path, uid = self._asset_request(ses, d)
        try:
            uid = self._with_owner_key(ses, uid, lambda acct: self.b.restore(acct, aid))
        except AppError as e:
            if d.get("from_trash") is True and uid and e.code in ("immich_400", "immich_404"):
                # from the trash view: Immich does not know the photo (any more): usually deleted for good after its trash delay.
                # The protocol takes it off the list, otherwise it would stay there for ever.
                self._log_row(aid, path, "", "trash", "gone", uid)
                raise AppError(404, "Immich does not know this photo any more (deleted for good?). It is taken off the list.", "trash_gone")
            raise
        with self.lock:
            self.folder_cache.pop((uid, path), None)            # read again from Immich: the photo is back
            self.user_folders.pop(uid, None)                    # (its folder may have been empty meanwhile)
            for key in [k for k in self.stats if k[0] == uid]:
                del self.stats[key]
            for key in [k for k in self.matches if k[0] == uid]:
                del self.matches[key]
            self._forget_similar(uid)
        self._log_row(aid, path, "", "trash", "restored", uid)
        out = self.api_progress(ses)
        out.update(ok=True, uid=uid)
        return out

    def _adjust_stats(self, uid, image, change, needed=True):
        """Keep the cached numbers of the user current after a change of one photo (call with the lock held). If the photo was not in
        the folder cache, its type is unknown: the user's numbers are counted anew instead of guessing."""
        if not needed:
            return
        if not image:
            for key in [k for k in self.stats if k[0] == uid]:
                del self.stats[key]
            return
        kind = "VIDEO" if image.get("video") else "IMAGE"
        for key, st in list(self.stats.items()):
            if key[0] == uid and kind in key[1]:
                self.stats[key] = change(st)

    def _forget_similar(self, uid):
        """Groups of the compare mode may hold a photo that went to / came back from the trash (call with the lock held)."""
        for key in [k for k in self.similar_cache if k[0] == uid]:
            del self.similar_cache[key]

    # --- Compare mode: the photo together with the photos that look like it
    def _similar_ranked(self, acct, aid):
        """Smart search answer for one account (cached per Immich user and photo)."""
        key = (acct["id"], aid)
        with self.lock:
            e = self.similar_cache.get(key)
            if e and time.time() - e[0] <= SIMILAR_TTL:
                return e[1]
        ranked = self.b.similar_ids(acct, aid, SIMILAR_POOL)
        with self.lock:
            self.similar_cache[key] = (time.time(), ranked)
            if len(self.similar_cache) > MAX_SIMILAR_CACHE:
                for old in sorted(self.similar_cache, key=lambda k: self.similar_cache[k][0])[:len(self.similar_cache) - MAX_SIMILAR_CACHE]:
                    del self.similar_cache[old]
        return ranked

    def _clip_group(self, ses, owner, ref, keep=lambda x: True):
        """Photos similar to ``ref`` by smart search AND taken within the time window, most similar first, at most similar_max - 1:
        the owner's own photos, then (if room is left) those of the session's other selected accounts. Raises AppError."""
        try:
            t0 = datetime.fromisoformat(ref["date"])
        except ValueError:
            return []                                   # no capture time: no window to apply
        room = self.similar_max - 1
        out, seen = [], {ref["id"]}
        hidden = self._excluder(ses)
        for k, acct in enumerate([owner] + [a for a in self.selection(ses) if a["id"] != owner["id"]]):
            if len(out) >= room:
                break
            try:
                ranked = self._similar_ranked(acct, ref["id"])
            except AppError as e:
                if k == 0 or e.code == "offline":        # a failing second account only leaves its photos out (usually it just cannot see the photo)
                    raise
                continue
            folders = {}
            for cid, folder, date in ranked:
                if cid in seen or len(out) >= room:
                    continue
                try:
                    if abs((datetime.fromisoformat(date) - t0).total_seconds()) > self.similar_window * 60:
                        continue
                except ValueError:
                    continue
                if hidden and hidden(folder):
                    continue
                if folder not in folders:               # the folder listing has the rating, shape, name and size (and hides stack members)
                    try:
                        folders[folder] = {x["id"]: x for x in self.user_images(acct, folder)}
                    except AppError as e:
                        if e.code == "offline":
                            raise
                        folders[folder] = {}
                rec = folders[folder].get(cid)
                if rec and not rec.get("video") and keep(rec):
                    seen.add(cid)
                    out.append(dict(rec, path=folder, display=self.display(folder)))
        return out

    def _series_group(self, ses, ref, path):
        """Burst fallback: the shots of the folder around ``ref`` that follow each other at most series_gap seconds apart."""
        imgs = [x for x in self.images(ses, path) if not x.get("video")]
        k = next((j for j, x in enumerate(imgs) if x["id"] == ref["id"]), None)
        if k is None:
            return []

        def when(x):
            try:
                return datetime.fromisoformat(x["date"])
            except ValueError:
                return None
        lo = hi = k
        while lo > 0 and self._close(when(imgs[lo - 1]), when(imgs[lo])):
            lo -= 1
        while hi + 1 < len(imgs) and self._close(when(imgs[hi]), when(imgs[hi + 1])):
            hi += 1
        run = list(range(lo, hi + 1))
        if len(run) > self.similar_max:                 # too long: the shots nearest in time to the reference (the reference first)
            t0 = when(imgs[k])
            run.sort(key=lambda j: (j != k, abs((when(imgs[j]) - t0).total_seconds()), abs(j - k)))
            run = run[:self.similar_max]
        return [dict(imgs[j], path=path, display=self.display(path)) for j in run if j != k]

    def _close(self, a, b):
        return a is not None and b is not None and abs((b - a).total_seconds()) <= self.series_gap

    def api_similar(self, ses, aid, path, uid=None):
        """The group for the compare mode: ``{ref, source, window, gap, max, fallback, images}``. The group is the photo itself plus the
        photos Immich's smart search finds similar and that were taken within +- similar_window minutes; without smart search the
        burst of the folder. Every Immich call uses the key of one of the session's accounts, so only its own photos can appear."""
        if not isinstance(aid, str) or not UUID_RE.match(aid):
            raise AppError(400, "id missing or invalid", "bad_request")
        if not isinstance(path, str) or len(path) > MAX_PATH:
            raise AppError(400, "path must be a string of at most %d characters" % MAX_PATH, "bad_request")
        uid = uid if isinstance(uid, str) and ses.account(uid) else None
        ref_uid, ref = self._find(ses, aid, path, uid)
        if not ref:
            for x in self.images(ses, path):
                if x["id"] == aid:
                    ref_uid, ref = x["uid"], x
                    break
        owner = ses.account(ref_uid) if ref else None
        if not ref or ref.get("video") or not owner:
            raise AppError(404, "Photo not found", "not_found")
        mine = dict(ref, path=path, display=self.display(path), ref=True)
        members, source, fallback = None, "clip", None
        f = self.current_filters(ses)
        revision = flt.uses_rating_query(f)             # e.g. only 5 stars: the group holds only photos with such a rating
        keep = (lambda x: flt.status_ok(f["status"], x.get("rating"))) if revision else (lambda x: True)
        if self.caps(ses)["search"]:
            with self.lock:
                off = time.time() - self.clip_off.get(ref_uid, 0) <= CLIP_OFF_TTL
            if not off:
                try:
                    members = self._clip_group(ses, owner, ref, keep)
                except AppError as e:
                    if e.code == "offline":
                        raise
                    with self.lock:
                        first = time.time() - self.clip_off.get(ref_uid, 0) > CLIP_OFF_TTL
                        self.clip_off[ref_uid] = time.time()
                    if first:
                        log("Smart search failed, showing bursts instead:", e.text)
        if members is None:
            members, source, fallback = self._series_group(ses, ref, path), "series", "clip_unavailable"
        members = [x for x in members if keep(x)]      # (the burst fallback is cut by time first, then filtered)
        images = sorted([mine] + members, key=lambda x: (x["date"], x["name"].casefold(), x["id"]))
        return {"ref": aid, "source": source, "window": self.similar_window, "gap": self.series_gap, "max": self.similar_max,
                "fallback": fallback, "images": images}

    def api_recent(self, ses, n=30):
        out = []
        for z in self._protocol_rows({a["id"] for a in ses.accounts})[-n:]:
            full = csv_text(z[2])
            path = full.rsplit("/", 1)[0] if "/" in full else full
            if z[4] in ("restored", "gone"):          # a photo taken out of the trash again (or deleted for good): its trash entry has nothing left to undo
                k = next((j for j in range(len(out) - 1, -1, -1) if out[j]["id"] == z[1] and out[j].get("trash")), None)
                if k is not None:
                    del out[k]
                continue
            if z[4] == "trash":             # undo = take it out of the trash again
                try:
                    out.append({"time": z[0], "id": z[1], "path": path, "uid": z[5], "trash": True, "name": full.rsplit("/", 1)[-1],
                                "old": int(z[3]) if z[3] != "" else None, "new": None})
                except ValueError:
                    pass
                continue
            try:
                out.append({"time": z[0], "id": z[1], "path": path, "uid": z[5],
                            "old": int(z[3]) if z[3] != "" else None, "new": int(z[4]) if z[4] != "" else None})
            except ValueError:
                continue
        return {"recent": out}

    def _candidates(self, ses, uid):
        """The accounts whose key may be used for a photo: the named one, else all accounts of the session (never others)."""
        acct = ses.account(uid) if isinstance(uid, str) else None
        return [acct] if acct else list(ses.accounts)

    def image(self, ses, aid, size, uid=None):
        """Thumbnail/preview with the key of the owner's account (uid from the browser; otherwise try the session's accounts)."""
        if not UUID_RE.match(aid or ""):
            raise AppError(400, "invalid id", "bad_request")
        candidates = self._candidates(ses, uid)
        for k, acct in enumerate(candidates):
            try:
                return self.b.image(acct, aid, size)
            except AppError as e:
                if k + 1 >= len(candidates) or e.code not in NO_ACCESS:
                    raise

    def video(self, ses, aid, uid=None, range_header=None):
        """Streaming answer for a video with the owner's key: (status, headers, response to read from and close)."""
        if not UUID_RE.match(aid or ""):
            raise AppError(400, "invalid id", "bad_request")
        candidates = self._candidates(ses, uid)
        for k, acct in enumerate(candidates):
            try:
                return self.b.video(acct, aid, range_header)
            except AppError as e:
                if k + 1 >= len(candidates) or e.code not in NO_ACCESS:
                    raise

    # --- Position (last folder / image): part of the session
    def api_state(self, ses):
        return dict(ses.state)

    def api_save_state(self, ses, d):
        ses.set_state({"path": str(d.get("path") or "")[:2000], "id": str(d.get("id") or "")[:100], "time": time.strftime("%F %T")})
        return {"ok": True}

    def api_status(self):
        try:
            self.b.ping()
            return {"ok": True, "demo": self.demo, "immich": True}
        except AppError as e:
            return {"ok": True, "demo": self.demo, "immich": False, "error": e.text}
