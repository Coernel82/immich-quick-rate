"""Sessions and the brake against key guessing.

Every user signs in with his own Immich API key. The key never leaves the server: it is kept in a session record
(``sessions.json`` in the data directory, mode 0600). The browser only gets a cookie with a random session id,
signed with a server secret (``session.key``). The record also holds what used to be global state: which of the
session's accounts are selected, the filter criteria and the last position.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from collections import deque

COOKIE_NAME = "immich_quick_rate_session"
MAX_ACCOUNTS = 8              # Immich accounts (API keys) per session
STATE_SAVE_EVERY = 5          # seconds between writes of the position while browsing within a folder
RENEW_AFTER = 86400            # a used session is extended at most once a day
MAX_SESSIONS = 500            # sessions kept in total; the oldest go first
# An Immich API key is printable ASCII without blanks. Anything else is refused before it is used in a header
# (so a malformed value can never end up in an exception text or a log line).
KEY_RE = re.compile(r"[\x21-\x7e]{8,512}")


def valid_key_format(key):
    return isinstance(key, str) and KEY_RE.fullmatch(key) is not None


class Session:
    """One signed-in browser. ``accounts`` is a list of ``{"id", "name", "key", "perms"}`` (perms: list or None);
    it is replaced, never changed in place, so a request can keep working with the list it started with."""

    def __init__(self, store, sid, data):
        self._store = store
        self.sid = sid                                # sha256 of the cookie's session id
        self.created = data.get("created", 0)
        self.expires = data.get("expires", 0)
        self.accounts = [dict(a) for a in data.get("accounts") or []]
        self.selected = data.get("selected")          # list of user ids, None = all accounts
        self.filters = data.get("filters")            # criteria dict (see filters.py) or None
        self.state = data.get("state") if isinstance(data.get("state"), dict) else {}
        self._state_saved = 0.0
        self.renewed = False                          # set when the lifetime was just extended (the cookie is renewed, too)

    def as_dict(self):
        return {"created": self.created, "expires": self.expires, "accounts": self.accounts, "selected": self.selected,
                "filters": self.filters, "state": self.state}

    def account(self, uid):
        return next((a for a in self.accounts if a["id"] == uid), None)

    def add_account(self, acct):
        """False if this Immich user is already part of the session; ValueError if there are too many accounts."""
        with self._store.lock:
            if self.account(acct["id"]):
                return False
            if len(self.accounts) >= MAX_ACCOUNTS:
                raise ValueError("too many accounts")
            self.accounts = self.accounts + [dict(acct)]
            self._store._save()
            return True

    def remove_account(self, uid):
        with self._store.lock:
            self.accounts = [a for a in self.accounts if a["id"] != uid]
            if isinstance(self.selected, list):
                self.selected = [i for i in self.selected if i != uid] or None
            self._store._save()

    def update(self, **fields):
        """Set selected / filters / state and write the record."""
        with self._store.lock:
            for k, v in fields.items():
                setattr(self, k, v)
            self._store._save()


    def set_state(self, state):
        """Remember the last folder / image. Navigation is frequent: the file is rewritten when the folder changes or
        every few seconds, not for every photo."""
        with self._store.lock:
            folder_changed = state.get("path") != self.state.get("path")
            self.state = state
            now = time.time()
            if folder_changed or now - self._state_saved > STATE_SAVE_EVERY:
                self._state_saved = now
                self._store._save()


class SessionStore:
    """Sessions in memory, mirrored to ``sessions.json`` (atomic write, mode 0600) so that they survive restarts."""

    def __init__(self, data_dir, session_days=365):
        self.lifetime = session_days * 86400
        self.dir = data_dir
        self.path = os.path.join(data_dir, "sessions.json")
        self.lock = threading.RLock()
        self._sessions = {}
        self._secret = self._load_secret()
        self._load()

    # --- secret for the cookie signature
    def _load_secret(self):
        path = os.path.join(self.dir, "session.key")
        try:
            with open(path, "rb") as f:
                key = f.read()
            if len(key) >= 32:
                return key
        except OSError:
            pass
        key = secrets.token_bytes(32)
        try:
            os.makedirs(self.dir, exist_ok=True)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(key)
        except OSError:
            pass            # read-only data dir: sessions then last only until the next restart
        return key

    # --- persistence
    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                raw = json.load(f)
            items = raw.get("sessions") if isinstance(raw, dict) else None
        except (OSError, ValueError):
            items = None
        for sid, data in (items or {}).items():
            if isinstance(data, dict) and isinstance(data.get("accounts"), list):
                self._sessions[sid] = Session(self, sid, data)
        with self.lock:
            self._purge(save=True)

    def _save(self):
        tmp = self.path + ".tmp"
        doc = {"version": 1, "sessions": {sid: s.as_dict() for sid, s in self._sessions.items()}}
        try:
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(doc, f)
            os.replace(tmp, self.path)
        except OSError:
            pass            # not writable: the sessions stay valid until the next restart

    def _purge(self, save=False, now=None):
        now = now or time.time()
        changed = False
        for sid in [k for k, s in self._sessions.items() if s.expires <= now or not s.accounts]:
            del self._sessions[sid]
            changed = True
        extra = len(self._sessions) - MAX_SESSIONS
        if extra > 0:
            for sid in sorted(self._sessions, key=lambda k: self._sessions[k].created)[:extra]:
                del self._sessions[sid]
            changed = True
        if changed and save:
            self._save()

    # --- cookie value <-> session
    def _sign(self, raw_id):
        return hmac.new(self._secret, raw_id.encode("ascii"), hashlib.sha256).hexdigest()

    @staticmethod
    def _hash(raw_id):
        return hashlib.sha256(raw_id.encode("ascii")).hexdigest()

    def create(self, accounts, now=None):
        """A new session (always a fresh id) for these accounts; returns the cookie value."""
        raw = secrets.token_urlsafe(32)
        now = now or time.time()
        with self.lock:
            self._purge(now=now)
            self._sessions[self._hash(raw)] = Session(self, self._hash(raw), {
                "created": now, "expires": now + self.lifetime, "accounts": accounts})
            self._purge(now=now)
            self._save()
        return f"v2.{raw}.{self._sign(raw)}"

    def _split(self, cookie):
        try:
            version, raw, sig = (cookie or "").split(".")
            raw.encode("ascii")
        except (ValueError, UnicodeEncodeError):
            return None
        if version != "v2" or not raw or not hmac.compare_digest(sig, self._sign(raw)):
            return None
        return raw

    def get(self, cookie, now=None):
        raw = self._split(cookie)
        if raw is None:
            return None
        with self.lock:
            s = self._sessions.get(self._hash(raw))
            if s is None:
                return None
            if s.expires <= (now or time.time()):
                del self._sessions[s.sid]
                self._save()
                return None
            now = now or time.time()
            # in use: the lifetime starts anew, so an active browser is never signed out (a one-day lifetime is renewed after half a day)
            if s.expires - now < self.lifetime - min(RENEW_AFTER, self.lifetime // 2):
                s.expires = now + self.lifetime
                s.renewed = True
                self._save()
            return s

    def destroy(self, cookie):
        """Logout: the session and with it all API keys of its accounts are deleted."""
        raw = self._split(cookie)
        if raw is None:
            return
        with self.lock:
            if self._sessions.pop(self._hash(raw), None) is not None:
                self._save()

    def count(self):
        with self.lock:
            return len(self._sessions)


class Throttle:
    """Allow ``limit`` failed sign-ins per client within ``window`` seconds; then answer 429 until it passes."""

    def __init__(self, limit=5, window=600, max_clients=10000):
        self.limit, self.window, self.max_clients = limit, window, max_clients
        self._fails = {}
        self._lock = threading.Lock()

    def _prune(self, client, now):
        q = self._fails.get(client)
        while q and q[0] <= now - self.window:
            q.popleft()
        if q is not None and not q:
            del self._fails[client]
            return None
        return q

    def retry_after(self, client, now=None):
        """Seconds the client must wait (0 = may try)."""
        now = now or time.time()
        with self._lock:
            q = self._prune(client, now)
            if q and len(q) >= self.limit:
                return int(q[0] + self.window - now) + 1
        return 0

    def fail(self, client, now=None):
        now = now or time.time()
        with self._lock:
            if client not in self._fails and len(self._fails) >= self.max_clients:
                self._fails.pop(next(iter(self._fails)))
            self._fails.setdefault(client, deque()).append(now)

    def success(self, client):
        with self._lock:
            self._fails.pop(client, None)
