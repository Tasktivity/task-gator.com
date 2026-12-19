#!/usr/bin/env python3
# Copyright (c) 2026 TaskGator LLC. All Rights Reserved.
# CONFIDENTIAL AND PROPRIETARY — unauthorized use, copying, or distribution
# of this file is strictly prohibited. See LICENSE or contact Sales@Task-Gator.com.
"""Checks for publishing task-gator.com to Tiiny Host. Standard library only.

The site is not published by merging. Someone uploads the whole folder to Tiiny
Host, and an upload replaces the hosted file set. This tool makes that upload
safe to repeat. It has three commands:

  pre-upload  Refuses if publishing COMMIT would roll back a page that is live
              now: one GET per page.
  bundle      Writes a zip of exactly the files that should be served at
              COMMIT, and prints a sha256 manifest. Makes no network call.
  check-live  After an upload, compares each live page with COMMIT (one GET per
              page), and each served asset by sha256 of its bytes (one GET per
              asset).

bundle and pre-upload accept only a commit contained in origin/main
(SP1b ruling R2), and refuse before any request is made.

Exit codes: 0 passed, 1 refused or differs, 2 unknown (a fetch or git error).

The served set and the normalization come from what WEB1 observed on
2026-12-19 (docs/sec-wave1/web1-site-publish-path-report.md, sections 3 and 5):
  - Tiiny inserts its Plausible <script> tag before </head> where a file lacks it.
  - Tiiny marks its SEO overrides with ` data-id="th-modified"`.
  - On index.html, Tiiny sets og:image to /__assets__/og-image.png and removes
    the SVG <link rel="icon" type="image/svg+xml"> tag. The PNG icon link stays
    (SP1's first real check-live run: live line 27 empty, line 28 unchanged).
  - Non-web files (.md, .py, .txt other than robots.txt, CNAME, dot-files) are
    not served.
This tool never uploads and never reads a Tiiny credential.
"""

import argparse
import difflib
import hashlib
import itertools
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from typing import NamedTuple

SITE_BASE_URL = "https://www.task-gator.com/"
PUBLISH_REF = "origin/main"
EXIT_OK, EXIT_REFUSED, EXIT_UNKNOWN = 0, 1, 2

# --- what Tiiny changes when it serves a file (WEB1 section 3) ---------------
TIINY_PLAUSIBLE_TAG = (b'<script defer data-domain="www.task-gator.com" '
                       b'src="https://analytics.tiiny.net/js/plausible.js"></script>')
TIINY_MODIFIED_ATTR = b' data-id="th-modified"'

# The named allowance for index.html. Each sub-rule turns the committed file
# into what Tiiny's project settings make of it. Only these are allowed, and
# only on index.html.
INDEX_SEO_RULE_NAME = "tiiny-index-seo-overrides"
INDEX_SEO_RULE_PAGE = "index.html"
TIINY_OG_IMAGE_URL = b"https://www.task-gator.com/__assets__/og-image.png"
_OG_IMAGE_RE = re.compile(rb'(<meta property="og:image" content=")[^"]*(")')
_SVG_FAVICON_LINK_RE = re.compile(rb'<link rel="icon" type="image/svg\+xml"[^>]*>')


def _rule_og_image(data):
    """Tiiny's og:image setting replaces the committed og:image URL."""
    return _OG_IMAGE_RE.sub(lambda m: m.group(1) + TIINY_OG_IMAGE_URL + m.group(2), data)


def _rule_svg_favicon_link(data):
    """Tiiny removes the committed SVG icon link; any other icon link must stay."""
    return _SVG_FAVICON_LINK_RE.sub(b"", data)


INDEX_SEO_SUBRULES = (("og-image", _rule_og_image), ("svg-favicon-link", _rule_svg_favicon_link))

# --- the served set (WEB1 section 3) ------------------------------------------
# The pages live on 2026-12-19. A commit without one of them is refused, so a
# page can only be dropped by a reviewed edit to this list.
REQUIRED_PAGES = (
    "checkout-cancel.html", "checkout-success.html", "delete-account.html",
    "deletion-success.html", "index.html", "pricing.html",
    "privacy-policy.html", "taskgator_auth.html", "taskgator_main.html",
    "terms-of-service.html",
)
SERVED_EXTENSIONS = frozenset({".html", ".css", ".svg", ".png", ".xml"})
SERVED_FILES = frozenset({"robots.txt"})
EXCLUDED_FILES = frozenset({
    "CNAME", "DEPRECATED.md", "SEO_SETUP_INSTRUCTIONS.md",
    "email-template-confirmation.txt", "gemini.md", "notice.md",
})
EXCLUDED_PREFIXES = ("tools/",)

USER_AGENT = "taskgator-site-publish-checker/1"
_DIFF_LINE_LIMIT = 40
_DIFF_LINE_WIDTH = 200
_REDACTIONS = (
    (re.compile(r"eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}"), "<redacted-jwt>"),
    (re.compile(r"sb_(?:publishable|secret)_[A-Za-z0-9_-]+"), "<redacted-supabase-key>"),
)


class Refused(Exception):
    """A check refused; the message says why."""


class GitError(Exception):
    """A git command failed."""


class FetchResult(NamedTuple):
    """One HTTP GET: status (None on a network error), body and error text."""
    status: object
    body: bytes
    error: object


class PageComparison(NamedTuple):
    """The result of comparing a committed page with the live page."""
    equal: bool
    rules: tuple
    repo_view: bytes
    live_view: bytes


def classify(path):
    """Return 'served', 'excluded', or None for a path nobody has classified."""
    if any(part.startswith(".") for part in path.split("/")):
        return "excluded"
    if path in EXCLUDED_FILES or path.startswith(EXCLUDED_PREFIXES):
        return "excluded"
    if path in SERVED_FILES:
        return "served"
    if os.path.splitext(path)[1].lower() in SERVED_EXTENSIONS:
        return "served"
    return None


def normalize(data):
    """Remove the two things Tiiny adds to every page (applied to both sides)."""
    return data.replace(TIINY_PLAUSIBLE_TAG, b"").replace(TIINY_MODIFIED_ATTR, b"")


def _rule_subsets():
    for size in range(1, len(INDEX_SEO_SUBRULES) + 1):
        yield from itertools.combinations(INDEX_SEO_SUBRULES, size)


def _apply(data, subset):
    for _, fn in subset:
        data = fn(data)
    return data


def compare_page(page, repo_bytes, live_bytes):
    """Compare a committed page with the live page after normalization.

    On index.html only, the named sub-rules may be applied to the committed
    side. ``rules`` names the sub-rules that the match needed.
    """
    repo_n, live_n = normalize(repo_bytes), normalize(live_bytes)
    if repo_n == live_n:
        return PageComparison(True, (), repo_n, live_n)
    if page != INDEX_SEO_RULE_PAGE:
        return PageComparison(False, (), repo_n, live_n)
    for subset in _rule_subsets():
        view = _apply(repo_n, subset)
        if view == live_n:
            return PageComparison(True, tuple(name for name, _ in subset), view, live_n)
    # No match: show the diff against whichever view differs least.
    views = [repo_n] + [_apply(repo_n, s) for s in _rule_subsets()]
    best = min(views, key=lambda v: _diff(v, live_n)[0])
    return PageComparison(False, (), best, live_n)


def _redact(line):
    for pattern, repl in _REDACTIONS:
        line = pattern.sub(repl, line)
    return line


def _clip(line):
    return line if len(line) <= _DIFF_LINE_WIDTH else line[:_DIFF_LINE_WIDTH] + " …"


def _span(lo, hi):
    if hi == lo:
        return "after line %d" % lo
    if hi - lo == 1:
        return "line %d" % (lo + 1)
    return "lines %d-%d" % (lo + 1, hi)


def _diff(repo_view, live_view):
    """Return (changed line count, display lines) for two page views."""
    a = repo_view.decode("utf-8", "replace").splitlines()
    b = live_view.decode("utf-8", "replace").splitlines()
    changed, lines = 0, []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        changed += max(i2 - i1, j2 - j1)
        lines.append("@@ repo %s, live %s @@" % (_span(i1, i2), _span(j1, j2)))
        lines.extend("- " + _clip(_redact(x)) for x in a[i1:i2])
        lines.extend("+ " + _clip(_redact(x)) for x in b[j1:j2])
    if len(lines) > _DIFF_LINE_LIMIT:
        hidden = len(lines) - _DIFF_LINE_LIMIT
        lines = lines[:_DIFF_LINE_LIMIT] + ["… %d more diff lines not shown" % hidden]
    return changed, lines


def _resolve(git, commit):
    sha = git.resolve(commit)
    if not sha:
        raise Refused("%r is not a commit in this repository" % commit)
    return sha


def _require_on_main(git, commit, sha):
    """Refuse unless ``sha`` is contained in origin/main; return main's tip."""
    tip = git.resolve(PUBLISH_REF)
    if not tip:
        raise Refused("%s is not known in this clone; run `git fetch origin` and retry" % PUBLISH_REF)
    if not git.contains(PUBLISH_REF, sha):
        raise Refused("%s (%s) is not contained in %s; only commits on main can be published. "
                      "Merge it to main, run `git fetch origin`, and retry" % (commit, sha[:12], PUBLISH_REF))
    return tip


def _pages_at(files):
    return {f for f in files if classify(f) == "served" and f.endswith(".html")}


def _rule_note(rules):
    return "  (rule %s: %s)" % (INDEX_SEO_RULE_NAME, ", ".join(rules)) if rules else ""


# --- bundle -------------------------------------------------------------------
def bundle(git, commit, out_path, out=None):
    """Write a zip of the files to serve at ``commit``. Makes no network call."""
    out = out or sys.stdout
    try:
        sha = _resolve(git, commit)
        dirty = [ln for ln in git.status_porcelain().splitlines() if ln.strip()]
        if dirty:
            raise Refused("the working tree is dirty; commit or remove these first:\n    "
                          + "\n    ".join(dirty))
        main_tip = _require_on_main(git, commit, sha)
        out_abs = os.path.realpath(os.path.abspath(out_path))
        top = os.path.realpath(git.toplevel)
        if out_abs == top or out_abs.startswith(top + os.sep):
            raise Refused("the output path %s is inside the repository; write the zip outside it"
                          % out_abs)
        if os.path.lexists(out_abs):
            raise Refused("%s already exists; it is never overwritten" % out_abs)
        files = git.tracked_files(sha)
        unclassified = [f for f in files if classify(f) is None]
        if unclassified:
            raise Refused("unclassified files (add each to SERVED_* or EXCLUDED_* in "
                          "site_publish.py, after checking whether Tiiny serves it): "
                          + ", ".join(unclassified))
        served = [f for f in files if classify(f) == "served"]
        missing = [p for p in REQUIRED_PAGES if p not in served]
        if missing:
            raise Refused("required pages missing from %s: %s" % (sha[:12], ", ".join(missing)))
        items = []
        for name in sorted(served):
            data = git.read_file(sha, name)
            if data is None:
                raise Refused("cannot read %s at %s" % (name, sha[:12]))
            items.append((name, data))
        _write_zip(out_abs, items)
    except Refused as exc:
        print("REFUSED: %s" % exc, file=out)
        return EXIT_REFUSED
    excluded = [f for f in files if classify(f) == "excluded"]
    print("bundle: %s = %s" % (commit, sha), file=out)
    print("contained in %s (at %s)" % (PUBLISH_REF, main_tip[:12]), file=out)
    for name, data in items:
        print("%s  %s" % (hashlib.sha256(data).hexdigest(), name), file=out)
    print("files: %d" % len(items), file=out)
    print("not served (%d): %s" % (len(excluded), ", ".join(excluded)), file=out)
    with open(out_abs, "rb") as fh:
        print("zip: %s sha256 %s" % (out_abs, hashlib.sha256(fh.read()).hexdigest()), file=out)
    return EXIT_OK


def _write_zip(path, items):
    """Write ``items`` to a new zip with fixed timestamps, so identical input gives identical bytes."""
    with open(path, "xb") as fh:
        try:
            with zipfile.ZipFile(fh, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for name, data in items:
                    info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                    info.compress_type = zipfile.ZIP_DEFLATED
                    info.create_system = 3
                    info.external_attr = 0o644 << 16
                    zf.writestr(info, data)
        except BaseException:
            fh.close()
            os.unlink(path)
            raise


# --- check-live ---------------------------------------------------------------
def check_live(git, commit, fetch, out=None, base_url=SITE_BASE_URL):
    """Compare every page and served asset at ``commit`` with the live site, one GET each."""
    out = out or sys.stdout
    try:
        sha = _resolve(git, commit)
        files = set(git.tracked_files(sha))
    except Refused as exc:
        print("REFUSED: %s" % exc, file=out)
        return EXIT_REFUSED
    pages = sorted(_pages_at(files) | set(REQUIRED_PAGES))
    print("check-live: %s = %s against %s (one GET per page and per asset)" % (commit, sha, base_url),
          file=out)
    counts = {"MATCH": 0, "MATCH-ALLOWED": 0, "DIFF": 0, "NOT-LIVE": 0,
              "MISSING-FROM-COMMIT": 0, "ERROR": 0}
    for page in pages:
        repo = git.read_file(sha, page) if page in files else None
        if repo is None:
            counts["MISSING-FROM-COMMIT"] += 1
            print("  MISSING-FROM-COMMIT  %s" % page, file=out)
            continue
        res = fetch(base_url + urllib.parse.quote(page))
        if res.status is None or (res.status not in (200, 404)):
            counts["ERROR"] += 1
            print("  ERROR                %s  (%s)" % (page, res.error or "HTTP %s" % res.status), file=out)
            continue
        if res.status == 404:
            counts["NOT-LIVE"] += 1
            print("  NOT-LIVE             %s  (HTTP 404)" % page, file=out)
            continue
        cmp = compare_page(page, repo, res.body)
        if cmp.equal and not cmp.rules:
            counts["MATCH"] += 1
            print("  MATCH                %s" % page, file=out)
        elif cmp.equal:
            counts["MATCH-ALLOWED"] += 1
            print("  MATCH-ALLOWED        %s%s" % (page, _rule_note(cmp.rules)), file=out)
        else:
            changed, lines = _diff(cmp.repo_view, cmp.live_view)
            counts["DIFF"] += 1
            print("  DIFF                 %s  (%d lines differ)" % (page, changed), file=out)
            for line in lines:
                print("      " + line, file=out)
    assets = sorted(f for f in files if classify(f) == "served" and not f.endswith(".html"))
    acounts = {"MATCH": 0, "DIFF": 0, "NOT-LIVE": 0, "ERROR": 0}
    for asset in assets:
        want = git.read_file(sha, asset)
        res = fetch(base_url + urllib.parse.quote(asset))
        if want is None or res.status is None or (res.status not in (200, 404)):
            acounts["ERROR"] += 1
            why = "cannot read it at the commit" if want is None else (res.error or "HTTP %s" % res.status)
            print("  ERROR                %s  (%s)" % (asset, why), file=out)
            continue
        if res.status == 404:
            acounts["NOT-LIVE"] += 1
            print("  NOT-LIVE             %s  (HTTP 404)" % asset, file=out)
            continue
        want_digest = hashlib.sha256(want).hexdigest()
        live_digest = hashlib.sha256(res.body).hexdigest()
        if want_digest == live_digest:
            acounts["MATCH"] += 1
            print("  MATCH                %s" % asset, file=out)
        else:
            acounts["DIFF"] += 1
            print("  DIFF                 %s  (commit sha256 %s, %d bytes; live sha256 %s, %d bytes)"
                  % (asset, want_digest, len(want), live_digest, len(res.body)), file=out)
    failed = (counts["DIFF"] + counts["NOT-LIVE"] + counts["MISSING-FROM-COMMIT"]
              + acounts["DIFF"] + acounts["NOT-LIVE"])
    tally = ", ".join("%d %s" % (n, k) for k, n in counts.items() if n)
    atally = ", ".join("%d %s" % (n, k) for k, n in acounts.items() if n)
    summary = "%d pages: %s; %d assets%s" % (len(pages), tally, len(assets), (": " + atally) if atally else "")
    if failed:
        print("result: FAIL (%s)" % summary, file=out)
        return EXIT_REFUSED
    if counts["ERROR"] or acounts["ERROR"]:
        print("result: UNKNOWN (%s)" % summary, file=out)
        return EXIT_UNKNOWN
    print("result: PASS (%s)" % summary, file=out)
    return EXIT_OK


# --- pre-upload ---------------------------------------------------------------
def pre_upload(git, commit, fetch, out=None, base_url=SITE_BASE_URL):
    """Refuse if publishing ``commit`` would lose anything that is live now."""
    out = out or sys.stdout
    try:
        sha = _resolve(git, commit)
        _require_on_main(git, commit, sha)
        files = set(git.tracked_files(sha))
    except Refused as exc:
        print("REFUSED: %s" % exc, file=out)
        return EXIT_REFUSED
    cand_pages = _pages_at(files)
    pages = sorted(cand_pages | set(REQUIRED_PAGES))
    print("pre-upload: candidate %s = %s against %s (one GET per page)" % (commit, sha, base_url),
          file=out)
    refusals, unknown = [], 0
    for page in pages:
        res = fetch(base_url + urllib.parse.quote(page))
        if res.status is None or res.status not in (200, 404):
            unknown += 1
            print("  ERROR       %s  (%s)" % (page, res.error or "HTTP %s" % res.status), file=out)
            continue
        if page not in cand_pages:
            if res.status == 200:
                refusals.append(page)
                print("  OFFLINE     %s  — live now, absent from %s; publishing would take it offline"
                      % (page, sha[:12]), file=out)
            else:
                refusals.append(page)
                print("  MISSING     %s  — a required page, absent from %s and not live"
                      % (page, sha[:12]), file=out)
            continue
        if res.status == 404:
            print("  NEW         %s  — not live yet; publishing adds it" % page, file=out)
            continue
        cand = git.read_file(sha, page)
        cmp = compare_page(page, cand, res.body)
        if cmp.equal:
            print("  SAME        %s%s" % (page, _rule_note(cmp.rules)), file=out)
            continue
        ancestor = _find_version(git.file_versions(sha, page), page, res.body)
        if ancestor:
            commit_of, rules = ancestor
            print("  SUPERSEDES  %s  — live is the version at %s, which %s replaces%s"
                  % (page, commit_of[:12], sha[:12], _rule_note(rules)), file=out)
            continue
        refusals.append(page)
        where = _find_version(git.file_versions_all(page), page, res.body)
        if where:
            refs = git.refs_containing(where[0]) or ["no branch"]
            found = "the live version is at %s (%s)" % (where[0][:12], ", ".join(refs))
        else:
            found = "the live version matches no commit in this clone"
        print("  ROLLBACK    %s  — the live page is no version in the history of %s; "
              "publishing would roll it back; %s" % (page, sha[:12], found), file=out)
        changed, lines = _diff(cmp.repo_view, cmp.live_view)
        print("      %d lines differ (- %s, + live):" % (changed, sha[:12]), file=out)
        for line in lines:
            print("      " + line, file=out)
    if refusals:
        print("result: REFUSED (%d of %d pages: %s)" % (len(refusals), len(pages), ", ".join(refusals)),
              file=out)
        return EXIT_REFUSED
    if unknown:
        print("result: UNKNOWN (%d pages could not be read)" % unknown, file=out)
        return EXIT_UNKNOWN
    print("result: OK (%d pages; nothing live would be lost)" % len(pages), file=out)
    return EXIT_OK


def _find_version(versions, page, live_body):
    for commit_of, data in versions:
        cmp = compare_page(page, data, live_body)
        if cmp.equal:
            return commit_of, cmp.rules
    return None


# --- real git and HTTP --------------------------------------------------------
class GitRepo:
    """Read-only git access through the git command line."""

    def __init__(self, path):
        self.path = path
        self.toplevel = self._run("rev-parse", "--show-toplevel").decode().strip()

    def _proc(self, *args):
        return subprocess.run(["git", "--no-optional-locks", "-C", self.path] + list(args),
                              capture_output=True)

    def _run(self, *args):
        proc = self._proc(*args)
        if proc.returncode != 0:
            raise GitError("git %s: %s" % (" ".join(args[:2]), proc.stderr.decode(errors="replace").strip()))
        return proc.stdout

    def _lines(self, *args):
        return [ln for ln in self._run(*args).decode().splitlines() if ln.strip()]

    def resolve(self, ref):
        """Return the full sha of ``ref`` as a commit, or None."""
        if not ref or ref.startswith("-"):
            return None
        proc = self._proc("rev-parse", "--verify", "--quiet", "--end-of-options", ref + "^{commit}")
        return proc.stdout.decode().strip() if proc.returncode == 0 else None

    def tracked_files(self, sha):
        """Return every path at ``sha``; refuse symlinks and submodules."""
        paths = []
        for entry in self._run("ls-tree", "-r", "-z", "--full-tree", sha).split(b"\0"):
            if not entry:
                continue
            meta, path = entry.split(b"\t", 1)
            mode, kind, _ = meta.split(b" ")
            name = path.decode()
            if kind != b"blob" or mode == b"120000":
                raise Refused("%s at %s is a %s; only regular files can be served"
                              % (name, sha[:12], "symlink" if mode == b"120000" else kind.decode()))
            paths.append(name)
        return sorted(paths)

    def read_file(self, sha, path):
        """Return the bytes of ``path`` at ``sha``, or None."""
        proc = self._proc("cat-file", "blob", "%s:%s" % (sha, path))
        return proc.stdout if proc.returncode == 0 else None

    def status_porcelain(self):
        """Return `git status --porcelain` output (empty when clean)."""
        return self._run("status", "--porcelain=v1", "--untracked-files=normal").decode()

    def contains(self, ref, sha):
        """Return True if ``sha`` is ``ref`` or one of its ancestors."""
        proc = self._proc("merge-base", "--is-ancestor", sha, ref)
        if proc.returncode in (0, 1):
            return proc.returncode == 0
        raise GitError("git merge-base --is-ancestor: %s" % proc.stderr.decode(errors="replace").strip())

    def refs_containing(self, sha):
        """Return local and remote-tracking branches that contain ``sha``."""
        return self._lines("branch", "-a", "--contains", sha, "--format=%(refname:short)")

    def _versions(self, rev_args, path):
        out, seen = [], set()
        for commit in self._lines("rev-list", "--full-history", *rev_args, "--", path):
            blob = self._proc("rev-parse", "--verify", "--quiet", "%s:%s" % (commit, path))
            if blob.returncode != 0:
                continue
            blob_id = blob.stdout.decode().strip()
            if blob_id in seen:
                continue
            seen.add(blob_id)
            out.append((commit, self._run("cat-file", "blob", blob_id)))
        return out

    def file_versions(self, sha, path):
        """Return (commit, bytes) for each distinct version of ``path`` in the history of ``sha``."""
        return self._versions([sha], path)

    def file_versions_all(self, path):
        """Return (commit, bytes) for each distinct version of ``path`` on any ref."""
        return self._versions(["--all"], path)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def http_get(url, timeout=30):
    """One GET with no redirect-following. Returns a FetchResult."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"})
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            return FetchResult(resp.status, resp.read(), None)
    except urllib.error.HTTPError as exc:
        return FetchResult(exc.code, exc.read() or b"", None)
    except (urllib.error.URLError, OSError, ValueError) as exc:
        return FetchResult(None, b"", "%s: %s" % (type(exc).__name__, exc))


def main(argv=None):
    """Command-line entry point."""
    default_repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    parser = argparse.ArgumentParser(
        prog="site_publish.py",
        description="Checks for publishing task-gator.com to Tiiny Host. Never uploads.")
    parser.add_argument("--repo", default=default_repo, help="the Website checkout (default: this file's repo)")
    sub = parser.add_subparsers(dest="command", required=True, metavar="{pre-upload,bundle,check-live}")
    p = sub.add_parser("pre-upload", help="refuse if publishing COMMIT would roll back a live page")
    p.add_argument("--commit", required=True)
    b = sub.add_parser("bundle", help="write a zip of exactly the files to serve at COMMIT")
    b.add_argument("--commit", required=True)
    b.add_argument("--out", required=True, help="a new zip path outside the repository")
    c = sub.add_parser("check-live", help="compare every live page with COMMIT")
    c.add_argument("--commit", required=True)
    args = parser.parse_args(argv)
    try:
        git = GitRepo(args.repo)
        if args.command == "bundle":
            return bundle(git, args.commit, args.out)
        if args.command == "check-live":
            return check_live(git, args.commit, http_get)
        return pre_upload(git, args.commit, http_get)
    except GitError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return EXIT_UNKNOWN


if __name__ == "__main__":
    sys.exit(main())
