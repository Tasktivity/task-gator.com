#!/usr/bin/env python3
# Copyright (c) 2026 TaskGator LLC. All Rights Reserved.
# CONFIDENTIAL AND PROPRIETARY — unauthorized use, copying, or distribution
# of this file is strictly prohibited. See LICENSE or contact Sales@Task-Gator.com.
"""Prepare and verify a manifest-based website replacement. Never uploads."""

import argparse
from collections import Counter
import difflib
import hashlib
from html.parser import HTMLParser
import http.client
import os
import posixpath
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
MANIFEST = "publish-manifest.txt"
STAMP = "publish-stamp.txt"
PUBLIC_SUFFIXES = (
    ".html", ".htm", ".js", ".mjs", ".cjs", ".css", ".xml", ".svg", ".svgz",
    ".png", ".jpg", ".jpeg", ".jfif", ".gif", ".ico", ".webp", ".avif", ".bmp",
    ".tif", ".tiff", ".apng", ".heic", ".heif", ".jxl",
)
USER_AGENT = "taskgator-site-publish-checker/2"
_DIFF_LINE_LIMIT = 40
_DIFF_LINE_WIDTH = 200
# A token-shaped run continues through base64 "+", "/" and "=" as well as base64url.
_REDACTIONS = (
    (re.compile(r"(?:eyJ|e30)[\w+/=-]*\.[\w+/=-]*\.[\w+/=-]*"), "<redacted-jwt>"),
    (re.compile(r"(?i)(?:sb_|\bsk[-_]|rk_live_|gh[pousr]_|github_pat_)[\w.+/=-]*"), "<redacted-key>"),
    (re.compile(r"(?i)\bBearer\s+\S+"), "<redacted-authorization>"),
)
TIINY_PLAUSIBLE_TAG = (b'<script defer data-domain="www.task-gator.com" '
                       b'src="https://analytics.tiiny.net/js/plausible.js"></script>')
# The host's newer form of the same tag, served since 2026-12-26: its own address first, the old one as fallback.
TIINY_PLAUSIBLE_TAG_2 = (
    b'<script defer data-domain="www.task-gator.com" data-api="/_th/api/event" src="/_th/js/plausible.js" '
    b'onerror="this.onerror=null;var s=document.createElement(\'script\');Array.prototype.forEach.call('
    b"this.attributes,function(a){if(['src','onerror','data-api'].indexOf(a.name)===-1)s.setAttribute(a.name,a.value)});"
    b"s.src='https://analytics.tiiny.net/js/plausible.js';this.parentNode.insertBefore(s,this.nextSibling)\"></script>")
INDEX_SEO_RULE_NAME = "tiiny-index-seo-overrides"
OG_SOURCE = b'<meta property="og:image" content="https://www.task-gator.com/og-card.png">'
OG_TARGET = b'<meta property="og:image" content="https://www.task-gator.com/__assets__/og-image.png"'
SVG_LINK = b'<link rel="icon" type="image/svg+xml" href="./assets/taskgator-mascot-512x512.svg">'
# The host appends this exact attribute, once, to the end of these index head start tags.
TH_MODIFIED_ATTR = b' data-id="th-modified"'
TH_MODIFIED_RULE = "th-modified-attribute"
TH_MODIFIED_TAGS = (
    ("title", None), ("meta", ("name", "description")),
    ("meta", ("property", "og:type")), ("meta", ("property", "og:url")),
    ("meta", ("property", "og:title")), ("meta", ("property", "og:description")),
    ("meta", ("property", "og:image")), ("meta", ("property", "og:image:width")),
    ("meta", ("property", "og:image:height")), ("meta", ("property", "og:image:type")),
)


class Refused(Exception):
    """A publication requirement failed."""


class Unknown(Exception):
    """There was insufficient evidence to decide."""


class GitError(Unknown):
    """A git command failed."""


class FetchResult(NamedTuple):
    status: object
    body: bytes
    error: object


class PageComparison(NamedTuple):
    equal: bool
    rules: tuple
    repo_view: bytes
    live_view: bytes


def _redact(line):
    for pattern, repl in _REDACTIONS:
        line = pattern.sub(repl, line)
    return line


def _emit(out, message, end="\n"):
    (out or sys.stdout).write(_redact(message) + end)


class Parser(argparse.ArgumentParser):
    def _print_message(self, message, file=None):
        if message:
            _emit(file or sys.stderr, message, end="")


def _failure(out, error):
    if isinstance(error, Refused):
        _emit(out, "result: REFUSED (%s)" % error)
        return EXIT_REFUSED
    _emit(out, "result: UNKNOWN (%s)" % error)
    return EXIT_UNKNOWN


class Document(HTMLParser):
    """Collect static links and exact source positions of direct head elements."""

    CDATA_CONTENT_ELEMENTS = ("script", "style", "title", "textarea", "iframe", "xmp")

    def __init__(self, source):
        super().__init__()
        self.links = []
        self.base = None
        self.head = {}
        self.head_tags = []  # (tag, attrs, start-tag text, offset) for each direct head element
        self.in_head = self.closed = False
        self.offsets = [0] + [m.end() for m in re.finditer("\n", source)]
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        for attr, value in attrs:
            if attr in ("href", "src") and value is not None:
                if tag == "base" and attr == "href" and self.base is None:
                    self.base = value
                self.links.append((tag, value))
        if tag == "head" and not self.closed:
            self.in_head = True
        elif tag not in ("html", "meta", "title", "base", "link", "style", "script"):
            self.closed = True
            self.in_head = False
        if self.in_head:
            line, column = self.getpos()
            text, offset = self.get_starttag_text(), self.offsets[line - 1] + column
            self.head.setdefault(text, []).append(offset)
            self.head_tags.append((tag, attrs, text, offset))

    def handle_endtag(self, tag):
        if tag == "head":
            self.closed = True
            self.in_head = False

    def handle_data(self, data):
        # Non-whitespace outside a text element implicitly closes the head.
        if not self.cdata_elem and data.strip(" \t\n\r\f"):
            self.in_head = False
            self.closed = True

    def position(self, element):
        # latin-1 preserves the byte offsets used by the comparison below.
        offsets = self.head.get(element.decode("latin-1"), ())
        return offsets[0] if len(offsets) == 1 else None


def compare_page(page, repo_bytes, live_bytes):
    """Only remove an added analytics element. Derive index variants from Git."""
    if repo_bytes == live_bytes:
        return PageComparison(True, (), repo_bytes, live_bytes)
    try:
        return _compare_edits(page, repo_bytes, live_bytes)
    except (ValueError, AssertionError):
        # Malformed HTML cannot establish that an edit is inside the head.
        return PageComparison(False, (), repo_bytes, live_bytes)


def _compare_edits(page, repo_bytes, live):
    if live.count(TIINY_PLAUSIBLE_TAG_2) == 1:
        pos = Document(live.decode("latin-1")).position(TIINY_PLAUSIBLE_TAG_2[:-len(b"</script>")])
        if pos is not None and live.startswith(TIINY_PLAUSIBLE_TAG_2, pos):
            live = live[:pos] + TIINY_PLAUSIBLE_TAG + live[pos + len(TIINY_PLAUSIBLE_TAG_2):]
    if TIINY_PLAUSIBLE_TAG not in repo_bytes and live.count(TIINY_PLAUSIBLE_TAG) == 1:
        pos = Document(live.decode("latin-1")).position(TIINY_PLAUSIBLE_TAG[:-len(b"</script>")])
        if pos is not None and live.startswith(TIINY_PLAUSIBLE_TAG, pos):
            live = live[:pos] + live[pos + len(TIINY_PLAUSIBLE_TAG):]
    if repo_bytes == live:
        return PageComparison(True, (), repo_bytes, live)
    if page == "index.html":
        rules = _match_sites(repo_bytes, live, _index_sites(repo_bytes))
        if rules is not None:
            return PageComparison(True, tuple(dict.fromkeys(rules)), repo_bytes, live)
    return PageComparison(False, (), repo_bytes, live)


def _index_sites(repo_bytes):
    """Allowed host edits on index.html, each at one Git head element: (offset, Git bytes, choices).

    A choice is (served bytes, rule names). The Git bytes themselves are always a choice.
    """
    doc = Document(repo_bytes.decode("latin-1"))
    sites = {}

    def allow(pos, source, value, rules):
        if pos is None or not repo_bytes.startswith(source, pos):
            return
        known, choices = sites.setdefault(pos, (source, [(source, ())]))
        if known == source:
            choices.append((value, rules))

    for name, attr in TH_MODIFIED_TAGS:
        found = [(text, pos) for tag, attrs, text, pos in doc.head_tags
                 if tag == name and (attr is None or attr in attrs)]
        if len(found) == 1:
            source = found[0][0].encode("latin-1")
            if source.endswith(b">") and not source.endswith(b"/>"):
                allow(found[0][1], source, source[:-1] + TH_MODIFIED_ATTR + b">", (TH_MODIFIED_RULE,))
    og = doc.position(OG_SOURCE)
    for value in (OG_TARGET + b">", OG_TARGET + TH_MODIFIED_ATTR + b">"):
        allow(og, OG_SOURCE, value, ("og-image",))
    allow(doc.position(SVG_LINK), SVG_LINK, b"", ("svg-favicon-link",))
    return [(pos,) + sites[pos] for pos in sorted(sites)]


def _match_sites(repo, live, sites, i=0, r=0, k=0):
    """Return the rules used if ``live`` is ``repo`` with one choice at each site, else None.

    ``r`` and ``k`` are offsets in ``repo`` and ``live``. Bytes between sites must be equal,
    so nothing outside the sites is normalised.
    """
    if i == len(sites):
        return () if repo[r:] == live[k:] else None
    pos, source, choices = sites[i]
    fixed = repo[r:pos]
    if live[k:k + len(fixed)] != fixed:
        return None
    k += len(fixed)
    for value, rules in choices:
        if live.startswith(value, k):
            rest = _match_sites(repo, live, sites, i + 1, pos + len(source), k + len(value))
            if rest is not None:
                return rules + rest
    return None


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
    def display(raw):
        text = raw.decode("utf-8", "backslashreplace")
        return _clip(_redact(text.replace("\r", r"\r").replace("\n", r"\n")))

    a = repo_view.splitlines(keepends=True)
    b = live_view.splitlines(keepends=True)
    changed, lines = 0, []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        changed += max(i2 - i1, j2 - j1)
        lines.append("@@ repo %s, live %s @@" % (_span(i1, i2), _span(j1, j2)))
        lines.extend("- " + display(x) for x in a[i1:i2])
        lines.extend("+ " + display(x) for x in b[j1:j2])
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
    if not git.contains(tip, sha):
        raise Refused("%s (%s) is not contained in %s; only commits on main can be published. "
                      "Merge it to main, run `git fetch origin`, and retry" % (commit, sha[:12], PUBLISH_REF))
    return tip


def _html(path):
    return path.lower().endswith((".html", ".htm"))


def _check_path(path):
    if _redact(path) != path:
        raise Refused("secret-shaped path")
    if (not path or path == MANIFEST or path != path.strip()
            or re.search(r"[\x00-\x1f\x7f\\?#:%]", path)
            or any(not part or part.startswith(".") for part in path.split("/"))):
        raise Refused("invalid public path in %s: %r" % (MANIFEST, path))


def _inventory(git, sha):
    """Membership comes exclusively from the committed list, including the stamp."""
    raw = git.read_file(sha, MANIFEST)
    if raw is None:
        raise Refused("missing %s at %s" % (MANIFEST, sha))
    try:
        lines = raw.decode("utf-8").splitlines()
    except UnicodeError as exc:
        raise Refused("invalid UTF-8 in %s" % MANIFEST) from exc
    paths = set()
    for path in lines:
        _check_path(path)
        if path in paths:
            raise Refused("duplicate in %s: %s" % (MANIFEST, path))
        paths.add(path)
    if STAMP not in paths or len(paths) == 1:
        raise Refused("%s must list %s and site content" % (MANIFEST, STAMP))
    return paths


def _local_path(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ("http", "https"):
        return None
    if parsed.hostname not in ("www.task-gator.com", "task-gator.com"):
        return None
    path = urllib.parse.unquote(parsed.path, errors="strict")
    if "\\" in path or "//" in path:
        raise ValueError("ambiguous path")
    if not path or path.endswith("/"):
        path += "index.html"
    return posixpath.normpath("/" + path.lstrip("/")).lstrip("/")


def _check_links(name, data, paths):
    try:
        doc = Document(data.decode("utf-8"))
        url = SITE_BASE_URL + urllib.parse.quote(name)
        base = urllib.parse.urljoin(url, doc.base or "")
        for tag, value in doc.links:
            target = _local_path(urllib.parse.urljoin(url if tag == "base" else base, value.strip()))
            if target is not None and target not in paths:
                raise Refused("%s links to unlisted path %s" % (name, target))
    except (ValueError, AssertionError) as exc:
        raise Refused("cannot resolve links in %s" % name) from exc


def _candidate(git, sha):
    paths = _inventory(git, sha)
    tracked = set(git.tracked_files(sha))
    if STAMP in tracked:
        raise Refused("%s is generated and must not be tracked" % STAMP)
    for path in sorted(tracked - paths):
        if _redact(path) != path:
            raise Refused("secret-shaped tracked path")
        if path.lower().endswith(PUBLIC_SUFFIXES) or path.lower() == "robots.txt":
            raise Refused("public file absent from %s: %s" % (MANIFEST, path))
    items = {}
    for name in sorted(paths):
        if name == STAMP:
            data = (sha + "\n").encode("ascii")
        else:
            data = git.read_file(sha, name) if name in tracked else None
            if data is None:
                raise Refused("MISSING-FROM-COMMIT %s at %s" % (name, sha))
            if _html(name):
                _check_links(name, data, paths)
        items[name] = data
    return items


def _read_host_list(path):
    """Return the host's served paths, copied by hand, one per line. Absent or unusable is UNKNOWN."""
    if path is None:
        raise Unknown("no --host-list: copy the host's complete file list by hand, one served path "
                      "per line, and pass --host-list FILE")
    try:
        with open(path, "rb") as fh:
            text = fh.read().decode("utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise Unknown("cannot read host list %s (%s)" % (path, exc)) from exc
    paths = set()
    for number, line in enumerate(text.splitlines(), 1):
        entry = line.strip()
        if not entry:
            continue
        if entry.startswith("/"):
            entry = entry[1:]
        if (not entry or entry.endswith("/") or re.search(r"[\x00-\x1f\x7f\\]", entry)
                or any(part in ("", ".", "..") for part in entry.split("/"))):
            raise Unknown("host list line %d is not a served file path: %r" % (number, line))
        if entry in paths:
            raise Unknown("host list line %d repeats %s" % (number, entry))
        paths.add(entry)
    if not paths:
        raise Unknown("host list %s names no files" % path)
    return paths


def _baseline(git, sha, fetch, base_url, first_publish, out):
    res = fetch(base_url + STAMP)
    if res.status == 404:
        if not first_publish:
            _emit(out, "UNKNOWN baseline: no live stamp (HTTP 404)")
            raise Unknown("missing live stamp, first upload requires --first-publish")
        _emit(out, "first publish: no live stamp (HTTP 404); the host list is the record of live files")
        return None, set()
    if res.status != 200:
        raise Unknown("cannot read live stamp: %s" % (res.error or res.status))
    if not re.fullmatch(rb"[0-9a-f]{40}\n?", res.body):
        raise Unknown("malformed live stamp")
    live = res.body.decode("ascii").strip()
    if git.resolve(live) != live:
        raise Unknown("live commit %s unavailable, fetch origin" % live)
    if not git.contains(sha, live):
        raise Refused("ROLLBACK: %s does not contain live commit %s" % (sha, live))
    if first_publish:
        raise Refused("live stamp exists, omit --first-publish")
    try:
        paths = _inventory(git, live)
    except Refused as exc:
        raise Unknown("cannot establish live inventory: %s" % exc) from exc
    _emit(out, "live commit: %s" % live)
    return live, paths


def _retirements(previous, host, candidate, retire, out):
    """Each live path the candidate drops, from the stamped manifest or the host list, needs --retire."""
    removed = previous.union(host).difference(candidate)
    for name in sorted(removed.difference(retire)):
        if name in previous:
            _emit(out, "  %-20s %s (in the live manifest, not in the candidate)" % ("DROPPED", name))
        else:
            _emit(out, "  %-20s %s (on the host, in neither manifest)" % ("HOST-ONLY", name))
    if removed != set(retire) or len(retire) != len(removed):
        raise Refused("supply --retire once per dropped path and no others: %s"
                      % (", ".join(sorted(removed)) or "(none)"))
    for name in sorted(removed):
        _emit(out, "  RETIRE %s" % name)


def _compare(name, want, body):
    if not _html(name):
        if want == body:
            return True, ""
        return False, " (commit sha256 %s, %d bytes, live sha256 %s, %d bytes)" % (
            hashlib.sha256(want).hexdigest(), len(want), hashlib.sha256(body).hexdigest(), len(body))
    result = compare_page(name, want, body)
    if result.equal:
        note = " (rule %s: %s)" % (INDEX_SEO_RULE_NAME, ", ".join(result.rules)) if result.rules else ""
        return True, note
    changed, lines = _diff(result.repo_view, result.live_view)
    return False, " (%d lines differ)\n      %s" % (changed, "\n      ".join(lines))


def _verify(git, items, fetch, base_url, out, *, preflight=False, live=None, previous=()):
    """Preflight checks the stamped bytes. Postflight checks the new bytes."""
    pages, assets = Counter(), Counter()
    for name, candidate in items.items():
        counts = pages if _html(name) else assets
        if preflight and name == STAMP:
            continue  # Already fetched by _baseline.
        res = fetch(base_url + urllib.parse.quote(name))
        new = preflight and name not in previous
        if res.status == 404:
            result, note = ("NEW", "") if new else ("NOT-LIVE", " (HTTP 404)")
        elif res.status != 200:
            result, note = "ERROR", " (%s)" % (res.error or "HTTP %s" % res.status)
        else:
            want = git.read_file(live, name) if preflight and not new else candidate
            if want is None:
                raise Unknown("cannot read %s at live commit %s" % (name, live))
            equal, note = _compare(name, want, res.body)
            if not equal:
                result = "ROLLBACK" if preflight else "DIFF"
            elif preflight:
                result = "SAME" if want == candidate else "SUPERSEDES"
            else:
                result = "MATCH-ALLOWED" if note else "MATCH"
        counts[result] += 1
        _emit(out, "  %-20s %s%s" % (result, name, note))

    def tally(counts):
        return ", ".join("%d %s" % (counts[k], k) for k in
                         ("MATCH", "MATCH-ALLOWED", "SAME", "SUPERSEDES", "NEW",
                          "DIFF", "ROLLBACK", "NOT-LIVE", "ERROR") if counts[k])

    summary = "%d pages: %s; %d assets: %s" % (
        sum(pages.values()), tally(pages), sum(assets.values()), tally(assets))
    all_counts = pages + assets
    if all_counts["ROLLBACK"] or all_counts["DIFF"] or all_counts["NOT-LIVE"]:
        raise Refused(summary)
    if all_counts["ERROR"]:
        raise Unknown(summary)
    return summary


def _preflight(git, commit, fetch, out, base_url, first_publish, retire, host_list):
    sha = _resolve(git, commit)
    tip = _require_on_main(git, commit, sha)
    items = _candidate(git, sha)
    _emit(out, "candidate %s = %s contained in %s (at %s)" % (commit, sha, PUBLISH_REF, tip))
    host = _read_host_list(host_list)  # Before any request.
    _emit(out, "host list: %d paths" % len(host))
    live, previous = _baseline(git, sha, fetch, base_url, first_publish, out)
    _retirements(previous, host, items, retire, out)
    summary = _verify(git, items, fetch, base_url, out, preflight=True, live=live, previous=previous)
    return items, summary


def pre_upload(git, commit, fetch, out=None, base_url=SITE_BASE_URL, *, first_publish=False, retire=(),
               host_list=None):
    try:
        _, summary = _preflight(git, commit, fetch, out, base_url, first_publish, retire, host_list)
        _emit(out, "result: OK (%s)" % summary)
        return EXIT_OK
    except (Refused, Unknown, OSError, http.client.HTTPException) as exc:
        return _failure(out, exc)


def _host_mismatch(host, items, out):
    """After an upload the host must hold exactly the manifest's paths. Return '' or a summary."""
    extra = sorted(host.difference(items))
    missing = sorted(set(items).difference(host))
    for name in extra:
        _emit(out, "  %-20s %s (on the host, not in the manifest)" % ("HOST-EXTRA", name))
    for name in missing:
        _emit(out, "  %-20s %s (in the manifest, not on the host)" % ("HOST-MISSING", name))
    if not extra and not missing:
        return ""
    return "host list: %d HOST-EXTRA, %d HOST-MISSING" % (len(extra), len(missing))


def check_live(git, commit, fetch, out=None, base_url=SITE_BASE_URL, *, host_list=None):
    try:
        sha = _resolve(git, commit)
        items = _candidate(git, sha)
        host = None if host_list is None else _read_host_list(host_list)
        _emit(out, "check-live: %s = %s against %s" % (commit, sha, base_url))
        mismatch = "" if host is None else _host_mismatch(host, items, out)
        try:
            summary = _verify(git, items, fetch, base_url, out)
        except (Refused, Unknown) as exc:
            if mismatch:  # A proven mismatch outranks a fetch error.
                raise Refused("%s; %s" % (exc, mismatch)) from exc
            raise
        if mismatch:
            raise Refused("%s; %s" % (summary, mismatch))
        if host is None:
            _emit(out, "host list: not given; files on the host outside the manifest were not compared")
        else:
            summary += "; host list equals the manifest"
        _emit(out, "result: PASS (%s)" % summary)
        return EXIT_OK
    except Refused as exc:
        _emit(out, "result: FAIL (%s)" % exc)
        return EXIT_REFUSED
    except (Unknown, OSError, http.client.HTTPException) as exc:
        return _failure(out, exc)


def bundle(git, commit, out_path, out=None, *, first_publish=False, retire=(), fetch=None, host_list=None):
    """Repeat the live gate immediately before creating a new archive."""
    try:
        dirty = git.status_porcelain().strip()
        if dirty:
            raise Refused("the working tree is dirty:\n" + dirty)
        path = os.path.abspath(out_path)
        top = os.path.realpath(git.toplevel)
        if _redact(path) != path or _redact(os.path.realpath(path)) != os.path.realpath(path):
            raise Refused("secret-shaped output path")
        if os.path.commonpath([top, os.path.realpath(path)]) == top:
            raise Refused("the output path %s is inside the repository" % path)
        if os.path.lexists(path):
            raise Refused("%s already exists" % path)
        items, summary = _preflight(git, commit, fetch or http_get, out, SITE_BASE_URL,
                                    first_publish, retire, host_list)
        _write_zip(path, items.items())
        with open(path, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        for name, data in items.items():
            _emit(out, "%s  %s" % (hashlib.sha256(data).hexdigest(), name))
        _emit(out, "files: %d" % len(items))
        _emit(out, "zip: %s sha256 %s" % (path, digest))
        _emit(out, "result: OK (%s)" % summary)
        return EXIT_OK
    except (Refused, Unknown, OSError, http.client.HTTPException, zipfile.BadZipFile) as exc:
        return _failure(out, exc)


def _write_zip(path, items):
    """Exclusive creation happens outside the cleanup region."""
    try:
        fh = open(path, "xb")
    except FileExistsError as exc:
        raise Refused("%s already exists" % path) from exc
    try:
        with fh, zipfile.ZipFile(fh, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for name, data in items:
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = 0o644 << 16
                zf.writestr(info, data)
    except BaseException as original:
        try:
            os.unlink(path)
        except OSError as exc:
            raise Unknown("write failed (%s), cleanup failed for %s (%s), do not upload"
                          % (original, path, exc)) from exc
        raise


# --- real git and HTTP --------------------------------------------------------
class GitRepo:
    """Read-only git access through the git command line."""

    def __init__(self, path):
        self.path = os.path.abspath(path)
        self.toplevel = self._run("rev-parse", "--show-toplevel").decode().strip()

    def _proc(self, *args):
        return subprocess.run(["git", "-C", self.path, "--no-optional-locks"] + list(args),
                              capture_output=True)

    def _run(self, *args):
        proc = self._proc(*args)
        if proc.returncode != 0:
            raise GitError("git %s: %s" % (" ".join(args[:2]), proc.stderr.decode(errors="replace").strip()))
        return proc.stdout

    def resolve(self, ref):
        """Return the full sha of ``ref`` as a commit, or None."""
        if not ref or ref.startswith("-"):
            return None
        if ref == PUBLISH_REF:
            ref = "refs/remotes/" + PUBLISH_REF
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
            try:
                name = path.decode()
            except UnicodeError as exc:
                raise Refused("invalid UTF-8 file name") from exc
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


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def http_get(url, timeout=30):
    """One GET with no redirect-following. Returns a FetchResult."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"})
    try:
        try:
            response = _OPENER.open(req, timeout=timeout)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            body = response.read()
            size = (response.headers or {}).get("Content-Length")
            if size is not None and len(body) != int(size):
                return FetchResult(None, b"", "incomplete HTTP read")
            return FetchResult(response.status, body, None)
    except (http.client.HTTPException, urllib.error.URLError, OSError, ValueError) as exc:
        return FetchResult(None, b"", "%s: %s" % (type(exc).__name__, exc))


def main(argv=None):
    default_repo = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    parser = Parser(prog="site_publish.py", description="Check a website release. Never uploads.")
    parser.add_argument("--repo", default=default_repo, help="Website checkout")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("pre-upload", "check the live baseline"),
                            ("bundle", "repeat preflight and create the ZIP"),
                            ("check-live", "verify all listed files after upload")):
        cmd = sub.add_parser(name, help=help_text, allow_abbrev=False)
        cmd.add_argument("--commit", required=True)
        if name == "bundle":
            cmd.add_argument("--out", required=True, help="new ZIP path outside the repository")
        if name != "check-live":
            cmd.add_argument("--first-publish", action="store_true", help="acknowledge a missing live stamp")
            cmd.add_argument("--retire", action="append", default=[], metavar="PATH",
                             help="acknowledge one dropped live path, repeat for each")
            cmd.add_argument("--host-list", metavar="FILE",
                             help="required: the host's file list, one served path per line")
        else:
            cmd.add_argument("--host-list", metavar="FILE",
                             help="after an upload: the host's file list, which must equal the manifest")
    args = parser.parse_args(argv)
    try:
        git = GitRepo(args.repo)
    except (GitError, OSError) as exc:
        return _failure(sys.stderr, exc)
    if args.command == "bundle":
        return bundle(git, args.commit, args.out, first_publish=args.first_publish, retire=args.retire,
                      host_list=args.host_list)
    if args.command == "check-live":
        return check_live(git, args.commit, http_get, host_list=args.host_list)
    return pre_upload(git, args.commit, http_get, first_publish=args.first_publish, retire=args.retire,
                      host_list=args.host_list)


if __name__ == "__main__":
    sys.exit(main())
