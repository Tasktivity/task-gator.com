# Publishing task-gator.com

The checker covers **only listed paths**. The owner uploads one ZIP as a full replacement in the Tiiny dashboard. A partial upload can take other pages offline. The checker reads public files from `https://www.task-gator.com/`. It never uploads or uses a host API key.

## Before making a ZIP

Use **one publisher at a time** from the initial check through verification. Start in a clean Website checkout with Python 3 and Git. Fetch and pin the exact commit once. Use that same SHA for every command. Both preflight and bundle require a commit contained in the fetched `origin/main`.

```sh
repo="$(pwd -P)"
git -C "$repo" fetch origin
sha="$(git -C "$repo" rev-parse --verify refs/remotes/origin/main)"
zip="$HOME/Desktop/task-gator-$sha.zip"
python3 tools/publish/site_publish.py pre-upload --commit "$sha"
```

- **First upload with this checker** — Compare the host's complete file list **by hand** with `git -C "$repo" show "$sha:publish-manifest.txt"`. Reconcile every extra file, including old URLs. A file absent from both lists in Git cannot be detected by the checker. The ZIP generates `publish-stamp.txt`. When the public stamp returns 404, the baseline is UNKNOWN. Only after the manual check, add `--first-publish` to both pre-upload and bundle. Existing listed files must still match. Stop if a previously published stamp disappears.
- **Subsequent uploads** — The stamp identifies the live commit. The candidate must contain it. Resolve ROLLBACK or any unexpected change before proceeding. For an intentional removal or rename, review the old URL and add `--retire path/to/old.html` to both commands. Repeat once per removed path, including assets. Verify every RETIRE line. A renamed page needs its new path listed too.
- **Stop on UNKNOWN** in the final result. Resolve the missing evidence and repeat. A malformed stamp, missing history or interrupted transfer is never a first-publish exception.

## Build, upload, verify

1. After preflight ends in `result: OK`, build with the same options. Bundle repeats the public checks. Choose a new output path outside the repository.

   ```sh
   python3 tools/publish/site_publish.py bundle --commit "$sha" --out "$zip"
   ```

2. Require `result: OK`. Check the SHA, file list, retirements and ZIP digest. If interrupted or anything was published since the check, rerun preflight **right before** uploading and rebuild against the new baseline. The checker cannot lock the dashboard. Upload the complete ZIP to the project serving www.task-gator.com. Leave project settings alone.
3. Verify the replacement against the pinned commit.

   ```sh
   python3 tools/publish/site_publish.py check-live --commit "$sha"
   ```

   Require `result: PASS`. This command can also diagnose a commit outside main. It reads every listed file, including the stamp. DIFF shows changed page lines or asset hashes. NOT-LIVE means HTTP 404.

Exit 0 means success, 1 means refusal or mismatch and 2 means unknown or invalid command syntax. Never upload a partial ZIP after an error. If cleanup failed, inspect the named path before removing your own incomplete file.

## Editing the list and interpreting comparisons

Commit `publish-manifest.txt` at the repository root, one public path per line. The manifest itself stays in Git. List `publish-stamp.txt` but leave it untracked. Its bytes are the candidate's full SHA and one newline. Review additions for public suitability. Unlisted files stay out of the ZIP. Unlisted HTML, scripts, stylesheets, images, XML and robots.txt block the build. Every listed source must exist. Local HTML href and src targets must resolve to listed paths. The checker does not execute scripts or inspect CSS references.

Preflight checks retained files against the stamped version and new paths against the candidate or a 404. Postflight checks the replacement against the candidate. Assets must match exactly. HTML extensions are case-insensitive. Page bytes must match except for one added exact Tiiny analytics script in the head and two named `tiiny-index-seo-overrides` on index.html. The og-image edit replaces the specific og:image tag with the hosted image URL (with or without its exact modification marker). The svg-favicon-link edit removes the specific SVG icon link. The PNG link, whitespace, and other attributes still count. Resolve any additional host edits before publishing.

Run the tests with `python3 -B -m unittest discover -s tools/publish -p 'test_*.py' -v`. They use temporary Git history and simulated HTTP.
