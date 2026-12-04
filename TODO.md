# TODO — Title Agent Kit

Living task board. `HISTORY.md` records what is done and what was learned; this
file records what is left. Update both at the end of a session.

**State as of 2026-12-04 (latest):** 294 tests green (~7 s, one opt-in live test skipped by
default). The recorder is one window: the steps, landmark and counters dock inside
the portal page, recording starts on launch, and Done saves, closes Chrome and exits.
`scripts/capture_daemon.py --site A --queue B,C` records several counties in one
sitting — each Done saves its county and opens the next portal in the same window, and
the last one writes `recordings/batch-<utc>.json` and closes the app.
`scripts/process_recordings.py` finishes recordings end to end (ingest → baseline →
verify → promote → coverage); Anoka, Washington and Scott are `automated` through it.
**Queued sitting (one window, seven portals):** Sherburne, Blue Earth, Rice, Wright,
Olmsted, St. Louis, Clay — `python3 scripts/capture_daemon.py --site sherburne_tax
--queue blue_earth_tax,rice_tax,wright_tax,olmsted_tax,stlouis_tax,clay_tax`. Each entry
starts on a page the county publishes; Beacon counties start on the county site because
the validator allows one site per host. After the sitting: `python3
scripts/process_recordings.py --headless` over the batch, then promotion with baselines.
Landmarks are public buildings; if one returns no parcel, the county office address
printed on the portal page is the fallback (it is always a real parcel).

**MCRO is blocked at the portal, not at the recorder.** Two automated Case Search
submissions were answered with "The requested URL was rejected…" (block page, zero rows),
so the circuit breaker stops at two and the county stays `needs_recording`. Next step is
a human check: submit the search in the owner's own browser and say what it shows. If it
shows the same rejection, MCRO becomes `manual` with a lookup card (and the party/case
screens get printed or saved by hand); if it shows real results, one Done on a case page
is enough to record it. Do not retry the automated search to "see if it works".

Dakota, Carver and MCRO are still `needs_recording` — the only manual step left is one
queue sitting for those three, then one pipeline run over the batch. The first Dakota
pass produced no trace (the app exited with nothing saved; `/done` and Quit now log a
line each so the next one is explainable). Dakota's Esri app renders its search
suggestion where `document.querySelectorAll` cannot reach it, but its panel text is
readable: a headless probe with `12805 Morgan Ave S` + Enter yields 37 fields. The four
refusals were the recorder reading the tax-statement tab it had followed, not the panel;
Done now carries the panel's own URL and fields. If a future pass is refused with the
panel on screen, that is a new capture gap — start from the log line. Scott's adapter
was repaired from its 20:25Z datalet trace (inline `PARID`, `pin=` menu URL,
`#piStreet`), and its `evidence_hosts` declares the record host the flow lands on.
Every baselined portal passes `scripts/verify_live_adapters.py` against
the live site in one cold-profile run (4 checks: Hennepin parcel, Hennepin taxes
due, MNSOS entity, Ramsey parcel). Ramsey moved `recorded -> automated` from a real
live run and reads six fields out of Beacon's tables. The recorder app and the
recording→adapter converter both run under test. GitHub Pages serves a plain-English
landing page at the site root, with the Defect Builder at `/defect_builder.html`.

## Live verification status (2026-12-04, cold Chrome profile per check)

| Check | Adapter | Host | Landmark | Expectation |
| :--- | :--- | :--- | :--- | :--- |
| Hennepin parcel | `hennepin_tax` | www16.co.hennepin.mn.us | 350 5th St N #001, Minneapolis | PASS — PID, owner, Torrens, municipality, total tax |
| Hennepin taxes due | `hennepin_tax_due` | www16.co.hennepin.mn.us | same parcel | PASS — owner, 1st-half tax, total-due row, no-prior-year line |
| MNSOS entity | `mnsos_entities` | mblsportal.sos.mn.gov | Target Corporation | PASS — name, Active status, entity type, details link |
| Ramsey parcel | `ramsey_tax` | beacon.schneidercorp.com | 15 Kellogg Blvd W, Saint Paul (parcel 062822130220) | PASS — parcel, address, owner, tax year, total tax, market value |
| Anoka parcel | `anoka_tax` | prtpublicweb.co.anoka.mn.us | 2100 3rd Ave, Anoka (parcel 06-31-24-33-0108) | PASS — parcel id, owner, owner address, property address, class, tax year (tax totals sit behind the Tax Summary tab, not claimed) |

Both sites with a baseline carry `verification.<site>` in `live_checks.json` from
that run: `hennepin_tax` (covers both Hennepin adapters), `mnsos_entities`, and
`ramsey_tax`, all with the same report SHA-256. Re-run any time with
`python3 scripts/verify_live_adapters.py --headed --report /tmp/live.json`; a
failing run demotes the site until a new pass refreshes the baseline.

**Everything left in this file needs the product owner.** There is nothing else
self-contained to build without a recording, an account, a machine this repo does
not have, or a publish decision. The table below is the complete list; nothing
here is "maybe doable".

| Open item | Class | What unblocks it (one human step) |
| :--- | :--- | :--- |
| P0-3 Scott, P0-6 Dakota, P0-7 Carver | needs recording | `python3 scripts/capture_daemon.py --site <id>` (or no `--site` for the next one): the portal opens with the steps docked beside it and recording already running. Do the lookup, press **Done — save recording** on the parcel page, hand over `recordings/<site>-<utc>.json`. Without a capture the selectors are documentation guesses, so a "pass" would prove nothing. |
| P0-2 Anoka | automated; totals tab open | The datalet is verified (parcel, owner, owner address, address, class, tax year). Total tax and special assessments are on the Tax Summary tab, which needs one recording that clicks that tab, then `process_recordings.py` promotes the richer adapter. |
| P0-5 MCRO | needs recording | same flow with `--site mcro_courts`; the case-detail header is only visible after a real search. |
| P0-8 delinquency, P0-9 land system | needs those recordings | They read fields that only appear on the county detail pages. Hennepin already ships both (`hennepin_tax_due`, Torrens); Ramsey's page never states a land system, so Ramsey is documented as intentionally dropped rather than guessed. |
| P2-1 outstate batch (10 counties) | needs recordings + portals | Each is a new portal entry: add the site, get a capture, ingest, baseline, promote. No capture → no adapter worth writing. |
| P2-3 Beacon reuse, P2-4 GCS reuse | needs Scott capture | Anoka (GCS) is now captured, so the GCS side of the shared template has a real page; Scott is the missing second Beacon/GCS side. With one side only, the other side would be invented selectors. |
| P1-1b issue-relay deploy | account + token | `cd worker && npx wrangler deploy`, then `wrangler secret put GITHUB_TOKEN` (fine-grained, Issues: write) and `GITHUB_REPO`, then set `diagnostics.issue_worker_url`. A local worker has no URL to POST to, and a committed token is a leak. |
| P0-0b live verifier in CI | policy decision | Your call whether GitHub's shared runners may send traffic to county portals. The job is a five-line workflow once you say yes; it is not a coding question. |
| P1-5 first real order walkthrough | human walkthrough | Needs a title processor and one real intake to time. The `<5 min setup` / `<2 min per order` claims stay unproven until then; no test can stand in. |
| P2-2 domains for 80 manual counties | trusted source | You pick the source (county GIS list, state directory). Guessing a domain is exactly the kind of invented data this repo refuses. |
| P1-6 Pages source | repo setting | Settings → Pages → Source → "GitHub Actions". Only a repo admin can change it; the site works either way today. |
| P2-6 Windows path audit | needs a Windows machine | `update_kit.py` and the runner profile dir need a real Windows host; the code paths are already written to be portable, but "audited" would be a claim without the machine. |
| Stray chat export (§3) | your decision | Say the word and I delete `chat-architectural-review-…-2026-12-04-0934.md` and gitignore `chat-*.md`. It never ships (`export-ignore`), so this is tidiness only. |

---

## 1. Needs your recordings (2 minutes each)

Record once with the desktop recorder (no extension to install), following the exact
per-site steps in `extension/RECORDING_GUIDE.md` (generated from
`packs/mn/coverage.json`), **clicking Done while the results page is on screen**:

```bash
python3 scripts/capture_daemon.py --site <site id>   # panel + visible Chrome
# click Start recording, do the lookup, click Done
python3 scripts/ingest_recording.py --trace recordings/<site>-<utc>.json
python3 scripts/build_coverage.py      # that county flips to "recorded" on the page + docs
python3 scripts/validate.py
python3 packs/mn/rpa/runner.py --county <County> --parcel <landmark PID> --headed --json
```

Ingest writes the adapter and registers the status. It refuses a malformed or
incomplete trace with a message naming the field (empty `page_fields`, no `fill`, an
unknown host, an SSN), so a bad recording never lands silently. `recorded` still
needs `scripts/verify_live_adapters.py` before anyone may say `automated`.

| # | Portal | What the recording must capture | Blocks |
|---|---|---|---|
| P0-1 | ~~**Ramsey** (Beacon)~~ **automated 2026-12-04** | done: recorded, converted to a table extractor, live-verified against `live_checks.json`; 6 fields read (owner, address, tax year, total tax, estimated market value, parcel) | none |
| P0-2 | **Anoka** (GCS Public Access) | result page + tax tab (portal was down 2026-12-04) | 1 metro county |
| P0-3 | **Scott** (GCS PropertyInfo) | tax page opened from the parcel menu's new tab (a Documents-tab or results-grid stop is refused) | 1 metro county |
| P0-4 | ~~**Washington** (Aumentum)~~ | done — automated against the live PIN 21.030.20.34.0083 account page | 1 metro county |
| P0-5 | **MCRO** | results table + a case-detail header | statewide court check |
| P0-6 | **Dakota** (Esri) | suggestion-select + info panel | 1 metro county |
| P0-7 | **Carver** (Esri) | suggestion-select + tax summary | 1 metro county |

- [x] **P0-11 Recorder smoke test.** Done with the desktop recorder on landmark parcel
      062822130220: 4 events, 3 steps, 20 page fields, and the trace ingested Ramsey
      `needs_recording -> recorded`. Capture, navigation survival and the panel are
      covered by `tests/test_capture_daemon.py` and `tests/test_capture_page_fields.py`.
      Remaining portal recordings use the same flow:
      `python3 scripts/capture_daemon.py --site <id>`.

### Unlocked by those recordings (do not start before)

- [ ] **P0-8 Delinquency per county** — *owner-blocked: needs the P0-2…P0-7
      recordings.* Hennepin has `hennepin_tax_due`; the others show prior-year lines
      somewhere in their detail pages.
- [ ] **P0-9 Land system per county** — *owner-blocked: needs the P0-2…P0-7
      recordings.* Only Hennepin prints "Abstract or Torrens".
      Ramsey's Beacon tax page never states it (verified live 2026-12-04), so Ramsey's
      adapter documents `land_system` as intentionally dropped rather than guessing;
      a Ramsey Abstract/Torrens claim needs the recorded document or the county's own
      land-records lookup.
      Until then the runner returns `Unknown` + `LAND_SYSTEM_UNKNOWN`.
- [x] **P0-0c A baseline is written in the same commit as the promotion.**
      `promote_coverage.py` writes `verification.<site>` (host, landmark, labels,
      timestamp, report SHA-256, per-adapter result) before flipping the status, and
      regenerates the page in the same run; `validate.py` fails on an `automated`
      site without a matching passing baseline. Proven by
      `tests/test_promotion.py::test_validate_fails_on_an_automated_site_without_a_baseline`
      and by the 2026-12-04 multi-portal run, where all three promoted sites carry the
      same report hash.
- [ ] **P2-1** *Owner-blocked: new portals need captures.* Outstate batch: St. Louis,
      Stearns, Olmsted, Sherburne, Wright, Rice, Blue Earth, Clay, Crow Wing,
      Otter Tail.
- [ ] **P2-3** *Owner-blocked: needs the Scott capture.* Beacon reuse (Ramsey + Scott
      share Schneider Geospatial); one side of the template is proven, the other
      would be invented.
- [ ] **P2-4** *Owner-blocked: needs the Anoka/Scott captures.* GCS reuse (Anoka +
      Scott share the vendor family).

## 2. Needs your account or your decision

- [x] **P1-1a Issue-relay code shipped.** `worker/issue-worker.js` + `worker/wrangler.toml`
      + `worker/README.md`: field whitelist, 8 KB cap (declared, raw and sanitized),
      two-pass PII scrub, 10/hour per-IP limit (KV-backed when bound, per-isolate
      otherwise and documented as such), and the GitHub PAT read from a worker secret.
      Verified locally with no account: 15 node contract tests in
      `worker/issue-worker.test.mjs` (whitelist, both size caps, redaction,
      residual-PII refusal, rate limit, misconfiguration, GitHub failure, token never
      in the body), run from the Python suite by `tests/test_issue_worker.py`, which
      also checks the worker's whitelist and 8 KB cap against `scrub_and_report.py`
      at runtime.
- [ ] **P1-1b Deploy the relay (owner-blocked).** Needs a Cloudflare account and a
      fine-grained GitHub PAT with **Issues: write** on this repo:
      `cd worker && npx wrangler deploy`, then
      `npx wrangler secret put GITHUB_TOKEN` and `... GITHUB_REPO`, then set
      `diagnostics.issue_worker_url` in `config/workspace.local.json`.
      Nothing local can stand in for this: a worker with no deployed URL changes
      nothing, and committing a token would be a credential leak. Until then the
      shipped fallback is correct — show the scrubbed JSON, human pastes it.
- [ ] **P0-0b Live verifier in CI**: `workflow_dispatch`-only job, or keep it
      local. This decides whether shared runners send traffic to county portals,
      which is a policy call, not a coding one.
- [ ] **P1-5 First real order walkthrough** with a title processor: intake →
      pre-check → defect draft, timed. The `<5 min setup` / `<2 min per order`
      claims stay unproven until this happens.
- [ ] **P2-2** Populate `counties.json` domains for the 80 manual counties from a
      source you trust; deliberately `null` rather than guessed.
- [ ] **P1-6 Pages source.** Pages currently deploys from the branch root, so the
      whole repository (tests, skills, config schema) is mirrored onto the site.
      Switching Settings → Pages → Source to "GitHub Actions" publishes only the
      assembled `_site` (landing page, builder, metadata). The site works either
      way — this is hygiene, and a repo-settings change only you can make.
- [ ] **P2-6** Windows path audit for `update_kit.py` and the runner profile dir —
      needs a Windows machine.

## 3. Closed 2026-12-04 (do not redo)

- [x] **P1-9 Guided recordings.** `extension/walkthroughs.json` is generated from the
      coverage data, the recorder ships a guide side panel with the per-site steps and
      landmark, and `scripts/open_guide.py` launches headed Chrome with the extension
      loaded (CDP fallback for branded Chrome 137+) and a portal already open.

- [x] **P1-2b Kit archive ships only kit files.** `.gitattributes` marks repository
      machinery, the test suite, the Pages-only files and `chat-*.md` as
      `export-ignore` (nothing was deleted from the repo), and
      `scripts/check_release_archive.py` fails the release on any top-level entry that
      is not an intended kit file. `v1.0.0` was re-pointed at the cleaned commit and its
      asset replaced; the anonymous download was re-walked and verified.

- [ ] **Owner decision: delete the stray chat export from the repo?**
      `chat-architectural-review-and-proje-google-ai-studio-2026-12-04-0934.md` is
      tracked at the repo root. It never ships now (`export-ignore`), so this is only
      about repo tidiness. Deleting your content is your call — say the word and I will
      remove it and add `chat-*.md` to `.gitignore` so a future export cannot be
      committed by accident.


- [x] **P1-2 Release published and install verified.** Tag `v1.0.0` with
      `Title-Agent-Kit.zip` attached, built by `.github/workflows/release.yml` on every
      `v*` tag. The anonymous path was walked as the agent would: `releases/latest`
      redirects, the asset downloads, and unzipping puts `AGENTS.md` and
      `skills/onboard-shop/SKILL.md` at the folder root. The first workflow file failed
      to parse (notes indented at column 0 inside a block scalar) and was fixed before
      the release published.

- [x] **`automated` is now an outcome of the tooling.** `scripts/promote_coverage.py`
      consumes a `scripts/verify_live_adapters.py --report` run, requires a pass for
      every adapter from the site's own host with all adapter labels present and a
      fresh timestamp, writes `live_checks.json` -> `verification.<site>` (host,
      landmark, labels, timestamp, report SHA-256, per-adapter result) and only then
      flips `recorded -> automated`, regenerating the page and docs. A failing run
      demotes back to `recorded`. `validate.py` fails loudly on any `automated` site
      without a matching passing baseline (and on a pass baseline left at
      `recorded`). Ingest still stops at `recorded`. 16 tests in
      `tests/test_promotion.py` cover accept, every reject, demotion, the
      needs_recording guard and committed-data backing.

- [x] **Coverage is a pipeline, not prose.** `packs/mn/coverage.json` lists all 87
      counties and 9 portal sites with status, recorder entry, landmark and notes;
      `scripts/build_coverage.py` generates the `index.html` table, `packs/mn/COVERAGE.md`
      and `extension/RECORDING_GUIDE.md`, and `--check` (in CI) fails on drift.
      `scripts/ingest_recording.py` validates a dropped trace (known host, replayable
      steps, a `fill`, results-page labels, no client identifiers) and flips that site
      to `recorded`, or refuses with the field named. 22 tests in
      `tests/test_coverage_pipeline.py` cover data/registry agreement, regeneration
      stability, ingest accept, every ingest rejection and the rule that a synthetic
      fixture never reaches the published page.

- [x] **Disclaimer guard, locally.** `tests/test_disclaimers.py` mirrors CI's rule
      instead of discovering it after a red push.
- [x] **Recording kit for the seven owner captures.** `extension/RECORDING_GUIDE.md`
      is generated per site: entry URL, landmark, numbered steps, good vs bad trace,
      what to send back.
- [x] **Landing page for GitHub Pages** (`index.html`): plain-English setup in
      three steps with a copy-paste prompt, coverage table, guardrails, FAQ,
      JSON-LD (`SoftwareApplication`, `HowTo`, `FAQPage`, `Person`), author credit
      in the footer and in metadata, plus `llms.txt`, `robots.txt` and
      `sitemap.xml`. Seven tests in `tests/test_site.py` guard the metadata, links,
      anchors, single-h1 rule and Pages workflow wiring.
- [x] **Defect Builder moved to `/defect_builder.html`** so the root can be the
      landing page; hash links from older installs forward automatically and
      `config/workspace.default.json` points at the new URL.

- [x] **Recorder capture harness.** `tests/test_capture_page_fields.py` injects
      `extension/content.js` verbatim into headless Chrome over a fixtures results
      page and calls the shipped capture: 9 tests over `dl`, table rows, `label[for]`,
      colon-separated lines, duplicates, empties and redaction.
- [x] **Recording→adapter converter.** `scripts/recording_to_adapter.py` +
      `packs/mn/rpa/recording_converter.py`, 15 tests including the real
      `validate.check_adapters()`.
- [x] **P0-0a Baseline currency.** `data_drift` prints the exact lines to paste
      into `live_checks.json`; the verifier still exits `1` until a human does it.
- [x] **P1-3 Email MCP worked example.** `skills/defect-outreach/SKILL.md` now has
      a Gmail-MCP draft walkthrough with the failure fallback.
- [x] **P1-4 Canary.** Onboarding Step 5 runs `verify_live_adapters --only
      hennepin_tax`; no duplicate `canary.py`.
- [x] **P2-5 Suite speed.** 97 tests in ~3.2 s including one headless Chrome launch.
- [x] **P2-7 Per-record diffs.** `state_manager.py diff` reports `flags[0].code`
      instead of a whole-list blob.
- [x] **P2-8 iframe variant.** `extension/manifest.iframe.json`
      (`all_frames: true`), documented in `extension/README.md`.
- [x] **P0-10 Municipal assessments.** Claim narrowed in `packs/mn/PACK.md` §3:
      raise the flag for any incorporated city; the config list is a starter list,
      not an allow-list. No invented city data.

## Done (do not redo)

See `HISTORY.md`. Highlights: 87-county registry, 9 adapters, CDP runner with
circuit breaker, 5 skills, defect builder + vendored composer, PII scrubber,
schema validator, updater with zip-slip protection, MV3 recorder extension with
results-page capture, recording→adapter converter, live adapter verifier with
baselines, 97 passing tests, CI + Pages workflows.

## Explicitly out of scope for v1 (do not build)

Paid recorder portals, OCR pipelines, Schedule A/B drafting, historical deed
chains, auto-send email, background inbox daemons, all 50 states. See the master
development document in the repo root.
