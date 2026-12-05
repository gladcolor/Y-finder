# Save and share implementation report

Implemented in the `save-share` worktree. No commit, push, deployment, key-file access, or live model/study call was needed.

## Files and behavior

- `static/projects.js`: `validate` and `clean` implement the portable format; `csv` guards spreadsheet formulas and adds a UTF-8 BOM; `ris` emits bibliographic records and flattens newlines.
- `static/app.js`: `projectSnapshot`, `importProject`, `copyProjectLink`, `loadProjectLink`, `projectMenu`, and `projectNotices` implement file and link round trips. `openConv`, `ensureSession`, replay, and preview polling distinguish portable projects. Snapshotting captures current graph, scope, picks, studies, and insights. Imported projects receive fresh conversation IDs. No imported model or access code is applied.
- `static/index.html` and `static/app.css`: one accessible Save or share icon beside New conversation, one compact menu, and Open a saved file in the history footer. Keyboard navigation, Escape, and outside-click closure work. Existing guide and consultant controls stay in place.
- `yfinder/projects.py`: project validation/stripping and `notebook`, using only existing local handbook examples. Notebook cells contain scope parameters, dataset sections, access notes, and credential redaction. Missing examples produce comments, including multiline access notes.
- `yfinder/shares.py`: capped gzip files, cryptographic IDs, hashed delete tokens, authenticated changes, expiry, quotas, and cleanup.
- `yfinder/app.py`, `config.py`, and `janitor.py`: API routes, configuration, asset versioning, explicit core-pick redraw requests, and expired-share sweeping.
- `tests/test_projects.py`, `tests/test_project_browser.py`, `tests/conftest.py`, `scripts/project_smoke.py`, `scripts/ui_smoke.py`, and `scripts/mutation_check.py`: server, browser, export, round-trip, security, and mutation coverage.

## Portable format

`<title-slug>.yfinder.json` is `{format: "yfinder-project", version: 1, saved_at, app_version, conversation}`. Browser import checks file size before reading and checks format, version, and replay shape. The file limit is 2 MiB.

Projects keep questions, answers, quick replies, refinement records, current graph and scope edits, dataset catalog references and fit notes, paid results, studies, costs, and insight text and summary numbers. Layer events keep only legend metadata: id, title, kind, source, and style.

Projects exclude datasets, uploaded-file contents, GeoJSON, layer URLs, tile URLs/keys, preview slices, chart samples, map-focus samples, session IDs, response IDs, access codes, and model selection. Browser and server both strip these fields, including crafted inputs. Catalog/source links remain safe HTTP(S) links; credential query parameters are removed.

Opening replays the record and restores graph, scope, picks, studies, and recap through the existing session restore endpoint, with no layers. It does not rerun study searches or previews. The Data tab and Layers panel explain that previews are omitted and offer Redraw previews, which explicitly requests the core picks from their sources. Uploads must be attached again. Saved insights retain their text and summary numbers, not preview charts.

Actual browser downloads: `az_snowbirds` 71,655 bytes; `beijing_olympics` 88,181 bytes; `yale_trees` 61,453 bytes. The trees smoke case includes a synthetic study run, an insight, and an upload-omission flag.

## Share API and limits

- `POST /api/share`: create a share from project JSON.
- `GET /api/share/<id>`: retrieve the project, without a token or dataset fetch.
- `PUT /api/share/<id>`: update using `X-Delete-Token`.
- `DELETE /api/share/<id>`: revoke using `X-Delete-Token`.
- `POST /api/project/notebook`: generate nbformat 4 JSON from project metadata and local handbooks, with nothing stored.

All share routes honor the existing access code. The share ID has 144 random bits; the delete token has 256 random bits, and only its SHA-256 hash is stored. Files live in `RUNTIME_DIR/shares/<id>.json.gz`. The browser remembers its own IDs, tokens, and expiries separately from exported projects.

Share and notebook requests are capped at 1 MiB; each compressed share at 300 KiB. Defaults are 90 days from last update, 200 MiB total storage, 10 creates/updates per hour per address, and 100 per day overall. Environment variables are `YFINDER_SHARE_DAYS`, `YFINDER_SHARE_MAX_BYTES`, `YFINDER_SHARE_RATE_PER_HOUR`, and `YFINDER_SHARE_DAILY_CAP`. A full store refuses new shares without deleting unexpired ones. A janitor sweep removes expired shares. `PUBLIC_BASE` produces an absolute link when configured; otherwise the browser resolves `?p=<id>` against its own public page path.

## Verification

- Full pytest: 674 passed, with four existing dependency warnings.
- Final UI smoke: all 258 checks passed, including file and link round trips, all export downloads, malicious layer input, restoration, no automatic preview/model/study requests, explicit redraw, link update/deletion, and phone layout.
- Demo text check: zero issues across 53 demos.
- Mutation suite: all 51 mutants caught, including `share_ignores_delete_token` and `import_trusts_layer_urls`. The frozen-code run also passed its full 674-test clean baseline. Owning tests run first for each mutant, with the full suite as a fallback. Individual failure logs are in `runtime/mutation_results/`; the final summary is `runtime/mutation-final.log`.
- `git diff --check` passed. Modified and added source files use LF. Protected files were not modified.

Screenshots (kept outside the repository, in the reviewer's scratch folder):

- `save-menu-desktop.png` (1440 x 950)
- `save-menu-phone.png` (390 x 844)
- `share-confirmation.png`
- `project-opened-from-link.png`

The screenshots were visually inspected. Verification used local APIs, recorded demos, and synthetic study results. Public source availability after an explicit redraw and handbook examples against live providers were not tested. Owner tokens are browser-local, so clearing browser storage loses link-management credentials. The existing single-worker server deployment remains the concurrency assumption for in-memory quotas and storage locks.
