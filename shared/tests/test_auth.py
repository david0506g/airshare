from __future__ import annotations

import unittest

from airshare.core import AuthError, SessionAuth


class SessionAuthTests(unittest.TestCase):
    def test_local_loopback_is_trusted(self):
        auth = SessionAuth("123456")
        token = auth.unlock("127.0.0.1", "")
        self.assertTrue(auth.validate(token))

    def test_remote_requires_correct_code(self):
        auth = SessionAuth("123456")
        with self.assertRaises(AuthError):
            auth.unlock("192.168.1.20", "000000")
        token = auth.unlock("192.168.1.20", "123456")
        self.assertTrue(auth.validate(token))
        self.assertFalse(auth.validate("not-a-token"))

    def test_rate_limit_blocks_after_five_failures(self):
        auth = SessionAuth("123456")
        for _ in range(5):
            with self.assertRaises(AuthError):
                auth.unlock("192.168.1.20", "999999")
        with self.assertRaises(AuthError) as caught:
            auth.unlock("192.168.1.20", "123456")
        self.assertEqual(caught.exception.status, 429)

    def test_session_can_be_revoked(self):
        auth = SessionAuth("123456")
        token = auth.unlock("127.0.0.1", "")
        auth.revoke(token)
        self.assertFalse(auth.validate(token))


if __name__ == "__main__":
    unittest.main()
