"""The trash view: a special filter that lists the photos this app moved to Immich's trash (read from the protocol)."""
import unittest
from urllib.parse import quote

from immich_quick_rate.demo import DemoBackend
from tests.helpers import RunningApp


class TrashViewTests(unittest.TestCase):
    def setUp(self):
        self.backend = DemoBackend()
        self.app = RunningApp(self.backend)
        self.addCleanup(self.app.close)
        self.app.login()
        _, folders = self.app.get_json("/api/folders")
        self.folders = [f["path"] for f in folders["folders"]]
        self.path = next(p for p in self.folders if p.endswith("Beach holiday"))
        _, imgs = self.app.get_json("/api/images?path=" + quote(self.path, safe=""))
        self.photos = [x for x in imgs["images"] if not x.get("video")]

    def trash(self, x, path=None):
        status, r = self.app.post_json("/api/trash", {"id": x["id"], "uid": x["uid"], "path": path or self.path})
        self.assertEqual(status, 200, r)

    def view(self, on=True):
        status, r = self.app.post_json("/api/filters", {"filters": {"trash": on}})
        self.assertEqual(status, 200, r)
        return r

    def test_the_filter_is_known_and_off_by_default(self):
        status, r = self.app.get_json("/api/filters")
        self.assertEqual((status, r["defaults"]["trash"], r["filters"]["trash"], r["active"]), (200, False, False, False))
        r = self.view(True)
        self.assertTrue(r["filters"]["trash"] and r["active"] and not r["search"])      # no search in Immich: it is read from the protocol
        status, r = self.app.post_json("/api/filters", {"filters": {"trash": "yes"}})
        self.assertEqual(status, 400)

    def test_empty_trash(self):
        self.view()
        self.assertEqual(self.app.get_json("/api/folders")[1]["folders"], [])
        self.assertEqual(self.app.get_json("/api/next?from=&incl=1")[1]["done"], True)
        status, p = self.app.get_json("/api/progress")
        self.assertEqual((p["mode"], p["matching"]), ("trash", 0))
        self.assertEqual(self.app.post_json("/api/count", {"filters": {"trash": True}})[1]["hits"], 0)

    def test_trashed_photos_are_listed_newest_first_with_their_old_rating(self):
        a, b = self.photos[0], self.photos[1]
        self.app.post_json("/api/rate", {"id": a["id"], "uid": a["uid"], "path": self.path, "rating": 4})
        self.trash(a)                                            # rated 4 before
        self.trash(b)
        self.view()
        _, fl = self.app.get_json("/api/folders")
        self.assertEqual([(f["path"], f["n"]) for f in fl["folders"]], [(self.path, 2)])
        _, imgs = self.app.get_json("/api/images?path=" + quote(self.path, safe=""))
        self.assertEqual([x["id"] for x in imgs["images"]], [b["id"], a["id"]])          # newest first
        self.assertEqual((imgs["first_open"], imgs["open"], imgs["targets"]), (0, 2, 2))
        x = imgs["images"][1]
        self.assertEqual((x["name"], x["rating"], x["uid"], x["trash"], x["m"]), (a["name"], 4, a["uid"], True, True))
        self.assertTrue(x["date"].startswith("20") and "path" not in x)
        self.assertEqual(self.app.get_json("/api/next?from=&incl=1")[1]["path"], self.path)
        self.assertEqual(self.app.get_json("/api/progress")[1]["matching"], 2)
        self.assertEqual(self.app.post_json("/api/count", {"filters": {"trash": True}})[1]["hits"], 2)
        ctx = self.app.get_json("/api/context?path=" + quote(self.path, safe="") + "&n=5")[1]
        self.assertEqual((ctx["before"], ctx["after"]), ([], []))

    def test_next_goes_through_the_folders_with_trash(self):
        other = next(p for p in self.folders if p.endswith("City break"))
        _, imgs = self.app.get_json("/api/images?path=" + quote(other, safe=""))
        c = next(x for x in imgs["images"] if not x.get("video"))
        self.trash(self.photos[0])
        self.trash(c, other)                                     # the City break photo went last
        self.view()
        first = self.app.get_json("/api/next?from=&incl=1")[1]["path"]
        self.assertEqual(first, other)                           # opens where the last photo went
        after = self.app.get_json("/api/next?from=" + quote(other, safe="") + "&incl=0")[1]["path"]
        self.assertEqual(after, self.path)                       # the next folder with trash, wrapping around
        nxt = self.app.get_json("/api/next?from=" + quote(self.path, safe="") + "&incl=0")[1]["path"]
        self.assertEqual(nxt, other)

    def test_restore_takes_the_photo_off_the_list_and_back_into_its_folder(self):
        a = self.photos[0]
        self.trash(a)
        self.view()
        status, r = self.app.post_json("/api/restore", {"id": a["id"], "uid": a["uid"], "path": self.path, "from_trash": True})
        self.assertEqual(status, 200, r)
        self.assertEqual(self.app.get_json("/api/folders")[1]["folders"], [])
        self.assertEqual(self.app.get_json("/api/progress")[1]["matching"], 0)
        self.view(False)
        _, imgs = self.app.get_json("/api/images?path=" + quote(self.path, safe=""))
        self.assertIn(a["id"], [x["id"] for x in imgs["images"]])

    def test_a_photo_trashed_again_is_listed_once(self):
        a = self.photos[0]
        self.trash(a)
        self.app.post_json("/api/restore", {"id": a["id"], "uid": a["uid"], "path": self.path})
        self.trash(a)
        self.view()
        _, imgs = self.app.get_json("/api/images?path=" + quote(self.path, safe=""))
        self.assertEqual([x["id"] for x in imgs["images"]], [a["id"]])

    def test_a_photo_that_immich_does_not_know_any_more_is_taken_off_the_list(self):
        a = self.photos[0]
        self.trash(a)
        self.view()
        del self.backend.assets[a["id"]]                         # Immich emptied its trash
        status, r = self.app.post_json("/api/restore", {"id": a["id"], "uid": a["uid"], "path": self.path, "from_trash": True})
        self.assertEqual((status, r["code"]), (404, "trash_gone"))
        self.assertEqual(self.app.get_json("/api/folders")[1]["folders"], [])
        self.assertEqual(self.app.get_json("/api/progress")[1]["matching"], 0)
        self.assertEqual(self.app.get_json("/api/recent")[1]["recent"], [])                # no undo entry for it, either
        self.assertEqual(self.app.get_json("/api/progress")[1]["today"], 0)                # and it is no rating of today

    def test_an_error_outside_the_trash_view_is_not_taken_for_a_gone_photo(self):
        a = self.photos[0]
        self.trash(a)
        del self.backend.assets[a["id"]]
        status, r = self.app.post_json("/api/restore", {"id": a["id"], "uid": a["uid"], "path": self.path})      # undo in the normal view
        self.assertEqual((status, r["code"]), (400, "immich_400"))
        self.view()
        self.assertEqual(self.app.get_json("/api/progress")[1]["matching"], 1)             # still listed

    def test_only_the_selected_accounts_photos_are_listed(self):
        a = self.photos[0]
        self.trash(a)
        self.view()
        other = next(u for u in self.app.get_json("/api/users")[1]["users"] if u["id"] != a["uid"])
        status, r = self.app.post_json("/api/users", {"ids": [other["id"]]})
        self.assertEqual(status, 200, r)
        self.assertEqual(self.app.get_json("/api/folders")[1]["folders"], [])


if __name__ == "__main__":
    unittest.main()
