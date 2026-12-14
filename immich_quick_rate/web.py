"""HTTP layer: routing, sign-in with an Immich API key, sessions, CSRF checks, static files, entry point."""
import argparse
import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import sys
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__
from .auth import COOKIE_NAME, SessionStore, Throttle
from .config import LANGUAGES, Config, ConfigError, load, normalize_base_path, read_env_file
from .core import CONTEXT_SIDE, App, log
from .demo import DEMO_LOGIN_KEYS, DemoBackend
from .i18n import pick_language, strings_for
from .immich import OPTIONAL_PERMISSIONS, REQUIRED_PERMISSIONS, AppError, ImmichBackend

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
# whitelist of files below /static/ -> (content type, cache policy); text types are served as UTF-8
_TEXT = "no-cache"
_ICON = "public, max-age=86400"
STATIC_TYPES = {
    "app.css": ("text/css; charset=utf-8", _TEXT), "login.css": ("text/css; charset=utf-8", _TEXT),
    "i18n.js": ("text/javascript; charset=utf-8", _TEXT), "app.js": ("text/javascript; charset=utf-8", _TEXT),
    "login.js": ("text/javascript; charset=utf-8", _TEXT), "theme.js": ("text/javascript; charset=utf-8", _TEXT),
    "favicon.svg": ("image/svg+xml", _ICON), "favicon-32.png": ("image/png", _ICON),
    "apple-touch-icon.png": ("image/png", _ICON), "favicon.ico": ("image/x-icon", _ICON),
    "icon-192.png": ("image/png", _ICON), "icon-512.png": ("image/png", _ICON),
}
LANG_COOKIE = "immich_quick_rate_lang"
MAX_BODY = 100_000
STATIC_URL_RE = re.compile(r'(src|href)="([^"]*?)/static/([A-Za-z0-9._-]+)"')
IMMUTABLE = "public, max-age=31536000, immutable"       # for files requested with the matching ?v=<hash>
PAGE_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self'; connect-src 'self'; manifest-src 'self'; "
            "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
IMAGE_CSP = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
RANGE_RE = re.compile(r"bytes=\d*-\d*")      # a single simple range is all a browser's video player asks for
STREAM_BLOCK = 64 * 1024


_hashes = {}


def file_version(name):
    """Short hash of a static file's content; pages link it as ?v=<hash> so that browsers reload changed files (icons too)."""
    path = os.path.join(STATIC_DIR, name)
    try:
        st = os.stat(path)
        sig = (st.st_mtime_ns, st.st_size)
        cached = _hashes.get(name)
        if cached and cached[0] == sig:
            return cached[1]
        with open(path, "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()[:10]
        _hashes[name] = (sig, digest)
        return digest
    except OSError:
        return ""


def add_versions(html):
    def one(m):
        name = m.group(3)
        v = file_version(name) if name in STATIC_TYPES else ""
        return f'{m.group(1)}="{m.group(2)}/static/{name}{"?v=" + v if v else ""}"'
    return STATIC_URL_RE.sub(one, html)


def json_for_html(obj):
    """JSON that is safe inside a <script type="application/json"> element."""
    return (json.dumps(obj, ensure_ascii=True).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026"))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ImmichQuickRate"
    sys_version = ""
    timeout = 30           # drop idle/slow connections
    app: App = None
    sessions: SessionStore = None
    throttle: Throttle = None
    cfg: Config = None

    def log_message(self, fmt, *args):
        log(self.client_ip(), fmt % args)

    # --- helpers
    def client_ip(self):
        if self.cfg.trust_proxy:
            # the proxy appends the address it sees, so only the LAST entry is trustworthy; everything before it
            # comes from the client and could be anything (a fresh fake address per attempt would defeat the brake)
            fwd = (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
            try:
                return str(ipaddress.ip_address(fwd))
            except ValueError:
                pass
        return self.client_address[0]

    def is_https(self):
        mode = self.cfg.cookie_secure
        if mode != "auto":
            return mode == "true"
        return (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower() == "https"

    def cookie_path(self):
        return self.cfg.base_path or "/"

    def make_cookie(self, name, value, max_age, http_only=True):
        parts = [f"{name}={value}", f"Path={self.cookie_path()}", f"Max-Age={max_age}", "SameSite=Strict"]
        if http_only:
            parts.append("HttpOnly")
        if self.is_https():
            parts.append("Secure")
        return "; ".join(parts)

    def get_cookie(self, name):
        for chunk in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = chunk.strip().partition("=")
            if k == name:
                return v
        return None

    def send(self, status, body, ctype, headers=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        renew, self._renew_cookie = getattr(self, "_renew_cookie", None), None
        if renew and "Set-Cookie" not in (headers or {}):
            self.send_header("Set-Cookie", renew)
        for item in (headers or {}).items():
            k, v = item
            if isinstance(v, list):
                for x in v:
                    self.send_header(k, x)
            else:
                self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, status, obj, headers=None):
        h = {"Cache-Control": "no-store"}
        h.update(headers or {})
        self.send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", h)

    def redirect(self, location, headers=None):
        h = {"Location": location, "Cache-Control": "no-store"}
        h.update(headers or {})
        self.send(302, b"", "text/plain", h)

    def lang(self):
        return pick_language(self.cfg.lang, self.get_cookie(LANG_COOKIE), self.headers.get("Accept-Language"))

    def page(self, name, headers=None, boot_extra=None):
        lang = self.lang()
        with open(os.path.join(STATIC_DIR, name), encoding="utf-8") as f:
            html = f.read()
        boot = {"base": self.cfg.base_path, "lang": lang, "strings": strings_for(lang), "demo": self.cfg.demo,
                "permissions": list(REQUIRED_PERMISSIONS),
                "optional_permissions": list(OPTIONAL_PERMISSIONS), "immich_public_url": self.cfg.immich_public_url,
                "demo_keys": list(DEMO_LOGIN_KEYS) if self.cfg.demo else []}
        boot.update(boot_extra or {})
        html = html.replace("{{BASE}}", self.cfg.base_path).replace("{{LANG}}", lang).replace("{{BOOT}}", json_for_html(boot))
        html = html.replace("{{VERSION}}", __version__)
        html = add_versions(html)
        h = {"Cache-Control": "no-store", "Content-Security-Policy": PAGE_CSP}
        h.update(headers or {})
        self.send(200, html.encode("utf-8"), "text/html; charset=utf-8", h)

    def manifest(self):
        """Web app manifest: lets phones and desktop browsers install the app (own window, icon on the home screen). It needs the
        base path, so it is built here rather than served as a file. No service worker: the app needs Immich anyway."""
        base = self.cfg.base_path
        icon = lambda size, purpose: {"src": f"{base}/static/icon-{size}.png?v={file_version(f'icon-{size}.png')}",
                                      "sizes": f"{size}x{size}", "type": "image/png", "purpose": purpose}
        m = {"name": "Immich Quick Rate", "short_name": "Quick Rate", "id": base + "/", "start_url": base + "/", "scope": base + "/",
             "display": "standalone", "background_color": "#0a0a0a", "theme_color": "#0a0a0a",
             "icons": [icon(192, "any"), icon(512, "any"), icon(192, "maskable"), icon(512, "maskable")]}
        return self.send(200, json.dumps(m).encode("utf-8"), "application/manifest+json", {"Cache-Control": "no-cache"})

    def static_file(self, name, version=None):
        ctype, cache = STATIC_TYPES[name]
        if version and version == file_version(name):
            cache = IMMUTABLE
        with open(os.path.join(STATIC_DIR, name), "rb") as f:
            body = f.read()
        headers = {"Cache-Control": cache}
        if ctype == "image/svg+xml":
            headers["Content-Security-Policy"] = IMAGE_CSP
        return self.send(200, body, ctype, headers)

    def stream_video(self, ses, aid, uid):
        """Pass a video from Immich through in blocks (never the whole file in memory), including Range / 206 answers."""
        rng = (self.headers.get("Range") or "").strip()
        status, up, resp = self.app.video(ses, aid, uid, rng if RANGE_RE.fullmatch(rng) else None)
        try:
            ctype = up.get("Content-Type", "")
            if not ctype.lower().startswith(("video/", "application/octet-stream")):
                raise AppError(502, "Unexpected content type from Immich", "immich_response")
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", up.get("Accept-Ranges") or "bytes")
            for name in ("Content-Length", "Content-Range"):
                if up.get(name):
                    self.send_header(name, up[name])
            if not up.get("Content-Length"):
                self.close_connection = True               # length unknown: the end of the body is the end of the connection
            self.send_header("Cache-Control", "private, max-age=3600")
            self.send_header("Content-Security-Policy", IMAGE_CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            renew, self._renew_cookie = getattr(self, "_renew_cookie", None), None
            if renew:                                      # the session was just extended: the cookie gets the new lifetime here, too
                self.send_header("Set-Cookie", renew)
            self.end_headers()
            if self.command == "HEAD":
                return
            try:
                while True:
                    block = resp.read(STREAM_BLOCK)
                    if not block:
                        break
                    self.wfile.write(block)
            except (OSError, http.client.HTTPException):
                self.close_connection = True               # the player went away (a new range request follows) or Immich broke off
        finally:
            resp.close()

    def current_session(self):
        raw = self.get_cookie(COOKIE_NAME)
        ses = self.sessions.get(raw)
        if ses is not None and ses.renewed:            # the lifetime was extended: the browser's cookie gets the same new lifetime
            ses.renewed = False
            self._renew_cookie = self.make_cookie(COOKIE_NAME, raw, self.sessions.lifetime)
        return ses

    def check_csrf(self):
        """Writing requests need a JSON body, the custom header (which a cross-site form cannot set) and,
        if the browser sends an Origin, an Origin that matches this host. SameSite=Strict cookies come on top."""
        if (self.headers.get("X-Requested-With") or "") != "immich-quick-rate":
            raise AppError(403, "Missing X-Requested-With header", "csrf")
        if not (self.headers.get("Content-Type") or "").lower().startswith("application/json"):
            raise AppError(403, "Content-Type must be application/json", "csrf")
        origin = self.headers.get("Origin")
        if origin is not None:
            host = urllib.parse.urlsplit(origin).netloc.lower()
            allowed = {(self.headers.get("Host") or "").lower(), (self.headers.get("X-Forwarded-Host") or "").lower()}
            if not host or host not in allowed:
                raise AppError(403, "Origin does not match", "csrf")

    def read_body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY:
            self.close_connection = True
            raise AppError(413, "Request too large", "too_large")
        return self.rfile.read(length) if length else b""

    # --- routing
    def route_path(self, path):
        base = self.cfg.base_path
        if base and (path == base or path.startswith(base + "/")):
            path = path[len(base):]
        return path or "/"

    def process(self, method):
        parts = urllib.parse.urlsplit(self.path)
        path = self.route_path(parts.path)
        query = {k: v[0] for k, v in urllib.parse.parse_qs(parts.query, keep_blank_values=True).items()}
        try:
            body = {}
            if method == "POST":
                raw = self.read_body()
                self.check_csrf()
                try:
                    body = json.loads(raw.decode("utf-8") or "{}")
                except ValueError:
                    raise AppError(400, "Not valid JSON", "bad_request")
                if not isinstance(body, dict):
                    raise AppError(400, "JSON object expected", "bad_request")
            return self.dispatch(method, path, query, body)
        except AppError as e:
            if not (e.status == 404 and path.startswith("/api/image/")):
                log("Error", path, e.status, e.text)
            hdr = {"Retry-After": str(e.extra["retry_after"])} if e.code == "throttled" else None
            return self.send_json(e.status or 500, dict(e.extra, error=e.text, code=e.code), hdr)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception as e:     # never crash; do not leak internals to the client
            log("Unexpected error", path, repr(e))
            try:
                return self.send_json(500, {"error": "Internal error", "code": "internal"})
            except Exception:
                return

    def dispatch(self, method, path, query, body):
        app = self.app
        # --- public
        if method == "GET":
            if path == "/healthz":
                return self.send(200, b"ok", "text/plain; charset=utf-8", {"Cache-Control": "no-store"})
            if path.startswith("/static/") and path[8:] in STATIC_TYPES:
                return self.static_file(path[8:], query.get("v"))
            if path == "/favicon.ico":            # browsers ask for it unasked, also on the login page
                return self.static_file("favicon.ico")
            if path == "/manifest.webmanifest":   # "install app" / "add to home screen": public, like the icons
                return self.manifest()
            if path in ("/", "/index.html", "/login") and query.get("lang") in LANGUAGES:
                return self.redirect((self.cfg.base_path + path) if path != "/" else (self.cfg.base_path or "/"),
                                     {"Set-Cookie": self.make_cookie(LANG_COOKIE, query["lang"], 31536000)})
            if path == "/login":
                if self.current_session():
                    return self.redirect(self.cfg.base_path + "/")
                return self.page("login.html")
        if method == "POST" and path == "/api/login":
            return self.login(body)
        if method == "POST" and path == "/api/logout":
            self.sessions.destroy(self.get_cookie(COOKIE_NAME))        # deletes the session with all its keys
            return self.send_json(200, {"ok": True}, {"Set-Cookie": self.make_cookie(COOKIE_NAME, "", 0)})
        # --- everything else needs a session; its accounts decide what may be seen and changed
        ses = self.current_session()
        if not ses:
            if method == "GET" and path in ("/", "/index.html"):
                return self.redirect(self.cfg.base_path + "/login")
            return self.send_json(401, {"error": "Sign-in required", "code": "unauthorized"})
        if method == "GET":
            if path in ("/", "/index.html"):
                return self.page("index.html")
            if path == "/api/status":
                return self.send_json(200, app.api_status())
            if path == "/api/users":
                return self.send_json(200, app.api_users(ses))
            if path == "/api/folders":
                return self.send_json(200, app.api_folders(ses))
            if path == "/api/images":
                return self.send_json(200, app.api_images(ses, query.get("path", ""), fresh=query.get("fresh", "1") != "0"))
            if path == "/api/next":
                try:
                    maximum = int(query.get("max") or 0)
                except ValueError:
                    raise AppError(400, "max must be a number", "bad_request")
                return self.send_json(200, app.api_next(ses, query.get("from", ""), query.get("incl") == "1", maximum))
            if path == "/api/filters":
                return self.send_json(200, app.api_filters(ses))
            if path == "/api/options":
                kind = query.get("kind", "")
                if kind not in ("makes", "models", "countries", "cities", "people", "albums", "tags"):
                    raise AppError(400, "unknown option list", "bad_request")
                return self.send_json(200, app.api_options(ses, kind, query.get("make", "")[:200], query.get("country", "")[:200]))
            if path.startswith("/api/video/"):
                return self.stream_video(ses, urllib.parse.unquote(path[len("/api/video/"):]), query.get("u"))
            if path == "/api/progress":
                return self.send_json(200, app.api_progress(ses))
            if path == "/api/context":
                try:
                    n = int(query.get("n", CONTEXT_SIDE))
                except ValueError:
                    n = CONTEXT_SIDE
                return self.send_json(200, app.api_context(ses, query.get("path", ""), n))
            if path == "/api/similar":      # read-only: no CSRF header needed
                return self.send_json(200, app.api_similar(ses, query.get("id", ""), query.get("path", ""), query.get("u")))
            if path == "/api/state":
                return self.send_json(200, app.api_state(ses))
            if path == "/api/recent":
                return self.send_json(200, app.api_recent(ses))
            if path.startswith("/api/image/"):
                size = query.get("size", "preview")
                if size not in ("preview", "thumbnail"):
                    raise AppError(400, "size must be preview or thumbnail", "bad_request")
                raw, ctype = app.image(ses, urllib.parse.unquote(path[len("/api/image/"):]), size, query.get("u"))
                if not ctype.lower().startswith(("image/", "application/octet-stream")):
                    raise AppError(502, "Unexpected content type from Immich", "immich_response")
                return self.send(200, raw, ctype, {"Cache-Control": "private, max-age=86400", "Vary": "Cookie",
                                                   "Content-Security-Policy": IMAGE_CSP})
        elif method == "POST":
            if path == "/api/rate":
                return self.send_json(200, app.api_rate(ses, body))
            if path == "/api/favorite":
                return self.send_json(200, app.api_favorite(ses, body))
            if path == "/api/trash":
                return self.send_json(200, app.api_trash(ses, body))
            if path == "/api/restore":
                return self.send_json(200, app.api_restore(ses, body))
            if path == "/api/state":
                return self.send_json(200, app.api_save_state(ses, body))
            if path == "/api/users":
                return self.send_json(200, app.api_set_users(ses, body))
            if path == "/api/accounts":
                return self.add_account(ses, body)
            if path == "/api/accounts/remove":
                return self.send_json(200, app.api_remove_account(ses, body))
            if path == "/api/filters":
                return self.send_json(200, app.api_set_filters(ses, body))
            if path == "/api/count":
                return self.send_json(200, app.api_count(ses, body))
        raise AppError(404, "Not found", "not_found")

    def check_key(self, body):
        """The pasted API key from a sign-in / add-account request, after the throttle (before Immich is asked) -
        or raises. A key that Immich does not know counts as a failed attempt."""
        ip = self.client_ip()
        wait = self.throttle.retry_after(ip)
        if wait:
            raise AppError(429, "Too many attempts", "throttled", retry_after=wait)
        key = body.get("key")
        return ip, key.strip() if isinstance(key, str) else None

    def ask_immich(self, ip, fn):
        try:
            return fn()
        except AppError as e:
            if e.code == "bad_key":
                self.throttle.fail(ip)
                log("Rejected API key from", ip)       # never the key itself
            raise

    def login(self, body):
        ip, key = self.check_key(body)
        acct = self.ask_immich(ip, lambda: self.app.identify_account(key))
        narrowed = self.app.narrow_account(acct) if body.get("narrow") is True else None
        cookie = self.make_cookie(COOKIE_NAME, self.sessions.create([acct]), self.sessions.lifetime)
        # signing in again replaces an older session of this browser (its keys are deleted)
        self.sessions.destroy(self.get_cookie(COOKIE_NAME))
        return self.send_json(200, {"ok": True, "name": acct["name"], "narrowed": narrowed}, {"Set-Cookie": cookie})

    def add_account(self, ses, body):
        ip, key = self.check_key(body)
        acct, narrowed = self.ask_immich(ip, lambda: self.app.add_account(ses, key, body.get("narrow") is True))
        out = self.app.api_users(ses)
        out["added"], out["narrowed"] = acct["id"], narrowed
        return self.send_json(200, out)

    def do_GET(self):
        self.process("GET")

    def do_HEAD(self):
        self.process("GET")

    def do_POST(self):
        self.process("POST")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True
    request_queue_size = 32

    def __init__(self, address, handler):
        if ":" in address[0]:                  # an IPv6 listen address such as :: or ::1
            self.address_family = socket.AF_INET6
        super().__init__(address, handler)


def build_handler(cfg, backend):
    """Handler class wired to an App, SessionStore and Throttle (also used by the tests)."""
    return type("BoundHandler", (Handler,), {
        "app": App(backend, cfg.data_dir, cfg.demo, cfg.strip_prefixes, similar_window=cfg.similar_window_minutes,
                  similar_max=cfg.similar_max, series_gap=cfg.series_gap_seconds),
        "sessions": SessionStore(cfg.data_dir, cfg.session_days),
        "throttle": Throttle(),
        "cfg": cfg,
    })


def healthcheck(config_file=None):
    """Exit code 0 if the local server answers /healthz (used by the Docker HEALTHCHECK)."""
    try:
        src = read_env_file(config_file or os.environ["CONFIG_FILE"]) if (config_file or os.environ.get("CONFIG_FILE")) else {}
        src.update(os.environ)
        host = src.get("HOST") or "127.0.0.1"
        host = {"0.0.0.0": "127.0.0.1", "::": "::1"}.get(host, host)
        host = f"[{host}]" if ":" in host else host            # an IPv6 address in a URL needs brackets
        url = f"http://{host}:{int(src.get('PORT') or 2290)}{normalize_base_path(src.get('BASE_PATH'))}/healthz"
        with urllib.request.urlopen(url, timeout=3) as r:
            return 0 if r.status == 200 and r.read() == b"ok" else 1
    except Exception:
        return 1


def parse_args(argv):
    ap = argparse.ArgumentParser(prog="immich-quick-rate", description="Rate your Immich photos quickly, folder by folder. "
                                 "Configuration is read from environment variables (see README).")
    ap.add_argument("--demo", action="store_true", help="run without Immich, with generated placeholder pictures")
    ap.add_argument("--config", help="optional KEY=VALUE config file (environment variables take precedence)")
    ap.add_argument("--host", help="listen address (env HOST)")
    ap.add_argument("--port", type=int, help="listen port (env PORT)")
    ap.add_argument("--data-dir", help="directory for ratings.csv, sessions.json (env DATA_DIR)")
    ap.add_argument("--healthcheck", action="store_true", help="check that the local server is up and exit")
    ap.add_argument("--version", action="version", version=f"immich-quick-rate {__version__}")
    return ap.parse_args(argv)


def main(argv=None):
    a = parse_args(argv)
    if a.healthcheck:
        return healthcheck(a.config)
    try:
        cfg = load({"demo": a.demo, "config": a.config, "host": a.host, "port": a.port, "data_dir": a.data_dir})
    except ConfigError as e:
        print(f"immich-quick-rate: {e}", file=sys.stderr)
        return 2
    if cfg.demo:
        backend = DemoBackend()
    else:
        backend = ImmichBackend(cfg.immich_url, cfg.verify_tls)
    try:
        for w in backend.connect(cfg.startup_wait, log):
            log("Warning:", w)
    except AppError as e:
        where = f" (IMMICH_URL={cfg.immich_url})" if e.code == "offline" else ""
        print(f"immich-quick-rate: {e.text}{where}", file=sys.stderr)
        return 1
    try:
        os.makedirs(cfg.data_dir, exist_ok=True)
        probe = os.path.join(cfg.data_dir, ".write-test")
        with open(probe, "w") as f:
            f.write("ok")
        os.remove(probe)
    except OSError as e:
        print(f"immich-quick-rate: DATA_DIR {cfg.data_dir!r} is not writable: {e}", file=sys.stderr)
        return 1
    Handler_ = build_handler(cfg, backend)
    srv = Server((cfg.host, cfg.port), Handler_)
    log(f"Immich Quick Rate {__version__} listening on {cfg.host}:{cfg.port}{cfg.base_path or ''} "
        f"({'demo mode' if cfg.demo else cfg.immich_url}); data in {os.path.abspath(cfg.data_dir)}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0
