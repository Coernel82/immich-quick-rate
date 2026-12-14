"""Compare mode: /api/similar (smart search + time window, bursts as the fallback) with the demo backend."""
import unittest

from immich_quick_rate.demo import ALEX, SAM, DemoBackend
from immich_quick_rate.immich import AppError
from tests.helpers import RunningApp

CITY = "/photos/alex/2023/2023-05-xx City break"
WEDDING = "/photos/alex/2021/2021-08-14 Wedding"
SKI = "/photos/alex/2022/2022-03-xx Ski trip"


class EverythingSimilar(DemoBackend):
    """A smart search that finds every photo of the whole demo library similar (also the other user's: Immich returns partners' photos)."""

    def similar_ids(self, acct, asset_id, pool):
        if self.assets[asset_id]["ownerId"] != self._uid(acct):
            raise AppError(400, "Not found or no asset.read access (demo)", "immich_400")
        return [(a["id"], a["originalPath"].rsplit("/", 1)[0], a["localDateTime"][:19]) for a in self.assets.values() if a["type"] == "IMAGE"]


class SimilarTests(unittest.TestCase):
    def app(self, backend=None, **cfg):
        app = RunningApp(backend=backend, **cfg)
        self.addCleanup(app.close)
        status, _ = app.login()[0].status, None
        self.assertEqual(status, 200)
        return app

    def images(self, app, path):
        status, r = app.get_json("/api/images?path=" + path.replace(" ", "%20"))
        self.assertEqual(status, 200)
        return r["images"]

    def similar(self, app, img, path):
        return app.get_json("/api/similar?id=%s&path=%s&u=%s" % (img["id"], path.replace(" ", "%20"), img["uid"]))

    def test_clip_group_of_a_burst(self):
        app = self.app()
        imgs = self.images(app, CITY)
        status, r = self.similar(app, imgs[0], CITY)
        self.assertEqual(status, 200)
        self.assertEqual((r["source"], r["fallback"], r["ref"], r["max"], r["window"], r["gap"]), ("clip", None, imgs[0]["id"], 8, 15, 10))
        self.assertEqual([x["id"] for x in r["images"]], [x["id"] for x in imgs[:4]])           # photos 1-4, in time order
        self.assertEqual([x["id"] for x in r["images"] if x.get("ref")], [imgs[0]["id"]])
        self.assertEqual(r["images"][0]["path"], CITY)
        self.assertTrue(r["images"][0]["display"].endswith("City break"))
        status, r = self.similar(app, imgs[2], CITY)                                           # the same group from any member
        self.assertEqual([x["id"] for x in r["images"]], [x["id"] for x in imgs[:4]])
        self.assertEqual([x["id"] for x in r["images"] if x.get("ref")], [imgs[2]["id"]])
        status, r = self.similar(app, imgs[6], CITY)
        self.assertEqual([x["id"] for x in r["images"]], [x["id"] for x in imgs[5:8]])

    def test_a_revision_filter_keeps_only_matching_ratings_in_the_group(self):
        app = self.app()
        imgs = self.images(app, CITY)
        app.post_json("/api/rate", {"id": imgs[0]["id"], "uid": ALEX, "path": CITY, "rating": 5})
        app.post_json("/api/rate", {"id": imgs[2]["id"], "uid": ALEX, "path": CITY, "rating": 5})
        app.post_json("/api/rate", {"id": imgs[3]["id"], "uid": ALEX, "path": CITY, "rating": 3})
        status, _ = app.post_json("/api/filters", {"filters": {"status": "5"}})
        self.assertEqual(status, 200)
        status, r = self.similar(app, imgs[0], CITY)
        self.assertEqual(status, 200)
        self.assertEqual([x["id"] for x in r["images"]], [imgs[0]["id"], imgs[2]["id"]])      # no unrated, no 3-star photo
        app.post_json("/api/filters", {"filters": {"status": "unrated"}})
        _, r = self.similar(app, imgs[1], CITY)
        self.assertEqual(len(r["images"]), 4)                  # the normal mode keeps the rated ones as context

    def test_a_photo_without_a_burst_is_alone(self):
        app = self.app()
        imgs = self.images(app, CITY)
        status, r = self.similar(app, imgs[4], CITY)
        self.assertEqual((status, r["source"], [x["id"] for x in r["images"]]), (200, "clip", [imgs[4]["id"]]))
        beach = self.images(app, "/photos/alex/2019/2019-07-xx Beach holiday")
        status, r = self.similar(app, beach[3], "/photos/alex/2019/2019-07-xx Beach holiday")
        self.assertEqual(len(r["images"]), 1)

    def test_time_window_is_respected(self):
        app = self.app(backend=EverythingSimilar())
        imgs = self.images(app, CITY)
        status, r = self.similar(app, imgs[0], CITY)
        self.assertEqual(status, 200)
        # photo 5 is 15 minutes after photo 1 (inside the window, borders included), photos 6-8 are 30 minutes away
        self.assertEqual([x["id"] for x in r["images"]], [x["id"] for x in imgs[:5]])
        app.handler.app.similar_window = 0.05                                                    # 3 seconds: photo 1 and 2 only
        app.handler.app.similar_cache.clear()
        status, r = self.similar(app, imgs[0], CITY)
        self.assertEqual([x["id"] for x in r["images"]], [x["id"] for x in imgs[:2]])

    def test_window_setting_comes_from_the_config(self):
        app = self.app(backend=EverythingSimilar(), similar_window_minutes=30)
        imgs = self.images(app, CITY)
        status, r = self.similar(app, imgs[0], CITY)
        self.assertEqual((r["window"], len(r["images"])), (30, 6))      # 1802 s and 1805 s are just outside

    def test_group_size_is_limited(self):
        app = self.app(similar_max=2)
        imgs = self.images(app, CITY)
        status, r = self.similar(app, imgs[0], CITY)
        self.assertEqual([x["id"] for x in r["images"]], [imgs[0]["id"], imgs[1]["id"]])        # the most similar one only
        self.assertEqual(r["max"], 2)
        app = self.app(backend=EverythingSimilar(), similar_max=3)
        imgs = self.images(app, CITY)
        status, r = self.similar(app, imgs[0], CITY)
        self.assertEqual(len(r["images"]), 3)
        self.assertIn(imgs[0]["id"], [x["id"] for x in r["images"]])                             # the reference is always in

    def test_videos_and_bad_ids(self):
        app = self.app()
        status, _ = app.post_json("/api/filters", {"filters": {"media": "both"}})              # videos are listed, too
        self.assertEqual(status, 200)
        imgs = self.images(app, WEDDING)
        video = next(x for x in imgs if x.get("video"))
        status, r = self.similar(app, video, WEDDING)
        self.assertEqual((status, r["code"]), (404, "not_found"))
        status, r = app.get_json("/api/similar?id=nope&path=" + CITY.replace(" ", "%20"))
        self.assertEqual((status, r["code"]), (400, "bad_request"))
        status, r = app.get_json("/api/similar?path=" + CITY.replace(" ", "%20"))
        self.assertEqual(status, 400)
        status, r = app.get_json("/api/similar?id=00000000-0000-4000-8000-999999999999&path=" + CITY.replace(" ", "%20"))
        self.assertEqual((status, r["code"]), (404, "not_found"))
        status, r = app.get_json("/api/similar?id=%s&path=/nowhere" % imgs[0]["id"])
        self.assertEqual(status, 404)

    def test_needs_a_session(self):
        app = self.app()
        status, r = app.client().get_json("/api/similar?id=00000000-0000-4000-8000-000000000001&path=x")
        self.assertEqual(status, 401)

    def test_without_smart_search_bursts_are_used(self):
        backend = DemoBackend()
        backend.clip = False
        app = self.app(backend=backend)
        imgs = self.images(app, CITY)
        status, r = self.similar(app, imgs[0], CITY)
        self.assertEqual((status, r["source"], r["fallback"]), (200, "series", "clip_unavailable"))
        self.assertEqual([x["id"] for x in r["images"]], [x["id"] for x in imgs[:4]])           # 0-7 s apart, at most 10 s between shots
        status, r = self.similar(app, imgs[4], CITY)
        self.assertEqual([x["id"] for x in r["images"]], [imgs[4]["id"]])                        # 15 minutes from the neighbours
        self.assertEqual(r["source"], "series")
        status, r = self.similar(app, imgs[7], CITY)
        self.assertEqual([x["id"] for x in r["images"]], [x["id"] for x in imgs[5:8]])
        self.assertEqual([x["id"] for x in r["images"] if x.get("ref")], [imgs[7]["id"]])

    def test_the_failure_is_remembered_and_clip_comes_back_with_its_ttl(self):
        backend = DemoBackend()
        backend.clip = False
        app = self.app(backend=backend)
        calls = []
        real = backend.similar_ids
        backend.similar_ids = lambda *a: (calls.append(a), real(*a))[1]
        imgs = self.images(app, CITY)
        self.similar(app, imgs[0], CITY)
        self.similar(app, imgs[1], CITY)
        self.assertEqual(len(calls), 1)                                                          # the second photo does not ask again
        backend.clip = True
        self.assertEqual(self.similar(app, imgs[0], CITY)[1]["source"], "series")                # still remembered
        app.handler.app.clip_off.clear()
        self.assertEqual(self.similar(app, imgs[0], CITY)[1]["source"], "clip")

    def test_series_gap_setting(self):
        backend = DemoBackend()
        backend.clip = False
        app = self.app(backend=backend, series_gap_seconds=2)
        imgs = self.images(app, CITY)
        status, r = self.similar(app, imgs[0], CITY)
        self.assertEqual([x["id"] for x in r["images"]], [x["id"] for x in imgs[:3]])           # 0, 2, 4 s; the 3 s gap to 7 s breaks the run
        self.assertEqual(r["gap"], 2)

    def test_series_keeps_the_nearest_shots_when_too_long(self):
        backend = DemoBackend()
        backend.clip = False
        app = self.app(backend=backend, similar_max=2)
        imgs = self.images(app, CITY)
        status, r = self.similar(app, imgs[3], CITY)                                             # 7 s; nearest: 4 s
        self.assertEqual([x["id"] for x in r["images"]], [imgs[2]["id"], imgs[3]["id"]])

    def test_ratings_stay_current(self):
        app = self.app()
        imgs = self.images(app, CITY)
        status, r = self.similar(app, imgs[0], CITY)
        self.assertTrue(all(x["rating"] is None for x in r["images"]))
        status, j = app.post_json("/api/rate", {"id": imgs[2]["id"], "uid": imgs[2]["uid"], "path": CITY, "rating": 4, "old": None})
        self.assertEqual(status, 200)
        status, r = self.similar(app, imgs[0], CITY)
        self.assertEqual({x["id"]: x["rating"] for x in r["images"]}[imgs[2]["id"]], 4)
        status, r = self.similar(app, imgs[1], CITY)
        self.assertEqual({x["id"]: x["rating"] for x in r["images"]}[imgs[2]["id"]], 4)

    def test_a_member_of_another_folder_is_rated_with_its_own_path(self):
        class AcrossFolders(DemoBackend):
            def similar_ids(self, acct, asset_id, pool):
                uid = self._uid(acct)
                a = self.assets[asset_id]
                if a["ownerId"] != uid:
                    raise AppError(400, "no access (demo)", "immich_400")
                other = next(b for b in self.assets.values() if b["ownerId"] == uid and b["_folder"] != a["_folder"] and b["type"] == "IMAGE")
                self.other = other
                return [(asset_id, a["originalPath"].rsplit("/", 1)[0], a["localDateTime"][:19]),
                        (other["id"], other["originalPath"].rsplit("/", 1)[0], a["localDateTime"][:19])]      # claims to be taken at the same time
        backend = AcrossFolders()
        app = self.app(backend=backend)
        imgs = self.images(app, CITY)
        status, r = self.similar(app, imgs[0], CITY)
        self.assertEqual(len(r["images"]), 2)
        other = next(x for x in r["images"] if x["id"] != imgs[0]["id"])
        self.assertNotEqual(other["path"], CITY)
        self.images(app, other["path"])                                                           # the folder is in the cache once it was shown
        status, j = app.post_json("/api/rate", {"id": other["id"], "uid": other["uid"], "path": other["path"], "rating": 5, "old": None})
        self.assertEqual(status, 200)
        self.assertEqual(next(x for x in self.images(app, other["path"]) if x["id"] == other["id"])["rating"], 5)
        status, r = self.similar(app, imgs[0], CITY)
        self.assertEqual(next(x for x in r["images"] if x["id"] == other["id"])["rating"], 5)

    def test_isolation_between_accounts_and_sessions(self):
        app = self.app()                                                                          # Alex + Sam in one session
        alex = app.client()
        alex.login("demo-alex", also=())
        sam = app.client()
        sam.login("demo-sam", also=())
        imgs = self.images(alex, CITY)
        for path in (CITY, SKI):
            status, r = sam.get_json("/api/similar?id=%s&path=%s&u=%s" % (imgs[0]["id"], path.replace(" ", "%20"), ALEX))
            self.assertEqual(status, 404, path)
            self.assertNotIn("images", r)
        status, r = alex.get_json("/api/similar?id=%s&path=%s" % (imgs[0]["id"], CITY.replace(" ", "%20")))     # a group without the u parameter
        self.assertEqual(status, 200)
        # even when the (partner-aware) smart search offers the other user's photos, a group holds only the owner's
        app2 = self.app(backend=EverythingSimilar())
        ski = self.images(app2, SKI)
        mine = [x for x in ski if x["uid"] == ALEX][0]
        status, r = self.similar(app2, mine, SKI)
        self.assertEqual(status, 200)
        self.assertTrue(r["images"] and all(x["uid"] == ALEX for x in r["images"]))
        sam_only = app2.client()
        sam_only.login("demo-sam", also=())
        status, r = sam_only.get_json("/api/similar?id=%s&path=%s&u=%s" % (mine["id"], SKI.replace(" ", "%20"), ALEX))
        self.assertEqual(status, 404)
        status, r = sam_only.get_json("/api/similar?id=%s&path=%s" % (mine["id"], SKI.replace(" ", "%20")))
        self.assertEqual(status, 404)
        self.assertNotEqual(ALEX, SAM)


if __name__ == "__main__":
    unittest.main()
