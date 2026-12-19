# Publishing task-gator.com

Merging to `main` does **not** publish the site. `www.task-gator.com` is served by Tiiny Host. GitHub Pages also builds `main`, but no public hostname reaches that build. The site changes only when someone uploads files to the Tiiny project, and **an upload replaces the whole hosted file set** (Tiiny docs: <https://tiiny.host/docs/reference/update-project/>). So:

- uploading only the changed files takes every other page offline;
- uploading a tree that lacks a change that is live now rolls that page back.

`site_publish.py` checks both before you upload, and checks the site afterwards. It never uploads and never reads a Tiiny credential. It uses Python 3 standard library only.

## The owner's publish steps

Work in a **clean** checkout of this repository: no local edits, no untracked files. Run `git fetch origin` first, because the checks read the remote-tracking branches. The examples publish `origin/main`.

`pre-upload` and `bundle` accept **only a commit contained in `origin/main`**. Anything else, such as a pull-request branch or a local-only commit, is refused before any request is made. Merge to `main` first.

1. **Check nothing live would be lost** (one GET per page):

   ```
   python3 tools/publish/site_publish.py pre-upload --commit origin/main
   ```

   Go on only if it ends `result: OK`.
   - `ROLLBACK <page>` means the live page is a version that `origin/main` does not have. The output names the commit and branch that hold it. Land that change on `main` first, then start again.
   - `OFFLINE <page>` means the page is live but missing from the commit.

2. **Build the zip** (no network):

   ```
   python3 tools/publish/site_publish.py bundle --commit origin/main --out ~/Desktop/task-gator-site.zip
   ```

   - It refuses if the tree is dirty, the commit is not contained in `origin/main`, a required page is missing, or a tracked file is unclassified.
   - It refuses if the output file exists or lies inside the repository.
   - On success it prints a `sha256  path` line per file, the file count, and the zip's own sha256.

3. **Upload in the Tiiny dashboard.** Open the project that serves `www.task-gator.com` and replace its content with the zip, as **one full replacement**. Never upload single files. Do not change the project's settings, such as page title, preview image or favicon, in the same step.

4. **Check the live site** (one GET per page and one per asset):

   ```
   python3 tools/publish/site_publish.py check-live --commit origin/main
   ```

   Done when it ends `result: PASS`.
   - Pages: `DIFF` lists the lines that differ, with keys redacted.
   - Assets (every served file that is not a page): compared by sha256 of the bytes, with no normalization. `DIFF` shows both digests and sizes.
   - `NOT-LIVE` means a page or asset returned 404.
   - The result line counts pages and assets separately.
   - `check-live` accepts any commit, so it can verify whatever was uploaded.
   - An `UNKNOWN` result means a fetch failed: run it again later.

Exit codes for all three commands: `0` passed, `1` refused or differs, `2` unknown (a fetch or git error).

## What the comparisons ignore

The rules come from the measurements on 2026-12-19 (WEB1). Both sides are normalized before comparing:

- Tiiny inserts its analytics tag `<script defer data-domain="www.task-gator.com" src="https://analytics.tiiny.net/js/plausible.js"></script>` before `</head>` when a file lacks it. The exact tag is removed.
- Tiiny marks the tags it rewrites with ` data-id="th-modified"`. The exact attribute is removed.

On `index.html` only, the named rule `tiiny-index-seo-overrides` allows the two edits that Tiiny's project settings make. Each is allowed on its own:

- `og-image`: the `og:image` URL becomes `https://www.task-gator.com/__assets__/og-image.png`;
- `svg-favicon-link`: the SVG icon link `<link rel="icon" type="image/svg+xml" …>` is removed. The PNG icon link stays, and removing it counts as a difference.

Any other difference counts.

## What gets uploaded

- **Served:** `*.html`, `*.css`, `*.svg`, `*.png`, `*.xml` and `robots.txt`.
- **Not served:**
  - any path with a part starting with `.`;
  - `tools/`, `CNAME`, `DEPRECATED.md`, `SEO_SETUP_INSTRUCTIONS.md`, `email-template-confirmation.txt`, `gemini.md`, `notice.md`.
- **Anything else** stops `bundle` until it is added to one list or the other in `site_publish.py`. Check first whether Tiiny serves it.
- **Required pages.** The 10 pages that were live on 2026-12-19 are listed in `REQUIRED_PAGES`. A commit without one of them is refused, so a page can only be removed by a reviewed edit to that list.

## Tests

```
python3 -m unittest discover -s tools/publish -p 'test_*.py' -v
```

Git and the network are faked in the tests; they make no request.
