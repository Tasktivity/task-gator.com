# Copyright (c) 2026 TaskGator LLC. All Rights Reserved.
# CONFIDENTIAL AND PROPRIETARY — unauthorized use, copying, or distribution
# of this file is strictly prohibited. See LICENSE or contact Sales@Task-Gator.com.
"""SP1d regression cases: host list, index host attributes, redaction, first-publish bytes.

All HTTP responses are local fixtures. ``fixtures/index-live-2026-12-19.fixture`` is the
body www.task-gator.com served for index.html on 2026-12-19; its MD5 is the host's ETag.
"""
import hashlib
import re
import zipfile
from pathlib import Path
import unittest

import site_publish as tool
from test_manifest import Commands, listed
from test_site_publish import (BASE, INDEX_HTML, MAIN, MANIFEST, OLD, PAGES, STAMP, TH,
                               FakeFetch, history, live_of, page_html, site_files)

FIXTURES = Path(__file__).with_name("fixtures")
GIT_INDEX = (FIXTURES / "index-git-31cd90bb.fixture").read_bytes()
LIVE_INDEX = (FIXTURES / "index-live-2026-12-19.fixture").read_bytes()
SECRET = "SECRETTAIL"
# Built at run time so no key-shaped literal sits in this file. Synthetic, not a real token.
JWT_HEAD = "ey" + "JhbGciOiJub25lIn0." + "ey" + "JzdWIiOiJ4In0."
TAILS = (JWT_HEAD + "abc+" + SECRET, JWT_HEAD + "abc/" + SECRET)


def manifest_paths(files=None):
    return sorted((files or site_files())[MANIFEST].decode().splitlines())


def f1b():
    """Grok's F1b: a stamp, candidate manifest equal to the stamped one, faq.html live on neither."""
    live = live_of(site_files(), OLD)
    live[BASE + "faq.html"] = page_html("faq.html", b"only on the host")
    return history(), live


class HostListTests(Commands):
    def test_f1b_needs_the_host_list_then_retire(self):
        repo, live = f1b()
        host = sorted(url[len(BASE):] for url in live)
        self.assertIn("faq.html", host)
        for command in ("pre-upload", "bundle"):
            with self.subTest(command=command):
                fetch = FakeFetch(live)
                code, text = self.cli(command, repo, fetch, host=None)
                self.assertEqual(code, 2, text)
                self.assertIn("result: UNKNOWN", text)
                self.assertIn("--host-list", text)
                self.assertNotIn("result: OK", text)
                self.assertEqual(fetch.calls, [])
                self.assertFalse(self.out.exists())
                code, text = self.cli(command, repo, FakeFetch(live), host=host)
                self.assertEqual(code, 1, text)
                self.assertIn("HOST-ONLY", text)
                self.assertIn("faq.html", text)
                self.assertIn("--retire", text)
                self.assertFalse(self.out.exists())
                code, text = self.cli(command, repo, FakeFetch(live), "--retire", "faq.html", host=host)
                self.assertEqual(code, 0, text)
                self.assertIn("RETIRE faq.html", text)
        with zipfile.ZipFile(self.out) as archive:
            self.assertNotIn("faq.html", archive.namelist())
            self.assertEqual(sorted(archive.namelist()), manifest_paths())

    def test_first_publish_needs_the_host_list(self):
        live = live_of(site_files())
        del live[BASE + STAMP]
        live[BASE + "faq.html"] = b"only on the host"
        host = sorted(url[len(BASE):] for url in live)
        for command in ("pre-upload", "bundle"):
            with self.subTest(command=command):
                fetch = FakeFetch(live)
                code, text = self.cli(command, history(), fetch, "--first-publish", host=None)
                self.assertEqual(code, 2, text)
                self.assertIn("result: UNKNOWN", text)
                self.assertNotIn("result: OK", text)
                self.assertEqual(fetch.calls, [])
                self.assertFalse(self.out.exists())
                code, text = self.cli(command, history(), FakeFetch(live), "--first-publish", host=host)
                self.assertEqual(code, 1, text)
                self.assertIn("faq.html", text)
                self.assertFalse(self.out.exists())
                code, text = self.cli(command, history(), FakeFetch(live), "--first-publish",
                                      "--retire", "faq.html", host=host)
                self.assertEqual(code, 0, text)
                self.assertIn("RETIRE faq.html", text)

    def test_manifest_path_missing_from_host_is_new(self):
        files = listed({"faq.html": page_html("faq.html")})
        live = live_of(site_files(), OLD)
        for command in ("pre-upload", "bundle"):
            code, text = self.cli(command, history(main_files=files), FakeFetch(live))
            self.assertEqual(code, 0, text)
            self.assertIn("NEW", text)
            self.assertIn("faq.html", text)
            self.assertNotIn("HOST-ONLY", text)
        with zipfile.ZipFile(self.out) as archive:
            self.assertIn("faq.html", archive.namelist())

    def test_retire_cannot_name_a_kept_or_absent_path(self):
        repo, live = f1b()
        host = sorted(url[len(BASE):] for url in live)
        for flags in (("--retire", "faq.html", "--retire", "pricing.html"),
                      ("--retire", "faq.html", "--retire", "nowhere.html"),
                      ("--retire", "faq.html", "--retire", "faq.html")):
            code, text = self.cli("pre-upload", repo, FakeFetch(live), *flags, host=host)
            self.assertEqual(code, 1, text)
            self.assertIn("--retire", text)

    def test_unusable_host_list_is_unknown_before_any_request(self):
        for body in (b"", b"\n \n", b"index.html\nindex.html\n", b"assets/\n", b"../x.html\n",
                     b"a//b.html\n", b"a/./b.html\n", b"a\x01b.html\n", b"a\\b.html\n", b"\xff\n"):
            for command in ("pre-upload", "bundle", "check-live"):
                with self.subTest(body=body, command=command):
                    path = self.root / "host.txt"
                    path.write_bytes(body)
                    fetch = FakeFetch(live_of(site_files()))
                    code, text = self.cli(command, history(), fetch, "--host-list", str(path), host=None)
                    self.assertEqual(code, 2, text)
                    self.assertIn("result: UNKNOWN", text)
                    self.assertEqual(fetch.calls, [])
                    self.assertFalse(self.out.exists())
        fetch = FakeFetch(live_of(site_files()))
        code, text = self.cli("pre-upload", history(), fetch, "--host-list", str(self.root / "absent.txt"),
                              host=None)
        self.assertEqual(code, 2, text)
        self.assertEqual(fetch.calls, [])

    def test_host_list_as_copied_by_hand(self):
        # Byte-order mark, CRLF, a leading slash, blank lines and surrounding spaces.
        path = self.root / "host.txt"
        path.write_bytes(b"\xef\xbb\xbf" + b"".join(
            b"  /" + name.encode() + b" \r\n\r\n" for name in manifest_paths()))
        code, text = self.cli("pre-upload", history(), FakeFetch(live_of(site_files())),
                              "--host-list", str(path), host=None)
        self.assertEqual(code, 0, text)

    def test_check_live_host_list_must_equal_the_manifest(self):
        live = live_of(site_files())
        manifest = manifest_paths()
        code, text = self.cli("check-live", history(), FakeFetch(live), host=manifest)
        self.assertEqual(code, 0, text)
        self.assertIn("result: PASS", text)
        self.assertIn("host list equals the manifest", text)
        for host, label, name in ((manifest + ["faq.html"], "HOST-EXTRA", "faq.html"),
                                  ([p for p in manifest if p != "tg.css"], "HOST-MISSING", "tg.css")):
            with self.subTest(label=label):
                fetch = FakeFetch(live)
                code, text = self.cli("check-live", history(), fetch, host=host)
                self.assertEqual(code, 1, text)
                self.assertIn("result: FAIL", text)
                self.assertIn(label, text)
                self.assertIn(name, text)
                self.assertNotIn(BASE + "faq.html", fetch.calls)
        # A proven host mismatch outranks a fetch error.
        fetch = FakeFetch(live, errors={BASE + "sitemap.xml": "timed out"})
        code, text = self.cli("check-live", history(), fetch, host=manifest + ["faq.html"])
        self.assertEqual(code, 1, text)
        # Without the flag the result is unchanged and says what it did not compare.
        code, text = self.cli("check-live", history(), FakeFetch(live), host=None)
        self.assertEqual(code, 0, text)
        self.assertIn("host list: not given", text)

    def test_f1b_check_live_after_an_upload_that_kept_faq(self):
        # The upload replaced the manifest files but the host still holds faq.html.
        _, live = f1b()
        live[BASE + STAMP] = (MAIN + "\n").encode()
        host = sorted(url[len(BASE):] for url in live)
        code, text = self.cli("check-live", history(), FakeFetch(live), host=host)
        self.assertEqual(code, 1, text)
        self.assertIn("HOST-EXTRA", text)
        self.assertIn("faq.html", text)


class HostIndexAttributeTests(unittest.TestCase):
    def test_fixtures_are_the_git_blob_and_the_served_body(self):
        blob = hashlib.sha1(b"blob %d\0" % len(GIT_INDEX) + GIT_INDEX).hexdigest()
        self.assertEqual(blob, "31cd90bba2587f3c76651a3a8636d666e24510bf")
        # The host's ETag and Content-Length for index.html, read on 2026-12-19T14:13:36Z.
        self.assertEqual(hashlib.md5(LIVE_INDEX).hexdigest(), "df13cec93d0a3fa95c3559e0ef57576d")
        self.assertEqual(len(LIVE_INDEX), 26419)
        self.assertEqual(LIVE_INDEX.count(TH), 10)

    def test_todays_live_index_compares_equal(self):
        result = tool.compare_page("index.html", GIT_INDEX, LIVE_INDEX)
        self.assertTrue(result.equal)
        self.assertEqual(result.rules, ("th-modified-attribute", "og-image", "svg-favicon-link"))
        equal, note = tool._compare("index.html", GIT_INDEX, LIVE_INDEX)
        self.assertTrue(equal)
        self.assertIn("th-modified-attribute", note)

    def test_changed_title_or_sentence_fails(self):
        title = LIVE_INDEX.replace(b"Never Miss an Assignment</title>", b"Never Miss a Deadline</title>", 1)
        head_sentence = LIVE_INDEX.replace(b"Free to organize.", b"Free to browse.", 1)
        body_sentence = LIVE_INDEX.replace(b"<h1>Never miss an", b"<h1>Never lose an", 1)
        for changed in (title, head_sentence, body_sentence):
            self.assertNotEqual(changed, LIVE_INDEX)
            self.assertFalse(tool.compare_page("index.html", GIT_INDEX, changed).equal)

    def test_marker_on_a_body_element_fails(self):
        for tag in (b"<h1>", b"<body>"):
            changed = LIVE_INDEX.replace(tag, tag[:-1] + TH + b">", 1)
            self.assertNotEqual(changed, LIVE_INDEX)
            self.assertFalse(tool.compare_page("index.html", GIT_INDEX, changed).equal)

    def test_second_copy_on_one_tag_fails(self):
        for tag in (b"<title", b'<meta property="og:type" content="website"',
                    b'<meta property="og:image" content="https://www.task-gator.com/__assets__/og-image.png"'):
            changed = LIVE_INDEX.replace(tag + TH, tag + TH + TH, 1)
            self.assertNotEqual(changed, LIVE_INDEX)
            self.assertFalse(tool.compare_page("index.html", GIT_INDEX, changed).equal)

    def test_marker_on_another_head_tag_or_elsewhere_in_a_tag_fails(self):
        for before, after in (
            (b'<meta name="author" content="TaskGator LLC">',
             b'<meta name="author" content="TaskGator LLC"' + TH + b">"),
            (b'<meta property="og:site_name" content="TaskGator">',
             b'<meta property="og:site_name" content="TaskGator"' + TH + b">"),
            (b'<meta property="og:type" content="website"' + TH + b">",
             b'<meta' + TH + b' property="og:type" content="website">'),
            (b"<title" + TH + b">", b"<title data-id='th-modified'>"),
        ):
            changed = LIVE_INDEX.replace(before, after, 1)
            self.assertNotEqual(changed, LIVE_INDEX, before)
            self.assertFalse(tool.compare_page("index.html", GIT_INDEX, changed).equal, before)

    def test_marker_on_any_other_page_fails(self):
        for page in PAGES:
            if page != "index.html":
                self.assertFalse(tool.compare_page(page, GIT_INDEX, LIVE_INDEX).equal, page)
        page = page_html("pricing.html")
        served = page.replace(b"<title>", b"<title" + TH + b">")
        self.assertFalse(tool.compare_page("pricing.html", page, served).equal)

    def test_each_allowed_tag_alone_and_url_rules_kept(self):
        repo = INDEX_HTML
        marked = repo.replace(b"<title>", b"<title" + TH + b">").replace(
            b'content="1200">', b'content="1200"' + TH + b">")
        result = tool.compare_page("index.html", repo, marked)
        self.assertTrue(result.equal)
        self.assertEqual(result.rules, ("th-modified-attribute",))
        og_marker_only = repo.replace(b'og-card.png">', b'og-card.png"' + TH + b">")
        self.assertTrue(tool.compare_page("index.html", repo, og_marker_only).equal)
        other_url = repo.replace(b"https://www.task-gator.com/og-card.png", b"https://evil.example/x.png")
        self.assertFalse(tool.compare_page("index.html", repo, other_url).equal)


class RedactionTests(Commands):
    def assert_hidden(self, text):
        self.assertNotIn(SECRET, text)

    def test_plus_slash_and_equals_tails_in_every_channel(self):
        values = TAILS + (JWT_HEAD + "abc=" + SECRET, "sb_" + "abc+" + SECRET, "sb_" + "abc/" + SECRET)
        for value in values:
            with self.subTest(value=value[-16:]):
                self.assert_hidden(tool._redact(value))
                self.assert_hidden("\n".join(tool._diff(b"left " + value.encode(), b"right " + value.encode())[1]))
                repo = history(site_files({"pricing.html": page_html("pricing.html", b"left " + value.encode())}))
                fetch = FakeFetch(live_of(site_files({"pricing.html": page_html("pricing.html",
                                                                                b"right " + value.encode())})))
                for command in ("pre-upload", "check-live"):
                    code, text = self.cli(command, repo, fetch)
                    self.assertEqual(code, 1, text)
                    self.assertIn("left", text)
                    self.assert_hidden(text)
                for code, text in (
                    self.cli("pre-upload", history(), fetch, commit=value),
                    self.cli("pre-upload", history(), fetch, "--bogus", value),
                    self.cli("pre-upload", history(), FakeFetch(live_of(site_files())),
                             host=manifest_paths() + ["old/" + value + ".html"]),
                    self.cli("check-live", history(), FakeFetch(live_of(site_files())),
                             host=manifest_paths() + ["old/" + value + ".html"]),
                ):
                    self.assertNotEqual(code, 0, text)
                    self.assert_hidden(text)

    def test_ordinary_prose_stays_readable(self):
        for prose in ("Free to organize. Pro for AI.", "1 + 1 = 2, and/or a/b/c.html?x=1&y=2",
                      "sky-blue task-gator.com/pricing.html", "key=value; a+b=c; risk-free/ask-me",
                      "Never miss an assignment again"):
            self.assertEqual(tool._redact(prose), prose)
        self.assertEqual(tool._redact("token " + TAILS[0] + " and the words after"),
                         "token <redacted-jwt> and the words after")
        self.assertEqual(tool._redact("see " + TAILS[1] + ". Next sentence."),
                         "see <redacted-jwt>. Next sentence.")


class FirstPublishBytesTests(Commands):
    def test_listed_file_with_other_live_bytes_is_rollback(self):
        for path, change in (("pricing.html", lambda b: b.replace(b"content", b"changed")),
                             ("index.html", lambda b: b.replace(b"Home", b"Changed")),
                             ("tg.css", lambda b: b"body{color:red}")):
            live = live_of(site_files())
            del live[BASE + STAMP]
            live[BASE + path] = change(live[BASE + path])
            for command in ("pre-upload", "bundle"):
                with self.subTest(path=path, command=command):
                    code, text = self.cli(command, history(), FakeFetch(live), "--first-publish")
                    self.assertEqual(code, 1, text)
                    self.assertRegex(text, r"ROLLBACK +%s \(" % re.escape(path))
                    self.assertIn("REFUSED", text)
                    self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
