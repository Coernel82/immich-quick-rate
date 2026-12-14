"""The shape (width / height) of a displayed photo: from Immich's own size, or from EXIF size and orientation."""
import unittest
from urllib.parse import quote

from immich_quick_rate.core import aspect_ratio, pixel_count
from tests.helpers import RunningApp


class AspectRatioTests(unittest.TestCase):
    def test_own_width_and_height_win(self):
        self.assertEqual(aspect_ratio({"width": 3000, "height": 4000}, {"exifImageWidth": 4000, "exifImageHeight": 3000, "orientation": "1"}), 0.75)
        self.assertEqual(aspect_ratio({"width": 1920, "height": 1080}, {}), 1.7778)

    def test_exif_size_is_swapped_for_quarter_turn_orientations(self):
        exif = {"exifImageWidth": 4000, "exifImageHeight": 3000}
        for o in (5, 6, 7, 8, "5", "6", "7", "8", " 6 "):
            self.assertEqual(aspect_ratio({}, dict(exif, orientation=o)), 0.75, o)
        for o in (1, 2, 3, 4, "1", "3", None, "", "Horizontal (normal)"):
            self.assertEqual(aspect_ratio({}, dict(exif, orientation=o)), 1.3333, o)
        self.assertEqual(aspect_ratio({}, exif), 1.3333)          # no orientation at all

    def test_missing_or_unusable_data_gives_none(self):
        for asset, exif in (({}, {}), ({"width": None, "height": None}, {}), ({"width": 0, "height": 100}, {}), ({"width": 100, "height": 0}, {}),
                            ({}, {"exifImageWidth": 4000}), ({}, {"exifImageWidth": 0, "exifImageHeight": 0, "orientation": 6}),
                            ({"width": "3000", "height": "4000"}, {}), ({"width": True, "height": True}, {}), ({}, {"exifImageWidth": -5, "exifImageHeight": 3})):
            self.assertIsNone(aspect_ratio(asset, exif), (asset, exif))
        self.assertEqual(aspect_ratio({"width": None, "height": 5}, {"exifImageWidth": 6, "exifImageHeight": 3}), 2.0)   # falls back to EXIF

    def test_rounded_to_four_decimals(self):
        self.assertEqual(aspect_ratio({"width": 1, "height": 3}, {}), 0.3333)


class PixelCountTests(unittest.TestCase):
    def test_own_size_wins_else_exif_size(self):
        self.assertEqual(pixel_count({"width": 4000, "height": 3000}, {"exifImageWidth": 10, "exifImageHeight": 10}), 12_000_000)
        self.assertEqual(pixel_count({}, {"exifImageWidth": 6000, "exifImageHeight": 4000, "orientation": 6}), 24_000_000)
        self.assertEqual(pixel_count({"width": None, "height": 5}, {"exifImageWidth": 6, "exifImageHeight": 3}), 18)

    def test_unknown_or_unusable_size_gives_none(self):
        for asset, exif in (({}, {}), ({"width": 0, "height": 100}, {}), ({"width": "3000", "height": "4000"}, {}),
                            ({"width": True, "height": True}, {}), ({}, {"exifImageWidth": 4000})):
            self.assertIsNone(pixel_count(asset, exif), (asset, exif))


class DemoAspectTests(unittest.TestCase):
    def test_images_carry_ar_and_portrait_demo_photos_are_portrait(self):
        app = RunningApp()
        self.addCleanup(app.close)
        app.login()
        app.post_json("/api/filters", {"filters": {"media": "both", "status": "all"}})
        _, folders = app.get_json("/api/folders")
        wedding = next(f["path"] for f in folders["folders"] if f["path"].endswith("Wedding"))
        _, imgs = app.get_json("/api/images?path=" + quote(wedding, safe=""))
        images = imgs["images"]
        self.assertTrue(all("ar" in i for i in images))
        for n, i in enumerate(images, 1):
            if i.get("video"):
                self.assertEqual(i["ar"], 1.7778)
            else:
                self.assertEqual(i["ar"], 0.6667 if n % 4 == 0 else 1.5, n)      # both ways of saying "portrait" (own size / EXIF + orientation)
        self.assertTrue(any(i["ar"] < 1 for i in images))
        self.assertTrue(all(i["px"] == (1920 * 1080 if i.get("video") else 960_000) for i in images))     # the compare tiles show it


if __name__ == "__main__":
    unittest.main()
