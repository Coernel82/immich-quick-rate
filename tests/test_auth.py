import json
import os
import tempfile
import time
import unittest

from immich_quick_rate.auth import MAX_ACCOUNTS, MAX_SESSIONS, SessionStore, Throttle, valid_key_format

ACCT = {"id": "11111111-1111-4111-8111-111111111111", "name": "Alex", "key": "secret-key-alex", "perms": ["all"]}
ACCT2 = {"id": "22222222-2222-4222-8222-222222222222", "name": "Sam", "key": "secret-key-sam", "perms": None}


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def store(self, **kw):
        return SessionStore(self.tmp.name, **kw)

    def test_create_lookup_and_tampering(self):
        st = self.store()
        c = st.create([ACCT])
        s = st.get(c)
        self.assertEqual([a["name"] for a in s.accounts], ["Alex"])
        for bad in ("", None, "garbage", "v2..", "v2.x.y", c[:-1] + ("0" if c[-1] != "0" else "1"), c.replace("v2.", "v1.", 1)):
            self.assertIsNone(st.get(bad), bad)
        version, raw, sig = c.split(".")
        other = st.create([ACCT2])
        self.assertIsNone(st.get(f"v2.{raw}.{other.split('.')[2]}"))        # signature of another session

    def test_every_sign_in_gets_a_fresh_id_and_its_own_record(self):
        st = self.store()
        a, b = st.create([ACCT]), st.create([ACCT])
        self.assertNotEqual(a, b)
        self.assertIsNot(st.get(a), st.get(b))

    def test_cookie_holds_no_key(self):
        c = self.store().create([ACCT])
        self.assertNotIn("secret-key", c)

    def test_expiry(self):
        st = self.store(session_days=1)
        c = st.create([ACCT], now=1000)
        self.assertIsNotNone(st.get(c, now=1000 + 3600))
        self.assertIsNone(st.get(c, now=1000 + 86400 + 5))
        self.assertEqual(st.count(), 0)                                      # an expired session is removed when seen

    def test_use_renews_the_session(self):
        st = self.store(session_days=10)
        c = st.create([ACCT], now=1000)
        day = 86400
        s = st.get(c, now=1000 + 3600)
        self.assertFalse(s.renewed)                                          # less than a day: nothing to do
        s = st.get(c, now=1000 + 2 * day)
        self.assertTrue(s.renewed)
        self.assertIsNotNone(st.get(c, now=1000 + 11 * day))                 # would have expired without the use at day 2
        self.assertIsNone(st.get(c, now=1000 + 40 * day))

    def test_a_one_day_session_is_renewed_too(self):
        st = self.store(session_days=1)
        c = st.create([ACCT], now=1000)
        s = st.get(c, now=1000 + 13 * 3600)                                 # more than half of its day has passed
        self.assertTrue(s.renewed)
        self.assertIsNotNone(st.get(c, now=1000 + 30 * 3600))                # would have expired without that use

    def test_survive_restart_and_hold_state(self):
        st = self.store()
        c = st.create([ACCT, ACCT2])
        s = st.get(c)
        s.update(selected=[ACCT2["id"]], filters={"media": "both"})
        s.set_state({"path": "/p", "id": "i", "time": "t"})
        s2 = self.store().get(c)                                              # a new process: same files
        self.assertEqual([a["key"] for a in s2.accounts], ["secret-key-alex", "secret-key-sam"])
        self.assertEqual((s2.selected, s2.filters, s2.state["path"]), ([ACCT2["id"]], {"media": "both"}, "/p"))

    def test_logout_deletes_the_session_and_its_keys(self):
        st = self.store()
        c = st.create([ACCT])
        path = os.path.join(self.tmp.name, "sessions.json")
        with open(path, encoding="utf-8") as f:
            self.assertIn("secret-key-alex", f.read())
        st.destroy(c)
        self.assertIsNone(st.get(c))
        with open(path, encoding="utf-8") as f:
            self.assertNotIn("secret-key-alex", f.read())
        self.assertIsNone(self.store().get(c))

    def test_session_ids_are_stored_hashed(self):
        c = self.store().create([ACCT])
        raw = c.split(".")[1]
        with open(os.path.join(self.tmp.name, "sessions.json"), encoding="utf-8") as f:
            self.assertNotIn(raw, f.read())                                  # a copy of the file cannot be used as a cookie

    @unittest.skipIf(os.name == "nt", "POSIX file modes")
    def test_files_are_private(self):
        st = self.store()
        st.create([ACCT])
        for name in ("sessions.json", "session.key"):
            self.assertEqual(os.stat(os.path.join(self.tmp.name, name)).st_mode & 0o777, 0o600, name)

    def test_changed_secret_invalidates_cookies(self):
        c = self.store().create([ACCT])
        os.remove(os.path.join(self.tmp.name, "session.key"))
        self.assertIsNone(self.store().get(c))

    def test_expired_sessions_are_dropped_on_load(self):
        st = self.store(session_days=1)
        old = st.create([ACCT], now=1)
        keep = st.create([ACCT2])
        st2 = self.store()
        self.assertIsNone(st2.get(old))
        self.assertIsNotNone(st2.get(keep))

    def test_accounts_add_remove_and_limits(self):
        st = self.store()
        s = st.get(st.create([ACCT]))
        self.assertTrue(s.add_account(ACCT2))
        self.assertFalse(s.add_account(dict(ACCT2, key="another-key-of-sam")))         # same Immich user twice
        s.update(selected=[ACCT["id"], ACCT2["id"]])
        s.remove_account(ACCT2["id"])
        self.assertEqual([a["id"] for a in s.accounts], [ACCT["id"]])
        self.assertEqual(s.selected, [ACCT["id"]])
        for i in range(MAX_ACCOUNTS - 1):
            s.add_account({"id": f"id{i}", "name": "n", "key": "k" * 10, "perms": None})
        with self.assertRaises(ValueError):
            s.add_account({"id": "one-too-many", "name": "n", "key": "k" * 10, "perms": None})

    def test_total_sessions_are_capped(self):
        st = self.store()
        first = st.create([ACCT], now=time.time() - 100)
        for _ in range(MAX_SESSIONS):
            st.create([ACCT])
        self.assertEqual(st.count(), MAX_SESSIONS)
        self.assertIsNone(st.get(first))                                      # the oldest went

    def test_broken_file_is_ignored(self):
        with open(os.path.join(self.tmp.name, "sessions.json"), "w") as f:
            f.write("{not json")
        self.assertEqual(self.store().count(), 0)

    def test_key_format(self):
        self.assertTrue(valid_key_format("abcDEF123_-=+/.~"))
        for bad in (None, 5, "", "short", "has blank in it", "line\nbreak1", "tab\there12", "umlaut-äääää", "x" * 513):
            self.assertFalse(valid_key_format(bad), repr(bad))
        self.assertTrue(json.dumps(ACCT))


class ThrottleTests(unittest.TestCase):
    def test_throttle(self):
        th = Throttle(limit=3, window=100)
        for i in range(3):
            self.assertEqual(th.retry_after("1.2.3.4", now=10 + i), 0)
            th.fail("1.2.3.4", now=10 + i)
        self.assertGreater(th.retry_after("1.2.3.4", now=20), 0)
        self.assertEqual(th.retry_after("9.9.9.9", now=20), 0)             # other clients unaffected
        self.assertEqual(th.retry_after("1.2.3.4", now=10 + 101), 0)       # window passed (oldest failure expired)
        th.success("1.2.3.4")
        self.assertEqual(th.retry_after("1.2.3.4", now=20), 0)


if __name__ == "__main__":
    unittest.main()
