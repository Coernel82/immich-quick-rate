"""Folder exclusions: wildcard / term rules that hide folders; stored per Immich user, so they outlive the session."""
import unittest
from urllib.parse import quote

from immich_quick_rate import filters as flt
from immich_quick_rate.demo import ALEX, DemoBackend
from tests.helpers import RunningApp

BEACH = "/photos/alex/2019/2019-07-xx Beach holiday"
EVE = "/photos/alex/2019/2019-12-31 New Year's Eve"


class StackedDemo(DemoBackend):
    """Alex has three non-primary stack members: a rated and an unrated one in the beach folder, an unrated one in another folder."""

    def non_primary(self, acct):
        if self._uid(acct) != ALEX:
            return {}
        beach = sorted((a for a in self.assets.values() if a["originalPath"].startswith(BEACH + "/") and a["type"] == "IMAGE"),
                       key=lambda a: a["originalPath"])
        picked = [next(a for a in beach if a["exifInfo"]["rating"] is not None), next(a for a in beach if a["exifInfo"]["rating"] is None),
                  next(a for a in self.assets.values() if a["originalPath"].startswith(EVE + "/") and a["type"] == "IMAGE")]
        return {a["id"]: (a["originalPath"].rsplit("/", 1)[0], a["exifInfo"]["rating"]) for a in picked}


class PatternTests(unittest.TestCase):
    def test_terms_and_wildcards(self):
        hide = flt.excluder(["Rebecca", "*/WhatsApp/*", "IMG_??"])
        self.assertTrue(hide("/mnt/photos/MobileBackup/Rebecca/DCIM"))
        self.assertTrue(hide("/mnt/photos/MobileBackup/rebecca"))           # no case
        self.assertTrue(hide("/x/WhatsApp/Media"))
        self.assertFalse(hide("/x/WhatsApp"))                               # the pattern asks for a subfolder
        self.assertTrue(hide("/x/IMG_12"))
        self.assertFalse(hide("/x/Camera"))
        self.assertFalse(flt.excluder(["a+b"])("/x/aab"))                  # everything but * and ? is literal
        self.assertIsNone(flt.excluder([]))

    def test_validation(self):
        self.assertEqual(flt.normalize({"exclude": [" Rebecca ", "rebecca", "*", " ", "*/x/*"]})["exclude"], ["Rebecca", "*/x/*"])
        for bad in ("Rebecca", [1], ["x" * 201], ["x"] * 51):
            with self.assertRaises(flt.AppError):
                flt.normalize({"exclude": bad})


class ExcludeApiTests(unittest.TestCase):
    def setUp(self):
        self.app = RunningApp()
        self.addCleanup(self.app.close)
        self.assertEqual(self.app.login("demo-alex", also=())[0].status, 200)
        self.folders = [f["path"] for f in self.app.get_json("/api/folders")[1]["folders"]]
        self.victim = self.folders[0]
        self.term = self.victim.rstrip("/").rsplit("/", 1)[-1]

    def test_hides_folder_counts_and_persists(self):
        _, p0 = self.app.get_json("/api/progress")
        status, r = self.app.post_json("/api/filters", {"filters": {"exclude": [self.term]}})
        self.assertEqual(status, 200)
        self.assertTrue(r["active"])
        self.assertEqual(r["filters"]["exclude"], [self.term])
        left = [f["path"] for f in self.app.get_json("/api/folders")[1]["folders"]]
        self.assertNotIn(self.victim, left)
        self.assertTrue(left)
        imgs = self.app.get_json("/api/images?path=" + quote(self.victim, safe=""))[1]["images"]
        self.assertEqual(imgs, [])
        _, p1 = self.app.get_json("/api/progress")
        self.assertLess(p1["total"], p0["total"])
        # signing out and in again (a new session) keeps the rule
        self.app.request("POST", "/api/logout", {}, {"Content-Type": "application/json", "X-Requested-With": "immich-quick-rate"})
        self.assertEqual(self.app.login("demo-alex", also=())[0].status, 200)
        self.assertEqual(self.app.get_json("/api/filters")[1]["filters"]["exclude"], [self.term])
        # another user does not get it
        other = self.app.client()
        self.assertEqual(other.login("demo-sam", also=())[0].status, 200)
        self.assertEqual(other.get_json("/api/filters")[1]["filters"]["exclude"], [])
        # removing it brings the folder back
        self.app.post_json("/api/filters", {"filters": {"exclude": []}})
        self.assertIn(self.victim, [f["path"] for f in self.app.get_json("/api/folders")[1]["folders"]])
        self.assertFalse(self.app.get_json("/api/filters")[1]["active"])

    def test_count_uses_the_draft_rules(self):
        _, c0 = self.app.post_json("/api/count", {"filters": {}})
        _, c1 = self.app.post_json("/api/count", {"filters": {"exclude": [self.term]}})
        self.assertLess(c1["hits"], c0["hits"])


class StackTests(unittest.TestCase):
    def test_excluding_a_folder_takes_off_exactly_its_shown_photos(self):
        app = RunningApp(backend=StackedDemo())
        self.addCleanup(app.close)
        self.assertEqual(app.login("demo-alex", also=())[0].status, 200)
        shown = app.get_json("/api/images?path=" + quote(BEACH, safe=""))[1]["images"]        # the non-primary members are hidden
        _, p0 = app.get_json("/api/progress")
        app.post_json("/api/filters", {"filters": {"exclude": ["Beach holiday"]}})
        _, p1 = app.get_json("/api/progress")
        self.assertEqual(p0["total"] - p1["total"], len(shown))
        self.assertEqual(p0["rated"] - p1["rated"], sum(1 for x in shown if x["rating"] is not None))

    def test_search_gates_are_removed_after_use(self):
        app = RunningApp()
        self.addCleanup(app.close)
        self.assertEqual(app.login("demo-alex", also=())[0].status, 200)
        for name in ("a", "b", "c"):
            self.assertEqual(app.post_json("/api/count", {"filters": {"name": name}})[0], 200)
        self.assertEqual(app.handler.app.building, {})

    def test_rating_a_video_outside_the_cache_leaves_the_photo_numbers_alone(self):
        app = RunningApp()
        self.addCleanup(app.close)
        self.assertEqual(app.login("demo-alex", also=())[0].status, 200)
        _, p0 = app.get_json("/api/progress")                                # photos only (the default)
        video = next(a for a in app.handler.app.b.assets.values()
                     if a["type"] == "VIDEO" and a["ownerId"] == ALEX and a["exifInfo"]["rating"] is None)
        folder = video["originalPath"].rsplit("/", 1)[0]                    # not opened: the app does not know it is a video
        status, p1 = app.post_json("/api/rate", {"id": video["id"], "uid": ALEX, "path": folder, "rating": 3})
        self.assertEqual(status, 200)
        self.assertEqual((p1["total"], p1["rated"]), (p0["total"], p0["rated"]))

if __name__ == "__main__":
    unittest.main()
