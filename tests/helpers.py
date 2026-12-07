"""Shared test helpers: start the app in-process on a free port and talk to it with http.client."""
import http.client
import json
import tempfile
import threading

from immich_quick_rate.config import Config
from immich_quick_rate.demo import DemoBackend
from immich_quick_rate.web import Server, build_handler

JSON = {"Content-Type": "application/json", "X-Requested-With": "immich-quick-rate"}
BOTH = ("demo-alex", "demo-sam")


class Client:
    """One browser: its own cookie jar."""

    def __init__(self, port):
        self.port = port
        self.cookie = None

    def request(self, method, path, body=None, headers=None, cookie=True):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = dict(headers or {})
        if cookie and self.cookie:
            h["Cookie"] = self.cookie
        data = None
        if body is not None:
            data = body if isinstance(body, (bytes, str)) else json.dumps(body)
        conn.request(method, path, body=data, headers=h)
        r = conn.getresponse()
        raw = r.read()
        conn.close()
        return r, raw

    def get_json(self, path, **kw):
        r, raw = self.request("GET", path, **kw)
        return r.status, json.loads(raw.decode("utf-8")) if raw else None

    def post_json(self, path, body, headers=None, **kw):
        r, raw = self.request("POST", path, body, dict(JSON, **(headers or {})), **kw)
        return r.status, json.loads(raw.decode("utf-8")) if raw else None

    def login(self, key="demo-alex", also=("demo-sam",)):
        """Sign in with ``key`` (a raw response is returned); on success the further keys are added as accounts
        (default: Alex and Sam in one session, like the household case)."""
        r, raw = self.request("POST", "/api/login", {"key": key}, JSON, cookie=False)
        if r.status == 200:
            self.cookie = r.getheader("Set-Cookie").split(";")[0]
            for k in also:
                status, body = self.post_json("/api/accounts", {"key": k})
                assert status == 200, (k, status, body)
        return r, raw


class RunningApp(Client):
    def __init__(self, backend=None, **cfg_overrides):
        self.tmp = tempfile.TemporaryDirectory()
        fields = dict(demo=True, data_dir=self.tmp.name, host="127.0.0.1", port=0)
        fields.update(cfg_overrides)
        self.cfg = Config(**fields)
        self.handler = build_handler(self.cfg, backend or DemoBackend())
        self.server = Server(("127.0.0.1", 0), self.handler)
        super().__init__(self.server.server_address[1])
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()

    def client(self):
        return Client(self.port)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()
