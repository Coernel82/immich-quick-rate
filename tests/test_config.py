import os
import tempfile
import unittest

from immich_quick_rate.config import ConfigError, load, normalize_base_path, normalize_immich_url, normalize_public_url

BASE_ENV = {"IMMICH_URL": "http://immich:2283"}


class ConfigTests(unittest.TestCase):
    def test_minimal_valid(self):
        c = load(env=BASE_ENV)
        self.assertEqual(c.immich_url, "http://immich:2283/api")
        self.assertEqual(c.immich_public_url, "")
        self.assertEqual(c.port, 2290)
        self.assertEqual(c.host, "127.0.0.1")
        self.assertEqual(c.lang, "auto")
        self.assertEqual(c.base_path, "")

    def test_url_normalisation(self):
        for given in ("http://h:2283", "http://h:2283/", "http://h:2283/api", "http://h:2283/api/"):
            self.assertEqual(normalize_immich_url(given), "http://h:2283/api")
        self.assertEqual(normalize_immich_url("https://photos.example.org/immich"), "https://photos.example.org/immich/api")
        with self.assertRaises(ConfigError):
            normalize_immich_url("immich:2283")

    def test_public_url(self):
        for given, want in (("https://photos.example.org", "https://photos.example.org"), ("https://photos.example.org/", "https://photos.example.org"),
                            ("http://192.168.1.5:2283/api", "http://192.168.1.5:2283"), ("https://example.org/immich/", "https://example.org/immich")):
            self.assertEqual(normalize_public_url(given), want)
        for bad in ("photos.example.org", "javascript:alert(1)", "https://x.org/?a=b", "ftp://x.org"):
            with self.assertRaises(ConfigError, msg=bad):
                normalize_public_url(bad)
        self.assertEqual(load(env=dict(BASE_ENV, IMMICH_PUBLIC_URL="https://p.example.org/")).immich_public_url, "https://p.example.org")
        with self.assertRaises(ConfigError):
            load(env=dict(BASE_ENV, IMMICH_PUBLIC_URL="not a url"))

    def test_base_path(self):
        self.assertEqual(normalize_base_path("rate/"), "/rate")
        self.assertEqual(normalize_base_path("/a/b"), "/a/b")
        self.assertEqual(normalize_base_path(""), "")
        with self.assertRaises(ConfigError):
            normalize_base_path("/bad path")
        with self.assertRaises(ConfigError):
            normalize_base_path("/x?y")

    def test_missing_url_is_reported(self):
        with self.assertRaises(ConfigError) as cm:
            load(env={})
        self.assertIn("IMMICH_URL", str(cm.exception))

    def test_no_secrets_are_configured_any_more(self):
        c = load(env=dict(BASE_ENV, APP_PASSWORD="x", IMMICH_API_KEYS="k", LOGIN_HINT="h", ALLOW_NO_AUTH="true"))   # ignored
        for name in ("password", "api_keys", "login_hint", "allow_no_auth"):
            self.assertFalse(hasattr(c, name), name)

    def test_config_file_and_precedence(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "app.env")
            with open(path, "w") as f:
                f.write("# comment\nIMMICH_URL='http://file:2283'\nexport IMMICH_PUBLIC_URL=https://p.example.org\nPORT=1111\n")
            c = load(env={"CONFIG_FILE": path, "PORT": "2222"})
            self.assertEqual((c.immich_url, c.immich_public_url, c.port), ("http://file:2283/api", "https://p.example.org", 2222))
            c = load({"config": path, "port": 3333}, env={})
            self.assertEqual(c.port, 3333)

    def test_invalid_values(self):
        for k, v in (("PORT", "70000"), ("PORT", "x"), ("APP_LANG", "fr"), ("TRUST_PROXY", "maybe"),
                     ("COOKIE_SECURE", "sometimes"), ("SESSION_DAYS", "0")):
            with self.assertRaises(ConfigError, msg=f"{k}={v}"):
                load(env=dict(BASE_ENV, **{k: v}))

    def test_compare_mode_settings(self):
        c = load(env=BASE_ENV)
        self.assertEqual((c.similar_window_minutes, c.similar_max, c.series_gap_seconds), (15, 8, 10))
        c = load(env=dict(BASE_ENV, SIMILAR_WINDOW_MINUTES="1440", SIMILAR_MAX="2", SERIES_GAP_SECONDS="600"))
        self.assertEqual((c.similar_window_minutes, c.similar_max, c.series_gap_seconds), (1440, 2, 600))
        for k, v in (("SIMILAR_WINDOW_MINUTES", "0"), ("SIMILAR_WINDOW_MINUTES", "1441"), ("SIMILAR_MAX", "1"), ("SIMILAR_MAX", "17"),
                     ("SERIES_GAP_SECONDS", "0"), ("SERIES_GAP_SECONDS", "601"), ("SIMILAR_MAX", "many")):
            with self.assertRaises(ConfigError, msg=f"{k}={v}"):
                load(env=dict(BASE_ENV, **{k: v}))

    def test_language_and_flags(self):
        c = load(env=dict(BASE_ENV, APP_LANG="DE", TRUST_PROXY="yes", BASE_PATH="/rate", PATH_STRIP_PREFIXES="/a/, /b/"))
        self.assertEqual((c.lang, c.trust_proxy, c.base_path, c.strip_prefixes), ("de", True, "/rate", ["/a/", "/b/"]))

    def test_demo_needs_no_immich_settings(self):
        c = load({"demo": True}, env={})
        self.assertTrue(c.demo)
        self.assertEqual(c.immich_url, "")


if __name__ == "__main__":
    unittest.main()
