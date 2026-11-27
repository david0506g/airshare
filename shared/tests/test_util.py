from __future__ import annotations

import unittest

from airshare import util
from airshare.core import ServiceError


class FileNameTests(unittest.TestCase):
    def test_clean_file_name_removes_paths_and_reserved_names(self):
        self.assertEqual(util.clean_file_name("../../etc/passwd"), "passwd")
        self.assertEqual(util.clean_file_name("CON.txt"), "_CON.txt")
        self.assertEqual(util.clean_file_name("a/b\\c.txt"), "c.txt")
        self.assertEqual(util.clean_file_name("..."), "未命名文件")
        self.assertEqual(util.clean_file_name("bad\x00name.txt"), "bad_name.txt")
        self.assertEqual(util.clean_file_name('quote"name.txt'), "quote_name.txt")

    def test_clean_file_name_keeps_unicode_and_bounds_length(self):
        self.assertEqual(util.clean_file_name("资料 2026.pdf"), "资料 2026.pdf")
        long_name = "a" * 400 + ".txt"
        self.assertLessEqual(len(util.clean_file_name(long_name)), 180)
        self.assertTrue(util.clean_file_name(long_name).endswith(".txt"))

    def test_relative_path_cannot_escape(self):
        path = util.safe_relative_path("../../secret/./file.txt", "file")
        self.assertEqual(str(path), "secret/file.txt")
        self.assertNotIn("..", path.parts)

    def test_relative_path_strips_absolute_prefix_and_hidden_parts(self):
        path = util.safe_relative_path("/private/tmp/.ssh/authorized_keys", "fallback")
        self.assertEqual(str(path), "private/tmp/authorized_keys")

    def test_relative_path_is_bounded(self):
        raw = "/".join(["目录" * 30] * 20 + ["really-long-name.txt"])
        path = util.safe_relative_path(raw, "fallback")
        self.assertLessEqual(len(str(path)), 170)
        self.assertTrue(str(path).endswith("really-long-name.txt"))


class EndpointTests(unittest.TestCase):
    def test_parse_manual_endpoint(self):
        from airshare.core import AirShareCore

        core = object.__new__(AirShareCore)
        self.assertEqual(core._parse_endpoint("192.168.1.4:5000"), ("192.168.1.4", 5000))
        self.assertEqual(core._parse_endpoint("http://192.168.1.4:5000/x"), ("192.168.1.4", 5000))
        self.assertEqual(core._parse_endpoint("my-pc.local"), ("my-pc.local", 47824))
        with self.assertRaises(ServiceError):
            core._parse_endpoint("host:99999")


if __name__ == "__main__":
    unittest.main()
