"""The permission list exists once in the code; the READMEs must show exactly that list."""
import os
import re
import unittest

from immich_quick_rate.immich import REQUIRED_PERMISSIONS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GONE = ("APP_PASSWORD", "IMMICH_API_KEY", "LOGIN_HINT", "ALLOW_NO_AUTH", "app_password")


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


class DocsTests(unittest.TestCase):
    def block(self, name):
        m = re.search(r"<!-- permissions:begin -->(.*?)<!-- permissions:end -->", read(name), re.S)
        self.assertTrue(m, name)
        return re.findall(r"`([a-z]+\.[a-z]+)`", m.group(1))

    def test_readmes_list_exactly_the_required_permissions(self):
        for name in ("README.md", "README.de.md"):
            self.assertEqual(self.block(name), list(REQUIRED_PERMISSIONS), name)

    def test_removed_settings_are_gone_from_the_documents(self):
        for name in ("README.md", "README.de.md", ".env.example", "docker-compose.yml", "immich-quick-rate.service", "Dockerfile", "SECURITY.md"):
            for word in GONE:
                self.assertNotIn(word, read(name), f"{word} in {name}")


if __name__ == "__main__":
    unittest.main()
