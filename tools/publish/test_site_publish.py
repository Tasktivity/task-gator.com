# Copyright (c) 2026 TaskGator LLC. All Rights Reserved.
# CONFIDENTIAL AND PROPRIETARY — unauthorized use, copying, or distribution
# of this file is strictly prohibited. See LICENSE or contact Sales@Task-Gator.com.
"""Tests for tools/publish/site_publish.py.

Git and the network are faked. No test reads a real repository or makes a
request. Run from the repository root:

    python3 -m unittest discover -s tools/publish -p 'test_*.py' -v

The tool module is imported inside each test (see ``sp()``). If it is missing,
every test fails on its own instead of the file failing to load.
"""

import importlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock
import zipfile
import hashlib

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def sp():
    """Import and return the module under test."""
    return importlib.import_module("site_publish")


BASE = "https://www.task-gator.com/"
PLAUSIBLE = (b'<script defer data-domain="www.task-gator.com" '
             b'src="https://analytics.tiiny.net/js/plausible.js"></script>')
# The form that the host writes since 2026-12-26, byte for byte as it was served.
PLAUSIBLE_2 = (b'<script defer data-domain="www.task-gator.com" data-api="/_th/api/event" src="/_th/js/plausible.js" '
               b'onerror="this.onerror=null;var s=document.createElement(\'script\');Array.prototype.forEach.call('
               b"this.attributes,function(a){if(['src','onerror','data-api'].indexOf(a.name)===-1)s.setAttribute(a.name,a.value)});"
               b"s.src='https://analytics.tiiny.net/js/plausible.js';this.parentNode.insertBefore(s,this.nextSibling)\"></script>")
TH = b' data-id="th-modified"'
TIINY_OG = b"https://www.task-gator.com/__assets__/og-image.png"

PAGES = (
    "checkout-cancel.html", "checkout-success.html", "delete-account.html",
    "deletion-success.html", "index.html", "pricing.html",
    "privacy-policy.html", "taskgator_auth.html", "taskgator_main.html",
    "terms-of-service.html",
)
SERVED_ASSETS = (
    "assets/Back_Turned_Gator2.svg", "assets/taskgator-mascot-512x512.svg",
    "og-card.png", "taskgator-favicon.png", "taskgator-logo.png", "tg.css", "robots.txt", "sitemap.xml",
)
NON_WEB = (
    ".gitignore", ".tg_copy_update.py", "CNAME", "DEPRECATED.md",
    "SEO_SETUP_INSTRUCTIONS.md", "email-template-confirmation.txt",
    "gemini.md", "notice.md", "tools/publish/site_publish.py",
    "tools/publish/README.md",
)

MANIFEST = "publish-manifest.txt"
STAMP = "publish-stamp.txt"
OLD, MAIN, SIDE, PR = (c * 40 for c in "abcd")


def stamp(sha):
    return (sha + "\n").encode("ascii")


def inventory(paths):
    return ("\n".join(sorted(paths)) + "\n").encode("utf-8")


INDEX_HTML = (
    b"<!DOCTYPE html>\n<html>\n<head>\n"
    b'    <title>TaskGator</title>\n'
    b'    <meta property="og:image" content="https://www.task-gator.com/og-card.png">\n'
    b'    <meta property="og:image:width" content="1200">\n'
    b'    <link rel="icon" type="image/svg+xml" href="./assets/taskgator-mascot-512x512.svg">\n'
    b'    <link rel="icon" type="image/png" href="./taskgator-favicon.png">\n'
    b"    <link rel=\"stylesheet\" href=\"tg.css\">\n"
    b"</head>\n<body>\n<h1>Home</h1>\n</body>\n</html>\n"
)


def page_html(name, body=b"content", with_tag=False):
    """A minimal page. ``with_tag`` commits Tiiny's analytics tag in the file."""
    head_end = (PLAUSIBLE + b"</head>") if with_tag else b"</head>"
    return (b"<!DOCTYPE html>\n<html>\n<head>\n    <title>" + name.encode() +
            b"</title>\n" + head_end + b"\n<body>\n<p>" + body +
            b"</p>\n</body>\n</html>\n")


def site_files(overrides=None, drop=()):
    """The file map of a commit: pages, served assets and non-web files."""
    files = {}
    for p in PAGES:
        files[p] = INDEX_HTML if p == "index.html" else page_html(p, with_tag=(p == "pricing.html"))
    for a in SERVED_ASSETS:
        files[a] = ("asset:" + a).encode()
    for n in NON_WEB:
        files[n] = ("non-web:" + n).encode()
    files[MANIFEST] = inventory(PAGES + SERVED_ASSETS + (STAMP,))
    files.update(overrides or {})
    for d in drop:
        files.pop(d, None)
    return files


def tiiny_serve(page, data, og=True, favicon=True):
    """Simulate only the allowed edits and keep the PNG link."""
    if PLAUSIBLE not in data:
        data = data.replace(b"</head>", PLAUSIBLE + b"</head>", 1)
    if page == "index.html":
        if og:
            data = data.replace(
                b'<meta property="og:image" content="https://www.task-gator.com/og-card.png">',
                b'<meta property="og:image" content="' + TIINY_OG + b'"' + TH + b">")
        if favicon:
            data = data.replace(
                b'<link rel="icon" type="image/svg+xml" href="./assets/taskgator-mascot-512x512.svg">', b"")
    return data


class FakeGit:
    """In-memory git: commits with parents, file maps and refs."""

    def __init__(self, commits, refs=None, status="", toplevel="/fake/repo"):
        self.commits = commits
        self.refs = refs or {}
        self.status = status
        self.toplevel = toplevel

    def resolve(self, ref):
        if ref in self.refs:
            return self.refs[ref]
        return ref if ref in self.commits else None

    def tracked_files(self, sha):
        return sorted(self.commits[sha]["files"])

    def read_file(self, sha, path):
        return self.commits[sha]["files"].get(path)

    def status_porcelain(self):
        return self.status

    def contains(self, ref, sha):
        tip = self.resolve(ref)
        if tip is None:
            # Real `git merge-base --is-ancestor` exits 128 for an unknown ref.
            raise sp().GitError("fatal: Not a valid object name %s" % ref)
        return sha in self._ancestry(tip)

    def _ancestry(self, sha):
        seen, order, todo = set(), [], [sha]
        while todo:
            c = todo.pop(0)
            if c in seen:
                continue
            seen.add(c)
            order.append(c)
            todo.extend(self.commits[c].get("parents", []))
        return order

    # Baseline adapter used when replaying the tests against 0672c9d.
    def file_versions(self, sha, path):
        out, seen = [], set()
        for c in self._ancestry(sha):
            data = self.commits[c]["files"].get(path)
            if data is not None and data not in seen:
                seen.add(data)
                out.append((c, data))
        return out

    def file_versions_all(self, path):
        out, seen = [], set()
        for c in self.commits:
            data = self.commits[c]["files"].get(path)
            if data is not None and data not in seen:
                seen.add(data)
                out.append((c, data))
        return out

    def refs_containing(self, sha):
        return sorted(r for r, tip in self.refs.items() if sha in self._ancestry(tip))


class FakeFetch:
    """Fake HTTP GET: a map of URL to (status, body). Counts every call."""

    def __init__(self, pages=None, errors=None):
        self.pages = pages or {}
        self.errors = errors or {}
        self.calls = []

    def __call__(self, url):
        self.calls.append(url)
        if url in self.errors:
            return sp().FetchResult(None, b"", self.errors[url])
        if url in self.pages:
            return sp().FetchResult(200, self.pages[url], None)
        return sp().FetchResult(404, b"not found", None)


def live_of(files, sha=MAIN, **kw):
    """The live site Tiiny would serve for a file map: pages changed, assets as committed."""
    live = {BASE + STAMP: stamp(sha)}
    for p in files[MANIFEST].decode().splitlines():
        if p in files:
            live[BASE + p] = tiiny_serve(p, files[p], **kw) if p.lower().endswith(".html") else files[p]
    return live


def host_paths(fetch):
    """The file list the host would show for a fake site: every URL it serves."""
    from urllib.parse import unquote
    if isinstance(fetch, FakeFetch):
        urls = set(fetch.pages) | set(fetch.errors)
        return sorted(unquote(u[len(BASE):]) for u in urls)
    return sorted(PAGES + SERVED_ASSETS + (STAMP,))


def write_host_list(directory, paths):
    """Write ``paths`` one per line, as an operator copies them from the host."""
    fd, name = tempfile.mkstemp(prefix="host-list-", suffix=".txt", dir=directory)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("".join(p + "\n" for p in paths))
    return name


# The repo shape the tests share: main (M1 -> M2), a local-only side branch S
# off M1, and a pull-request branch P off M2 that is on the remote but not on main.
SIDE_AUTH = page_html("taskgator_auth.html", b"auth fixed on side branch")
PR_BRANCH = "origin/security/wave1-delete-page-wording"


def history(main_files=None, side_files=None, old_files=None):
    """Four commits: M1 (old) -> M2 (main tip); S (local) off M1; P (remote PR) off M2."""
    old_files = old_files or site_files()
    main_files = main_files or site_files()
    side_files = side_files or site_files({"taskgator_auth.html": SIDE_AUTH})
    pr_files = dict(main_files)
    pr_files["delete-account.html"] = page_html("delete-account.html", b"pr wording")
    commits = {
        OLD: {"parents": [], "files": old_files},
        MAIN: {"parents": [OLD], "files": main_files},
        SIDE: {"parents": [OLD], "files": side_files},
        PR: {"parents": [MAIN], "files": pr_files},
    }
    refs = {"origin/main": MAIN, "fix/n10-confirm-page": SIDE, PR_BRANCH: PR}
    return FakeGit(commits, refs=refs)


class ExactByteTests(unittest.TestCase):

    def test_only_exact_injected_tag(self):
        data = page_html("pricing.html")
        for tag in (PLAUSIBLE.replace(b"www.task-gator.com", b"example.com"),
                    PLAUSIBLE * 2, TH, b' data-id="th-other"'):
            served = data.replace(b"</head>", tag + b"</head>")
            self.assertFalse(sp().compare_page("pricing.html", data, served).equal)

    def test_committed_tag_is_preserved(self):
        data = page_html("pricing.html", with_tag=True)
        self.assertTrue(sp().compare_page("pricing.html", data, data).equal)
        for replacement in (b"", PLAUSIBLE * 2):
            self.assertFalse(sp().compare_page("pricing.html", data, data.replace(PLAUSIBLE, replacement)).equal)

    def test_page_without_committed_tag_matches_after_injection(self):
        committed = page_html("privacy-policy.html")
        served = tiiny_serve("privacy-policy.html", committed)
        self.assertNotEqual(committed, served)
        r = sp().compare_page("privacy-policy.html", committed, served)
        self.assertTrue(r.equal)
        self.assertEqual(r.rules, ())

    def test_the_hosts_newer_tag_reads_as_the_known_one(self):
        committed = page_html("privacy-policy.html")
        served = committed.replace(b"</head>", PLAUSIBLE_2 + b"</head>", 1)
        self.assertTrue(sp().compare_page("privacy-policy.html", committed, served).equal)
        index = tiiny_serve("index.html", INDEX_HTML).replace(PLAUSIBLE, PLAUSIBLE_2)
        self.assertTrue(sp().compare_page("index.html", INDEX_HTML, index).equal)
        with_tag = page_html("pricing.html", with_tag=True)
        self.assertTrue(sp().compare_page("pricing.html", with_tag, with_tag.replace(PLAUSIBLE, PLAUSIBLE_2)).equal)

    def test_only_the_exact_newer_tag_once_and_in_the_head(self):
        committed = page_html("privacy-policy.html")
        for served in (
            committed.replace(b"</head>", PLAUSIBLE_2.replace(b"/_th/js/plausible.js", b"/_th/js/other.js") + b"</head>", 1),
            committed.replace(b"</head>", PLAUSIBLE_2 + PLAUSIBLE_2 + b"</head>", 1),
            committed.replace(b"</head>", PLAUSIBLE + PLAUSIBLE_2 + b"</head>", 1),
            committed.replace(b"</body>", PLAUSIBLE_2 + b"</body>", 1),
            committed.replace(b"content</p>", b"other</p>").replace(b"</head>", PLAUSIBLE_2 + b"</head>", 1),
        ):
            self.assertFalse(sp().compare_page("privacy-policy.html", committed, served).equal)


class IndexAllowanceTests(unittest.TestCase):

    def test_raw_equal_index_needs_no_rule(self):
        served = tiiny_serve("index.html", INDEX_HTML, og=False, favicon=False)
        r = sp().compare_page("index.html", INDEX_HTML, served)
        self.assertTrue(r.equal)
        self.assertEqual(r.rules, ())

    def test_both_overrides_allowed_by_named_rule(self):
        r = sp().compare_page("index.html", INDEX_HTML, tiiny_serve("index.html", INDEX_HTML))
        self.assertTrue(r.equal)
        self.assertEqual(r.rules, ("og-image", "svg-favicon-link"))
        self.assertEqual(sp().INDEX_SEO_RULE_NAME, "tiiny-index-seo-overrides")

    def test_og_image_override_alone(self):
        r = sp().compare_page("index.html", INDEX_HTML,
                              tiiny_serve("index.html", INDEX_HTML, favicon=False))
        self.assertTrue(r.equal)
        self.assertEqual(r.rules, ("og-image",))

    def test_favicon_removal_alone(self):
        r = sp().compare_page("index.html", INDEX_HTML,
                              tiiny_serve("index.html", INDEX_HTML, og=False))
        self.assertTrue(r.equal)
        self.assertEqual(r.rules, ("svg-favicon-link",))

    def test_png_favicon_removal_is_a_difference(self):
        served = tiiny_serve("index.html", INDEX_HTML).replace(
            b'<link rel="icon" type="image/png" href="./taskgator-favicon.png">', b"")
        r = sp().compare_page("index.html", INDEX_HTML, served)
        self.assertFalse(r.equal)

    def test_rule_does_not_apply_to_other_pages(self):
        committed = INDEX_HTML
        served = tiiny_serve("index.html", committed)
        r = sp().compare_page("privacy-policy.html", committed, served)
        self.assertFalse(r.equal)

    def test_other_og_image_value_is_a_difference(self):
        served = tiiny_serve("index.html", INDEX_HTML).replace(TIINY_OG, b"https://evil.example/x.png")
        r = sp().compare_page("index.html", INDEX_HTML, served)
        self.assertFalse(r.equal)

    def test_other_index_change_is_still_a_difference(self):
        served = tiiny_serve("index.html", INDEX_HTML).replace(b"<h1>Home</h1>", b"<h1>Changed</h1>")
        r = sp().compare_page("index.html", INDEX_HTML, served)
        self.assertFalse(r.equal)


class BundleTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out_zip = os.path.join(self.tmp.name, "site.zip")

    def tearDown(self):
        self.tmp.cleanup()

    def run_bundle(self, git, commit="origin/main", out_path=None):
        buf = io.StringIO()
        fetch = FakeFetch(live_of(site_files(), OLD))
        host = write_host_list(self.tmp.name, host_paths(fetch))
        with mock.patch.object(sp(), "http_get", fetch):
            code = sp().bundle(git, commit, out_path or self.out_zip, out=buf, host_list=host)
        return code, buf.getvalue()

    def test_complete_bundle(self):
        git = history()
        code, text = self.run_bundle(git)
        self.assertEqual(code, 0, text)
        files = site_files()
        files[STAMP] = stamp(MAIN)
        expected = sorted(PAGES + SERVED_ASSETS + (STAMP,))
        with zipfile.ZipFile(self.out_zip) as z:
            self.assertEqual(sorted(z.namelist()), expected)
            for name in expected:
                self.assertEqual(z.read(name), files[name])
        self.assertIn("files: %d" % len(expected), text)
        manifest = [ln for ln in text.splitlines()
                    if len(ln) > 66 and ln[64:66] == "  " and all(c in "0123456789abcdef" for c in ln[:64])]
        self.assertEqual(
            manifest,
            ["%s  %s" % (hashlib.sha256(files[n]).hexdigest(), n) for n in expected])
        with open(self.out_zip, "rb") as f:
            self.assertIn("sha256 " + hashlib.sha256(f.read()).hexdigest(), text)

    def test_bundle_is_deterministic(self):
        git = history()
        self.assertEqual(self.run_bundle(git)[0], 0)
        second = os.path.join(self.tmp.name, "again.zip")
        self.assertEqual(self.run_bundle(git, out_path=second)[0], 0)
        with open(self.out_zip, "rb") as a, open(second, "rb") as b:
            self.assertEqual(a.read(), b.read())

    def test_bundle_missing_page_is_refused(self):
        git = history(main_files=site_files(drop=("taskgator_auth.html",)))
        code, text = self.run_bundle(git)
        self.assertEqual(code, 1)
        self.assertIn("taskgator_auth.html", text)
        self.assertFalse(os.path.exists(self.out_zip))

    def test_dirty_tree_is_refused(self):
        git = history()
        git.status = " M index.html\n?? scratch.txt\n"
        code, text = self.run_bundle(git)
        self.assertEqual(code, 1)
        self.assertIn("dirty", text)
        self.assertFalse(os.path.exists(self.out_zip))

    def test_local_only_commit_is_refused(self):
        git = history()
        code, text = self.run_bundle(git, commit="fix/n10-confirm-page")
        self.assertEqual(code, 1)
        self.assertIn("not contained in origin/main", text)
        self.assertFalse(os.path.exists(self.out_zip))

    def test_remote_commit_not_on_main_is_refused(self):
        git = history()
        code, text = self.run_bundle(git, commit=PR_BRANCH)
        self.assertEqual(code, 1, text)
        self.assertIn("not contained in origin/main", text)
        self.assertFalse(os.path.exists(self.out_zip))

    def test_older_main_commit_is_accepted(self):
        code, text = self.run_bundle(history(), commit=OLD)
        self.assertEqual(code, 0, text)
        self.assertIn("contained in origin/main", text)

    def test_missing_origin_main_is_refused(self):
        git = history()
        del git.refs["origin/main"]
        code, text = self.run_bundle(git, commit=OLD)
        self.assertEqual(code, 1, text)
        self.assertIn("origin/main is not known in this clone", text)
        self.assertIn("git fetch origin", text)
        self.assertFalse(os.path.exists(self.out_zip))

    def test_unknown_ref_is_refused(self):
        code, text = self.run_bundle(history(), commit="no-such-ref")
        self.assertEqual(code, 1)
        self.assertFalse(os.path.exists(self.out_zip))

    def test_unclassified_file_is_refused(self):
        git = history(main_files=site_files({"app.js": b"x"}))
        code, text = self.run_bundle(git)
        self.assertEqual(code, 1)
        self.assertIn("app.js", text)
        self.assertFalse(os.path.exists(self.out_zip))

    def test_existing_output_is_not_overwritten(self):
        with open(self.out_zip, "wb") as f:
            f.write(b"keep me")
        code, text = self.run_bundle(history())
        self.assertEqual(code, 1)
        with open(self.out_zip, "rb") as f:
            self.assertEqual(f.read(), b"keep me")

    def test_output_inside_the_repo_is_refused(self):
        git = history()
        git.toplevel = self.tmp.name
        code, text = self.run_bundle(git, out_path=os.path.join(self.tmp.name, "sub", "site.zip"))
        self.assertEqual(code, 1)
        self.assertIn("inside the repository", text)


class CheckLiveTests(unittest.TestCase):

    def run_check(self, git, fetch, commit="origin/main"):
        buf = io.StringIO()
        code = sp().check_live(git, commit, fetch, out=buf)
        return code, buf.getvalue()

    def test_all_pages_match_including_index_allowance(self):
        git = history()
        fetch = FakeFetch(live_of(site_files()))
        code, text = self.run_check(git, fetch)
        self.assertEqual(code, 0, text)
        self.assertEqual(sorted(fetch.calls), sorted(BASE + p for p in PAGES + SERVED_ASSETS + (STAMP,)))
        self.assertIn("MATCH-ALLOWED", text)
        self.assertIn("tiiny-index-seo-overrides", text)
        self.assertIn("result: PASS (10 pages: 9 MATCH, 1 MATCH-ALLOWED; 9 assets: 9 MATCH)", text)
        for a in SERVED_ASSETS:
            self.assertIn("  MATCH                %s\n" % a, text)

    def test_asset_with_other_bytes_is_a_diff(self):
        files = site_files()
        live = live_of(files)
        live[BASE + "tg.css"] = b"body{color:red}"
        code, text = self.run_check(history(), FakeFetch(live))
        self.assertEqual(code, 1, text)
        self.assertIn("DIFF                 tg.css", text)
        self.assertIn(hashlib.sha256(files["tg.css"]).hexdigest(), text)
        self.assertIn(hashlib.sha256(b"body{color:red}").hexdigest(), text)
        self.assertIn("9 assets: 8 MATCH, 1 DIFF", text)

    def test_asset_is_compared_raw_not_normalized(self):
        files = site_files()
        live = live_of(files)
        live[BASE + "assets/Back_Turned_Gator2.svg"] = files["assets/Back_Turned_Gator2.svg"] + PLAUSIBLE
        code, text = self.run_check(history(), FakeFetch(live))
        self.assertEqual(code, 1, text)
        self.assertIn("DIFF                 assets/Back_Turned_Gator2.svg", text)

    def test_asset_not_live_fails(self):
        live = live_of(site_files())
        del live[BASE + "og-card.png"]
        code, text = self.run_check(history(), FakeFetch(live))
        self.assertEqual(code, 1, text)
        self.assertIn("NOT-LIVE             og-card.png", text)

    def test_asset_fetch_error_is_unknown(self):
        fetch = FakeFetch(live_of(site_files()), errors={BASE + "sitemap.xml": "timed out"})
        code, text = self.run_check(history(), fetch)
        self.assertEqual(code, 2, text)
        self.assertIn("ERROR                sitemap.xml", text)
        self.assertIn("UNKNOWN", text)

    def test_check_live_accepts_a_commit_off_main(self):
        # check-live verifies whatever was uploaded; only bundle and pre-upload are main-only.
        live = live_of(site_files({"taskgator_auth.html": SIDE_AUTH}), SIDE)
        code, text = self.run_check(history(), FakeFetch(live), commit="fix/n10-confirm-page")
        self.assertEqual(code, 0, text)

    def test_differing_page_reports_lines(self):
        git = history()
        live = live_of(site_files({"taskgator_auth.html": SIDE_AUTH}))
        code, text = self.run_check(git, FakeFetch(live))
        self.assertEqual(code, 1, text)
        self.assertIn("DIFF", text)
        self.assertIn("taskgator_auth.html", text)
        self.assertIn("- <p>content</p>", text)
        self.assertIn("+ <p>auth fixed on side branch</p>", text)
        self.assertIn("@@ repo line 7, live line 7 @@", text)

    def test_page_not_live_fails(self):
        git = history()
        live = live_of(site_files())
        del live[BASE + "terms-of-service.html"]
        code, text = self.run_check(git, FakeFetch(live))
        self.assertEqual(code, 1)
        self.assertIn("NOT-LIVE", text)

    def test_network_error_is_unknown(self):
        git = history()
        live = live_of(site_files())
        fetch = FakeFetch(live, errors={BASE + "pricing.html": "timed out"})
        code, text = self.run_check(git, fetch)
        self.assertEqual(code, 2)
        self.assertIn("ERROR", text)
        self.assertIn("UNKNOWN", text)

    def test_required_page_missing_from_commit_fails(self):
        git = history(main_files=site_files(drop=("pricing.html",)))
        code, text = self.run_check(git, FakeFetch(live_of(site_files())))
        self.assertEqual(code, 1)
        self.assertIn("MISSING-FROM-COMMIT", text)

    def test_diff_output_redacts_keys(self):
        # Built at run time so no key-shaped literal sits in this file.
        jwt = b".".join([b"ey" + b"JhbGciOiJIUzI1NiJ9", b"ey" + b"Jyb2xlIjoiYW5vbiJ9",
                         b"c2lnbmF0dXJl" * 2])
        pub = b"sb_" + b"publishable_" + b"abc123XYZ"
        repo = site_files({"taskgator_auth.html": page_html("taskgator_auth.html", b"k=" + jwt)})
        live = live_of(site_files({"taskgator_auth.html": page_html("taskgator_auth.html", b"k=" + pub)}))
        code, text = self.run_check(history(main_files=repo), FakeFetch(live))
        self.assertEqual(code, 1)
        self.assertNotIn(jwt.decode(), text)
        self.assertNotIn(pub.decode(), text)
        self.assertIn("<redacted", text)


class PreUploadTests(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def run_pre(self, git, fetch, commit="origin/main"):
        buf = io.StringIO()
        host = write_host_list(self.tmp.name, host_paths(fetch))
        code = sp().pre_upload(git, commit, fetch, out=buf, host_list=host)
        return code, buf.getvalue()

    def test_rollback_is_refused(self):
        git = history()
        live = live_of(site_files({"taskgator_auth.html": SIDE_AUTH}))
        fetch = FakeFetch(live)
        code, text = self.run_pre(git, fetch)
        self.assertEqual(code, 1, text)
        self.assertIn("ROLLBACK", text)
        self.assertIn("taskgator_auth.html", text)
        self.assertIn(MAIN, text)
        self.assertIn("REFUSED", text)
        self.assertIn("- <p>content</p>", text)
        self.assertIn("+ <p>auth fixed on side branch</p>", text)
        self.assertEqual(sorted(fetch.calls), sorted(BASE + p for p in PAGES + SERVED_ASSETS + (STAMP,)))

    def test_same_as_live_passes(self):
        git = history()
        code, text = self.run_pre(git, FakeFetch(live_of(site_files())))
        self.assertEqual(code, 0, text)
        self.assertIn("SAME", text)
        self.assertIn("tiiny-index-seo-overrides", text)

    def test_forward_change_supersedes_live(self):
        old = site_files()
        new = site_files({"delete-account.html": page_html("delete-account.html", b"new wording")})
        git = history(old_files=old, main_files=new)
        code, text = self.run_pre(git, FakeFetch(live_of(old, OLD)))
        self.assertEqual(code, 0, text)
        self.assertIn("SUPERSEDES", text)
        self.assertIn(OLD, text)

    def test_live_page_missing_from_candidate_is_refused(self):
        main = site_files(drop=("checkout-cancel.html",))
        main[MANIFEST] = inventory(set(PAGES + SERVED_ASSETS + (STAMP,)) - {"checkout-cancel.html"})
        git = history(main_files=main)
        code, text = self.run_pre(git, FakeFetch(live_of(site_files(), OLD)))
        self.assertEqual(code, 1, text)
        self.assertIn("--retire", text)
        self.assertIn("checkout-cancel.html", text)

    def test_new_page_not_yet_live_is_allowed(self):
        main = site_files({"faq.html": page_html("faq.html")})
        main[MANIFEST] = inventory(PAGES + SERVED_ASSETS + (STAMP, "faq.html"))
        git = history(main_files=main)
        code, text = self.run_pre(git, FakeFetch(live_of(site_files(), OLD)))
        self.assertEqual(code, 0, text)
        self.assertIn("NEW", text)
        self.assertIn("faq.html", text)

    def test_index_with_tiiny_overrides_is_not_a_rollback(self):
        git = history()
        code, text = self.run_pre(git, FakeFetch(live_of(site_files(), og=True, favicon=True)))
        self.assertEqual(code, 0, text)
        self.assertNotIn("ROLLBACK", text)

    def test_network_error_is_unknown(self):
        git = history()
        fetch = FakeFetch(live_of(site_files()), errors={BASE + "index.html": "reset"})
        code, text = self.run_pre(git, fetch)
        self.assertEqual(code, 2)
        self.assertIn("UNKNOWN", text)

    def test_rollback_wins_over_network_error(self):
        git = history()
        live = live_of(site_files({"taskgator_auth.html": SIDE_AUTH}))
        fetch = FakeFetch(live, errors={BASE + "index.html": "reset"})
        code, text = self.run_pre(git, fetch)
        self.assertEqual(code, 1)

    def test_remote_candidate_not_on_main_is_refused_without_fetching(self):
        fetch = FakeFetch(live_of(site_files()))
        code, text = self.run_pre(history(), fetch, commit=PR_BRANCH)
        self.assertEqual(code, 1, text)
        self.assertIn("not contained in origin/main", text)
        self.assertEqual(fetch.calls, [])

    def test_local_only_candidate_is_refused_without_fetching(self):
        fetch = FakeFetch(live_of(site_files()))
        code, text = self.run_pre(history(), fetch, commit="fix/n10-confirm-page")
        self.assertEqual(code, 1, text)
        self.assertIn("not contained in origin/main", text)
        self.assertEqual(fetch.calls, [])

    def test_older_main_candidate_passes(self):
        code, text = self.run_pre(history(), FakeFetch(live_of(site_files(), OLD)), commit=OLD)
        self.assertEqual(code, 0, text)
        self.assertIn("result: OK", text)


class CliTests(unittest.TestCase):

    def test_help_lists_three_commands(self):
        buf = io.StringIO()
        old = sys.stdout
        sys.stdout = buf
        try:
            with self.assertRaises(SystemExit) as cm:
                sp().main(["--help"])
        finally:
            sys.stdout = old
        self.assertEqual(cm.exception.code, 0)
        for cmd in ("bundle", "check-live", "pre-upload"):
            self.assertIn(cmd, buf.getvalue())


if __name__ == "__main__":
    unittest.main()
