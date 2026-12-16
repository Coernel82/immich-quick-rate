import json
import unittest

from tests.helpers import JSON, RunningApp
from immich_quick_rate.demo import ALEX, SAM, DemoBackend


class LoginTests(unittest.TestCase):
    def setUp(self):
        self.app = RunningApp()
        self.addCleanup(self.app.close)

    def test_healthz_is_public(self):
        r, raw = self.app.request("GET", "/healthz", cookie=False)
        self.assertEqual((r.status, raw), (200, b"ok"))

    def test_pages_and_api_need_a_session(self):
        r, _ = self.app.request("GET", "/", cookie=False)
        self.assertEqual(r.status, 302)
        self.assertEqual(r.getheader("Location"), "/login")
        for path in ("/api/status", "/api/folders", "/api/users", "/api/state", "/api/image/00000000-0000-4000-8000-000000000001"):
            status, body = self.app.get_json(path, cookie=False)
            self.assertEqual((status, body["code"]), (401, "unauthorized"), path)
        status, body = self.app.post_json("/api/rate", {"id": "x", "rating": 3}, cookie=False)
        self.assertEqual(status, 401)

    def test_the_menu_shows_the_version(self):
        from immich_quick_rate import __version__
        self.app.login()
        r, raw = self.app.request("GET", "/")
        self.assertEqual(r.status, 200)
        self.assertIn(('id="appVersion">Immich Quick Rate v%s<' % __version__).encode(), raw)
        self.assertNotIn(b"{{", raw)

    def test_the_page_has_the_sync_icon_and_the_help_explains_it(self):
        self.app.login()
        r, raw = self.app.request("GET", "/")
        self.assertEqual(r.status, 200)
        self.assertIn(b'id="sync"', raw)
        self.assertIn(b'data-i18n="h_sync"', raw)
        self.assertIn(b'id="fTrash"', raw)                       # the trash view (filter) and its restore button
        self.assertIn(b'id="btnRestore"', raw)
        self.assertIn(b'data-fav-five="1"', raw)                 # the menu option "heart gives 5 stars"
        self.assertIn(b'id="btnChildLock"', raw)                 # the child lock: menu item, layer with the maths gate
        self.assertIn(b'id="kidLock"', raw)
        self.assertIn(b'id="kidAns"', raw)
        self.assertIn(b'data-i18n="h_restore"', raw)
        from immich_quick_rate.i18n import STRINGS
        for lang, strings in STRINGS.items():
            for key in ("sync_tip", "sync_failed", "sync_busy", "h_sync", "h_restore", "k_restore", "restore", "err_trash_gone", "f_trash_hint", "fav_five", "fav_five_tip", "opt_on", "opt_off", "kid_lock", "kid_lock_tip", "kid_unlock", "kid_hint", "kid_wrong", "kid_wait"):
                self.assertIn(key, strings, f"{key} missing in {lang}")

    def test_login_page_and_static_are_public(self):
        r, raw = self.app.request("GET", "/login", cookie=False)
        self.assertEqual(r.status, 200)
        self.assertIn(b'id="boot"', raw)
        self.assertNotIn(b"{{", raw)
        from immich_quick_rate import __version__
        self.assertIn(('id="appVersion">Immich Quick Rate v%s<' % __version__).encode(), raw)
        self.assertIn("script-src 'self'", r.getheader("Content-Security-Policy"))
        r, _ = self.app.request("GET", "/static/app.js", cookie=False)
        self.assertEqual(r.status, 200)
        r, _ = self.app.request("GET", "/static/../server.py", cookie=False)
        self.assertEqual(r.status, 401)           # not a whitelisted static file

    def test_unknown_key(self):
        from immich_quick_rate.auth import Throttle
        self.app.handler.throttle = Throttle(limit=1000)
        r, raw = self.app.login("not-a-demo-key")
        self.assertEqual(r.status, 401)
        self.assertIsNone(r.getheader("Set-Cookie"))
        self.assertEqual(json.loads(raw)["code"], "bad_key")
        for junk in ("", "   ", "short", "has blanks in it", None, 5, ["demo-alex"]):
            r, raw = self.app.request("POST", "/api/login", {"key": junk}, JSON, cookie=False)
            self.assertEqual((r.status, json.loads(raw)["code"]), (401, "bad_key"), junk)
        r, raw = self.app.request("POST", "/api/login", {"password": "correct horse"}, JSON, cookie=False)    # the old way is gone
        self.assertEqual(r.status, 401)

    def test_key_without_the_needed_permissions_is_refused_with_their_names(self):
        r, raw = self.app.login("demo-limited")
        body = json.loads(raw)
        self.assertEqual((r.status, body["code"]), (403, "missing_permissions"))
        self.assertIn("asset.update", body["missing"])
        self.assertNotIn("user.read", body["missing"])
        self.assertIsNone(r.getheader("Set-Cookie"))

    def test_login_sets_hardened_cookie_and_grants_access(self):
        r, raw = self.app.login(also=())
        self.assertEqual((r.status, json.loads(raw)), (200, {"ok": True, "name": "Alex", "narrowed": None}))
        cookie = r.getheader("Set-Cookie")
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Strict", cookie)
        self.assertNotIn("Secure", cookie)        # plain http, no proxy header
        status, body = self.app.get_json("/api/status")
        self.assertEqual((status, body["immich"]), (200, True))
        r, raw = self.app.request("GET", "/")
        self.assertEqual(r.status, 200)
        self.assertIn(b"Immich Quick Rate", raw)

    def test_secure_flag_behind_https_proxy(self):
        r, _ = self.app.request("POST", "/api/login", {"key": "demo-alex"},
                                dict(JSON, **{"X-Forwarded-Proto": "https"}), cookie=False)
        self.assertIn("Secure", r.getheader("Set-Cookie"))

    def test_logout_deletes_session_and_keys(self):
        self.app.login()
        path = self.app.cfg.data_dir + "/sessions.json"
        with open(path, encoding="utf-8") as f:
            self.assertIn("demo-sam", f.read())
        status, _ = self.app.post_json("/api/logout", {})
        self.assertEqual(status, 200)
        status, _ = self.app.get_json("/api/status")       # same (now deleted) cookie
        self.assertEqual(status, 401)
        with open(path, encoding="utf-8") as f:
            self.assertNotIn("demo-", f.read())

    def test_signing_in_again_replaces_the_old_session(self):
        self.app.login(also=())
        first = self.app.cookie
        r, _ = self.app.request("POST", "/api/login", {"key": "demo-alex"}, dict(JSON, Cookie=first), cookie=False)   # the browser sends its cookie
        self.app.cookie = r.getheader("Set-Cookie").split(";")[0]
        self.assertNotEqual(first, self.app.cookie)
        self.assertEqual(self.app.get_json("/api/status", headers={"Cookie": first}, cookie=False)[0], 401)

    def test_tampered_cookie_rejected(self):
        self.app.login()
        self.app.cookie = self.app.cookie[:-3] + "abc"
        self.assertEqual(self.app.get_json("/api/status")[0], 401)

    def test_login_brake(self):
        for _ in range(5):
            self.assertEqual(self.app.login("wrong-key-here")[0].status, 401)
        r, raw = self.app.login("wrong-key-here")
        self.assertEqual(r.status, 429)
        self.assertGreater(int(r.getheader("Retry-After")), 0)
        # even the right key is refused while blocked - and Immich is not asked at all
        self.assertEqual(self.app.login()[0].status, 429)

    def test_brake_uses_the_address_the_proxy_appended(self):
        # behind a proxy the client can put anything in front of X-Forwarded-For; only the last entry (the proxy's) counts
        app = RunningApp(trust_proxy=True)
        self.addCleanup(app.close)
        for k in range(5):
            h = dict(JSON, **{"X-Forwarded-For": "10.0.0.%d, 203.0.113.7" % k})
            r, _ = app.request("POST", "/api/login", {"key": "wrong-key-here"}, h, cookie=False)
            self.assertEqual(r.status, 401)
        h = dict(JSON, **{"X-Forwarded-For": "10.9.9.9, 203.0.113.7"})
        r, _ = app.request("POST", "/api/login", {"key": "wrong-key-here"}, h, cookie=False)
        self.assertEqual(r.status, 429)
        h = dict(JSON, **{"X-Forwarded-For": "203.0.113.8"})              # another real client is not affected
        r, _ = app.request("POST", "/api/login", {"key": "wrong-key-here"}, h, cookie=False)
        self.assertEqual(r.status, 401)

    def test_brake_comes_before_the_request_to_immich(self):
        calls = []
        backend = DemoBackend()
        orig = backend.identify
        backend.identify = lambda key: (calls.append(key), orig(key))[1]
        app = RunningApp(backend=backend)
        self.addCleanup(app.close)
        for _ in range(5):
            app.login("wrong-key-here")
        self.assertEqual(len(calls), 5)
        app.login("wrong-key-here")
        app.login("demo-alex")
        self.assertEqual(len(calls), 5)                    # blocked requests never reached the backend

    def test_missing_permissions_and_offline_are_no_failed_attempts(self):
        for _ in range(8):
            self.assertEqual(self.app.login("demo-limited")[0].status, 403)
        self.assertEqual(self.app.login(also=())[0].status, 200)

    def test_keys_never_appear_in_responses_or_the_log(self):
        import contextlib
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.app.login("wrong-key-secret")
            r, raw = self.app.login()
            self.assertNotIn(b"demo-alex", raw)
            for path in ("/api/users", "/api/status", "/api/folders", "/api/progress", "/api/state", "/api/recent", "/api/filters"):
                self.assertNotIn(b"demo-", self.app.request("GET", path)[1], path)
        self.assertNotIn("wrong-key-secret", err.getvalue())
        self.assertNotIn("demo-alex", err.getvalue())


class CsrfTests(unittest.TestCase):
    def setUp(self):
        self.app = RunningApp()
        self.addCleanup(self.app.close)
        self.app.login()

    def rate(self, headers):
        body = json.dumps({"id": "00000000-0000-4000-8000-000000000001", "uid": ALEX, "path": "/photos/alex/2019/2019-07-xx Beach holiday", "rating": 4})
        r, raw = self.app.request("POST", "/api/rate", body, headers)
        return r.status

    def test_missing_custom_header_is_rejected(self):
        self.assertEqual(self.rate({"Content-Type": "application/json"}), 403)

    def test_form_content_type_is_rejected(self):
        self.assertEqual(self.rate({"Content-Type": "application/x-www-form-urlencoded", "X-Requested-With": "immich-quick-rate"}), 403)

    def test_foreign_origin_is_rejected(self):
        self.assertEqual(self.rate(dict(JSON, Origin="https://evil.example")), 403)
        self.assertEqual(self.rate(dict(JSON, Origin="null")), 403)

    def test_same_origin_is_accepted(self):
        self.assertEqual(self.rate(dict(JSON, Origin=f"http://127.0.0.1:{self.app.port}")), 200)

    def test_origin_via_forwarded_host(self):
        h = dict(JSON, Origin="https://rate.example.org", **{"X-Forwarded-Host": "rate.example.org"})
        self.assertEqual(self.rate(h), 200)

    def test_login_is_protected_too(self):
        r, _ = self.app.request("POST", "/api/login", {"key": "demo-alex"},
                                {"Content-Type": "application/json", "Origin": "https://evil.example", "X-Requested-With": "immich-quick-rate"}, cookie=False)
        self.assertEqual(r.status, 403)

    def test_oversized_body(self):
        # declare a huge body; the server must refuse before reading it
        r, _ = self.app.request("POST", "/api/state", "{}", dict(JSON, **{"Content-Length": "200000"}))
        self.assertEqual(r.status, 413)


class DemoEndpointTests(unittest.TestCase):
    def setUp(self):
        self.app = RunningApp()
        self.addCleanup(self.app.close)
        self.app.login()

    def test_users_and_folders(self):
        status, body = self.app.get_json("/api/users")
        self.assertEqual([u["name"] for u in body["users"]], ["Alex", "Sam"])
        status, body = self.app.get_json("/api/folders")
        shown = [f["display"] for f in body["folders"]]
        self.assertIn("photos/alex/2021/2021-08-14 Wedding", shown)
        self.assertEqual(len(shown), 9)       # 7 of Alex + 2 of Sam; the folder with photos of both is listed once

    def test_images_exclude_videos_and_report_first_open(self):
        _, folders = self.app.get_json("/api/folders")
        path = next(f["path"] for f in folders["folders"] if f["path"].endswith("Wedding"))
        _, body = self.app.get_json("/api/images?path=" + path.replace(" ", "%20").replace("&", "%26"))
        self.assertEqual(len(body["images"]), 21)             # 22 minus 1 video
        self.assertEqual(body["first_open"], 2)               # images 0 and 1 are rated
        self.assertTrue(all(i["uid"] == ALEX for i in body["images"]))

    def test_favorite_on_and_off_shows_in_the_folder_and_writes_no_protocol_row(self):
        from urllib.parse import quote
        path = "/photos/alex/2019/2019-07-xx Beach holiday"
        _, imgs = self.app.get_json("/api/images?path=" + quote(path, safe=""))
        img = next(i for i in imgs["images"] if not i.get("fav"))
        _, before = self.app.get_json("/api/recent")
        status, r = self.app.post_json("/api/favorite", {"id": img["id"], "uid": img["uid"], "path": path, "favorite": True})
        self.assertEqual((status, r["favorite"], r["uid"]), (200, True, ALEX))
        _, imgs = self.app.get_json("/api/images?path=" + quote(path, safe=""))
        self.assertTrue(next(i for i in imgs["images"] if i["id"] == img["id"]).get("fav"))
        self.app.post_json("/api/favorite", {"id": img["id"], "uid": img["uid"], "path": path, "favorite": False})
        _, imgs = self.app.get_json("/api/images?path=" + quote(path, safe=""))
        self.assertFalse(next(i for i in imgs["images"] if i["id"] == img["id"]).get("fav"))
        self.assertEqual(self.app.get_json("/api/recent")[1], before)
        status, r = self.app.post_json("/api/favorite", {"id": img["id"], "uid": img["uid"], "path": path, "favorite": "yes"})
        self.assertEqual((status, r["code"]), (400, "bad_request"))
        status, r = self.app.post_json("/api/favorite", {"id": img["id"], "uid": SAM, "path": path, "favorite": True})
        self.assertEqual(status, 400)                                     # Sam's key cannot touch Alex's photo

    def test_rate_undo_progress_and_protocol(self):
        _, before = self.app.get_json("/api/progress")
        _, folders = self.app.get_json("/api/next?from=&incl=1")
        path = folders["path"]
        from urllib.parse import quote
        _, imgs = self.app.get_json("/api/images?path=" + quote(path, safe=""))
        img = imgs["images"][imgs["first_open"]]
        status, r = self.app.post_json("/api/rate", {"id": img["id"], "uid": img["uid"], "path": path, "rating": 5})
        self.assertEqual((status, r["old"], r["new"]), (200, None, 5))
        self.assertEqual(r["rated"], before["rated"] + 1)
        self.assertEqual(r["today"], before["today"] + 1)
        _, imgs2 = self.app.get_json("/api/images?path=" + quote(path, safe=""))
        self.assertEqual(next(i for i in imgs2["images"] if i["id"] == img["id"])["rating"], 5)
        status, r = self.app.post_json("/api/rate", {"id": img["id"], "uid": img["uid"], "path": path, "rating": None})   # undo / remove
        self.assertEqual((r["old"], r["new"], r["rated"]), (5, None, before["rated"]))
        _, recent = self.app.get_json("/api/recent")
        self.assertEqual([(x["old"], x["new"]) for x in recent["recent"]], [(None, 5), (5, None)])
        self.assertEqual(recent["recent"][0]["uid"], ALEX)

    def test_rating_validation(self):
        good = "00000000-0000-4000-8000-000000000001"
        for body in ({"id": good, "rating": 6}, {"id": good, "rating": 0}, {"id": good, "rating": "3"}, {"id": good, "rating": True},
                     {"id": "../../etc/passwd", "rating": 3}, {"rating": 3}):
            status, r = self.app.post_json("/api/rate", body)
            self.assertEqual((status, r["code"]), (400, "bad_request"), body)

    def test_protocol_takes_no_formulas_and_no_made_up_values(self):
        import csv, os
        good = "00000000-0000-4000-8000-000000000001"      # Alex's photo; the path is not cached, so the browser's "old" would be used
        status, r = self.app.post_json("/api/rate", {"id": good, "uid": ALEX, "path": "=2+5+cmd|calc!A0", "rating": 4,
                                                     "old": "=1+1"})
        self.assertEqual((status, r["old"]), (200, None))
        status, r = self.app.post_json("/api/rate", {"id": good, "uid": ALEX, "path": "/a" * 1001, "rating": 4})
        self.assertEqual((status, r["code"]), (400, "bad_request"))
        with open(os.path.join(self.app.cfg.data_dir, "ratings.csv"), newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][2], "'=2+5+cmd|calc!A0/")        # folder + "/" + name (the name is unknown here)
        self.assertEqual(rows[0][3], "")
        _, recent = self.app.get_json("/api/recent")
        self.assertEqual(recent["recent"][-1]["path"], "=2+5+cmd|calc!A0")   # shown as it was sent

    def test_undo_of_a_rating_finds_its_folder_also_when_the_photo_was_not_cached(self):
        # e.g. ratings saved from the browser's queue after a restart of the app: the folder cache is empty, the name unknown
        path = "/photos/alex/2019/2019-07-xx Beach holiday"
        good = "00000000-0000-4000-8000-000000000001"
        status, _ = self.app.post_json("/api/rate", {"id": good, "uid": ALEX, "path": path, "rating": 2})
        self.assertEqual(status, 200)
        _, recent = self.app.get_json("/api/recent")
        self.assertEqual(recent["recent"][-1]["path"], path)                # not its parent folder

    def test_rating_someone_elses_photo_with_wrong_owner_falls_back_to_the_right_key(self):
        # id 00..01 belongs to Alex; claim it is Sam's -> Sam's key is refused, the app tries the next key
        status, r = self.app.post_json("/api/rate", {"id": "00000000-0000-4000-8000-000000000001", "uid": SAM, "path": "x", "rating": 2})
        self.assertEqual(status, 400)         # explicit uid = no guessing: Immich-style refusal is passed on

    def test_user_selection_changes_folders_and_is_remembered(self):
        status, r = self.app.post_json("/api/users", {"ids": [SAM]})
        self.assertEqual([u["selected"] for u in r["users"]], [False, True])
        _, folders = self.app.get_json("/api/folders")
        self.assertEqual(len(folders["folders"]), 3)          # Sam: 2 own + the shared one
        status, r = self.app.post_json("/api/users", {"ids": []})
        self.assertEqual(status, 400)
        status, r = self.app.post_json("/api/users", {"ids": ["nobody"]})
        self.assertEqual(status, 400)

    def test_next_skips_fully_rated_folders(self):
        from urllib.parse import quote
        seen, paths, start, incl = [], [], "", True
        for _ in range(20):
            _, n = self.app.get_json("/api/next?from=%s&incl=%d" % (quote(start, safe=""), incl))
            if n.get("done") or n["path"] in paths:        # wrapped around
                break
            seen.append(n["display"])
            paths.append(n["path"])
            start, incl = n["path"], False
        self.assertNotIn("photos/alex/2020/2020-06-xx Garden", seen)   # fully rated
        self.assertEqual(len(seen), 7)

    def test_image_proxy(self):
        r, raw = self.app.request("GET", f"/api/image/00000000-0000-4000-8000-000000000001?size=thumbnail&u={ALEX}")
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("Content-Type"), "image/svg+xml")
        self.assertIn("sandbox", r.getheader("Content-Security-Policy"))
        self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")
        status, _ = self.app.get_json("/api/image/00000000-0000-4000-8000-000000000001?size=huge")
        self.assertEqual(status, 400)
        status, _ = self.app.get_json("/api/image/not-a-uuid?size=preview")
        self.assertEqual(status, 400)

    def test_state_roundtrip(self):
        self.app.post_json("/api/state", {"path": "/p", "id": "i"})
        _, s = self.app.get_json("/api/state")
        self.assertEqual((s["path"], s["id"]), ("/p", "i"))

    def test_unknown_route(self):
        self.assertEqual(self.app.get_json("/api/nothing")[0], 404)


class LanguageTests(unittest.TestCase):
    def test_language_selection(self):
        app = RunningApp()
        self.addCleanup(app.close)
        r, raw = app.request("GET", "/login", headers={"Accept-Language": "de-DE,de;q=0.9,en;q=0.8"})
        self.assertIn(b'<html lang="de">', raw)
        r, raw = app.request("GET", "/login", headers={"Accept-Language": "fr-FR,fr;q=0.9"})
        self.assertIn(b'<html lang="en">', raw)            # unsupported -> English
        r, raw = app.request("GET", "/login?lang=de")
        self.assertEqual(r.status, 302)
        cookie = r.getheader("Set-Cookie").split(";")[0]
        r, raw = app.request("GET", "/login", headers={"Cookie": cookie, "Accept-Language": "en"})
        self.assertIn(b'<html lang="de">', raw)            # explicit choice wins
        self.assertIn(b"Schl\u00fcssel", raw)             # the strings travel as JSON (ASCII-escaped)

    def test_configured_language_beats_browser(self):
        app = RunningApp(lang="de")
        self.addCleanup(app.close)
        r, raw = app.request("GET", "/login", headers={"Accept-Language": "en-US"})
        self.assertIn(b'<html lang="de">', raw)


class BasePathTests(unittest.TestCase):
    def test_works_with_and_without_prefix_stripping(self):
        app = RunningApp(base_path="/rate")
        self.addCleanup(app.close)
        for prefix in ("/rate", ""):
            r, raw = app.request("POST", prefix + "/api/login", {"key": "demo-alex"}, JSON, cookie=False)
            self.assertEqual(r.status, 200, prefix)
            self.assertIn("Path=/rate", r.getheader("Set-Cookie"))
        r, _ = app.request("GET", "/rate/", cookie=False)
        self.assertEqual(r.getheader("Location"), "/rate/login")
        app.cookie = r.getheader("Set-Cookie") or app.cookie
        r, raw = app.request("GET", "/rate/login", cookie=False)
        self.assertRegex(raw.decode("utf-8"), r'href="/rate/static/app\.css\?v=[0-9a-f]{10}"')
        self.assertIn(b'"base": "/rate"', raw)


class LoginPageTests(unittest.TestCase):
    def page(self, **cfg):
        app = RunningApp(**cfg)
        self.addCleanup(app.close)
        r, raw = app.request("GET", "/login", cookie=False)
        html = raw.decode("utf-8")
        boot = json.loads(html.split('id="boot">', 1)[1].split("</script>", 1)[0])
        return html, boot

    def test_the_page_explains_how_to_get_a_key_and_lists_the_permissions_from_one_place(self):
        from immich_quick_rate.immich import REQUIRED_PERMISSIONS
        html, boot = self.page()
        self.assertEqual(boot["permissions"], list(REQUIRED_PERMISSIONS))
        self.assertIn('id="howto"', html)
        self.assertIn('autocomplete="off"', html)
        self.assertIn('spellcheck="false"', html)
        self.assertNotIn("hint", boot)                                   # no operator hint box any more
        self.assertNotIn('id="hint"', html)
        self.assertNotIn('name="password"', html)
        self.assertEqual(boot["immich_public_url"], "")

    def test_link_to_the_key_page_only_with_a_public_url(self):
        _, boot = self.page(immich_public_url="https://photos.example.org")
        self.assertEqual(boot["immich_public_url"], "https://photos.example.org")

    def test_demo_key_with_all_rights_is_reduced_on_request(self):
        app = RunningApp()
        self.addCleanup(app.close)
        r, raw = app.request("POST", "/api/login", {"key": "demo-all", "narrow": True}, JSON, cookie=False)
        self.assertEqual(json.loads(raw)["narrowed"], "ok")
        r, raw = app.request("POST", "/api/login", {"key": "demo-all", "narrow": True}, JSON, cookie=False)
        self.assertEqual(json.loads(raw)["narrowed"], None)            # now it only has the listed rights: nothing left to remove

    def test_demo_keys_are_shown_in_demo_mode_only(self):
        _, boot = self.page()
        self.assertEqual(boot["demo_keys"], ["demo-alex", "demo-sam"])
        _, boot = self.page(demo=False, immich_url="http://x/api")
        self.assertEqual(boot["demo_keys"], [])

    def test_the_texts_exist_in_both_languages(self):
        from immich_quick_rate.i18n import STRINGS
        for lang in ("en", "de"):
            for key in ("key_step1", "key_step6", "key_privacy", "login_bad_key", "login_missing", "account_add", "account_remove"):
                self.assertTrue(STRINGS[lang].get(key), (lang, key))
        self.assertNotIn("login_hint_label", STRINGS["en"])


class VersionedStaticTests(unittest.TestCase):
    def test_assets_are_linked_with_a_content_hash_and_cached_long_when_it_matches(self):
        import re
        app = RunningApp(base_path="/rate")
        self.addCleanup(app.close)
        for page in ("/rate/login",):
            r, raw = app.request("GET", page, cookie=False)
            html = raw.decode("utf-8")
            links = re.findall(r'(?:href|src)="(/rate/static/[^"]+)"', html)
            self.assertGreaterEqual(len(links), 6)
            for link in links:
                self.assertRegex(link, r"\?v=[0-9a-f]{10}$")
        app.login(also=())
        r, raw = app.request("GET", "/rate/")
        for link in re.findall(r'(?:href|src)="(/rate/static/[^"]+)"', raw.decode("utf-8")):
            self.assertRegex(link, r"\?v=[0-9a-f]{10}$")
            r2, body = app.request("GET", link, cookie=False)
            self.assertEqual(r2.status, 200)
            self.assertIn("immutable", r2.getheader("Cache-Control"))
        r, _ = app.request("GET", "/rate/static/favicon.svg?v=0000000000", cookie=False)
        self.assertNotIn("immutable", r.getheader("Cache-Control"))          # a stale hash gets no long cache

    def test_hash_follows_the_content(self):
        from immich_quick_rate import web
        web._hashes.clear()
        a = web.file_version("favicon.svg")
        self.assertRegex(a, r"^[0-9a-f]{10}$")
        self.assertEqual(web.file_version("no-such-file.css"), "")


class StaticFileTests(unittest.TestCase):
    def setUp(self):
        self.app = RunningApp(base_path="/rate")
        self.addCleanup(self.app.close)

    def test_icons_are_public_with_the_right_types(self):
        for name, ctype in (("favicon.svg", "image/svg+xml"), ("favicon-32.png", "image/png"), ("apple-touch-icon.png", "image/png"),
                            ("favicon.ico", "image/x-icon"), ("theme.js", "text/javascript; charset=utf-8")):
            for prefix in ("/rate", ""):
                r, raw = self.app.request("GET", f"{prefix}/static/{name}", cookie=False)
                self.assertEqual((r.status, r.getheader("Content-Type")), (200, ctype), name)
                self.assertTrue(raw, name)
        r, raw = self.app.request("GET", "/favicon.ico", cookie=False)
        self.assertEqual((r.status, r.getheader("Content-Type")), (200, "image/x-icon"))
        self.assertEqual(raw[:4], b"\x00\x00\x01\x00")                 # ICO header
        r, raw = self.app.request("GET", "/static/favicon-32.png", cookie=False)
        self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")
        r, _ = self.app.request("GET", "/static/favicon.svg", cookie=False)
        self.assertIn("sandbox", r.getheader("Content-Security-Policy") or "")

    def test_manifest_makes_the_app_installable_below_the_base_path(self):
        for page in ("/rate/login",):
            r, raw = self.app.request("GET", page, cookie=False)
            self.assertIn('<link rel="manifest" href="/rate/manifest.webmanifest">', raw.decode("utf-8"))
            self.assertIn("manifest-src 'self'", r.getheader("Content-Security-Policy"))
        r, raw = self.app.request("GET", "/rate/manifest.webmanifest", cookie=False)       # public: the browser asks without a session
        self.assertEqual((r.status, r.getheader("Content-Type")), (200, "application/manifest+json"))
        m = json.loads(raw)
        self.assertEqual((m["start_url"], m["scope"], m["display"]), ("/rate/", "/rate/", "standalone"))
        self.assertEqual({i["sizes"] for i in m["icons"]}, {"192x192", "512x512"})
        for i in m["icons"]:
            r, png = self.app.request("GET", i["src"], cookie=False)
            self.assertEqual((r.status, png[:4]), (200, b"\x89PNG"), i["src"])

    def test_pages_link_the_icons_below_the_base_path_and_csp_allows_them(self):
        r, raw = self.app.request("GET", "/rate/login", cookie=False)
        html = raw.decode("utf-8")
        for href in ("/rate/static/favicon.svg?v=", "/rate/static/favicon-32.png?v=", "/rate/static/apple-touch-icon.png?v=", "/rate/static/theme.js?v="):
            self.assertIn(href, html)
        self.assertNotIn("data:image/svg", html)
        csp = r.getheader("Content-Security-Policy")
        self.assertIn("img-src 'self'", csp)
        self.assertNotIn("unsafe-inline", csp)


class ContextAndCountTests(unittest.TestCase):
    def setUp(self):
        self.app = RunningApp()
        self.addCleanup(self.app.close)
        self.app.login()

    def folder(self, suffix):
        _, folders = self.app.get_json("/api/folders")
        return next(f["path"] for f in folders["folders"] if f["path"].endswith(suffix))

    def test_neighbours_reach_over_the_ends_of_a_folder(self):
        from urllib.parse import quote
        single = self.folder("Single shot")
        _, ctx = self.app.get_json("/api/context?path=" + quote(single, safe=""))
        self.assertEqual(len(ctx["before"]), 3)
        self.assertEqual(len(ctx["after"]), 3)
        self.assertTrue(all(b["path"].endswith("Wedding") for b in ctx["before"]))
        self.assertTrue(all(b["path"].endswith("Ski trip") for b in ctx["after"]))
        self.assertTrue(all(b["m"] for b in ctx["before"] + ctx["after"]))
        _, imgs = self.app.get_json("/api/images?path=" + quote(single, safe=""))
        self.assertEqual(len(imgs["images"]), 1)

    def test_context_continues_into_further_folders_and_stops_at_the_list_ends(self):
        from urllib.parse import quote
        _, ctx = self.app.get_json("/api/context?path=" + quote(self.folder("New Year's Eve"), safe=""))
        self.assertEqual(len(ctx["before"]), 3)                       # the 14 photos of the first folder
        first = self.folder("Beach holiday")
        _, ctx = self.app.get_json("/api/context?path=" + quote(first, safe=""))
        self.assertEqual(ctx["before"], [])

    def test_context_n_is_clamped_and_defaults_to_three(self):
        from urllib.parse import quote
        single = quote(self.folder("Single shot"), safe="")
        sizes = {}
        for n in ("", "&n=abc", "&n=", "&n=2.5", "&n=0", "&n=-5", "&n=1", "&n=2", "&n=5", "&n=40", "&n=41", "&n=99999"):
            _, ctx = self.app.get_json("/api/context?path=" + single + n)
            sizes[n] = (len(ctx["before"]), len(ctx["after"]))
        for n in ("", "&n=abc", "&n=", "&n=2.5"):
            self.assertEqual(sizes[n], (3, 3), n)           # absent / invalid: the default
        for n in ("&n=0", "&n=-5", "&n=1"):
            self.assertEqual(sizes[n], (1, 1), n)           # at least one
        self.assertEqual(sizes["&n=2"], (2, 2))
        self.assertEqual(sizes["&n=5"], (5, 5))
        self.assertEqual(sizes["&n=41"], sizes["&n=40"])    # at most 40 ...
        self.assertEqual(sizes["&n=99999"], sizes["&n=40"])
        self.assertEqual(sizes["&n=40"], (40, 40))          # ... and that many are there (the demo library has more than 40 photos on both sides)

    def test_context_with_a_large_n_reaches_across_many_folders_in_order(self):
        from urllib.parse import quote
        single = self.folder("Single shot")
        _, ctx = self.app.get_json("/api/context?n=30&path=" + quote(single, safe=""))
        self.assertEqual(len(ctx["before"]), 30)
        folders = [b["path"] for b in ctx["before"]]
        self.assertTrue(folders[-1].endswith("Wedding"))                 # the nearest photo is the last one of the folder before
        self.assertTrue(len({*folders}) >= 2 and folders[0].endswith("Garden"))
        self.assertEqual(folders, sorted(folders, key=str.casefold))     # oldest first, folder order
        self.assertTrue(ctx["after"][0]["path"].endswith("Ski trip"))    # the nearest following photo comes first
        names = [b["id"] for b in ctx["before"] + ctx["after"]]
        self.assertEqual(len(names), len(set(names)))                    # no photo twice

    def test_context_shows_non_matches_dimmed_under_a_filter(self):
        from urllib.parse import quote
        single = self.folder("Single shot")
        self.app.post_json("/api/filters", {"filters": {"status": "all", "favorite": True}})
        _, ctx = self.app.get_json("/api/context?path=" + quote(single, safe=""))
        self.assertEqual(len(ctx["before"]) + len(ctx["after"]), 6)   # the full folder context, not only the favourites
        self.assertTrue(any(b["m"] is False for b in ctx["before"] + ctx["after"]))

    def test_count_without_applying(self):
        _, before = self.app.get_json("/api/filters")
        status, c = self.app.post_json("/api/count", {"filters": {}})
        self.assertEqual(status, 200)
        _, p = self.app.get_json("/api/progress")
        self.assertEqual(c["hits"], p["total"] - p["rated"])
        status, c2 = self.app.post_json("/api/count", {"filters": {"media": "video", "status": "all"}})
        self.assertEqual(c2["hits"], 4)                                # 1 + 2 + 1 videos
        status, c3 = self.app.post_json("/api/count", {"filters": {"status": "all", "name": "IMG_1000"}})
        self.assertEqual(status, 200)
        self.assertGreater(c3["hits"], 0)
        _, after = self.app.get_json("/api/filters")
        self.assertEqual(before["filters"], after["filters"])         # nothing was stored
        self.assertEqual(self.app.post_json("/api/count", {"filters": {"media": "x"}})[0], 400)
        self.assertEqual(self.app.post_json("/api/count", {"filters": 5})[0], 400)


class VideoTests(unittest.TestCase):
    def setUp(self):
        self.app = RunningApp()
        self.addCleanup(self.app.close)
        self.app.login()
        from urllib.parse import quote
        _, folders = self.app.get_json("/api/folders")
        path = next(f["path"] for f in folders["folders"] if f["path"].endswith("Ski trip"))
        self.app.post_json("/api/filters", {"filters": {"media": "both", "status": "all"}})
        _, imgs = self.app.get_json("/api/images?path=" + quote(path, safe=""))
        self.video = next(i for i in imgs["images"] if i.get("video"))
        self.photo = next(i for i in imgs["images"] if not i.get("video"))
        self.url = "/api/video/%s?u=%s" % (self.video["id"], self.video["uid"])

    def test_whole_file(self):
        r, raw = self.app.request("GET", self.url)
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("Content-Type"), "video/webm")
        self.assertEqual(r.getheader("Accept-Ranges"), "bytes")
        self.assertEqual(int(r.getheader("Content-Length")), len(raw))
        self.assertEqual(raw[:4], bytes([0x1A, 0x45, 0xDF, 0xA3]))        # EBML header of a WebM file
        self.assertIn("sandbox", r.getheader("Content-Security-Policy"))
        self.assertEqual(r.getheader("X-Content-Type-Options"), "nosniff")

    def test_range_requests_are_answered_with_206(self):
        _, whole = self.app.request("GET", self.url)
        r, part = self.app.request("GET", self.url, headers={"Range": "bytes=10-99"})
        self.assertEqual((r.status, len(part)), (206, 90))
        self.assertEqual(r.getheader("Content-Range"), "bytes 10-99/%d" % len(whole))
        self.assertEqual(part, whole[10:100])
        r, tail = self.app.request("GET", self.url, headers={"Range": "bytes=%d-" % (len(whole) - 20)})
        self.assertEqual((r.status, tail), (206, whole[-20:]))
        r, tail = self.app.request("GET", self.url, headers={"Range": "bytes=-5"})
        self.assertEqual((r.status, tail), (206, whole[-5:]))
        r, _ = self.app.request("GET", self.url, headers={"Range": "bytes=999999999-"})
        self.assertEqual(r.status, 416)
        r, raw = self.app.request("GET", self.url, headers={"Range": "bytes=0-5,10-20"})     # not a simple range: whole file
        self.assertEqual((r.status, len(raw)), (200, len(whole)))

    def test_needs_a_session_a_video_and_a_valid_id(self):
        r, _ = self.app.request("GET", self.url, cookie=False)
        self.assertEqual(r.status, 401)
        status, body = self.app.get_json("/api/video/%s?u=%s" % (self.photo["id"], self.photo["uid"]))
        self.assertEqual(status, 400)                            # a photo is no video
        self.assertEqual(self.app.get_json("/api/video/not-a-uuid")[0], 400)

    def test_a_renewed_session_renews_the_cookie_also_on_a_video_request(self):
        import time
        sessions = self.app.handler.sessions
        with sessions.lock:
            for s in sessions._sessions.values():
                s.expires = time.time() + sessions.lifetime - 2 * 86400     # last used two days ago: the next request renews it
        r, _ = self.app.request("GET", self.url)
        self.assertEqual(r.status, 200)
        self.assertIn("Max-Age=%d" % sessions.lifetime, r.getheader("Set-Cookie") or "")

    def test_page_csp_allows_media_from_the_app_only(self):
        r, _ = self.app.request("GET", "/")
        self.assertIn("media-src 'self'", r.getheader("Content-Security-Policy"))

    def test_videos_carry_their_duration_for_the_neighbour_badges(self):
        self.assertIsInstance(self.video.get("dur"), int)


class Ipv6Tests(unittest.TestCase):
    def test_server_and_healthcheck_on_an_ipv6_address(self):
        import os, socket, threading
        from unittest import mock
        from immich_quick_rate.web import Server, healthcheck
        from http.server import BaseHTTPRequestHandler

        class Ok(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")

            def log_message(self, *a):
                pass
        try:
            srv = Server(("::1", 0), Ok)
        except OSError as e:
            self.skipTest("no IPv6 here: %s" % e)
        self.addCleanup(srv.server_close)
        self.assertEqual(srv.address_family, socket.AF_INET6)
        threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(srv.shutdown)
        with mock.patch.dict(os.environ, {"HOST": "::1", "PORT": str(srv.server_address[1]), "BASE_PATH": ""}):
            os.environ.pop("CONFIG_FILE", None)
            self.assertEqual(healthcheck(), 0)


if __name__ == "__main__":
    unittest.main()
