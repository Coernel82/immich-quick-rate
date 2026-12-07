"""Filters: validation, translation into Immich's search filter, and the app logic around them (demo backend)."""
import json
import os
import unittest
from urllib.parse import quote

from immich_quick_rate import filters as F
from immich_quick_rate.demo import (ALBUM_FAMILY, ALEX, SAM, MB, PEOPLE, TAG_HOLIDAY, DemoBackend)
from immich_quick_rate.immich import AppError
from tests.helpers import RunningApp

ANNA = {"id": PEOPLE[ALEX][0][0], "name": "Anna", "u": [ALEX]}
DORA = {"id": PEOPLE[SAM][1][0], "name": "Dora", "u": [SAM]}


class NormalizeTests(unittest.TestCase):
    def test_defaults_and_unknown_keys(self):
        f = F.normalize({"whatever": 1})
        self.assertEqual(f, F.DEFAULTS)
        self.assertTrue(F.is_default(f))
        self.assertFalse(F.needs_search(f))

    def test_which_criteria_need_a_search(self):
        for change in ({"media": "video"}, {"status": "1"}, {"status": "rejected"}, {"size_min": 1}, {"favorite": True},
                       {"name": "x"}, {"make": "Canon"}, {"city": "Verona"}, {"date_from": "2020-01-01"}, {"people": [ANNA]}):
            self.assertTrue(F.needs_search(F.normalize(change)), change)
        for change in ({"media": "both"}, {"status": "all"}, {"media": "photo", "status": "unrated"}):
            self.assertFalse(F.needs_search(F.normalize(change)), change)

    def test_invalid_input_is_a_400(self):
        for bad in ({"media": "audio"}, {"status": "6"}, {"status": 3.5}, {"size_min": -1}, {"size_min": "x"}, {"size_min": True},
                    {"size_min": 5, "size_max": 1}, {"date_from": "2020-13-01"}, {"date_from": "2021-01-02", "date_to": "2021-01-01"},
                    {"make": 5}, {"make": "x" * 300}, {"favorite": "yes"}, {"people": "Anna"}, {"people": [{"id": "nope"}]},
                    {"people": [{"id": ANNA["id"], "u": "x"}]}, {"people": [ANNA] * 1 + [dict(ANNA, id="1" * 8)]}, "text"):
            with self.assertRaises(AppError, msg=bad) as cm:
                F.normalize(bad)
            self.assertEqual(cm.exception.status, 400)

    def test_revision_combinations(self):
        self.assertEqual(F.normalize({"status": "5,rejected,1"})["status"], "1,5,rejected")    # fixed order, so equal choices are equal
        self.assertEqual(F.normalize({"status": ["4", 5, "4"]})["status"], "4,5")
        self.assertEqual(F.normalize({"status": 3})["status"], "3")
        self.assertEqual(F.normalize({"status": ["all"]})["status"], "all")
        self.assertTrue(F.needs_search(F.normalize({"status": "4,5"})))
        for bad in ("unrated,4", "all,5", "", "4,", "4,6", [], [True], [4.5], ["4", None], ["1"] * 7):
            with self.assertRaises(AppError, msg=bad):
                F.normalize({"status": bad})

    def test_exact_values_keep_their_blanks(self):
        f = F.normalize({"make": "KONICA MINOLTA DIGITAL CAMERA ", "name": "  x  ", "city": "   "})
        self.assertEqual((f["make"], f["name"], f["city"]), ("KONICA MINOLTA DIGITAL CAMERA ", "x", ""))

    def test_status_ok(self):
        self.assertTrue(F.status_ok("unrated", None))
        self.assertFalse(F.status_ok("unrated", 3))
        self.assertTrue(F.status_ok("all", 3) and F.status_ok("all", None))
        self.assertTrue(F.status_ok("3", 3))
        self.assertFalse(F.status_ok("3", None))
        self.assertTrue(F.status_ok("rejected", -1))
        self.assertFalse(F.status_ok("rejected", 1) or F.status_ok("rejected", None))
        self.assertTrue(F.status_ok("4,5", 4) and F.status_ok("4,5", 5))
        self.assertFalse(F.status_ok("4,5", 3) or F.status_ok("4,5", None) or F.status_ok("4,5", -1))
        self.assertTrue(F.status_ok("1,rejected", -1) and F.status_ok("1,rejected", 1))

    def test_duration(self):
        self.assertEqual(F.duration_seconds(35774), 35)
        self.assertEqual(F.duration_seconds("0:01:05.250000"), 65)
        self.assertIsNone(F.duration_seconds(None))


class BuildFilterTests(unittest.TestCase):
    def build(self, uid=ALEX, **kw):
        return F.build_filter(F.normalize(kw), uid)

    def test_base(self):
        self.assertEqual(self.build(), {"visibility": {"eq": "timeline"}, "trashedAt": {"eq": None}, "type": {"eq": "IMAGE"}})
        self.assertEqual(self.build(media="both")["type"], {"in": ["IMAGE", "VIDEO"]})
        self.assertEqual(self.build(media="video")["type"], {"eq": "VIDEO"})

    def test_rating_is_sent_only_for_a_chosen_rating(self):
        self.assertNotIn("rating", self.build(status="unrated"))      # the app evaluates unrated / all itself
        self.assertNotIn("rating", self.build(status="all"))
        self.assertEqual(self.build(status="4")["rating"], {"eq": 4})
        self.assertEqual(self.build(status="rejected")["rating"], {"eq": -1})
        self.assertEqual(self.build(status="5,4")["rating"], {"in": [4, 5]})
        self.assertEqual(self.build(status="1,rejected")["rating"], {"in": [-1, 1]})

    def test_size_date_text(self):
        q = self.build(size_min=10, size_max=100.5, date_from="2024-06-01", date_to="2024-06-30", make="Canon", model="EOS R6",
                       country="Italy", city="Verona", favorite=True, name="50%_x")
        self.assertEqual(q["fileSizeInBytes"], {"gte": 10 * MB, "lte": int(100.5 * MB)})
        self.assertEqual(q["takenAt"], {"gte": "2024-06-01T00:00:00.000Z", "lt": "2024-07-01T00:00:00.000Z"})   # end day is inclusive
        self.assertEqual((q["make"], q["model"], q["country"], q["city"]), ({"eq": "Canon"}, {"eq": "EOS R6"}, {"eq": "Italy"}, {"eq": "Verona"}))
        self.assertEqual(q["isFavorite"], {"eq": True})
        self.assertEqual(q["originalFileName"], {"like": "%50\\%\\_x%"})          # LIKE wildcards in the text are escaped

    def test_ids_are_per_user(self):
        shared = {"id": ALBUM_FAMILY, "name": "Family", "u": [ALEX, SAM]}
        self.assertEqual(self.build(ALEX, people=[ANNA], albums=[shared])["personIds"], {"all": [ANNA["id"]]})
        self.assertEqual(self.build(SAM, albums=[shared])["albumIds"], {"any": [ALBUM_FAMILY]})
        self.assertIsNone(self.build(SAM, people=[ANNA]))         # Anna is unknown to Sam: nothing can match for him
        self.assertEqual(self.build(ALEX, tags=[{"id": TAG_HOLIDAY, "name": "t", "u": [ALEX]}])["tagIds"], {"all": [TAG_HOLIDAY]})


class FilterApiTests(unittest.TestCase):
    def setUp(self):
        self.app = RunningApp()
        self.addCleanup(self.app.close)
        self.app.login()

    def set(self, **kw):
        status, r = self.app.post_json("/api/filters", {"filters": kw})
        self.assertEqual(status, 200, r)
        return r

    def folders(self):
        return {f["display"].split("/", 1)[1]: f.get("n") for f in self.app.get_json("/api/folders")[1]["folders"]}

    def images(self, path):
        return self.app.get_json("/api/images?path=" + quote(path, safe=""))[1]

    def target_paths(self):
        return {f["path"]: f.get("n") for f in self.app.get_json("/api/folders")[1]["folders"]}

    def test_default_is_the_classic_behaviour(self):
        _, r = self.app.get_json("/api/filters")
        self.assertEqual((r["active"], r["search"], r["filters"]), (False, False, F.DEFAULTS))
        self.assertTrue(r["caps"]["search"])
        self.assertEqual(len(self.folders()), 9)
        self.assertNotIn("n", next(iter(self.app.get_json("/api/folders")[1]["folders"])))      # no counts without a search
        _, p = self.app.get_json("/api/progress")
        self.assertNotEqual(p.get("mode"), "filtered")

    def test_videos(self):
        r = self.set(media="video", status="all")
        self.assertTrue(r["active"] and r["search"])
        self.assertEqual(self.folders(), {"alex/2021/2021-08-14 Wedding": 1, "alex/2022/2022-03-xx Ski trip": 2,
                                          "sam/2026/2026-09-28": 1})
        path = next(p for p in self.target_paths() if p.endswith("Wedding"))
        imgs = self.images(path)
        self.assertEqual(len(imgs["images"]), 22)                              # the whole folder is context, videos included
        self.assertEqual([i["m"] for i in imgs["images"]].count(True), 1)
        video = next(i for i in imgs["images"] if i["m"])
        self.assertTrue(video["video"] and video["dur"] > 0)
        self.assertEqual(imgs["first_open"], imgs["images"].index(video))
        self.assertEqual(imgs["targets"], 1)

    def test_photos_only_folder_has_no_videos(self):
        path = next(p for p in self.target_paths() if p.endswith("Wedding"))
        self.assertEqual(len(self.images(path)["images"]), 21)
        self.set(media="both")
        self.assertEqual(len(self.images(path)["images"]), 22)

    def test_file_size(self):
        self.set(media="both", status="all", size_min=100)
        path = next(p for p in self.target_paths() if p.endswith("Ski trip"))
        hits = [i for i in self.images(path)["images"] if i["m"]]
        self.assertEqual(len(hits), 1)
        self.assertGreater(hits[0]["size"], 100 * MB)
        self.set(status="all", size_max=1)
        small = [i for f in self.target_paths() for i in self.images(f)["images"] if i["m"]]
        self.assertTrue(small and all(i["size"] <= MB for i in small))

    def test_exact_stars_and_rejected(self):
        self.set(status="1")
        self.assertEqual(self.folders(), {"alex/2019/2019-07-xx Beach holiday": 1, "alex/2022/2022-03-xx Ski trip": 1})
        self.set(status="rejected")
        self.assertEqual(self.folders(), {"alex/2022/2022-03-xx Ski trip": 1})
        _, p = self.app.get_json("/api/progress")
        self.assertEqual((p["mode"], p["matching"], p["total"]), ("filtered", 1, None))

    def test_revision_of_several_ratings(self):
        self.set(status="1,rejected")
        self.assertEqual(self.folders(), {"alex/2019/2019-07-xx Beach holiday": 1, "alex/2022/2022-03-xx Ski trip": 2})
        _, p = self.app.get_json("/api/progress")
        self.assertEqual((p["mode"], p["matching"], p["total"]), ("filtered", 3, None))
        status, r = self.app.post_json("/api/count", {"filters": {"status": ["1", "rejected"]}})
        self.assertEqual((status, r["hits"]), (200, 3))

    def test_all_ratings_are_navigable(self):
        self.set(status="all", country="Italy")
        imgs = self.images(next(p for p in self.target_paths() if p.endswith("Wedding")))
        self.assertTrue(any(i["rating"] is not None and i["m"] for i in imgs["images"]))      # rated photos count as hits
        self.assertEqual(imgs["targets"], sum(1 for i in imgs["images"] if i["m"]))

    def test_date_camera_place_favorite_name(self):
        self.set(status="all", date_from="2021-01-01", date_to="2021-12-31")
        self.assertEqual(self.folders(), {"alex/2021/2021-08-14 Wedding": 21})
        self.set(status="all", make="Canon")
        self.assertTrue(len(self.folders()) > 1)
        self.assertTrue(all(i["m"] is not None for i in self.images(next(iter(self.target_paths())))["images"]))
        self.set(status="all", country="Italy", city="Verona")
        self.assertEqual(self.folders(), {"alex/2021/2021-08-14 Wedding": 21})
        self.set(status="all", country="Italy", city="Nowhere")
        self.assertEqual(self.folders(), {})
        self.set(status="all", favorite=True)
        self.assertEqual(sum(self.folders().values()), 8)               # 6 of Alex + 2 of Sam
        self.set(status="all", name="img_1007")                          # case-insensitive, "_" is escaped text, not a wildcard
        self.assertTrue(self.folders())
        self.set(status="all", name="IMG-1007")
        self.assertEqual(self.folders(), {})

    def test_people_albums_tags_are_per_user(self):
        self.set(status="all", people=[ANNA])
        total_anna = sum(self.folders().values())
        self.assertGreater(total_anna, 0)
        self.assertTrue(all(p.startswith("/photos/alex") for p in self.target_paths()))   # Sam has no 'Anna'
        self.set(status="all", people=[ANNA, DORA])        # each user is searched with the people of his own library
        self.assertTrue(any(p.startswith("/photos/alex") for p in self.target_paths()))
        self.assertTrue(any(p.startswith("/photos/sam") for p in self.target_paths()))
        self.set(status="all", albums=[{"id": ALBUM_FAMILY, "name": "Family", "u": [ALEX, SAM]}])
        self.assertEqual(self.folders(), {"alex/2022/2022-03-xx Ski trip": 14})         # 9 photos of Alex + 5 of Sam
        self.set(status="all", tags=[{"id": TAG_HOLIDAY, "name": "holiday", "u": [ALEX, SAM]}])
        self.assertTrue(self.folders())

    def test_unrated_with_other_criterion_progress_and_rating_updates(self):
        self.set(country="Italy")                    # status stays 'unrated'
        _, p = self.app.get_json("/api/progress")
        self.assertEqual((p["mode"], p["total"], p["rated"], p["matching"]), ("filtered", 21, 3, 18))
        path = next(iter(self.target_paths()))
        imgs = self.images(path)
        img = imgs["images"][imgs["first_open"]]
        status, r = self.app.post_json("/api/rate", {"id": img["id"], "uid": img["uid"], "path": path, "rating": 4})
        self.assertEqual((status, r["mode"], r["rated"], r["total"], r["matching"]), (200, "filtered", 4, 21, 17))
        self.assertEqual(self.folders(), {"alex/2021/2021-08-14 Wedding": 17})
        again = self.images(path)
        self.assertEqual(again["targets"], 17)
        self.assertEqual(next(i for i in again["images"] if i["id"] == img["id"])["rating"], 4)
        self.app.post_json("/api/rate", {"id": img["id"], "uid": img["uid"], "path": path, "rating": None})
        self.assertEqual(self.images(path)["targets"], 18)               # undo: back among the unrated

    def test_next_and_search_only_in_folders_with_hits(self):
        self.set(status="all", country="Austria")
        _, n = self.app.get_json("/api/next?from=&incl=1")
        self.assertTrue(n["path"].endswith("Ski trip"))
        _, n = self.app.get_json("/api/next?from=%s&incl=0" % quote(n["path"], safe=""))
        self.assertTrue(n["path"].endswith("Ski trip"))                  # the only folder: wraps around
        self.set(status="all", country="Nowhere")
        self.assertEqual(self.app.get_json("/api/next?from=&incl=1")[1], {"done": True})

    def test_classic_all_ratings_and_both_media(self):
        r = self.set(status="all")
        self.assertFalse(r["search"])
        _, n = self.app.get_json("/api/next?from=&incl=1")
        self.assertIn("Beach", n["path"])
        _, p = self.app.get_json("/api/progress")
        self.assertNotEqual(p.get("mode"), "filtered")
        self.set(media="both")
        _, p2 = self.app.get_json("/api/progress")
        self.assertGreater(p2["total"], p["total"])                      # videos count, too

    def test_validation_and_csrf(self):
        for body in ({"filters": {"status": "9"}}, {"filters": "x"}, {}):
            self.assertEqual(self.app.post_json("/api/filters", body)[0], 400, body)
        r, _ = self.app.request("POST", "/api/filters", json.dumps({"filters": {}}), {"Content-Type": "application/json"})
        self.assertEqual(r.status, 403)
        self.assertEqual(self.app.get_json("/api/options?kind=bogus")[0], 400)
        self.assertEqual(self.app.get_json("/api/filters", cookie=False)[0], 401)

    def test_options(self):
        g = lambda q: self.app.get_json("/api/options?" + q)[1]["items"]
        self.assertEqual(g("kind=makes"), ["Apple", "Canon", "Google"])
        self.assertEqual(g("kind=models&make=Apple"), ["iPhone 13"])
        self.assertIn("Italy", g("kind=countries"))
        self.assertEqual(g("kind=cities&country=Italy"), ["Verona"])
        people = g("kind=people")
        self.assertEqual([p["name"] for p in people], ["Anna", "Ben", "Ben", "Carla", "Dora"])   # both users' lists, merged
        self.assertEqual({tuple(p["u"]) for p in people if p["name"] == "Ben"}, {(ALEX,), (SAM,)})
        albums = g("kind=albums")
        self.assertEqual([a["u"] for a in albums if a["id"] == ALBUM_FAMILY], [[ALEX, SAM]])      # the shared album once
        self.assertEqual(len(g("kind=tags")), 2)

    def test_filters_and_position_are_remembered_in_the_session_across_restarts(self):
        self.set(status="2", make="Canon")
        self.app.post_json("/api/state", {"path": "/p", "id": "i"})          # saving the position keeps the filters
        self.assertEqual(self.app.get_json("/api/filters")[1]["filters"]["make"], "Canon")
        # a new process on the same data directory
        from immich_quick_rate.web import Server, build_handler
        import threading
        from tests.helpers import Client
        handler = build_handler(self.app.cfg, DemoBackend())
        server = Server(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        c = Client(server.server_address[1])
        c.cookie = self.app.cookie
        _, f = c.get_json("/api/filters")
        self.assertEqual((f["filters"]["status"], f["filters"]["make"]), ("2", "Canon"))
        self.assertEqual(c.get_json("/api/state")[1]["path"], "/p")
        c2 = Client(server.server_address[1])                                 # nobody else sees them
        self.assertEqual(c2.get_json("/api/filters")[0], 401)

    def test_user_selection_applies_to_matches(self):
        self.set(status="all", media="video")
        self.assertEqual(sum(self.folders().values()), 4)
        self.app.post_json("/api/users", {"ids": [SAM]})
        self.assertEqual(self.folders(), {"sam/2026/2026-09-28": 1})


if __name__ == "__main__":
    unittest.main()
