"""Two sessions with different Immich users must not reach each other's photos, metadata, ratings or settings.

Before there was one shared password and everything behind it was one trust zone; now every session has its own accounts
(= API keys), and every request is made with a key of the requesting session only."""
import contextlib
import io
import json
import unittest
from urllib.parse import quote

from immich_quick_rate.demo import ALEX, SAM, DemoBackend
from tests.helpers import RunningApp
from tests.test_immich import A1, A2, ALL, FakeImmich, U1, U2
from immich_quick_rate.immich import ImmichBackend
import threading
from http.server import ThreadingHTTPServer


class DemoIsolationTests(unittest.TestCase):
    def setUp(self):
        self.backend = DemoBackend()
        self.app = RunningApp(backend=self.backend)
        self.addCleanup(self.app.close)
        self.a = self.app.client()          # Alex only
        self.b = self.app.client()          # Sam only
        self.assertEqual(self.a.login("demo-alex", also=())[0].status, 200)
        self.assertEqual(self.b.login("demo-sam", also=())[0].status, 200)
        # Sam's world
        self.sam_folder = next(f["path"] for f in self.b.get_json("/api/folders")[1]["folders"] if f["path"].endswith("2026-07-06"))
        self.sam_video_folder = next(f["path"] for f in self.b.get_json("/api/folders")[1]["folders"] if f["path"].endswith("2026-09-28"))
        self.b.post_json("/api/filters", {"filters": {"media": "both", "status": "all"}})
        imgs = self.b.get_json("/api/images?path=" + quote(self.sam_folder, safe=""))[1]["images"]
        self.sam_photo = imgs[0]
        vids = self.b.get_json("/api/images?path=" + quote(self.sam_video_folder, safe=""))[1]["images"]
        self.sam_video = next(i for i in vids if i.get("video"))
        self.b.post_json("/api/filters", {"filters": {}})
        self.assertEqual(self.sam_photo["uid"], SAM)

    def assert_not_sams(self, status, raw, what):
        text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        for needle in (self.sam_photo["id"], self.sam_video["id"], self.sam_folder, "2026-07-06"):
            self.assertNotIn(needle, text, what)

    def only_alex(self, ctx):
        """The neighbour list for a path may echo the requested path, but may only contain the caller's own photos."""
        items = ctx["before"] + ctx["after"]
        self.assertTrue(all(i["uid"] == ALEX for i in items))
        self.assertNotIn(self.sam_photo["id"], json.dumps(ctx))
        self.assertNotIn(self.sam_video["id"], json.dumps(ctx))

    def test_thumbnail_and_preview(self):
        for q in ("?size=thumbnail", "?size=preview", f"?size=preview&u={SAM}", f"?size=thumbnail&u={ALEX}"):
            r, raw = self.a.request("GET", f"/api/image/{self.sam_photo['id']}{q}")
            self.assertNotEqual(r.status, 200, q)
            self.assertNotIn(b"<svg", raw, q)
        r, raw = self.b.request("GET", f"/api/image/{self.sam_photo['id']}?size=thumbnail&u={SAM}")
        self.assertEqual(r.status, 200)                     # Sam himself gets it

    def test_video(self):
        for q in ("", f"?u={SAM}", f"?u={ALEX}"):
            r, raw = self.a.request("GET", f"/api/video/{self.sam_video['id']}{q}")
            self.assertNotEqual(r.status, 200, q)
            r, raw = self.a.request("GET", f"/api/video/{self.sam_video['id']}{q}", headers={"Range": "bytes=0-9"})
            self.assertNotEqual(r.status, 206, q)
        r, raw = self.b.request("GET", f"/api/video/{self.sam_video['id']}?u={SAM}")
        self.assertEqual(r.status, 200)

    def test_metadata_context_and_folders(self):
        _, folders = self.a.get_json("/api/folders")
        self.assert_not_sams(200, json.dumps(folders), "folders")
        self.assertFalse(any("/sam/" in f["path"] for f in folders["folders"] if "Ski trip" not in f["path"]))
        status, imgs = self.a.get_json("/api/images?path=" + quote(self.sam_folder, safe=""))   # Sam's own folder, asked by Alex
        self.assertEqual((status, imgs["images"]), (200, []))
        for target in (self.sam_folder, self.sam_video_folder):
            _, ctx = self.a.get_json("/api/context?path=" + quote(target, safe=""))
            self.only_alex(ctx)
        _, nxt = self.a.get_json("/api/next?from=&incl=1")
        self.assert_not_sams(200, json.dumps(nxt), "next")
        # a folder both have (Ski trip): Alex sees only his own photos in it
        shared = next(f["path"] for f in folders["folders"] if f["path"].endswith("Ski trip"))
        _, imgs = self.a.get_json("/api/images?path=" + quote(shared, safe=""))
        self.assertTrue(imgs["images"] and all(i["uid"] == ALEX for i in imgs["images"]))

    def test_cached_data_of_the_other_user_is_not_reachable(self):
        # Sam's browsing filled the caches; Alex must not get anything out of them
        self.b.get_json("/api/context?path=" + quote(self.sam_folder, safe=""))
        self.b.get_json("/api/progress")
        _, imgs = self.a.get_json("/api/images?path=" + quote(self.sam_folder, safe=""))
        self.assertEqual(imgs["images"], [])
        _, ctx = self.a.get_json("/api/context?path=" + quote(self.sam_folder, safe=""))
        self.only_alex(ctx)
        _, prog = self.a.get_json("/api/progress")
        _, prog_b = self.b.get_json("/api/progress")
        self.assertNotEqual((prog["total"], prog["rated"]), (prog_b["total"], prog_b["rated"]))

    def test_large_neighbour_count_never_returns_the_other_users_photos(self):
        for target in (self.sam_folder, self.sam_video_folder):
            self.b.get_json("/api/context?n=40&path=" + quote(target, safe=""))      # Sam warms the caches first
        for target in (self.sam_folder, self.sam_video_folder):
            for n in (3, 40, 1000):
                _, ctx = self.a.get_json(f"/api/context?n={n}&path=" + quote(target, safe=""))
                self.only_alex(ctx)
                self.assertTrue(ctx["before"] or ctx["after"])
        _, ctx = self.b.get_json("/api/context?n=40&path=" + quote(self.sam_folder, safe=""))
        self.assertTrue(any(i["uid"] == SAM for i in ctx["before"] + ctx["after"]))      # Sam still gets his own

    def test_rating(self):
        before = self.backend.assets[self.sam_photo["id"]]["exifInfo"]["rating"]
        for body in ({"id": self.sam_photo["id"], "rating": 5},
                     {"id": self.sam_photo["id"], "uid": SAM, "path": self.sam_folder, "rating": 5},
                     {"id": self.sam_photo["id"], "uid": ALEX, "path": self.sam_folder, "rating": 5},
                     {"id": self.sam_photo["id"], "path": self.sam_folder, "rating": None, "old": 3},
                     {"id": self.sam_video["id"], "path": self.sam_video_folder, "rating": 2}):
            status, r = self.a.post_json("/api/rate", body)
            self.assertGreaterEqual(status, 400, body)
        self.assertEqual(self.backend.assets[self.sam_photo["id"]]["exifInfo"]["rating"], before)
        self.assertIsNone(self.backend.assets[self.sam_video["id"]]["exifInfo"]["rating"])
        self.assertEqual(self.a.get_json("/api/recent")[1]["recent"], [])            # nothing was logged
        status, r = self.b.post_json("/api/rate", {"id": self.sam_photo["id"], "uid": SAM, "path": self.sam_folder, "rating": 5})
        self.assertEqual(status, 200)                                                 # Sam may, of course

    def test_protocol_and_today_are_per_user(self):
        self.b.post_json("/api/rate", {"id": self.sam_photo["id"], "uid": SAM, "path": self.sam_folder, "rating": 4})
        self.assertEqual(len(self.b.get_json("/api/recent")[1]["recent"]), 1)
        _, recent = self.a.get_json("/api/recent")
        self.assertEqual(recent["recent"], [])
        self.assertEqual(self.a.get_json("/api/progress")[1]["today"], 0)
        self.assertEqual(self.b.get_json("/api/progress")[1]["today"], 1)
        # and a protocol row without a user id is nobody's
        with open(self.app.cfg.data_dir + "/ratings.csv", "a", encoding="utf-8") as f:
            f.write("2099-01-01T00:00:00+00:00,%s,/x/y.jpg,,3,\n" % self.sam_photo["id"])
        self.assertEqual(self.a.get_json("/api/recent")[1]["recent"], [])
        self.assertEqual(len(self.b.get_json("/api/recent")[1]["recent"]), 1)

    def test_settings_filters_and_position_are_per_session(self):
        self.b.post_json("/api/filters", {"filters": {"status": "all", "favorite": True}})
        self.b.post_json("/api/state", {"path": self.sam_folder, "id": self.sam_photo["id"]})
        self.assertEqual(self.a.get_json("/api/filters")[1]["filters"]["favorite"], False)
        self.assertEqual(self.a.get_json("/api/state")[1], {})
        self.assertEqual(self.b.get_json("/api/state")[1]["path"], self.sam_folder)
        _, opts = self.a.get_json("/api/options?kind=people")
        self.assertNotIn("Dora", json.dumps(opts))                                      # Sam's people
        _, users = self.a.get_json("/api/users")
        self.assertEqual([u["id"] for u in users["users"]], [ALEX])
        self.assertEqual(self.a.post_json("/api/users", {"ids": [SAM]})[0], 400)       # cannot select an account it does not have

    def test_filter_search_never_matches_other_users_photos(self):
        self.a.post_json("/api/filters", {"filters": {"media": "both", "status": "all"}})
        _, folders = self.a.get_json("/api/folders")
        self.assert_not_sams(200, json.dumps(folders), "filtered folders")
        _, imgs = self.a.get_json("/api/images?path=" + quote(self.sam_folder, safe=""))
        self.assertEqual(imgs["images"], [])

    def test_a_session_with_both_accounts_sees_both(self):
        both = self.app.client()
        both.login("demo-alex", also=("demo-sam",))
        _, imgs = both.get_json("/api/images?path=" + quote(self.sam_folder, safe=""))
        self.assertTrue(imgs["images"])
        self.assertEqual(both.post_json("/api/rate", {"id": self.sam_photo["id"], "path": self.sam_folder, "rating": 3})[0], 200)

    def test_removing_an_account_removes_the_access(self):
        both = self.app.client()
        both.login("demo-alex", also=("demo-sam",))
        self.assertEqual(both.post_json("/api/accounts/remove", {"id": SAM})[0], 200)
        r, _ = both.request("GET", f"/api/image/{self.sam_photo['id']}?size=thumbnail&u={SAM}")
        self.assertNotEqual(r.status, 200)
        with open(self.app.cfg.data_dir + "/sessions.json", encoding="utf-8") as f:
            doc = json.load(f)
        keys = [a["key"] for s in doc["sessions"].values() for a in s["accounts"]]
        self.assertEqual(sorted(keys), ["demo-alex", "demo-alex", "demo-sam"])           # both's Sam key is gone; A's and B's remain

    def test_logout_ends_access_with_the_old_cookie(self):
        old = self.a.cookie
        self.a.post_json("/api/logout", {})
        r, _ = self.a.request("GET", "/api/folders", headers={"Cookie": old}, cookie=False)
        self.assertEqual(r.status, 401)
        self.assertEqual(self.b.get_json("/api/folders")[0], 200)                        # the other session is untouched


class FakeImmichIsolationTests(unittest.TestCase):
    """Against a recording fake Immich: which API keys were used for which session's requests?"""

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
        FakeImmich.keys = {"tok-alex-key": {"id": U1, "name": "Alex", "perms": ALL}, "tok-sam-key": {"id": U2, "name": "Sam", "perms": ALL}}
        FakeImmich.assets = {A1: {"owner": U1, "rating": None}, A2: {"owner": U2, "rating": 3}}
        FakeImmich.calls, FakeImmich.searches, FakeImmich.ranges = [], [], []
        FakeImmich.hits = 5
        b = ImmichBackend(self.url)
        b.connect(wait=0)
        self.app = RunningApp(backend=b, demo=False)
        self.addCleanup(self.app.close)
        self.a, self.b = self.app.client(), self.app.client()
        self.a.login("tok-alex-key", also=())
        self.b.login("tok-sam-key", also=())

    def keys_used(self, client, requests):
        start = len(FakeImmich.calls)
        for method, path, *body in requests:
            if method == "GET":
                client.request("GET", path)
            else:
                client.post_json(path, body[0])
        return {c[2] for c in FakeImmich.calls[start:] if c[2]}

    def test_every_request_leaves_with_a_key_of_its_own_session_only(self):
        sam_asset = A2
        reqs = [("GET", f"/api/image/{sam_asset}?size=thumbnail"), ("GET", f"/api/image/{sam_asset}?size=preview&u={U2}"),
                ("GET", f"/api/video/{sam_asset}"), ("GET", f"/api/video/{sam_asset}?u={U2}"),
                ("GET", "/api/folders"), ("GET", "/api/images?path=" + quote("/lib/Sam", safe="")), ("GET", "/api/context?path=" + quote("/lib/Sam", safe="")),
                ("GET", "/api/progress"), ("GET", "/api/next?from=&incl=1"), ("GET", "/api/options?kind=people"),
                ("POST", "/api/rate", {"id": sam_asset, "uid": U2, "path": "/lib/Sam", "rating": 1}),
                ("POST", "/api/rate", {"id": sam_asset, "path": "/lib/Sam", "rating": 1}),
                ("POST", "/api/filters", {"filters": {"status": "3"}}), ("POST", "/api/count", {"filters": {"name": "x"}})]
        self.assertEqual(self.keys_used(self.a, reqs), {"tok-alex-key"})
        self.assertEqual(FakeImmich.assets[A2]["rating"], 3)                               # Sam's photo is untouched
        reqs_b = [("GET", f"/api/image/{A1}?size=thumbnail&u={U1}"), ("GET", f"/api/video/{A1}"), ("GET", "/api/folders"),
                  ("POST", "/api/rate", {"id": A1, "path": "/lib/Alex", "rating": 1}), ("POST", "/api/filters", {"filters": {"status": "3"}})]
        self.assertEqual(self.keys_used(self.b, reqs_b), {"tok-sam-key"})
        self.assertIsNone(FakeImmich.assets[A1]["rating"])

    def test_nothing_of_the_other_session_comes_back(self):
        self.b.get_json("/api/folders")
        self.b.get_json("/api/images?path=" + quote("/lib/Sam", safe=""))
        _, imgs = self.a.get_json("/api/images?path=" + quote("/lib/Sam", safe=""))
        self.assertEqual(imgs["images"], [])           # Alex's key lists no folder /lib/Sam, so the cache of Sam's is not offered
        _, f = self.a.get_json("/api/folders")
        self.assertEqual([x["path"] for x in f["folders"]], ["/lib/Alex"])

    def test_keys_are_not_in_logs_responses_or_the_protocol(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.a.post_json("/api/rate", {"id": A1, "uid": U1, "path": "/lib/Alex", "rating": 2})
            self.a.post_json("/api/rate", {"id": A2, "path": "/lib/Sam", "rating": 2})              # refused by Immich
            self.a.login("tok-bad-key-xx", also=())
            self.a.request("GET", "/api/image/" + A2 + "?size=preview")
        self.assertNotIn("tok-", err.getvalue())
        with open(self.app.cfg.data_dir + "/ratings.csv", encoding="utf-8") as f:
            self.assertNotIn("tok-", f.read())

    def test_the_sessions_file_holds_keys_only_while_signed_in(self):
        path = self.app.cfg.data_dir + "/sessions.json"
        with open(path, encoding="utf-8") as f:
            raw = f.read()
        self.assertIn("tok-alex-key", raw)
        self.a.post_json("/api/logout", {})
        with open(path, encoding="utf-8") as f:
            raw = f.read()
        self.assertNotIn("tok-alex-key", raw)
        self.assertIn("tok-sam-key", raw)


if __name__ == "__main__":
    unittest.main()
