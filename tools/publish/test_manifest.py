# Copyright (c) 2026 TaskGator LLC. All Rights Reserved.
# CONFIDENTIAL AND PROPRIETARY — unauthorized use, copying, or distribution
# of this file is strictly prohibited. See LICENSE or contact Sales@Task-Gator.com.
"""SP1c regression cases. All HTTP responses are local fixtures."""
import contextlib
import http.client
import io
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock
import zipfile

import site_publish as tool
from test_site_publish import (BASE, MAIN, MANIFEST, OLD, PAGES, PLAUSIBLE,
                               SERVED_ASSETS, SIDE, STAMP, TH, TIINY_OG,
                               FakeFetch, INDEX_HTML, history, host_paths, inventory,
                               live_of, page_html, site_files, stamp, tiiny_serve,
                               write_host_list)

# ``Commands.cli`` default: pre-upload and bundle get the fake host's own file list.
DERIVE = object()


def listed(extra=None, drop=()):
    paths = set(PAGES + SERVED_ASSETS + (STAMP,)).union(extra or ()).difference(drop)
    return site_files({**(extra or {}), MANIFEST: inventory(paths)}, drop=drop)


class Commands(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "site.zip"

    def cli(self, command, repo, fetch, *args, commit=MAIN, host=DERIVE):
        """Run one command. ``host`` is a path list, None (no flag) or DERIVE."""
        argv = [command, "--commit", commit, *args]
        if command == "bundle":
            argv.extend(["--out", str(self.out)])
        if host is DERIVE:
            host = None if command == "check-live" else host_paths(fetch)
        if host is not None:
            argv.extend(["--host-list", write_host_list(str(self.root), host)])
        output = io.StringIO()
        with mock.patch.object(tool, "GitRepo", return_value=repo), \
                mock.patch.object(tool, "http_get", fetch), \
                contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            try:
                code = tool.main(argv)
            except SystemExit as error:
                code = error.code
        return code, output.getvalue()


class InventoryTests(Commands):
    def test_missing_list_has_no_fallback(self):
        files = site_files(drop=(MANIFEST,))
        for command in ("bundle", "pre-upload", "check-live"):
            fetch = FakeFetch(live_of(site_files()))
            code, text = self.cli(command, history(files), fetch)
            self.assertEqual(code, 1, text)
            self.assertIn(MANIFEST, text)
            self.assertEqual(fetch.calls, [])
            self.assertFalse(self.out.exists())

    def test_public_looking_unlisted_paths_even_under_tools(self):
        for path in ("docs/manual.HTML", "app.js", "tools/reset.CSS", "a/.hidden.png",
                     "photo.JpEg", "a.svg", "movie.gif", "icon.ico", "x.webp", "a.avif"):
            with self.subTest(path=path):
                files = site_files({path: b"unlisted"})
                code, text = self.cli("bundle", history(files), FakeFetch(live_of(files)))
                self.assertEqual(code, 1)
                self.assertIn(path, text)
                self.assertFalse(self.out.exists())

    def test_one_membership_for_zip_preflight_and_check(self):
        files = listed({"FAQ.HTML": page_html("FAQ"), "scripts/app.js": b"x"})
        files["docs/notes.md"] = b"internal"
        fetch = FakeFetch(live_of(files))
        fetch.pages[BASE + "docs/notes.md"] = b"ignored"
        repo = history(files)
        expected = sorted(files[MANIFEST].decode().splitlines())
        for command in ("bundle", "pre-upload", "check-live"):
            fetch.calls.clear()
            code, text = self.cli(command, repo, fetch, host=expected)
            self.assertEqual(code, 0, text)
            self.assertEqual(sorted(fetch.calls), sorted(BASE + name for name in expected))
            self.assertIn("11 pages", text)
        with zipfile.ZipFile(self.out) as archive:
            self.assertEqual(archive.namelist(), expected)
            self.assertEqual(archive.read(STAMP), stamp(MAIN))
            self.assertEqual(archive.read("FAQ.HTML"), files["FAQ.HTML"])

    def test_invalid_entries_and_missing_asset(self):
        for entry in ("", "../pricing.html", "/pricing.html", "a//b", "a/./b", ".env",
                      "a\\b", "a?b", "a#b", MANIFEST, STAMP, "index.html", "a\x00b"):
            with self.subTest(entry=entry):
                files = site_files()
                files[MANIFEST] += entry.encode() + b"\n"
                if entry and entry != MANIFEST:
                    files[entry] = b"x"
                code, text = self.cli("bundle", history(files), FakeFetch())
                self.assertEqual(code, 1, text)
                self.assertFalse(self.out.exists())
        for files in (site_files(drop=("og-card.png",)), listed(drop=(STAMP,)),
                      site_files({STAMP: b"stale"}), site_files({MANIFEST: b"\xff"})):
            code, text = self.cli("bundle", history(files), FakeFetch())
            self.assertEqual(code, 1, text)
            self.assertFalse(self.out.exists())

    def test_local_references_must_resolve_before_writing(self):
        for target in (b"../missing.png", b"/missing.png?x#y", b"//www.task-gator.com/x",
                       b"https://task-gator.com/x", b"../%6Dissing.png", b"/docs/notes.md"):
            files = listed({"nested/FAQ.HTML": b"<img SRC='" + target + b"'>"})
            files["docs/notes.md"] = b"internal"
            code, text = self.cli("bundle", history(files), FakeFetch(live_of(files)))
            self.assertEqual(code, 1)
            self.assertIn("nested/FAQ.HTML", text)
            self.assertFalse(self.out.exists())
        for name in ("tg.css", "assets/taskgator-mascot-512x512.svg"):
            files = listed(drop=(name,))
            code, text = self.cli("bundle", history(files), FakeFetch(live_of(files)))
            self.assertEqual(code, 1)
            self.assertIn(name, text)
            self.assertFalse(self.out.exists())

    def test_relative_root_query_fragment_external_and_encoded_links(self):
        files = listed({"docs/FAQ.HTmL": (
            b'<a href="/">Home</a><link href="../tg.css?v=1&amp;q=2#x">'
            b'<a href="#jump"></a><img src="/og%2Dcard.png">'
            b'<a href="https://example.org/external"></a><a href="mailto:info@example.org"></a>'
            b'<a href="//www.task-gator.com/pricing.html"></a>')})
        code, text = self.cli("bundle", history(files), FakeFetch(live_of(files)))
        self.assertEqual(code, 0, text)

    def test_readme_spells_out_coverage_and_serialization(self):
        readme = Path(__file__).with_name("README.md").read_text().lower()
        for phrase in (MANIFEST, STAMP, "--first-publish", "--retire", "--host-list", "by hand",
                       "only listed paths", "one publisher at a time", "right before",
                       'data-id="th-modified"'):
            self.assertIn(phrase, readme)


class BaselineTests(Commands):
    def test_f1_delete_rename_and_asset_retirement(self):
        for path, replacement in (("faq.html", {}), ("faq.html", {"help.html": page_html("help")}),
                                  ("previous.png", {})):
            with self.subTest(path=path, replacement=list(replacement)):
                old = listed({path: b"previous"})
                repo = history(listed(replacement), old_files=old)
                for command in ("pre-upload", "bundle"):
                    for flags in ((), ("--retire", "typo.html"),
                                  ("--retire", path, "--retire", "pricing.html")):
                        code, text = self.cli(command, repo, FakeFetch(live_of(old, OLD)), *flags)
                        self.assertEqual(code, 1, text)
                        self.assertIn("--retire", text)
                        self.assertFalse(self.out.exists())
                    code, text = self.cli(command, repo, FakeFetch(live_of(old, OLD)), "--retire", path)
                    self.assertEqual(code, 0, text)
                    self.assertIn("RETIRE", text)
                    self.assertIn(path, text)
                with zipfile.ZipFile(self.out) as archive:
                    self.assertNotIn(path, archive.namelist())
                    self.assertTrue(set(replacement).issubset(archive.namelist()))
                self.out.unlink()

    def test_first_publish_is_explicit_and_only_on_stamp_404(self):
        # SP1d: a live page outside the manifest is covered by HostListTests in test_sp1d.py.
        live = live_of(site_files())
        del live[BASE + STAMP]
        for command in ("pre-upload", "bundle"):
            code, text = self.cli(command, history(), FakeFetch(live))
            self.assertEqual(code, 2, text)
            self.assertIn("UNKNOWN", text)
            self.assertIn("--first-publish", text)
            self.assertFalse(self.out.exists())
            code, text = self.cli(command, history(), FakeFetch(live), "--first-publish")
            self.assertEqual(code, 0, text)
            self.assertIn("first publish", text)
            self.assertNotIn("UNKNOWN", text)
        self.out.unlink()
        for stamp_body in (b"", b"main", stamp("e" * 40), stamp(MAIN) + b"x"):
            live[BASE + STAMP] = stamp_body
            code, text = self.cli("bundle", history(), FakeFetch(live), "--first-publish")
            self.assertEqual(code, 2, text)
            self.assertIn("UNKNOWN", text)
            self.assertFalse(self.out.exists())
        code, text = self.cli("bundle", history(), FakeFetch(live_of(site_files())), "--first-publish")
        self.assertEqual(code, 1, text)
        self.assertFalse(self.out.exists())

    def test_repeated_page_and_sibling_cannot_authorize_rollback(self):
        for sha in (MAIN, SIDE):
            repo = history()
            for command in ("bundle", "pre-upload"):
                code, text = self.cli(command, repo, FakeFetch(live_of(site_files(), sha)), commit=OLD)
                self.assertEqual(code, 1, text)
                self.assertIn("ROLLBACK", text)
                self.assertFalse(self.out.exists())

    def test_f3_bundle_rechecks_after_intervening_publish(self):
        fetch = FakeFetch(live_of(site_files(), OLD))
        self.assertEqual(self.cli("pre-upload", history(), fetch, commit=OLD)[0], 0)
        fetch.pages[BASE + STAMP] = stamp(MAIN)
        code, text = self.cli("bundle", history(), fetch, commit=OLD)
        self.assertEqual(code, 1, text)
        self.assertIn("ROLLBACK", text)
        self.assertFalse(self.out.exists())

    def test_stamp_and_actual_bytes_must_agree(self):
        for path in ("pricing.html", "tg.css"):
            for override in (None, b"unexpected"):
                live = live_of(site_files(), OLD)
                if override is None:
                    del live[BASE + path]
                else:
                    live[BASE + path] = override
                code, text = self.cli("pre-upload", history(), FakeFetch(live))
                self.assertEqual(code, 1, text)
                self.assertIn(path, text)
        code, text = self.cli("check-live", history(), FakeFetch(live_of(site_files(), OLD)))
        self.assertEqual(code, 1, text)
        self.assertIn(STAMP, text)

    def test_no_unstamped_fallback_on_error(self):
        for status in (None, 302, 403, 500):
            fetch = mock.Mock(return_value=tool.FetchResult(status, b"", None))
            code, text = self.cli("pre-upload", history(), fetch, "--first-publish")
            self.assertEqual(code, 2, text)
            fetch.assert_called_once_with(BASE + STAMP)

    def test_unavailable_baseline_manifest_is_unknown(self):
        repo = history(old_files=site_files(drop=(MANIFEST,)))
        code, text = self.cli("bundle", repo, FakeFetch(live_of(site_files(), OLD)))
        self.assertEqual(code, 2, text)
        self.assertIn("UNKNOWN", text)
        self.assertFalse(self.out.exists())


class ComparisonTests(Commands):
    def test_locations_and_cardinality(self):
        for data, changed in (
            (INDEX_HTML, INDEX_HTML.replace(b"Home", b"Home" + TH)),
            # SP1d allows one marker on the index title; two copies stay a difference.
            (INDEX_HTML, INDEX_HTML.replace(b"<title>", b"<title" + TH + TH + b">")),
            (INDEX_HTML, INDEX_HTML.replace(b"<h1>", b"<h1" + TH + b">")),
            (INDEX_HTML, INDEX_HTML + PLAUSIBLE),
            (INDEX_HTML, INDEX_HTML.replace(b"Home", PLAUSIBLE + b"Home")),
            (INDEX_HTML, INDEX_HTML.replace(b"</head>", PLAUSIBLE * 2 + b"</head>")),
            (INDEX_HTML, INDEX_HTML.replace(b"</head>", PLAUSIBLE + b"</head>\r")),
        ):
            with self.subTest(changed=len(changed)):
                self.assertFalse(tool.compare_page("index.html", data, changed).equal)
        for wrapper in (b"<!--%s-->", b"<script>let x = '%s'</script>", b"<title>%s</title>",
                        b'<meta content="%s">', b"<style>/* %s */</style>"):
            repo = INDEX_HTML.replace(b"</head>", wrapper % b"" + b"</head>")
            live = INDEX_HTML.replace(b"</head>", wrapper % PLAUSIBLE + b"</head>")
            self.assertFalse(tool.compare_page("index.html", repo, live).equal)

    def test_literal_index_examples_outside_head_remain_exact(self):
        og, svg = [line.strip() for line in INDEX_HTML.splitlines() if
                   b'property="og:image"' in line or b'image/svg+xml' in line]
        repo = INDEX_HTML + b"<textarea>" + og + svg + b"</textarea>"
        allowed = tiiny_serve("index.html", INDEX_HTML) + repo[len(INDEX_HTML):]
        self.assertTrue(tool.compare_page("index.html", repo, allowed).equal)
        for wrong in (allowed.replace(svg, b""),
                      allowed.replace(b"https://www.task-gator.com/og-card.png", TIINY_OG)):
            self.assertFalse(tool.compare_page("index.html", repo, wrong).equal)

    def test_implied_head_end_and_malformed_markup(self):
        for prefix in (b"<head>body text", b"<head><![bogus]>", b"<head></head><body>",
                       b"<html><body><head>"):
            with self.subTest(prefix=prefix):
                repo = prefix + b"</head>"
                live = prefix + PLAUSIBLE + b"</head>"
                self.assertFalse(tool.compare_page("pricing.html", repo, live).equal)

    def test_byte_only_changes_have_a_diff_location(self):
        for before, after in ((b"title\r\n", b"title\n"), (b"title", b"title\n"),
                              (b"title\xff", b"title\xfe")):
            count, lines = tool._diff(before, after)
            self.assertEqual(count, 1)
            self.assertIn("line 1", lines[0])

    def test_f6_both_commands_see_heading_text(self):
        live = live_of(site_files())
        live[BASE + "index.html"] = live[BASE + "index.html"].replace(b"Home", b"Home" + TH)
        for cmd in ("pre-upload", "check-live"):
            code, text = self.cli(cmd, history(), FakeFetch(live))
            self.assertEqual(code, 1, text)
            self.assertIn("Home", text)


class OutputTests(Commands):
    def test_redact_before_clipping_both_diff_sides_and_diagnostics(self):
        for value in ("ey" + "Jabcde.e30.abcdef", "sb_" + "anyDummy", "sb_" + "secret_dummy"):
            with self.subTest(length=len(value)):
                marker = value.encode()
                repo = history(site_files({"pricing.html": b"left " + marker}))
                fetch = FakeFetch(live_of(site_files({"pricing.html": b"right " + marker})))
                for cmd in ("pre-upload", "check-live"):
                    code, text = self.cli(cmd, repo, fetch)
                    self.assertEqual(code, 1)
                    self.assertIn("left", text)
                    self.assertIn("right", text)
                    self.assertNotIn(value, text)
                    self.assertGreaterEqual(text.count("<redacted"), 2)
                repo = history()
                repo.status = "?? " + value
                for code, text in (
                    self.cli("bundle", repo, fetch),
                    self.cli("pre-upload", history(), fetch, commit=value),
                    self.cli("check-live", history(), FakeFetch(live_of(site_files()), {BASE+"tg.css": value})),
                    self.cli("pre-upload", history(), fetch, "--bogus", value),
                ):
                    self.assertNotEqual(code, 0)
                    self.assertNotIn(value, text)
                files = listed({value + ".png": b"fake"})
                code, text = self.cli("bundle", history(files), FakeFetch(live_of(files)))
                self.assertEqual(code, 1, text)
                self.assertNotIn(value, text)
                self.assertFalse(self.out.exists())
                lines = tool._diff(b"x" * 196 + marker, b"")[1]
                self.assertNotIn(value[:3], "\n".join(lines))

    def test_git_stderr_and_output_path(self):
        value = "sb_" + "secret_dummy"
        output = io.StringIO()
        with mock.patch.object(tool, "GitRepo", side_effect=tool.GitError(value)), \
                contextlib.redirect_stderr(output), contextlib.redirect_stdout(output):
            self.assertEqual(tool.main(["check-live", "--commit", MAIN]), 2)
        self.assertNotIn(value, output.getvalue())
        self.out = self.root / (value + ".zip")
        code, text = self.cli("bundle", history(), FakeFetch(live_of(site_files())))
        self.assertEqual(code, 1)
        self.assertNotIn(value, text)
        self.assertFalse(self.out.exists())

    def test_transport_incomplete_read_is_unknown_even_for_error_responses(self):
        for status in (200, 404):
            for command in ("check-live", "pre-upload", "bundle"):
                output = io.StringIO()
                args = [command, "--commit", MAIN]
                if command == "bundle":
                    args.extend(["--out", str(self.out)])
                if command != "check-live":
                    # Without it the exit 2 would come from the missing list, not the read.
                    args.extend(["--host-list", write_host_list(str(self.root), host_paths(None))])
                response = mock.MagicMock(status=status)
                response.__enter__.return_value = response
                response.read.side_effect = http.client.IncompleteRead(b"x", 2)
                with mock.patch.object(tool, "GitRepo", return_value=history()), \
                        mock.patch.object(tool._OPENER, "open", return_value=response) as op, \
                        contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
                    if status == 404:
                        op.side_effect = tool.urllib.error.HTTPError(BASE, 404, "missing", {}, response)
                    self.assertEqual(tool.main(args), 2)
                self.assertIn("UNKNOWN", output.getvalue())
                self.assertNotIn("--host-list", output.getvalue())
                self.assertFalse(self.out.exists())

    def test_short_read_and_complete_error_status(self):
        response = mock.MagicMock(status=200, headers={"Content-Length": "10"})
        response.read.return_value = b"short"
        with mock.patch.object(tool._OPENER, "open", return_value=response):
            self.assertIsNone(tool.http_get(BASE).status)
        for status in (302, 404, 503):
            error = tool.urllib.error.HTTPError(BASE, status, "status", {}, io.BytesIO(b"error"))
            with mock.patch.object(tool._OPENER, "open", side_effect=error):
                self.assertEqual(tool.http_get(BASE).status, status)

    def test_competing_creation_keeps_winner(self):
        original = tool._write_zip

        def race(path, items):
            Path(path).write_bytes(b"winner")
            return original(path, items)

        with mock.patch.object(tool, "_write_zip", race):
            code, text = self.cli("bundle", history(), FakeFetch(live_of(site_files())))
        self.assertEqual(code, 1)
        self.assertIn("REFUSED", text)
        self.assertTrue(self.out.exists(), text)
        self.assertEqual(self.out.read_bytes(), b"winner")

    def test_failed_cleanup_is_explicit(self):
        with mock.patch.object(zipfile.ZipFile, "writestr", side_effect=OSError("disk full")), \
                mock.patch.object(os, "unlink", side_effect=PermissionError("denied")):
            code, text = self.cli("bundle", history(), FakeFetch(live_of(site_files())))
        self.assertEqual(code, 2)
        self.assertIn("cleanup failed", text)
        self.assertIn(str(self.out), text)
        self.assertTrue(self.out.exists())


class RealGitTests(Commands):
    def git(self, *args):
        return subprocess.check_output(
            ["git", "-C", str(self.repo), "-c", "user.name=Test", "-c",
             "user.email=test@example.invalid", "-c", "commit.gpgSign=false", *args],
            stderr=subprocess.PIPE, text=True).strip()

    def version(self, name):
        (self.repo / "index.html").write_bytes(page_html("index", name.encode()))
        self.git("add", "index.html", MANIFEST)
        self.git("commit", "-qm", name)
        return self.git("rev-parse", "HEAD")

    def setUp(self):
        super().setUp()
        self.repo = self.root / "website"
        self.repo.mkdir()
        self.git("init", "-q", "-b", "main")
        (self.repo / MANIFEST).write_bytes(inventory(["index.html", STAMP]))
        self.first = self.version("one")
        self.git("switch", "-qc", "topic")
        self.second = self.version("two")
        self.git("switch", "-q", "main")
        self.git("merge", "--no-ff", "-qm", "merge topic", "topic")
        self.third = self.version("three")
        self.git("update-ref", "refs/remotes/origin/main", self.third)
        self.git("switch", "-q", "--detach", self.first)
        self.sibling = self.version("sibling")
        self.git("update-ref", "refs/remotes/origin/sibling", self.sibling)
        self.git("switch", "-q", "main")
        self.off = self.version("local")
        self.adapter = tool.GitRepo(str(self.repo))

    def live(self, sha):
        return FakeFetch({BASE + STAMP: stamp(sha),
                          BASE + "index.html": self.git("show", sha + ":index.html").encode() + b"\n"})

    def test_sibling_and_local_refuse_before_http(self):
        self.assertEqual(self.git("branch", "--format=%(refname)", "--contains", self.sibling), "")
        self.assertEqual(self.git("rev-parse", "origin/sibling"), self.sibling)
        for ref in ("origin/sibling", self.off):
            for command in ("pre-upload", "bundle"):
                fetch = self.live(self.first)
                code, text = self.cli(command, self.adapter, fetch, commit=ref)
                self.assertEqual(code, 1, text)
                self.assertIn("not contained in origin/main", text)
                self.assertFalse(self.out.exists())
                self.assertEqual(fetch.calls, [])

    def test_local_branch_cannot_substitute_for_remote_tracking_main(self):
        self.git("branch", "origin/main", self.off)
        for command in ("pre-upload", "bundle"):
            fetch = self.live(self.first)
            code, text = self.cli(command, self.adapter, fetch, commit=self.off)
            self.assertEqual(code, 1, text)
            self.assertIn("not contained in origin/main", text)
            self.assertEqual(fetch.calls, [])
            self.assertFalse(self.out.exists())

    def test_merged_parent_and_three_versions(self):
        self.assertEqual(self.git("rev-parse", self.third + "^1^2"), self.second)
        for sha in (self.second, self.third):
            for command in ("pre-upload", "bundle"):
                fetch = self.live(self.first)
                code, text = self.cli(command, self.adapter, fetch, commit=sha)
                self.assertEqual(code, 0, text)
                self.assertEqual(fetch.calls, [BASE + STAMP, BASE + "index.html"])
                if command == "bundle":
                    with zipfile.ZipFile(self.out) as archive:
                        self.assertEqual(archive.read(STAMP), stamp(sha))
                        self.assertEqual(archive.read("index.html"), self.live(sha).pages[BASE + "index.html"])
                    self.out.unlink()

    def test_real_rollback_and_repeated_bytes(self):
        for previous in (self.sibling, self.third):
            code, text = self.cli("pre-upload", self.adapter, self.live(previous), commit=self.second)
            self.assertEqual(code, 1, text)
            self.assertIn("ROLLBACK", text)
        restored = self.version("one")
        self.git("update-ref", "refs/remotes/origin/main", restored)
        self.assertEqual(self.live(restored).pages[BASE + "index.html"], self.live(self.first).pages[BASE + "index.html"])
        code, text = self.cli("pre-upload", self.adapter, self.live(restored), commit=self.second)
        self.assertEqual(code, 1, text)
        self.assertIn("ROLLBACK", text)
