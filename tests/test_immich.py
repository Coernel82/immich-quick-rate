"""ImmichBackend against a tiny fake Immich server (no real Immich needed)."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from immich_quick_rate.immich import OPTIONAL_PERMISSIONS, REQUIRED_PERMISSIONS, AppError, ImmichBackend
from tests.helpers import JSON, RunningApp

U1, U2 = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
A1, A2 = "aaaaaaaa-0000-4000-8000-000000000001", "aaaaaaaa-0000-4000-8000-000000000002"
ALL = list(REQUIRED_PERMISSIONS)
NARROWED = ALL + list(OPTIONAL_PERMISSIONS)       # what a key with "all" is reduced to


class FakeImmich(BaseHTTPRequestHandler):
    keys = {}          # token -> {"id", "name", "perms"}
    assets = {}        # id -> {"owner", "rating"}
    calls = []
    searches = []
    smart = []         # bodies of /search/smart requests
    ranges = []
    hits = 5
    stacks = []        # answer of GET /stacks
    refuse_narrow = False
    version = {"major": 3, "minor": 4, "patch": 2}
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def reply(self, status, obj):
        raw = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def handle_any(self, method):
        u = urlsplit(self.path)
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n)) if n else None
        token = self.headers.get("x-api-key")
        FakeImmich.calls.append((method, u.path, token))
        if u.path == "/api/server/ping":
            return self.reply(200, {"res": "pong"})
        if u.path == "/api/server/version":
            return self.reply(200, FakeImmich.version)
        k = self.keys.get(token)
        if not k:
            return self.reply(401, {"message": "Invalid API key"})

        def need(p):
            if "all" in k["perms"] or p in k["perms"]:
                return True
            self.reply(403, {"message": f"Missing required permission: {p}"})
            return False
        if u.path == "/api/users/me":
            return need("user.read") and self.reply(200, {"id": k["id"], "name": k["name"], "email": "x@example.org"})
        if u.path == "/api/api-keys/k" and method == "PUT":
            if FakeImmich.refuse_narrow:
                return self.reply(403, {"message": "Missing required permission: apiKey.update"})
            if not need("apiKey.update"):
                return
            k["perms"] = body["permissions"]
            return self.reply(200, {"id": "k", "name": body.get("name"), "permissions": k["perms"]})
        if u.path == "/api/api-keys/me":
            return self.reply(200, {"id": "k", "name": "t", "permissions": k["perms"]})
        if u.path == "/api/view/folder/unique-paths":
            return need("folder.read") and self.reply(200, [f"/lib/{k['name']}"])
        if u.path == "/api/view/folder":
            if not need("folder.read"):
                return
            return self.reply(200, [{"id": i, "type": "IMAGE", "originalFileName": i[-1] + ".jpg", "ownerId": a["owner"],
                                     "localDateTime": "2020-01-01T10:00:00.000Z", "exifInfo": {"rating": a["rating"]}}
                                    for i, a in self.assets.items() if a["owner"] == k["id"] and not a.get("trashed")])
        if u.path in ("/api/assets", "/api/trash/restore/assets"):
            if not need("asset.delete"):
                return
            trashed = method == "DELETE"
            if trashed and body.get("force") is not False:
                return self.reply(400, {"message": "the test only expects force: false"})
            for i in body["ids"]:
                a = self.assets.get(i)
                if not a or a["owner"] != k["id"]:
                    return self.reply(400, {"message": "Not found or no asset.delete access"})
                a["trashed"] = trashed
            return self.reply(204, {}) if trashed else self.reply(200, {"count": len(body["ids"])})
        if u.path == "/api/stacks":
            return need("stack.read") and self.reply(200, FakeImmich.stacks)
        if u.path.startswith("/api/assets/") and method == "PUT":
            if not need("asset.update"):
                return
            a = self.assets.get(u.path.rsplit("/", 1)[1])
            if not a or a["owner"] != k["id"]:
                return self.reply(400, {"message": "Not found or no asset.update access"})
            for k_ in ("rating", "isFavorite"):
                if k_ in body:
                    a[k_] = body[k_]
            return self.reply(200, {})
        if u.path.endswith("/video/playback"):
            if not need("asset.view"):
                return
            a = self.assets.get(u.path.split("/")[-3])
            if not a or a["owner"] != k["id"]:
                return self.reply(400, {"message": "Not found or no asset.view access"})
            FakeImmich.ranges.append(self.headers.get("Range"))
            data = bytes(range(256)) * 40                          # 10 240 bytes
            start, end, status = 0, len(data) - 1, 200
            if (self.headers.get("Range") or "").startswith("bytes="):
                lo, _, hi = self.headers["Range"][6:].partition("-")
                start, end, status = int(lo), int(hi or len(data) - 1), 206
            self.send_response(status)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{len(data)}")
            self.end_headers()
            self.wfile.write(data[start:end + 1])
            return
        if u.path.endswith("/thumbnail"):
            if not need("asset.view"):
                return
            raw = b"\x89PNG-fake"
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        if u.path == "/api/search/metadata":
            if not need("asset.read"):
                return
            FakeImmich.searches.append(body)
            start = int(__import__("base64").b64decode(body["cursor"]).decode()) if body.get("cursor") else 0
            size = body["size"]
            everything = [{"id": f"s{n:07d}-0000-4000-8000-000000000000", "ownerId": U2 if n % 5 == 4 else k["id"], "type": "IMAGE",
                           "originalPath": f"/lib/f{n % 3}/x{n}.jpg", "exifInfo": {"rating": n % 4 or None}} for n in range(FakeImmich.hits)]
            page = everything[start:start + size]
            nxt = __import__("base64").b64encode(str(start + size).encode()).decode() if start + size < len(everything) else None
            return self.reply(200, {"albums": {}, "assets": {"items": page, "count": len(page), "total": len(page), "nextCursor": nxt}})
        if u.path == "/api/search/smart":
            if not need("asset.read"):
                return
            FakeImmich.smart.append(body)
            mk = lambda n, owner, kind, path: {"id": f"c{n:07d}-0000-4000-8000-000000000000", "ownerId": owner, "type": kind, "originalPath": path,
                                              "localDateTime": "2024-05-01T10:00:0%d.000Z" % n}
            return self.reply(200, {"albums": {}, "assets": {"items": [
                mk(1, k["id"], "IMAGE", "/lib/a/b/x1.jpg"), mk(2, U2, "IMAGE", "/lib/a/b/x2.jpg"), mk(3, k["id"], "VIDEO", "/lib/a/b/x3.mp4"),
                mk(4, k["id"], "IMAGE", "/lib/c/x4.jpg"), mk(5, k["id"], "IMAGE", "x5.jpg")], "count": 5, "total": 5, "nextCursor": None}})
        if u.path == "/api/search/suggestions":
            if not need("asset.read"):
                return
            return self.reply(200, ["B", "a", ""] if parse_qs(u.query)["type"] == ["camera-make"] else [])
        if u.path == "/api/people":
            return need("person.read") and self.reply(200, {"people": [{"id": "p1", "name": "Ann"}, {"id": "p2", "name": ""}], "hasNextPage": False})
        if u.path == "/api/albums":
            return need("album.read") and self.reply(200, [{"id": "al1", "albumName": "Trip", "assetCount": 3}])
        if u.path == "/api/tags":
            return need("tag.read") and self.reply(200, [{"id": "t1", "name": "b", "value": "a/b"}])
        if u.path == "/api/search/statistics":
            if not need("asset.statistics"):
                return
            mine = [a for a in self.assets.values() if a["owner"] == k["id"]]
            if "rating" in json.dumps(body):
                mine = [a for a in mine if a["rating"] is None]
            return self.reply(200, {"total": len(mine)})
        self.reply(404, {"message": "nope"})

    def do_GET(self):
        self.handle_any("GET")

    def do_PUT(self):
        self.handle_any("PUT")

    def do_POST(self):
        self.handle_any("POST")

    def do_DELETE(self):
        self.handle_any("DELETE")


def acct(token, uid, name):
    return {"id": uid, "name": name, "key": token, "perms": None}


AL, SA = acct("tok-alex-key", U1, "Alex"), acct("tok-sam-key", U2, "Sam")


class ImmichTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeImmich)
        threading.Thread(target=cls.srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/api"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        FakeImmich.keys = {"tok-alex-key": {"id": U1, "name": "Alex", "perms": ALL},
                           "tok-sam-key": {"id": U2, "name": "Sam", "perms": ALL}}
        FakeImmich.assets = {A1: {"owner": U1, "rating": None}, A2: {"owner": U2, "rating": 3}}
        FakeImmich.calls = []
        FakeImmich.searches = []
        FakeImmich.smart = []
        FakeImmich.ranges = []
        FakeImmich.hits = 5
        FakeImmich.stacks = []
        FakeImmich.refuse_narrow = False
        FakeImmich.version = {"major": 3, "minor": 4, "patch": 2}

    def backend(self):
        b = ImmichBackend(self.url)
        b.connect(wait=0)
        return b

    def app(self):
        app = RunningApp(backend=self.backend(), demo=False)
        self.addCleanup(app.close)
        return app

    def tokens_seen(self, since=0):
        return {c[2] for c in FakeImmich.calls[since:] if c[2]}

    # --- identify: the sign-in check of a pasted key
    def test_connect_reads_the_version_and_needs_no_keys(self):
        b = self.backend()
        self.assertEqual(b.version, (3, 4, 2))
        self.assertEqual(self.tokens_seen(), set())

    def test_identify_ok(self):
        self.assertEqual(self.backend().identify("tok-alex-key"), {"id": U1, "name": "Alex", "perms": ALL})

    def test_identify_accepts_all_permission(self):
        FakeImmich.keys["tok-alex-key"]["perms"] = ["all"]
        self.assertEqual(self.backend().identify("tok-alex-key")["perms"], ["all"])

    def test_missing_permissions_are_named(self):
        FakeImmich.keys["tok-alex-key"]["perms"] = [p for p in ALL if p not in ("asset.update", "tag.read")]
        with self.assertRaises(AppError) as cm:
            self.backend().identify("tok-alex-key")
        self.assertEqual((cm.exception.status, cm.exception.code), (403, "missing_permissions"))
        self.assertEqual(cm.exception.extra["missing"], ["asset.update", "tag.read"])
        self.assertNotIn("tok-alex-key", cm.exception.text)

    def test_missing_user_read_is_named_even_though_users_me_fails(self):
        FakeImmich.keys["tok-sam-key"]["perms"] = [p for p in ALL if p != "user.read"]
        with self.assertRaises(AppError) as cm:
            self.backend().identify("tok-sam-key")
        self.assertEqual(cm.exception.extra["missing"], ["user.read"])

    def test_unknown_key(self):
        with self.assertRaises(AppError) as cm:
            self.backend().identify("tok-unknown-key")
        self.assertEqual((cm.exception.status, cm.exception.code), (401, "bad_key"))

    def test_malformed_keys_never_reach_immich(self):
        b = self.backend()
        for bad in ("", "short", "with blank inside", "new\nline-key", "\u00e4\u00f6\u00fc-umlaut-key", None, 5):
            with self.assertRaises(AppError) as cm:
                b.identify(bad)
            self.assertEqual(cm.exception.code, "bad_key")
        self.assertEqual([c for c in FakeImmich.calls if c[1] not in ("/api/server/ping", "/api/server/version")], [])

    def test_unreachable_immich(self):
        b = ImmichBackend("http://127.0.0.1:9/api")
        with self.assertRaises(AppError) as cm:
            b.connect(wait=0)
        self.assertEqual(cm.exception.code, "offline")
        with self.assertRaises(AppError) as cm:
            b.identify("tok-alex-key")
        self.assertEqual((cm.exception.status, cm.exception.code), (503, "offline"))

    def test_without_api_keys_me_the_key_is_accepted_when_users_me_works(self):
        orig = FakeImmich.handle_any

        def no_me(self_, method):
            if self_.path.startswith("/api/api-keys/me"):
                return self_.reply(404, {"message": "Cannot GET"})
            return orig(self_, method)
        FakeImmich.handle_any = no_me
        try:
            got = self.backend().identify("tok-alex-key")
        finally:
            FakeImmich.handle_any = orig
        self.assertEqual((got["id"], got["perms"]), (U1, None))            # rights unknown: refusals are reported when used

    # --- the app on top of it: sessions with one or two accounts
    def test_sign_in_and_add_account_end_to_end(self):
        app = self.app()
        r, raw = app.login("tok-alex-key", also=())
        self.assertEqual(r.status, 200)
        _, users = app.get_json("/api/users")
        self.assertEqual([u["name"] for u in users["users"]], ["Alex"])
        status, body = app.post_json("/api/accounts", {"key": "tok-sam-key"})
        self.assertEqual([u["name"] for u in body["users"]], ["Alex", "Sam"])
        status, body = app.post_json("/api/accounts", {"key": "tok-sam-key"})
        self.assertEqual((status, body["code"]), (409, "duplicate_account"))
        FakeImmich.keys["tok-limited"] = {"id": "33333333-3333-4333-8333-333333333333", "name": "L", "perms": ["user.read"]}
        status, body = app.post_json("/api/accounts", {"key": "tok-limited"})
        self.assertEqual((status, body["code"]), (403, "missing_permissions"))
        status, body = app.post_json("/api/accounts", {"key": "tok-bogus-key"})
        self.assertEqual((status, body["code"]), (401, "bad_key"))
        status, body = app.post_json("/api/accounts/remove", {"id": U2})
        self.assertEqual([u["name"] for u in body["users"]], ["Alex"])
        status, body = app.post_json("/api/accounts/remove", {"id": U1})
        self.assertEqual((status, body["code"]), (400, "last_account"))
        self.assertEqual(app.post_json("/api/accounts/remove", {"id": "nobody"})[0], 400)

    # --- "Remove the rights the app does not need": a key with every right is reduced to the required ones
    def test_sign_in_with_narrow_reduces_a_key_that_has_all_rights(self):
        FakeImmich.keys["tok-alex-key"]["perms"] = ["all"]
        app = self.app()
        r, raw = app.request("POST", "/api/login", {"key": "tok-alex-key", "narrow": True}, JSON, cookie=False)
        self.assertEqual((r.status, json.loads(raw)["narrowed"]), (200, "ok"))
        self.assertEqual(FakeImmich.keys["tok-alex-key"]["perms"], NARROWED)             # the required and the optional ones, nothing more
        self.assertIn(("PUT", "/api/api-keys/k", "tok-alex-key"), FakeImmich.calls)      # made with the key itself

    def test_without_the_choice_a_key_is_never_changed(self):
        FakeImmich.keys["tok-alex-key"]["perms"] = ["all"]
        app = self.app()
        r, raw = app.request("POST", "/api/login", {"key": "tok-alex-key"}, JSON, cookie=False)
        self.assertEqual((r.status, json.loads(raw)["narrowed"]), (200, None))
        self.assertEqual(FakeImmich.keys["tok-alex-key"]["perms"], ["all"])
        self.assertFalse([c for c in FakeImmich.calls if c[0] == "PUT" and "api-keys" in c[1]])

    def test_a_key_with_the_listed_rights_is_left_alone_even_if_narrow_is_ticked(self):
        app = self.app()
        r, raw = app.request("POST", "/api/login", {"key": "tok-alex-key", "narrow": True}, JSON, cookie=False)
        self.assertEqual(json.loads(raw)["narrowed"], None)
        self.assertFalse([c for c in FakeImmich.calls if c[0] == "PUT" and "api-keys" in c[1]])

    def test_if_immich_refuses_the_sign_in_goes_on_and_says_so(self):
        FakeImmich.keys["tok-alex-key"]["perms"] = ["all"]
        FakeImmich.refuse_narrow = True
        app = self.app()
        r, raw = app.request("POST", "/api/login", {"key": "tok-alex-key", "narrow": True}, JSON, cookie=False)
        self.assertEqual((r.status, json.loads(raw)["narrowed"]), (200, "failed"))
        self.assertNotIn("tok-alex-key", raw.decode())
        self.assertEqual(FakeImmich.keys["tok-alex-key"]["perms"], ["all"])

    def test_add_account_can_reduce_the_key_too_but_not_a_duplicate(self):
        app = self.app()
        app.login("tok-alex-key", also=())
        FakeImmich.keys["tok-sam-key"]["perms"] = ["all"]
        status, body = app.post_json("/api/accounts", {"key": "tok-sam-key", "narrow": True})
        self.assertEqual((status, body["narrowed"]), (200, "ok"))
        self.assertEqual(FakeImmich.keys["tok-sam-key"]["perms"], NARROWED)
        FakeImmich.keys["tok-sam-key"]["perms"] = ["all"]
        status, body = app.post_json("/api/accounts", {"key": "tok-sam-key", "narrow": True})
        self.assertEqual((status, body["code"]), (409, "duplicate_account"))
        self.assertEqual(FakeImmich.keys["tok-sam-key"]["perms"], ["all"])               # a duplicate's key is not touched

    def test_favorite_with_the_owners_key(self):
        app = self.app()
        app.login("tok-alex-key", also=("tok-sam-key",))
        FakeImmich.calls.clear()
        status, r = app.post_json("/api/favorite", {"id": A2, "uid": U2, "path": "/lib/Sam", "favorite": True})
        self.assertEqual((status, r["favorite"]), (200, True))
        self.assertEqual([c for c in FakeImmich.calls if c[0] == "PUT"], [("PUT", "/api/assets/" + A2, "tok-sam-key")])
        self.assertIs(FakeImmich.assets[A2]["isFavorite"], True)
        self.assertEqual(FakeImmich.assets[A2]["rating"], 3)            # the rating is left alone

    # --- Trash (optional right asset.delete)
    def test_trash_with_the_owners_key_and_restore_on_undo(self):
        FakeImmich.keys["tok-sam-key"]["perms"] = NARROWED
        app = self.app()
        app.login("tok-alex-key", also=("tok-sam-key",))
        _, f = app.get_json("/api/filters")
        self.assertEqual(f["caps"]["trash"], [U2])                    # only Sam's key may use the trash
        app.get_json("/api/images?path=" + "/lib/Sam")
        FakeImmich.calls.clear()
        status, r = app.post_json("/api/trash", {"id": A2, "uid": U2, "path": "/lib/Sam"})
        self.assertEqual((status, r["ok"], r["uid"], r["old"]), (200, True, U2, 3))
        self.assertEqual([c for c in FakeImmich.calls if c[0] == "DELETE"], [("DELETE", "/api/assets", "tok-sam-key")])
        self.assertTrue(FakeImmich.assets[A2]["trashed"])
        _, imgs = app.get_json("/api/images?path=" + "/lib/Sam")
        self.assertEqual(imgs["images"], [])                              # gone from the folder at once
        _, rec = app.get_json("/api/recent")
        self.assertEqual((rec["recent"][-1]["id"], rec["recent"][-1]["trash"], rec["recent"][-1]["old"]), (A2, True, 3))
        status, r = app.post_json("/api/restore", {"id": A2, "uid": U2, "path": "/lib/Sam"})
        self.assertEqual((status, r["ok"]), (200, True))
        self.assertFalse(FakeImmich.assets[A2]["trashed"])
        _, imgs = app.get_json("/api/images?path=" + "/lib/Sam")
        self.assertEqual([x["id"] for x in imgs["images"]], [A2])
        _, rec = app.get_json("/api/recent")
        self.assertFalse(any(x.get("trash") for x in rec["recent"]))    # restored: nothing left to undo

    def test_trash_is_refused_without_asset_delete(self):
        app = self.app()
        app.login("tok-alex-key", also=())
        app.get_json("/api/images?path=" + "/lib/Alex")
        status, r = app.post_json("/api/trash", {"id": A1, "uid": U1, "path": "/lib/Alex"})
        self.assertEqual((status, r["code"]), (403, "no_trash"))
        self.assertFalse(FakeImmich.assets[A1].get("trashed"))
        self.assertFalse([c for c in FakeImmich.calls if c[0] == "DELETE"])

    def test_the_owners_key_is_used_for_each_rating(self):
        app = self.app()
        app.login("tok-alex-key", also=("tok-sam-key",))
        FakeImmich.calls.clear()
        status, r = app.post_json("/api/rate", {"id": A1, "uid": U1, "path": "/lib/Alex", "rating": 4})
        self.assertEqual((status, r["new"]), (200, 4))
        self.assertEqual(FakeImmich.assets[A1]["rating"], 4)
        self.assertEqual([c[2] for c in FakeImmich.calls if c[0] == "PUT"], ["tok-alex-key"])      # the owner's key, not Sam's
        # unknown owner -> the session's keys are tried in turn, Sam's key wins for Sam's photo
        status, r = app.post_json("/api/rate", {"id": A2, "path": "/lib/Sam", "rating": 5})
        self.assertEqual((status, r["uid"]), (200, U2))
        self.assertEqual(FakeImmich.assets[A2]["rating"], 5)
        r, raw = app.request("GET", f"/api/image/{A1}?size=thumbnail&u={U1}")
        self.assertEqual((r.status, raw), (200, b"\x89PNG-fake"))
        for path in ("/api/users", "/api/status", "/api/folders", "/api/progress"):
            self.assertNotIn(b"tok-", app.request("GET", path)[1])
        with open(app.cfg.data_dir + "/ratings.csv", encoding="utf-8") as f:
            self.assertNotIn("tok-", f.read())

    def test_video_is_streamed_with_the_owners_key_and_ranges(self):
        app = self.app()
        app.login("tok-alex-key", also=("tok-sam-key",))
        FakeImmich.calls.clear()
        r, raw = app.request("GET", f"/api/video/{A1}?u={U1}")
        self.assertEqual((r.status, len(raw), r.getheader("Content-Type"), r.getheader("Accept-Ranges")), (200, 10240, "video/mp4", "bytes"))
        r, raw = app.request("GET", f"/api/video/{A1}?u={U1}", headers={"Range": "bytes=1024-2047"})
        self.assertEqual((r.status, raw, r.getheader("Content-Range")), (206, (bytes(range(256)) * 40)[1024:2048], "bytes 1024-2047/10240"))
        self.assertEqual(FakeImmich.ranges, [None, "bytes=1024-2047"])        # the Range header reaches Immich
        self.assertEqual({c[2] for c in FakeImmich.calls if c[1].endswith("/video/playback")}, {"tok-alex-key"})
        r, raw = app.request("GET", f"/api/video/{A2}")                       # unknown owner: the session's keys are tried in turn
        self.assertEqual((r.status, len(raw)), (200, 10240))
        self.assertEqual(FakeImmich.calls[-1][2], "tok-sam-key")
        r, raw = app.request("GET", f"/api/video/{A1}?u={U2}")                # someone else's video through the wrong account: refused
        self.assertEqual(r.status, 400)
        self.assertNotIn(b"tok-", raw)

    def test_stack_members_come_with_folder_and_rating(self):
        def member(n, owner=U1, kind="IMAGE", rating=None):
            return {"id": f"b{n:07d}-0000-4000-8000-000000000000", "ownerId": owner, "type": kind,
                    "originalPath": f"/lib/s/{n}.jpg", "exifInfo": {"rating": rating}}
        FakeImmich.stacks = [{"id": "st1", "primaryAssetId": member(1)["id"],
                              "assets": [member(1), member(2, rating=4), member(3, rating=0), member(4, owner=U2), member(5, kind="VIDEO")]}]
        self.assertEqual(self.backend().non_primary(AL), {member(2)["id"]: ("/lib/s", 4), member(3)["id"]: ("/lib/s", None)})

    def test_a_rating_of_0_counts_as_unrated(self):
        # Immich before v3 accepted 0 (= no stars); v3 refuses it and reads an EXIF rating of 0 as none
        FakeImmich.assets[A1]["rating"] = 0
        app = self.app()
        app.login("tok-alex-key", also=())
        _, imgs = app.get_json("/api/images?path=" + "/lib/Alex")
        self.assertEqual([(x["id"], x["rating"]) for x in imgs["images"]], [(A1, None)])
        self.assertEqual(imgs["open"], 1)

    def test_immich_error_is_passed_on(self):
        app = self.app()
        app.login("tok-alex-key", also=())
        FakeImmich.keys["tok-alex-key"]["perms"] = [p for p in ALL if p != "asset.update"]    # revoked later
        status, r = app.post_json("/api/rate", {"id": A1, "uid": U1, "path": "/lib/Alex", "rating": 4})
        self.assertEqual((status, r["code"]), (502, "immich_403"))
        self.assertIsNone(FakeImmich.assets[A1]["rating"])
        self.assertNotIn("tok-", json.dumps(r))

    def test_a_revoked_key_is_reported_clearly(self):
        app = self.app()
        app.login("tok-alex-key", also=())
        del FakeImmich.keys["tok-alex-key"]
        status, r = app.get_json("/api/folders")
        self.assertEqual((status, r["code"]), (502, "immich_401"))

    # --- filters
    def test_search_pages_by_cursor_and_keeps_only_own_photos(self):
        from unittest import mock
        from immich_quick_rate import immich
        FakeImmich.hits = 12
        b = self.backend()
        with mock.patch.object(immich, "SEARCH_PAGE", 5):
            rows, truncated = b.search_assets(AL, {"type": {"eq": "IMAGE"}})
        self.assertFalse(truncated)
        self.assertEqual(len(FakeImmich.searches), 3)                       # 5 + 5 + 2
        self.assertEqual(FakeImmich.searches[0]["size"], 5)
        self.assertTrue(FakeImmich.searches[0]["withExif"])
        self.assertEqual(FakeImmich.searches[0]["filter"], {"type": {"eq": "IMAGE"}})
        self.assertNotIn("cursor", FakeImmich.searches[0])
        self.assertIn("cursor", FakeImmich.searches[1])
        self.assertEqual(len(rows), 12 - 2)                                  # photos 4 and 9 belong to the partner (U2)
        self.assertEqual(rows[0], ("s0000000-0000-4000-8000-000000000000", "/lib/f0", None, "IMAGE"))
        self.assertEqual(rows[1][2], 1)

    def test_search_limit(self):
        from unittest import mock
        from immich_quick_rate import immich
        FakeImmich.hits = 12
        b = self.backend()
        with mock.patch.object(immich, "SEARCH_PAGE", 5):
            rows, truncated = b.search_assets(AL, {}, limit=6)
        self.assertTrue(truncated)
        self.assertLess(len(rows), 12)

    def test_similar_ids_sends_the_filter_and_keeps_own_photos_in_order(self):
        b = self.backend()
        rows = b.similar_ids(AL, A1, 200)
        self.assertEqual(rows, [("c0000001-0000-4000-8000-000000000000", "/lib/a/b", "2024-05-01T10:00:01"),   # partner's photo and the video are gone
                                ("c0000004-0000-4000-8000-000000000000", "/lib/c", "2024-05-01T10:00:04"),
                                ("c0000005-0000-4000-8000-000000000000", "", "2024-05-01T10:00:05")])
        self.assertEqual(FakeImmich.smart, [{"queryAssetId": A1, "size": 200,
                                            "filter": {"type": {"eq": "IMAGE"}, "visibility": {"eq": "timeline"}, "trashedAt": {"eq": None}}}])
        self.assertNotIn("withExif", FakeImmich.smart[0])
        self.assertEqual(self.tokens_seen(), {"tok-alex-key"})

    def test_similar_ids_uses_the_flat_fields_before_immich_3_2(self):
        FakeImmich.version = {"major": 3, "minor": 1, "patch": 9}
        b = self.backend()
        b.similar_ids(AL, A1, 50)
        self.assertEqual(FakeImmich.smart, [{"queryAssetId": A1, "size": 50, "type": "IMAGE", "visibility": "timeline"}])
        FakeImmich.smart = []
        b.version = None                                                                   # unknown version: the current format
        b.similar_ids(AL, A1, 50)
        self.assertIn("filter", FakeImmich.smart[0])

    def test_similar_ids_needs_asset_read(self):
        FakeImmich.keys["tok-alex-key"]["perms"] = ["user.read"]
        with self.assertRaises(AppError) as cm:
            self.backend().similar_ids(AL, A1, 200)
        self.assertEqual(cm.exception.code, "immich_403")

    def test_options_calls(self):
        b = self.backend()
        self.assertEqual(b.suggestions(AL, "camera-make"), ["B", "a"])      # empty values dropped
        self.assertEqual(b.people(AL), [{"id": "p1", "name": "Ann"}])        # unnamed people dropped
        self.assertEqual(b.albums(AL), [{"id": "al1", "name": "Trip", "n": 3}])
        self.assertEqual(b.tags(AL), [{"id": "t1", "name": "a/b"}])

    def test_capabilities_follow_the_accounts_permissions_and_the_version(self):
        b = self.backend()
        full = dict(AL, perms=ALL)
        self.assertEqual(b.capabilities([full, SA]), {"search": True, "reason": "", "people": True, "albums": True, "tags": True, "trash": [U2]})   # SA: rights unknown
        self.assertEqual(b.capabilities([dict(AL, perms=NARROWED), dict(SA, perms=["all"]), dict(SA, perms=None)])["trash"], [U1, U2, U2])
        part = dict(SA, perms=[p for p in ALL if p not in ("person.read", "tag.read")])
        c = b.capabilities([full, part])
        self.assertEqual((c["search"], c["people"], c["albums"], c["tags"]), (True, False, True, False))
        c = b.capabilities([full, dict(SA, perms=[p for p in ALL if p != "asset.read"])])
        self.assertEqual((c["search"], c["reason"]), (False, "permission"))
        self.assertEqual(b.capabilities([dict(SA, perms=["all"])])["search"], True)
        FakeImmich.version = {"major": 3, "minor": 1, "patch": 9}
        c = self.backend().capabilities([full])
        self.assertEqual((c["search"], c["reason"]), (False, "version"))

    def test_app_filter_end_to_end_with_fake_immich(self):
        FakeImmich.hits = 8
        app = self.app()
        app.login("tok-alex-key", also=("tok-sam-key",))
        status, r = app.post_json("/api/filters", {"filters": {"status": "3", "make": "Canon"}})
        self.assertEqual(status, 200, r)
        sent = FakeImmich.searches[-1]["filter"]
        self.assertEqual((sent["rating"], sent["make"], sent["type"]), ({"eq": 3}, {"eq": "Canon"}, {"eq": "IMAGE"}))
        _, folders = app.get_json("/api/folders")
        self.assertTrue(all(f["n"] >= 1 for f in folders["folders"]))

    def test_filters_unavailable_without_asset_read_in_a_key(self):
        FakeImmich.keys["tok-alex-key"]["perms"] = ["all"]
        app = self.app()
        app.login("tok-alex-key", also=())
        app.handler.sessions.get(app.cookie.split("=", 1)[1]).accounts[0]["perms"] = [p for p in ALL if p != "asset.read"]     # as a key whose rights are known
        status, r = app.post_json("/api/filters", {"filters": {"status": "3"}})
        self.assertEqual((status, r["code"]), (400, "filters_unavailable"))
        self.assertFalse(app.get_json("/api/filters")[1]["caps"]["search"])


if __name__ == "__main__":
    unittest.main()
