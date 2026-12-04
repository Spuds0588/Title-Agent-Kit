# HISTORY — Title Agent Kit

What was built, what was verified, and what the portals actually do. Newest first.
Every entry should say *how* something was checked, not just that it was done.

---

## 2026-12-04 (latest) — Seven more counties queued for one sitting

Sherburne, Blue Earth, Rice, Wright, Olmsted, St. Louis and Clay are now real sites in
`coverage.json` (status `needs_recording`), each with a portal URL the county publishes,
a public-building landmark, and steps that end on the parcel page. All seven are in one
recorder queue so a single sitting covers them.

Two things shaped the list:

- **A validator rule: one site per host.** Fourteen Minnesota counties share
  `beacon.schneidercorp.com` (Sherburne, Blue Earth, Rice, Morrison, Nicollet, Freeborn,
  and others), and `validate.py` refuses a second site on a host it has already seen, on
  purpose — a trace is attributed to a county by its host, so two counties on one host
  would let a Sherburne trace be written into Blue Earth. Rather than weaken that guard,
  the Beacon counties in this batch start on **their own county website**, which links to
  Beacon; the recording captures that click, and `evidence_hosts` covers the Beacon host
  at promotion time. Morrison, Nicollet and Freeborn stay `manual` until either a
  county-page entry or a safe way to tell Beacon app IDs apart lands.
- **A site waiting on its first recording has no adapter yet.** `render_walkthroughs` now
  names the adapter the recording will fill in instead of leaving the field empty, so the
  panel can show it and `validate.py` does not need a placeholder adapter file. Writing
  empty `labeled_lines` skeletons was the alternative and they fail validation for a good
  reason: labels come from the page, not from us.

## 2026-12-04 — MCRO's search is refused by the portal itself

Two CDP-driven Case Search submissions — one straight to `/CaseSearch`, one through the
home page link with 1.5–3.5 s pauses — both came back with MCRO's own block page:
`CASE SEARCH RESULTS — The requested URL was rejected. Please proceed to the next page
via this link to submit…`, no table rows, nothing to capture. Two consecutive blocks on
one portal is the circuit breaker in AGENTS.md §3, so no third attempt was made.

What the trace from the owner's own window shows is the same story from the other side:
5 steps ending on `/CaseSearch`, and its 94 "fields" are the search form's own controls
(87 county checkbox values, `Sounds Like = true`, `Enter Business Name = target
corporation`). Nothing on that page is a case record.

That trace is not a recording of MCRO; it is the query. So the capture stopped treating
editable controls as data (`recorder/recorder.js` now takes only values the page is
showing, i.e. read-only or disabled), Done on a search page is refused with the reason
written onto the page (so the panel shows it even when its own request is blocked), and
the refused trace was moved to `recordings/rejected/` with a note rather than ingested.
Verified in headless Chrome against a new fixture shaped like MCRO's Case Search
(`tests/fixtures/search_form.html`): zero pairs from the form, the results-page fixture
still captures its dl/table pairs (294 tests).

Also fixed in this stretch, each found by a real failure rather than a test: closing the
recording window used to reopen the portal (it restarted on every close and lost the
steps held in that tab) — it now quits; a Done whose request the page cannot deliver is
now read off the page (`__TAK_FINISH`) by a daemon-side poll, which is how MCRO's trace
got saved at all; and a refusal re-enables Done instead of leaving a dead button.

## 2026-12-04 — Scott is automated, and one sitting records several counties

Scott's 20:25Z trace ended on the datalet the parcel menu opens, so the pipeline could
grade it at last. Three things had to line up:

- **The search page and the record page are different county hosts.** The read ends on
  `publicaccess.scottcountymn.gov`; the recorder entry is `www2.co.scott.mn.us`.
  Promotion refuses evidence from an undeclared host, so `scott_tax` declares
  `evidence_hosts: [publicaccess.scottcountymn.gov]` and everything else is still
  refused.
- **The parcel id lives inside a label.** GCS prints `PARID: 275500460` beside
  `ROLL: REAL PROPERTY`, so the pipeline takes the id out of the label (and falls back
  to `pin=` in a menu's URL) instead of pairing it with the cell next to it.
- **The street field is `#piStreet`.** `\bstreet\b` never matched it, so the address
  came out as `2071` and the read had no `--parcel` at all (a navigate step keeps its
  URL under `url`, which `adapter_args` was not looking at).

Result: `scott_tax` is `automated` with 14 expectations from the live read — parcel,
owner, owner address, property address/city/acres/town/district, homestead, delinquent,
tax year `2026`, current-year tax `$348.00`, and the newest assessment row (2026: EMV
`149,400`, TMV `80,200`). Extraction is the datalet's own label text plus a `patterns`
sub-spec for the inline id; no selectors beyond the search form.

### Queue a sitting

`scripts/capture_daemon.py --site A --queue B,C` records them back to back:

- the first portal opens and starts recording as before;
- Done saves that county's trace, adds it to the session's saved list, closes the
  county's other tabs and navigates the same window to the next portal with that
  site's panel data (events, pages and fields reset);
- the panel header reads `Recorder · 2 of 3` and the button becomes
  **Done — save and continue**; the last Done writes `recordings/batch-<utc>.json`
  (one entry per trace plus `next_step`) and closes the app.

Checked with two local mock portals in headless Chrome: panel badge `1 of 2`, Done
saved trace one and named the next portal, the window moved to portal two with its own
panel (`window.__TAK_SITE.id = mock_two`) and no leftover events (trace two's only fill
was its own `pin`), and the second Done reported `complete` with both traces in the
batch file. 280 tests, `validate.py` clean, `build_coverage.py --check` clean.

### A session that ends without a trace is now readable

The first live queue (Dakota → Carver → MCRO) ended after the owner's Dakota lookup
with no trace saved, no error on stderr and exit code 0 — nothing in the log said
which request did it. So the daemon now prints one line per state-changing request:

```
request /done 200: site=dakota_tax recording=False fields=12 saved=1 next=Carver County error=-
request /done 200: site=dakota_tax recording=True fields=0 saved=0 next=- error=No result fields on this page
```

It also confirms **Quit without saving** before discarding a capture, because that
button is the only path that closes the app with `saved=[]`. The app is now started
with `setsid -f` so the recording outlives the shell that launched it.

Dakota's portal is an Esri Experience Builder app: its search suggestion and panels
are not reachable with `document.querySelectorAll` (the text is there, the elements are
not reachable from the document), and the tax-statement pages that open from it carry
only PDF links.

### Four refusals, then a window that would not close

The next sitting's log named the cause in four identical lines:

```
request /done 200: site=dakota_tax recording=True fields=0 saved=0 next=- error=No result fields …
request /cancel 200: site=dakota_tax recording=False …
```

The recorder captures from the page it is *attached* to, and Dakota's lookup opens tax
statement tabs, so Done was read from an empty PDF page while the parcel panel was on
screen. A headless probe of the real panel (type `12805 Morgan Ave S`, press Enter)
returns **37 fields** — `2026 Total Estimated Value (Payable 2027) 256,500`,
`Net Tax (Payable 2026) 2,608.00`, `Homestead Status FULL HOMESTEAD`, building details —
so the page was readable all along; the daemon was looking at the wrong tab.

Fix: the panel posts `{url, title, fields}` with Done and the daemon records *that*
page, so a side tab cannot swallow a finished recording. Closing the browser is now
wrapped so a failure there cannot keep the app open, which is the other half of
"it wouldn't quit".

## 2026-12-04 — recording and replay now follow a tab that opens

Scott's parcel menu opens the tax detail in a **new tab**. The recorder stayed pinned
to the results tab, so the 19:23Z re-record captured only the grid
(`Property ID`, `275500460`, `Select to View…`) and the tax page was never seen. The
guard refused it with the honest reason:

```
skipped scott_tax-20261204T192345Z.json: landing page has no parcel/tax labels
(Property ID, 275500460) — re-record from the parcel page
```

### What changed

- **Recorder follows popups (`capture_daemon.Session._target`).** A page target it
  has never attached to wins over the current one, whatever its host — Scott's
  datalet lives on `publicaccess.scottcountymn.gov`, not the search host. `poll()`
  drains the old tab (where the click lives) before switching, then injects the
  panel and recorder into the new tab.
- **Runner follows popups (`Chrome.follow_popup`).** After a click, fill, press or
  dismiss, a newly appeared page target becomes the attached page for the rest of
  the recipe; `followed_tab` records the URL it moved to.
- **Converter turns a URL-valued menu into a navigation.** GCS menus navigate by
  option value (`Datalet.aspx?UseSearch=no&pin=275500460`); assigning that to a
  `<select>` never goes anywhere. The option URL becomes a `navigate` step with the
  recorded parcel replaced by `{{parcel_id_stripped}}`.

### Verified

Headless session on the Scott portal, then a second target opened at the results
page: after two polls the recorder was attached to
`SearchPropertyInfo_Results.aspx?street=kestrel&houseno=2071`, the new tab was in the
page list, and `window.__TAK_RECORDER__` was present. 265 tests pass; Scott still
needs a re-record that ends on the tax tab.

## 2026-12-04 — Washington is automated, and the runner learned to type

Washington's recording captured the real ACCOUNT page (owner, mailing address,
parcel number, property address, taxing district, payment history), but the converted
recipe could not reach it: the converter started at the recorded
`Account.aspx?p=21.030.20.34.0083&a=5943` deep link and filled address fields that
sit behind a collapsed accordion, so the first live read died on
`selector not found: input[name="Situsstreetnumber"]`.

### What changed

- **`type` action (`cdp.type_text`).** Aumentum's PIN box is a masked Angular input
  (`tr-masked-text-input`) that only commits on keydown carrying a virtual key
  code. `fill()` left the field looking full while Search stayed disabled; real
  keystrokes fix it. The runner now types one key event per character.
- **`"row": "latest"` in `labeled_table`.** Payment history is a year grid
  (2026, 2026, 2025 …). `latest` picks the newest year by value, and only a bare
  year cell counts — the statements table above it has `2026 TAX STATEMENT` cells,
  which are documents, not years.
- **`tables` sub-spec on `labeled_lines`.** The account page prints its identifiers
  as `Parcel Number:` divs and its payments in a grid, so one extraction now reads
  both. `validate.py` accepts both additions.
- **Converter starts at the published entry URL.** `convert(..., entry_url=...)`
  (fed from `recorder_entry`) takes precedence over the recorded detail page, which
  is session-scoped and pinned to the landmark parcel.
- **Ingest is idempotent for an unchanged recording.** Re-ingesting the same trace
  hash keeps the adapter as it is, so the pipeline cannot undo a repaired recipe.
- **`process_recordings.py --refresh-baseline`.** Re-reads the portal, replaces the
  `live_checks` snapshot and skips ingest, for when extraction changed but the
  recording did not.

### Evidence

```
washington_tax · washington_tax-20261204T190705Z.json
  [ok] ingest: kept the verified adapter; refreshing the baseline only
  [ok] baseline: 8 expectation(s) from a live read: parcel_id, owner_name, owner_address,
       property_address, taxing_district, tax_year, last_payment_date, last_payment_amount
  [ok] verify: pass
  [ok] promote: recorded -> automated
  => automated
```

`live_checks.json` now holds `parcel_id 2103020340083`, `owner_name LOCK STERLING &
BETH DOHERTY`, both addresses, `taxing_district 7601 STILLWATER U-834-MSCWMO`,
`tax_year 2026`, `last_payment_date 10/14/26`, `last_payment_amount $2,031.00`, and
`verification.washington_tax` passes against `mn-washington.publicaccessnow.com`.
Total tax due is *not* claimed: the page says "No bills available at this time" and
the payment amounts are installments.

### Scott did not arrive

The only Scott trace on disk is still the 19:03Z one that stopped on the Recorded
Documents grid, which ingest refuses. No newer trace exists, so Scott stays
`needs_recording`; a redo has to run inside a Scott recording session, with the
parcel's Value/Tax tab on screen when Done is pressed.

## 2026-12-04 — one command now finishes a recording, and Anoka is automated

Saving a trace used to be step one of five hand-run scripts, with a hand-written
baseline in between. `scripts/process_recordings.py` is that whole chain, and it
promoted Anoka against the live portal on the first real run.

### `process_recordings.py`

`python3 scripts/process_recordings.py` finds the newest **usable** trace for every
county that is not `automated` (result fields, one fill, one click), then per county:

1. **ingest** — `ingest_recording.py` merges the recipe and sets `recorded`.
2. **baseline** — one live read through `runner.py`; the `live_checks` entry is built
   only from labels the adapter declares. An existing baseline is reused.
3. **verify** — `verify_live_adapters.py --only <adapter>` against that baseline.
4. **promote** — `promote_coverage.py` only on a pass; the verification evidence and
   `automated` come from the report, not from this script.
5. **coverage** — regenerated, then `validate.py` is the reviewer's last word.

Safety: automated counties are skipped (`--force` re-records one), traces from a
host that does not match the portal are refused, superseded traces are named, and a
failed verify deletes the baseline it just wrote so nothing unearned survives.
`--dry-run`, `--only`, `--headless` and `--timeout` are there for the same reason.

**Landing-page guard (found on Scott's first capture).** Scott's portal has a
Recorded Documents tab; a capture that clicks into it stops on deed rows
(`Document Number`, `A1209269`) and saves those as the result fields. That is real
data, but it is not a valuation/tax page, so `ingest_recording.py` now refuses a
tax-site trace whose labels contain nothing tax-like (`tax|value|market|valuation|
parcel|pid|owner|address|assess`) and `process_recordings.py` skips it with that
reason instead of failing on a missing search argument. The owner's Scott trace was
left in `recordings/` untouched and Scott stays `needs_recording`.

### Two adapter bugs the live run exposed

- **Placeholders.** Anoka's `#inpNumber` was recorded with `2100` and finished as
  `{{address}}`, so a live read would type the whole street address into a
  house-number box. `infer_placeholder` now maps `Address No.` / `House #` to
  `{{house_number}}` and a bare `Street` box to `{{street}}` (not `{{street_full}}`);
  the guard does not fire on a selector like `#...txtAddress`.
- **Extraction.** The datalet prints the parcel id as `PARID: 06-31-24-33-0108` in a
  heading and the owner as the `Name` row. `labeled_table` gained an `inline` plan
  (`{"parcel_id": {"inline": "PARID"}}`) so a table adapter can read that heading;
  `validate.py` accepts it. Anoka now extracts parcel id, owner, owner address,
  property address, class and tax year. Tax totals live behind the Tax Summary tab,
  which no recording covered, so they are deliberately not claimed.

### Evidence

Anoka, `recordings/anoka_tax-20261204T183348Z.json`:

```
anoka_tax · anoka_tax-20261204T183348Z.json
  [ok] ingest: recorded -> recorded; adapter packs/mn/rpa/adapters/anoka_tax.json
  [ok] baseline: 6 expectation(s) from a live read: parcel_id, owner_name, …
  [ok] verify: pass
  [ok] promote: recorded -> automated
  => automated
```

`live_checks.json` now carries `checks[anoka_tax]` and
`verification.anoka_tax` (pass, `checked_host` `prtpublicweb.co.anoka.mn.us`,
labels present, 6 fields) and `coverage.json` says `automated`. Re-running the same
command prints "nothing waiting" and lists the superseded traces; `--force` re-ran
the verify and promoted again at 18:59Z. 242 tests pass, `build_coverage.py --check`
and `validate.py` are clean.

## 2026-12-04 — the recorder is one window, and Anoka's capture is in

The owner ran the Anoka lookup and then asked for the two things that made the
recorder slow: a second window with instructions, and a Start button to press.

### What changed

- **Panel docks inside the portal page.** `recorder/recorder.js` mounts a shadow-DOM
  sidebar (`#__tak-panel-host`) on the right of every page: portal name, landmark,
  numbered steps, the notes, live action/page/field counters, **Done** and Quit.
  It re-mounts after each navigation because it rides the same init script the
  recorder already used.
- **Auto-start.** `serve(start_site=...)` starts a `Session` as soon as the app binds
  port 8766, so opening the app opens the portal and begins recording. No Start press.
- **Done closes the app.** `/done` answers the panel, then `stop_app()` writes nothing
  more, closes Chrome (`Browser.close` when the Chrome was reused from an earlier run,
  `terminate()` when this run spawned it) and shuts the server down.
- **A search page cannot be saved.** Zero result fields returns an error, keeps
  recording and leaves no file, instead of writing a trace no adapter can use.
- **CORS + port injection.** The panel runs on the county's origin, so it posts to
  `window.__TAK_DAEMON` (injected with the UI port) and the daemon answers with
  `Access-Control-Allow-Origin` and handles `OPTIONS`.
- **Panel clicks never become steps.** `fromPanel()` walks the composed path, because
  shadow DOM retargets those events to the host element.
- `--url` points the app at a mock page (tests); `--panel` still opens the status page
  at `127.0.0.1:8766` for diagnostics.

### Follow-up from the owner's first look

- **The sidebar covered the page.** It now reserves `324px` on `document.documentElement`
  (`setReserved`), so the portal reflows beside it. Verified in the owner's own window on
  Scott's search page: content right edge `845` = panel left edge `845`, zero controls
  under the panel. Hiding the panel releases the space again.
- **The landmarks were buildings, not homes.** County government centers are not
  residential parcels, so the pending portals now point at real single-family
  addresses from current public listings: Scott `2071 Kestrel Dr, Shakopee`,
  Washington `314 Stillwater Ave W, Stillwater`, Dakota `12805 Morgan Ave S,
  Burnsville`, Carver `1952 Park Ridge Ct, Chaska`. Scott and Washington step text
  changed to "search the landmark address" so the instruction matches the landmark.
- **Restart hygiene.** A reused window kept the previous session's injected panel
  (old landmark, no reserved space), because `start()` only navigated when the URL
  differed. It now always navigates, which is what re-runs the init script. A second
  launch on a busy port now says so instead of printing a traceback.

### How it was verified

A mock county portal on `127.0.0.1:8897` with an isolated Chrome (debug port 9333,
`/tmp` profile, so the owner's window and traces were untouched), driven over CDP:
auto-start without pressing Start; panel docked with 5 steps and the landmark; the
typed parcel counted as 1 action; panel present after navigating to the results page
with the live counter reading 5 fields; pressing the panel's Done wrote
`recordings/ramsey_tax-<utc>.json` (2 steps: `fill`, `click`; 5 fields), closed the
Chrome and exited the daemon. The test trace was then deleted; `recordings/` still
holds only the owner's files. Re-run after the layout fix with a right-aligned
search row: `margin=324px`, content right `845` = panel left `845`, `0` overlapping
controls, the right-aligned Search button clicked normally, and Done again wrote a
trace (`fill`, `click`; 4 fields) and closed the app.

### Anoka's capture

`recordings/anoka_tax-20261204T183348Z.json` (5 steps, 2 fills, 3 clicks, 39 result
fields) was ingested: `anoka_tax` went `needs_recording -> recorded` with adapters
merged (`tax_year`, `property_address`, `property_type`, `owner_name`).
`build_coverage.py` and `validate.py` run clean. It is `recipe_unverified` until a
human confirms the values in a browser, which is why it is not in `live_checks.json`
(the file's own rule forbids listing an unverified adapter).

## 2026-12-04 — the issue relay exists, and the todo says who is blocking what

The todo board still listed P1-1 as "not started by design" and carried a stale
item that the machinery had already satisfied. Both were resolved: one with code
plus tests, one with evidence.

### P1-1a: the portal-issue relay (`worker/`)

`scripts/scrub_and_report.py` already scrubs locally and can POST, but there was no
second gate. The worker is small, dependency-free and tested without an account:

- **Whitelist** — the seven documented fields, everything else dropped before it can
  be logged (not echoed back, not truncated: dropped).
- **8 KB cap** — checked on the declared length, the raw body, and the sanitized
  JSON.
- **Two-pass PII scrub** — pass one redacts SSN/email/phone/account/address/parcel
  id/DOB/blob; pass two refuses to send a payload that still matches any of those
  shapes, so a bug in pass one fails closed instead of leaking.
- **Rate limit** — 10/hour per client. KV when `RATE_KV` is bound, in-memory
  per isolate otherwise, and the README says exactly that instead of claiming a
  guarantee it does not have.
- **Token handling** — the GitHub PAT is a worker secret read from `env`; the tests
  assert it appears in the Authorization header and never in the issue body.

Verified with `node --test` (15 tests: health, CORS, method guard, whitelist,
redaction, both caps, invalid JSON, array body, required-field defaults, the
rate-limit boundary, 503 when unconfigured, 502 when GitHub refuses, and that the
issue text never claims a title search). `tests/test_issue_worker.py` runs that
suite from the Python suite and compares the worker's whitelist and cap against
`scrub_and_report.py` **at runtime**, so the two cannot drift.

Deployment stays with the owner (`cd worker && npx wrangler deploy` + two secrets +
`diagnostics.issue_worker_url`); the README says why local work cannot substitute.

### P0-0c closed as already true

A baseline is written by `promote_coverage.py` in the same commit that flips the
status, and `validate.py` refuses an `automated` site without a matching passing
baseline. The 2026-12-04 multi-portal run left all three promoted sites carrying the
same report hash, which is the evidence the item asked for.

### The todo is now decidable

Every unchecked item carries either a shipped date or an **owner-blocked** label
with the one human step that unblocks it and why nothing local can stand in:
recordings (P0-2…P0-9, P2-1, P2-3, P2-4), the worker deploy (P1-1b), the CI-live
policy call (P0-0b), the walkthrough (P1-5), the domain source (P2-2), the Pages
source setting (P1-6), a Windows host (P2-6) and the stray-export deletion.

---

## 2026-12-04 (later) — every baselined portal re-verified after the shared-code change

The previous turn changed code under every adapter (a new `labeled_table`
extraction, the verifier's county gate, promotion/ingest county syncing) and only
re-ran Ramsey. Hennepin and MNSOS were therefore claims about code that no longer
existed in the form that produced them.

### What was run

`scripts/verify_live_adapters.py --headed --report …` across **all four** checks in
one pass: `hennepin_tax` (parcel), `hennepin_tax_due`, `mnsos_entities`,
`ramsey_tax`. Each check gets its own temporary Chrome profile, so every portal was
driven cold — no cookie, no accepted terms, no cached session.

**4 passed, 0 drifted, 0 failed, 0 stuck**, twice in a row. No adapter, ingest or
comparison needed repair: the new extractor only added a strategy, and no other
adapter uses it. That is the answer to "may the others disagree now" — they do not.

### Provenance refreshed, not hand-edited

Both runs were promoted (`promote_coverage.py --report …`), so the committed
baselines now come from the second full run rather than from a 2026-12-04 morning
session: `hennepin_tax` (covering both Hennepin adapters), `mnsos_entities` and
`ramsey_tax` each carry `verified_utc` from that run, `checked_host`, the labels
read, and the report's SHA-256. `validate.py` re-checks that the site's
`verified_utc` equals the baseline's.

### Docs now show the evidence date

`packs/mn/COVERAGE.md` gained a **Verified live** column generated from
`site.verified_utc` (the promotion timestamp), so the date next to a portal is a
live-run fact rather than a hand-typed claim. TODO carries the per-check table
(host, landmark, what each proves) and HISTORY records the run. Dates were also
corrected to the actual UTC evidence day (2026-12-04), which the timestamps in
`live_checks.json` confirm.

### Still owner-only

Anoka, Scott, Washington, Dakota, Carver and MCRO have no capture. Their recipes
stay `needs_recording` and the verifier refuses them until a recorded session
exists (by design: a pass against an unrecorded adapter would prove nothing).

---

## 2026-12-04 (earlier) — Ramsey is live-verified, and the extractor had to change

The recorded Ramsey adapter was `recorded` but not usable: it mapped owner, tax
year, total tax and market value to *page-text* labels (`Owner:`, `Total Tax`,
`Tax Year`, `Torrens`) that Beacon does not print. Ingest reported those labels as
unmapped for a reason — they are not on the page.

### What the live page actually is

Driven over CDP on landmark parcel 062822130220, the property-tax page has no
`Label: value` text for the tax figures at all:

- the parcel panel is a two-cell table (`Parcel ID | 062822130220`, `Owner |
  Ramsey County | <mailing address>`), so text extraction returned the owner with
  its mailing address glued on;
- the tax grid (`#ctlBodyPane_ctl05_ctl01_grdTaxation`) has year headers
  `2026 Payable … 2022 Payable` and rows `Estimated Market Value`, `Taxable Market
  Value`, `Total Taxes`, `Outstanding Balance`, with a leading `+`/`=` decorator
  cell;
- **nothing on the page says Abstract or Torrens.**

### What changed

- **New `labeled_table` extract strategy** in `runner.py`: reads fields by row
  label and, for grid rows, by the newest year column above the row. Pure parsing
  (`labeled_table()`) is unit-tested against the live shapes, including the
  decorator cell and the payment-history table whose rows also start with a year.
- **Ramsey adapter rewritten**: steps are the recorded ones (search by parcel →
  open the result), extraction is six table fields — `parcel_id`,
  `property_address`, `owner_name`, `tax_year`, `total_tax`, `assessed_value`.
  `land_system` is documented as intentionally dropped, with the reason, instead of
  pointing at a label that does not exist.
- **Verifier gate corrected.** It refused every `recipe_unverified` county, which
  made promotion impossible by construction: the county keeps that tier until the
  run it is supposed to allow. It now refuses only counties with **no recorded
  session** (`recorded_adapters()` reads coverage.json).
- **Promotion carries the county.** Flipping a site to `automated` left
  `coverage.counties` and `counties.json` at `recipe_unverified`, so the generated
  page and `COVERAGE.md` still advertised a recording need. `promote_coverage.py`
  now syncs the county row and runner tier on both promotion and demotion, and
  ingest syncs the row to `recorded`.
- **Merge stopped mixing schemas.** Re-ingesting a trace into a table-based
  adapter injected `extract.labels` beside `fields`; it now leaves a non-
  `labeled_lines` extract untouched.

### Evidence

- `scripts/verify_live_adapters.py --only ramsey_tax --headed --report …` on a cold
  Chrome profile: PASS on all six expectations (`parcel_id` digits, address
  contains, owner equals `Ramsey County`, tax year `2026`, total tax `$41,205.88`,
  estimated market value `$39,747,200`), report exit 0.
- `promote_coverage.py --report …`: `promoted ramsey_tax: recorded -> automated`,
  baseline written with `checked_host: beacon.schneidercorp.com`, all six labels
  present, `report_sha256` provenance; `validate.py` and `build_coverage.py
  --check` clean afterwards.
- Suite: 211 tests. The old "never contact a recipe_unverified county" test was
  replaced by the evidence rule, since it asserted the bug.

---

## 2026-12-04 (earlier still) — the recorder is a desktop app, not an extension

The owner tried the extension once and it failed for reasons that were structural, not
cosmetic: the content script loads after the portal tab, so the first page is never
instrumented; the panel's Start needs the portal to be the active tab; and events died
on navigation. Rather than harden that, the capture moved into a local app.

### What replaced it

- **`scripts/capture_daemon.py`** (stdlib only) serves the instructions UI on
  `127.0.0.1:8766` and drives a *visible* Chrome over CDP on port 9224. It launches
  Chrome itself with the gitignored `browser-profile/`, opens the site's entry URL, and
  injects `recorder/recorder.js` with `Page.addScriptToEvaluateOnNewDocument`, so every
  navigation is instrumented before any script on the page runs. No extension, no
  install step, no "load unpacked".
- **`recorder/recorder.js`** records inputs, clicks and `change` events with a stable
  selector, and keeps them in the tab's `sessionStorage`. That is the fix for the
  nav-loss bug: the search page fills, the results page reads, and the steps survive.
- **`recorder/index.html`** is the panel: the per-site steps and landmark on the left,
  live event/page/field counters, and Start / Done / Cancel. It shows the counters so a
  zero-field capture announces itself instead of looking like a success — the exact
  failure mode that cost the first Ramsey attempt.
- **`recorder-app/`** is a Tauri v2 shell (no tray, no global shortcuts, so no `libxdo`)
  that finds the kit, starts the daemon, waits for the port, and shows the panel in a
  native window.

### How it was checked

- Mock portal (`/tmp/tak-mock`, TH/TD label rows like Beacon): 4 events, 3 steps, 4
  fields, recipe written — end to end through `Session`, and separately through the
  HTTP endpoints.
- **Real Ramsey lookup** (`beacon.schneidercorp.com`, landmark parcel 062822130220):
  4 events, 3 steps, **20 result fields**, recipe at
  `recordings/ramsey_tax-<utc>.json`. `ingest_recording.py` flipped the county
  `needs_recording → recorded`, mapped parcel id / address / owner / tax year / total
  tax / assessed value / land system, and listed the 17 labels it did not map.
- Two bugs found and fixed during that run: the CDP page object has to stay on one
  connection for the session (a fresh connection got a page without the init script),
  and **`Page.addScriptToEvaluateOnNewDocument` is silently ignored unless
  `Page.enable` was called first on Chrome 158** — the registration returns an
  identifier and never runs. Both are why earlier runs reported 0 steps.

### Still true

`recorded` is not `automated`. Ramsey needs `scripts/verify_live_adapters.py` against a
`live_checks.json` baseline before any label changes, and the other six portals still
need their one recording each.

---

## 2026-12-05 — one-prompt install, minimal page

The owner's read: the page had too many tags and too much text, and the install
flow was wrong. Downloading a ZIP by hand then opening a folder is three steps for
the user; the agent can do the download itself.

### What changed

- **The page is one screen and one action.** Removed the primary nav, the CTA pair,
  the five badges, the six "what it does" cards, the five-item guardrails list and
  the eight-question FAQ. What remains: a one-line promise, the honest disclaimer,
  the single setup prompt with its copy button, the generated coverage table, and
  the footer credit. `index.html` went from ~35 KB to ~16 KB with three sections.
- **`llms.txt` and the README now describe the same one-prompt install** so the AI
  summaries and the docs do not disagree with the page.
- **Structured data trimmed to match the page.** `WebSite`, `Person` and
  `SoftwareApplication` remain; the `FAQPage` and `HowTo` nodes were removed because
  the page no longer shows that content, and hidden-content markup is exactly the
  kind of thing the page should not claim. `downloadUrl` now points at the release.

### The install flow

The single prompt tells the agent to download the latest release zip from
`https://github.com/Spuds0588/Title-Agent-Kit/releases/latest`, unzip it to
`~/TitleAgentKit`, then run `skills/onboard-shop/SKILL.md`. The page no longer
mentions "Code -> Download ZIP" and no longer asks the user to unzip anything.

### Guided recordings: the panel, the data behind it, and the launcher

The recorder recorded but nothing told the owner what to click. Three pieces close
that:

- **`extension/walkthroughs.json`** is generated by `scripts/build_coverage.py` from
  `packs/mn/coverage.json` — one entry per site with the entry URL, the zero-PII
  landmark, the steps and the adapter that recording will fill in. It is a fourth
  generated output, so `--check` (CI and the suite) fails if the panel drifts from the
  coverage data.
- **`extension/guide.html` + `guide.js`** are a Chrome side panel: a portal picker,
  the numbered steps with per-site checkboxes, the landmark with a copy button, and
  recorder controls (start / stop-and-capture / clear / download / copy send-back
  note). It reuses the popup's message protocol and refuses to start when the active
  tab is not that portal's host. When a stop captures zero result fields it says so
  instead of pretending the recording worked.
- **`scripts/open_guide.py`** launches headed Chrome against `browser-profile/` (never
  the owner's daily profile) with the extension and prints the plan.

**Chrome 158 refused the extension twice, in different ways.** `--load-extension` is
ignored on branded Chrome builds, and `--disable-features=DisableLoadExtensionCommandLineSwitch`
did not bring it back (the browser started, the extension never appeared, and the
launcher's own check said so instead of declaring success). The supported path is CDP
`Extensions.loadUnpacked` with `--enable-unsafe-extension-debugging`; the launcher now
falls back to it and verifies the service worker target exists before claiming the
extension loaded. Also learned: a browser started from a tool-spawned shell dies with
that shell unless the launcher is detached with `setsid`.

### The archive, constrained to the kit

`v1.0.0` shipped `chat-architectural-review-…-2026-12-04-0934.md` at its root: `git
archive` publishes the whole tracked tree, and the workflow only checked for a few
known-private paths, so a committed scratch file reached users. Fixed without deleting
anything from the repo:

- **`.gitattributes`** marks `.github/`, `.gitignore`, `.gitattributes`, `tests/`, the
  Pages-only files (`llms.txt`, `robots.txt`, `sitemap.xml`, `defect_builder.html`) and
  `chat-*.md` as `export-ignore`. `index.html` deliberately still ships, because
  `build_coverage.py` and `promote_coverage.py` render its table — dropping it would
  break the promotion flow inside the kit.
- **`scripts/check_release_archive.py`** replaces the ad-hoc check with an allowlist:
  every top-level entry must be an intended kit file, every required file must exist,
  and private or scratch patterns (`orders/`, `config/workspace.local.json`, `.github/`,
  `chat-*.md`, `__pycache__`, `.DS_Store`) fail anywhere in the tree. Run against the
  old asset it reports eight stray top-level entries; against the new one, none.
- **`tests/test_release_archive.py`** covers the gate itself (stray root file, unknown
  directory, private path, missing requirement) and builds the real `git archive` to
  assert the archive a release would publish is exactly the intended file list.
- **The first anchoring attempt broke the kit, and the kit said so.**
  `defect_builder.html export-ignore` is unanchored, so it also removed
  `templates/defect_builder.html`; extracting the republished zip and running
  `validate.py` reported `missing required file: templates/defect_builder.html`. Every
  root-only pattern now starts with `/`, the gate requires the files `validate.py`
  checks for, and the archive test extracts the zip and runs the validator, so the
  release cannot regress this way. `v1.0.0` was re-pointed twice within the hour (both
  times with zero downloads) and its asset rebuilt; the final asset is 187,913 bytes
  and 84 files.

### The release gap, closed

That copy pointed at `releases/latest`, which did not exist: the API returned an empty
array for both releases and tags, so the install path was a 404 dressed up as a
feature.

- **`.github/workflows/release.yml`** builds `Title-Agent-Kit.zip` with
  `git archive --prefix=''` on every `v*` tag (and on demand), refuses to publish if
  `AGENTS.md`, `skills/onboard-shop/SKILL.md` or the other essentials are not at the
  archive root, refuses if `orders/` or `config/workspace.local.json` slipped in, then
  creates or updates the release with the asset attached.
- **The first version of that workflow never ran.** The multi-line release notes were
  indented at column 0 inside a `run: |` block, so GitHub registered the file as
  `.github/workflows/release.yml` (path as name) and every push produced a zero-second
  failure. PyYAML reproduced it locally (`could not find expected ':'` at line 66); the
  notes now come from a heredoc inside the block, and the YAML is parsed before pushing.
- **`v1.0.0` is published** with a 239,734-byte asset, and the install copy everywhere
  names the deterministic URL
  `https://github.com/Spuds0588/Title-Agent-Kit/releases/latest/download/Title-Agent-Kit.zip`
  instead of asking an agent to discover a filename.

### Verified

- 12 page tests pass, including two new ones: the prompt contains the release URL and
  there are no manual-download instructions, and the page stays minimal (no
  `<details>`, fewer than four sections, under 30 KB).
- `build_coverage.py --check` clean after regenerating the table into the new page;
  `validate.py` clean; full suite green.

---

## 2026-12-05 (earlier) — `automated` became evidence

Coverage was reproducible up to a point: `needs_recording -> recorded` came from a
trace, but `recorded -> automated` was a hand edit. The claim that mattered most was
the only one the tooling could not grant — or take back.

### What shipped

- **`scripts/promote_coverage.py`** reads a `verify_live_adapters.py --report` run and
  requires, per adapter, a `pass` status, the site's own host in the result URL, at
  least one extracted field, every adapter label present (minus fields the baseline
  marks legitimately absent), and a timestamp inside `--max-age-days` (default 30).
- It writes `packs/mn/rpa/live_checks.json` -> `verification.<site>`: checked host,
  entry URL, landmark, `landmark_present`, labels read, per-adapter result, the
  report's SHA-256 and checked time. Only then does it flip `recorded -> automated`,
  and it regenerates the page and docs in the same step so the claim appears
  everywhere or nowhere.
- **Revocation is the same command.** A failing, stuck or mismatched run on a site
  that is already `automated` sets it back to `recorded`, clears `verified_utc` and
  records the failure reason in the baseline.
- **`validate.py`** fails when an `automated` site has no baseline, when the result
  is not `pass`, when `verified_utc` or the host disagrees with the data file, when an
  adapter has no passing record, or when a passing baseline sits on a site still
  marked `recorded`. Ingest is untouched and still cannot promote.
- **The synthetic fixture left the committed data.** `packs/mn/coverage.json` now has
  an empty `fixtures` array; the fixture is `tests/fixtures/coverage_synthetic.json`
  and is injected into temp copies, so "no synthetic site in committed data" is a
  literal fact rather than a rendering convention.

### Proven with real runs, not stand-ins

The two shipped `automated` sites were verified again from this machine:
Hennepin headless (exit 0, `2026-12-04T17:12:13Z`, both `hennepin_tax` and
`hennepin_tax_due` passing) and MNSOS headed as its adapter requires (exit 0,
`2026-12-04T17:12:48Z`). Those two reports are what the baselines now record.

Two real problems surfaced while doing it:

- **MNSOS was pointed at the wrong host.** `coverage.json` said
  `mblsportal.sos.mn.us`; the adapter and the live portal are `.mn.gov`. Promotion
  refused the evidence and **demoted** the site — exactly the behaviour wanted — so the
  data was corrected and the site re-promoted from the same run. The public row is
  unchanged; only `packs/mn/COVERAGE.md` now carries the right URL.
- **Promotion rendered one status behind.** It generated the page before persisting
  the new status, so `--check` reported drift immediately afterwards. The order is
  now: write status and baseline, then render.

### Verified

- 149 tests pass (16 new in `tests/test_promotion.py`), `validate.py` OK on the
  committed data, `build_coverage.py --check` clean.
- The synthetic site walked `needs_recording -> recorded` (ingest) `-> automated`
  (promotion with a synthetic report) in a temp copy, rendered as `Automated`, then
  was demoted by a failing run and rendered as `Recorded`; every reject case left the
  temp data byte-identical.
- `index.html` is unchanged by this work — no real status moved — and the live page
  still matches the data file.

---

## 2026-12-05 (earlier) — coverage became a pipeline

The coverage table was hand-written prose that would rot the moment a recording
landed: one set of claims in the HTML table, another in the README, and a TODO table
that disagreed with both about what "recorded" even meant. A new recording meant
editing three places by hand, and nothing failed if you forgot one.

### What shipped

- **`packs/mn/coverage.json`** — the single source of truth. All 87 counties (status,
  site id, lookup hint) plus 9 portal sites (status, recorder entry, landmark,
  adapters, notes, per-site guide steps). Statuses are outcomes: `automated` (live
  verifier passed), `recorded` (trace ingested, adapter written, not yet verified),
  `needs_recording` (mapped, waiting on one capture), `manual`.
- **`scripts/build_coverage.py`** — generates the coverage rows inside `index.html`
  (between markers), `packs/mn/COVERAGE.md` and `extension/RECORDING_GUIDE.md`.
  `--check` exits 1 on drift and runs in CI and the test suite, so the page, the doc
  and the guide cannot disagree with the data.
- **`scripts/ingest_recording.py`** — one command from a dropped trace to registered
  coverage: validates the trace, writes the adapter through the existing converter,
  sets the site to `recorded`, and records the trace name and SHA-256. It updates
  `counties.json` only when the site belongs to a county.
- **`scripts/validate.py`** now cross-checks the data file against `counties.json`
  tiers (`recorded` and `needs_recording` both imply `recipe_unverified`), that every
  county is listed exactly once, that hosts are unique, and that a `needs_recording`
  site has guide steps.
- **`extension/RECORDING_GUIDE.md`** — the kit the owner actually needs: per-site
  steps, entry URL, landmark, a good-vs-bad trace table, and what to send back.

### Proven, not asserted

- The synthetic fixture (`tests/fixtures/trace_synthetic_county.json`, on
  `example.gov`, labelled SYNTHETIC in its own note) was ingested into a temporary
  copy of the kit: the site moved `needs_recording -> recorded`, the adapter landed
  with `verified_utc: null`, and the regenerated page row flipped to the `Recorded`
  pill — never to `Automated`.
- Rejected variants, each exiting `2` with the field named and leaving the data file
  byte-identical: unknown portal host, empty `page_fields`, empty `steps`, no `fill`,
  an action the runner cannot replay, an SSN in a value, an unredacted sensitive
  label, unparseable JSON, and a newer `schema_version`.
- The committed page, doc and guide contain no fixture and no `example.gov`; a test
  asserts that, and the fixture also requires `--allow-synthetic`, so a real ingest
  cannot use it by accident.
- Regeneration is stable: `--check` passes twice in a row with identical output, and
  `tests/test_coverage_pipeline.py` compares the committed files with a fresh render.
- 132 tests pass, `validate.py` OK, and the live page's table is byte-identical to
  what the data file generates.

### Judgment calls

- **Fixtures are not counties.** The synthetic entry lives in a separate `fixtures`
  array, not in `counties`, so the 87-county math cannot quietly include it and no
  status total counts it as coverage.
- **`recorded` is not `automated`.** Ingest deliberately cannot promote a site: only
  `scripts/verify_live_adapters.py` against the live portal can, which keeps the
  page's honesty rule intact.
- **The existing table design was kept.** The generator emits the same three-column
  rows and pills, adding one `.pill-recorded` style; the wording for manual counties
  and for sites awaiting a recording is unchanged.

---

## 2026-12-05 (later still) — public landing page for GitHub Pages

The repo could be found on GitHub but not *understood* in thirty seconds: the
README leads with an autonomy caveat, and the only published URL was the Defect
Builder. Pages is enabled on `main`, so the root now serves a page for title agents
and agency owners rather than a tool.

### What shipped

- **`index.html`** — one self-contained page, no external scripts, fonts or
  images (an inline SVG mark only). Structure: what it does in plain English,
  setup front and centre as three steps with the copy-paste prompt and a copy
  button, an honest coverage table (Hennepin and MNSOS automated; six metro
  counties and MCRO need one two-minute recording; 80 counties manual), a
  "what it will never do" guardrail list, an eight-question FAQ built from
  `<details>` so it works without JavaScript, and the disclaimer in plain words.
- **Credit** — footer: "Built and maintained by Corey Burns" with LinkedIn and
  GitHub links; metadata: `author`/`creator`/`publisher`, `rel="me author"`, and a
  JSON-LD `Person` node (`@id` referenced by the app's `author`, `creator` and
  `maintainer`) carrying `sameAs` for LinkedIn and GitHub.
- **AEO files** — `llms.txt` (project summary, setup, coverage, limits, author and
  a section telling assistants how to describe the project honestly),
  `robots.txt`, and `sitemap.xml` with the two published URLs.
- **SEO/AEO metadata** — title, description, canonical, Open Graph and Twitter
  cards, robots directives, `theme-color`, plus a JSON-LD `@graph` with
  `SoftwareApplication` (free `Offer`, `featureList`, `audience`), `HowTo` for the
  three setup steps, `FAQPage` mirroring the visible answers, `WebSite`, `Person`.

### Pages wiring changed, old links kept working

The workflow previously published the Defect Builder *as* the site root. The root
is now the landing page and the builder moved to `/defect_builder.html`, so
`email.defect_builder_url` changed in `config/workspace.default.json`. Installs
configured with the old root URL would have opened the marketing page instead of
their draft, so the landing page forwards any `#<payload>` hash longer than 40
characters to `defect_builder.html` with the hash intact. The workflow assembles
`_site` from `index.html`, `templates/defect_builder.html`, `vendor/maillayer.js`,
`llms.txt`, `robots.txt` and `sitemap.xml`, and fails the build if the builder
cannot find its composer or the landing page loses its builder link or credit.

### Deployment reality, discovered by checking instead of assuming

The deploy job reported success, and `/` served the new landing page — which would
have been enough to claim done. Probing the live site said otherwise:
`/defect_builder.html` was **404**, while `/README.md` and `/AGENTS.md` returned
200. That is the signature of Pages serving the **branch root** (the older
"deploy from a branch" mode), not this repo's `_site` artifact: the whole
repository is mirrored, and files that only exist in the assembled `_site` are not
there. `api.github.com/repos/.../deployments` confirmed deployments for both
`main` commits, and the branch build is what answers requests.

Fix that works in both modes without duplicating the builder: a root
`defect_builder.html` bridge that forwards to `templates/defect_builder.html` with
the `#payload` hash intact. Under branch mode that is a real page forwarding to a
real builder; the builder already resolves `../vendor/maillayer.js`, so its
composer loads from `/vendor/maillayer.js` (200). Under artifact mode the
workflow publishes the real builder at `/defect_builder.html` and the bridge is
never uploaded. `TODO.md` records the cleaner long-term setting (switch Pages
source to GitHub Actions) as an owner decision, because branch mode also publishes
`tests/`, `skills/` and the config schema — harmless for a public repo, but noise.

### CI was red before this work, and is now green

The `ci` workflow failed on "Disclaimer survives in every skill" for this commit
**and for the two commits before it**. `skills/onboard-shop/SKILL.md` and
`packs/_template/PACK.md` were the only content files missing the mandatory notice;
both now carry it verbatim rather than the guard being relaxed, and
`tests/test_disclaimers.py` (3 tests) runs the same rule locally so it fails before a push.

### Verified

- Live site (branch deployment): `/` = landing page with 6 LinkedIn references and
  9 GitHub references, `/llms.txt` served with the author line, `/robots.txt` and
  `/sitemap.xml` 200, canonical URL correct, and `/defect_builder.html` now 200 and
  forwarding to the builder.
- CI and the Pages build are green on `42e6843` and the follow-up commit.
- 110 tests pass (10 new in `tests/test_site.py`: JSON-LD parses and credits the
author, required meta, single `h1`, footer credit and both links, no dead
anchors, no third-party scripts or fonts, `llms.txt` content, Pages workflow
wiring, the root→template builder bridge, the published builder URL in the
default config, and legacy hash forwarding).
- `scripts/validate.py` OK; inline script passes `node --check`; the Pages build
  was simulated locally and every published path returned 200
  (`/`, `/defect_builder.html`, `/llms.txt`, `/robots.txt`, `/sitemap.xml`,
  `/vendor/maillayer.js`).

## 2026-12-05 (later) — the capture path now runs for real, and the verifier is tested

The previous session added results-page capture to the recorder and admitted it had
never executed: syntax-checked only. That gap is closed, not deferred.

### The capture runs in a real browser under test

`tests/test_capture_page_fields.py` injects `extension/content.js` **verbatim** into
headless Chrome (via the kit's own `cdp.py`), over a fixture that mirrors a county
results page, and calls the function the script exposes. There is no copy of the
logic in the test: if the shipped capture breaks, the test fails.

Nine assertions cover `dl`/`dt`/`dd` pairs, table body rows, `label[for]` inputs,
colon-separated "Label:" lines, duplicate labels (first value wins), empty values
(not exported), the 250-pair bound, and redaction.

Two behaviours were fixed while writing it, because building the harness made them
obvious to check — the test passed on its first execution, so it is a regression
guard rather than a discovery:

1. **Header rows produced junk.** `<th>Business Name</th><th>Status</th>` was
exported as a label/value pair. A row whose first cell is `<th>` is now skipped.
2. **Nothing redacted identifiers.** A `Taxpayer ID` of `123-45-6789` and a
`Loan Number` went straight into the export. Capture now redacts values shaped like
an SSN and values under labels matching SSN / date of birth / account number /
loan number / driver's license, replacing them with `[redacted]` and keeping the
label so the field is still visible.

Honest limit: the popup→background wiring (`tak:capture-fields` → `page_fields` in
the export) is still click-untested. One real recording confirms it (`TODO.md`
P0-11).

### The verifier's decision logic is now unit-tested

`tests/test_verify_live_adapters.py` covers what previously only ran against live
government portals: every `compare` mode (`equals`, `contains`, `digits`, `money`,
`money_any`, `absent`, `regex`, unknown), block-page detection, refused-connection
detection, and `baseline_suggestion` (only failed expectations, 120-char bound).
It also asserts invariants on the committed baselines: unique ids, every referenced
adapter file exists, every check has args + a landmark + at least one expectation,
and **no baseline may name a `recipe_unverified` county**.

### Also finished (no owner needed)

- **P2-8** `extension/manifest.iframe.json` — an `all_frames: true` variant for
  portals that embed their search in a frame, instead of telling people to hand-edit
  the manifest.
- **P0-10** `packs/mn/PACK.md` §3 no longer implies the city list is authoritative:
  raise `MUNICIPAL_ASSESSMENT_CHECK_REQUIRED` for any incorporated city; the list
  is a work-sorting aid. No city data was invented.
- **P1-3** `skills/defect-outreach/SKILL.md` gained a worked Gmail-MCP draft example,
  including the "MCP call failed, fall back to the builder link" rule.
- `extension/README.md` documents stop-on-results capture, redaction, the converter,
  and the iframe variant.

### Verified

- 97 tests pass in ~3.2 s (one opt-in live test skipped), `scripts/validate.py` OK,
  `node --check` clean on all extension JS and JSON parses.
- Fresh clone of the pushed commit re-runs the suite green.
- No adapter promoted, no county tier changed, `live_checks.json` untouched, no
  network calls to `recipe_unverified` counties.

## 2026-12-05 — recording→adapter converter, results-page capture, per-record diffs

Every remaining portal is blocked on one recorded session, so this session attacked
the cost of *using* a recording. Before: a human exported JSON from the extension
and hand-wrote adapter steps and labels. Now: one command.

### Built

- **`packs/mn/rpa/recording_converter.py`** (+ `scripts/recording_to_adapter.py`
  shim, beside the runner it feeds): turns a recorder export into an adapter.
  - Recorded landmark values become `{{address}}`, `{{parcel_id}}`,
    `{{parcel_id_stripped}}`, `{{entity}}`, name-part placeholders — chosen from
    the field's label/name/selector, never from the value beyond "has digits only".
  - A value it cannot map is kept verbatim **and reported as an ISSUE**, so nobody
    ships an adapter with a landmark address baked in.
  - Agreement/cookie dialogs (`Agree`, `Accept`, `Close`) become optional `dismiss`
    steps, which is what Ramsey, Anoka and Washington each needed.
  - Duplicate click events (the browser fires twice) collapse to one step, and a
    trailing `wait` lets asynchronous result pages paint.
  - Extraction labels are mapped from the results-page labels captured in the
    recording; unmapped labels are listed, never guessed.
  - Merge mode preserves hand-tuned labels and notes, keeps the existing
    `start_url`, and **refuses to overwrite a verified adapter** without `--force`.
    Any merge clears `verified_utc`: new steps need re-verification.
  - Refuses a recording whose `schema_version` is newer than the kit, and refuses
    one containing something shaped like an SSN.
- **Recorder capture.** Pressing Stop now asks the page for label/value pairs
  (`dl/dt/dd`, table rows, `label[for]`, and a "Label:" line fallback) and the
export carries them as `page_fields`. That is what makes the label mapping
  automatic instead of a research task.
- **Drift, not failure (P0-0a).** `verify_live_adapters.py` now prints
  `baseline_suggestion` lines for a `data_drift` result: the exact JSON to paste
  into `live_checks.json` when a tax total or status legitimately changes.
- **Per-record diffs (P2-7).** `state_manager.py diff` flattens lists of records
  per item (`flags[0].code`) and skips volatile keys at every depth, so "Changes
  Since Last Check" names the parcel or flag that moved.

### Verified

- 71 tests pass (17 new), `scripts/validate.py` OK, `node --check` clean on the
  three extension files.
- Converter exercised end-to-end on `tests/fixtures/recording_ramsey.json` (a
  synthetic, zero-PII export): 1 fill → `{{address}}`, 3 click/dismiss steps,
  6 labels mapped, `Neighborhood` reported unmapped, and the generated adapter
  passes the real `validate.check_adapters()`. A CLI test proves the shim writes
  the file and that `--merge` against a verified adapter exits 2.

### Not verified (honest gaps)

- **The extension's field capture has never run in a browser.** This host has no
  way to drive a popup, so it is syntax-checked only. Stopping one real recording
  and checking for a non-empty `page_fields` array is the confirmation step
  (`TODO.md` P0-11).
- No adapter was promoted, no county tier changed, `live_checks.json` untouched,
  and no network call was made to a `recipe_unverified` county.

## 2026-12-04 (later) — adapters proven through the shipped runner

Until this run, only the *engine* had been tested (against a local mock page). The
Hennepin and MNSOS adapters had been hand-checked in a browser, never executed by
`packs/mn/rpa/runner.py`. That is now closed, and the run found two genuine bugs.

### Command

```bash
python3 scripts/verify_live_adapters.py            # headed, all checks
python3 scripts/verify_live_adapters.py --headless --json --report /tmp/live.json
TAK_LIVE=1 python3 -m unittest tests.test_live_adapters -v   # same thing via unittest
```

Baselines live in `packs/mn/rpa/live_checks.json`; exit codes are `0` pass,
`1` adapter produced wrong/missing values, `4` Stuck (blocked, down, or no
browser). The verifier refuses to call any county listed as `recipe_unverified`.

### Run 1 — 2026-12-04T16:01:41Z (headed Chrome 158, DISPLAY=:1)

| check | result | detail |
|---|---|---|
| `hennepin_tax` | **PASS** | owner `BIT NLG III INVESTORS LLC`, `TORRENS`, `$18.27`, PID digits, `MINNEAPOLIS` |
| `hennepin_tax_due` | **FAIL** | `first_half_tax` missing, `total_due` missing |
| `mnsos_entities` | **DRIFT** | name/status/type correct, `details_href` returned `'Details'` instead of the URL |

### Three real defects, all in shipped code

1. **The runner never read attributes.** The `css` extraction strategy returned
   `el.value || el.innerText` and nothing else, so `getAttribute('href')` was
   unreachable. The MNSOS adapter asked for a link and silently got its text.
   The extension's extractor had href logic; the Python runner did not — a
   divergence that only a live run could expose.
   *Fix:* selectors may now be `{selector, attribute}` objects (runner,
   `validate.py`, and `extension/content.js` for parity). `details_href` now
   returns `/Business/SearchDetails?filingGuid=897f2a7c-…`.
2. **Label matching was too strict for the taxes-due page.** Hennepin prints
   `1st half tax (due 05/15/2026)\t$18.27`; the matcher required `label` or
   `label:`, so rows with a parenthetical never matched. Multi-column money rows
   (`Total Due\t$1.46\t$0.06\t$1.52`) also made "first dollar amount" the wrong
   answer for a total.
   *Fix:* separator-aware prefix matching (`:`, tab, ` (`, ` -`) with inline-value
   parsing that strips parentheticals and tabs, plus a unit test that `Total Tax`
   must not match `Total Taxes`; and `hennepin_tax_due.json` moved to anchored
   regex patterns with an explicit `total_due_row` (the whole row, because the
   columns are Tax / Penalty / Totals).
3. **A blank labelled value swallowed the next label.** In run 2's output,
   `total_special_assessments` came back as `'Solid waste fee:'`. Hennepin prints
   `Total special assessments:` with nothing after it when a parcel has none, and
   the extractor took the following line as the value. In a pre-check report that
   is worse than a miss: a tax field would carry a label as if it were a figure.
   *Fix:* a short line ending in `:` is treated as the next label, so the field is
   reported missing. Locked in by a unit test and by a new `absent` match mode in
   the live verifier, so a future regression fails loudly instead of quietly
   producing a plausible-looking value. The extension's extractor got the same
   guard for parity.

### Run 2 — 2026-12-04T16:03:56Z (same machine, after fixes)

```
hennepin_tax      PASS  owner BIT NLG III INVESTORS LLC · TORRENS · $18.27 · PID 2202924420128
hennepin_tax_due  PASS  first_half_tax $18.27 · total_due_row 'Total Due\t$1.46\t$0.06\t$1.52'
                        · prior_year_statement 'There are no prior year taxes due on this property.'
                        · owner BIT NLG III INVESTORS LLC
mnsos_entities    PASS  'Target Corporation' · Active · Business Corporation (Domestic)
                        · href /Business/SearchDetails?filingGuid=897f2a7c-a5d4-e011-a886-001ec94ffe7f
Summary: 3 passed, 0 drifted, 0 failed, 0 stuck (exit 0)
```

Artifacts: full-page screenshots and result JSON per adapter (copied with
`--artifacts`, and always written into the order folder by the runner).
**Screenshots are deliberately not committed to this repo**: the order-folder
copies are covered by the `orders/` ignore rule, and `--artifacts` is pointed
outside the tree (these runs used `/tmp/tak-live-artifacts`). `git ls-files`
contains no images. What the repo does carry is the machine-readable result
(`--report` JSON) and the baselines that make a re-run meaningful.

### Run 3 — 2026-12-04T16:05:34Z (after the blank-value fix)

```
hennepin_tax      PASS  owner BIT NLG III INVESTORS LLC · TORRENS · $18.27
                        · total_special_assessments absent (correct: none on this parcel)
mnsos_entities    PASS  'Target Corporation' · Active · Business Corporation (Domestic) · details href
hennepin_tax_due  PASS  first_half_tax $18.27 · prior_year_statement 'There are no prior year
                        taxes due on this property.'
Summary: 3 passed, 0 drifted, 0 failed, 0 stuck (exit 0)
```

Unit suite alongside it: 54 tests, green (1 skip: the live test unless `TAK_LIVE=1`).

### Run 4 — 2026-12-04T16:08:42Z, report stamped 16:09:06Z (after the Stuck-reason change)

A final full headed run confirmed the verifier's reporting change touched no
adapter behaviour: **3 passed, 0 drifted, 0 failed, 0 stuck (exit 0)**. This is
the run whose report is cited above, and its `checked_utc` is the timestamp stored
in `packs/mn/counties.json` under `verification.last_run_utc`.

The screenshots from that run were inspected and match the reported fields:
Hennepin PINS shows PID `22-029-24-42-0128`, owner `BIT NLG III INVESTORS LLC`,
`Abstract or Torrens: TORRENS`, `Total tax $18.27`, and a *blank* "Total special
assessments" row (the page itself prints the label with no value, which is why the
baseline asserts `absent`); the Treasurer page shows `1st half tax (due
05/15/2026) $18.27`, `Total Due $1.46 $0.06 $1.52`, and the sentence "There are no
prior year taxes due on this property."; the MNSOS results table shows
`Target Corporation`, `Active`, `Business Corporation (Domestic)` with a Details
link. No Chrome error page, CAPTCHA, or maintenance interstitial appears in any of
the three.

### Stuck, not a selector bug (headless)

`--headless` on `mnsos_entities` returns exit `4` on this host:

```
STUCK mnsos_entities: portal refused the connection (ERR_CONNECTION_RESET), so no page
was ever served — retry without --headless (this host resets headless connections)
```

The first version of this message said "selector never appeared", which sent the
reader hunting through `mnsos_entities.json`. The page was Chrome's own error page
(`chrome-error://chromewebdata/`), so no HTML existed to select against. The
verifier now inspects the runner's page excerpt and names a refused connection
separately from a missing selector, and the baseline records
`"requires_headed": true`. Hennepin served headless fine; MNSOS does not.

### What this changes in the claims

- `hennepin_tax` and `mnsos_entities`: **verified through the shipped code path**,
  not merely hand-checked. `Hennepin` stays `automated` in `counties.json`; the
  evidence note now cites the runner run.
- **Statewide:** `hennepin_tax_due` is newly proven end-to-end, so Hennepin
  delinquency is an automated check rather than a planned one — including the
  page's own "no prior year taxes due" sentence, which is what a report should
  quote instead of inferring delinquency from a penalty figure.
- **Unchanged:** Ramsey, Anoka, Scott, Washington, Dakota, Carver and MCRO remain
  `recipe_unverified`. Per the mission rules the verifier makes **no network calls**
  to them, and this run made none. They are still Stuck-pending-recording, not
  "probably fine".
- **Still open:** delinquency outside Hennepin, land-system detection outside
  Hennepin (now see `TODO.md` P0-8/P0-9).

---

## 2026-12-04 — v1.0.0 built, portal-mapped, tested

### Built

| Area | Files | State |
|---|---|---|
| Operating instructions | `AGENTS.md` | static; scope, guardrails, polite-RPA rules, handoff protocol, MN specifics |
| Config contract | `config/workspace.schema.json`, `workspace.default.json` | validated by our own schema subset validator |
| Order engine | `scripts/state_manager.py` | idempotent keys, per-parcel checks, flags, snapshots, diffs, follow-ups, Finish report |
| Updater | `scripts/update_kit.py` | release zip → `app/`, preserves `config/ orders/ browser-profile/`, refuses zip-slip and symlinks |
| PII scrubber | `scripts/scrub_and_report.py` | two-stage scrub, field whitelist, 8 KB cap, dry-run default |
| Validator | `scripts/validate.py` | schema subset, 87-county check, adapter↔county cross-check, required files |
| Browser engine | `packs/mn/rpa/cdp.py`, `runner.py` | hand-rolled WebSocket + CDP, no Playwright, no pip |
| Recipes | `packs/mn/rpa/adapters/*.json` (9) | Hennepin ×2 and MNSOS verified; 6 metro + MCRO mapped |
| Packet data | `packs/mn/PACK.md`, `counties.json` | 87 counties: 1 automated, 6 recipe-ready, 80 manual |
| Playbooks | `packs/mn/playbooks/*.md` (9) | human/browser-MCP instructions incl. manual county card |
| Skills | `skills/*/SKILL.md` (5) | onboard, intake, precheck, outreach, report-issue |
| Outreach | `templates/defect_builder.html`, 4 drafts, `vendor/maillayer.js` | local `#hash` builder, no CDN, copy fallback |
| Recorder | `extension/` (MV3) | record a lookup → recipe JSON; run a recipe in-tab |
| CI | `.github/workflows/ci.yml`, `pages.yml` | tests, JSON/JS/Python syntax, disclaimer check, no-CDN check, secret scan; Pages publishes the builder |
| Tests | `tests/` (49) | state engine, scrubber, validator, updater, CDP framing, label extraction, live Chrome e2e |

### Verified how

- **Full test suite:** `python3 -m unittest discover -s tests -v` → 49 tests, all
  passing (after fixing 3 real bugs found by the tests themselves).
- **Repo data:** `python3 scripts/validate.py` → clean.
- **JS:** `node --check` on all four extension/vendor files.
- **Automation engine end-to-end:** `tests/test_runner_e2e.py` launches real
  headless Chrome, navigates to a local mock portal, fills a field, clicks search,
  extracts three labelled values, and asserts a >1 KB screenshot and a result JSON
  land in the order folder. This is the claim that the runner works — not a
  reading of the code.
- **Hennepin, live:** PID `22-029-24-42-0128` (350 5th St N, Minneapolis) →
  detail page, owner `BIT NLG III INVESTORS LLC`, `Abstract or Torrens: TORRENS`,
  `Total Tax $18.27`, plus the taxes-due page showing `1st half tax (due
  05/15/2026)`, a `$1.52` penalty, and the sentence *"There are no prior year
  taxes due on this property."*
- **MNSOS, live:** `Target Corporation` → `Active`, `Business Corporation
  (Domestic)`, file details page read.
- **Ramsey, live:** address search `15 Kellogg Blvd W` → parcel `062822130220`,
  owner `RAMSEY COUNTY (OWNER)`.

### What the portals actually do (hard-won)

1. **Beacon returns 403 to plain HTTP but works fine in a real browser.** Its
   Terms-and-Conditions *modal* blocks every interaction until "Agree" is
   clicked. Any scraper that skips the modal sees a wall; any HTTP client sees a
   WAF. This one finding justified the visible-browser architecture.
2. **Hennepin and MNSOS are deep-linkable.** `pins/pidresult.jsp?pid=…`,
   `taxpayments/taxesdue.jsp?pid=…`, and
   `Business/BusinessSearch?BusinessName=…&Type=Contains` are plain GETs. Those
   two are now the most reliable automations in the kit — no form filling at all.
3. **Parcel pages are label/value text, not tables.** Hennepin's detail page has
   zero `<table>` elements. A label-anchored extractor (`Owner name:` → next
   line) is more durable than CSS selectors, so that is the default strategy.
4. **Anoka's portal was down all day** (2026-12-04): every search returned
   *"The System is currently unavailable due to maintenance."* Selectors are
   captured, results are not. This is a genuine Stuck-handoff case, and the
   playbook now names the exact banner text to detect.
5. **Dakota and Carver are Esri/WebGL map apps**, not record pages. Their search
   boxes are suggestion comboboxes: typing + Enter does nothing, a suggestion must
   be picked. Partial automation at best; manual cards by default.
6. **Washington (Aumentum/DNN) has a single PIN field** and a search button that
   stays disabled until the field commits. No top-level address field.
7. **Scott's records portal is `www2.co.scott.mn.us`, not `scottcountymn.gov`**,
   and it is the same GCS vendor family as Anoka (`#piPID`/`#inpParid`,
   `#searchPropInfo`/`#btSearch`) — adapters can share a shape.
8. **MCRO name search is exact**, wildcards only after two characters, Soundex
   cannot combine with wildcards, and pending criminal cases never return on a
   defendant-name search. The common-name circuit breaker is not optional.
9. **MNSOS prints `Active / In Good Standing` on the details page** while the
   results list prints `Active`. Same entity, different strings — record exactly
   what the page said.
10. **Beacon's Ramsey search button id is misspelled**: 
    `#ctlBodyPane_ctl01_ctl01_btnSplitAddresssSearch` (three s's). Documented so
    nobody "fixes" a working selector.

### Bugs the tests caught (fixed before shipping)

- `labelled_lines` used `list.index(value)` to find the continuation point for
  multiline fields; when owner and taxpayer are identical strings (very common),
  it resumed from the wrong occurrence. Now index-tracked.
- The PII scrubber's street-address regex required an alphabetic first street
  token, so `350 5th Street North` slipped through. Now allows alphanumerics and
  a trailing directional.
- `runner.py` had `--headed` defaulting to `True`, which made `--headless`
  impossible to select — the e2e test would have silently run headed.

### Decisions

- **Standard library only.** No Playwright, no `requests`, no `jsonschema`.
  Target users are non-technical and offline-capable; `pip install` is a support
  burden, and a 300 MB browser download violates the "use the browser they have"
  rule.
- **Recipes are data, not code.** Selector fixes need no Python and can be
  produced by the recorder extension.
- **Never fabricate coverage.** 80 counties have `portal_url: null` on purpose,
  with a route through the state directory instead of a guessed domain.
- **Three tiers** (`automated`, `recipe_unverified`, `manual`) so an unverified
  portal can never be reported as an all-clear.

### Known gaps

- 6 metro portals + MCRO still need one recorded session each (see `TODO.md` P0).
- Delinquency automation exists only for Hennepin.
- The Cloudflare Worker relay is documented but not deployed; the client
  scrubber is complete and defaults to dry-run.
- Windows paths untested.
- The defect builder was not opened in a browser during this build.

---

## Earlier

- **2026-12-04 (before this session):** repo held `README.md` (one paragraph),
  `LICENSE`, and an exported AI Studio architectural review containing the master
  development document (v2.0.0 scope) and a draft `AGENTS.md`. Those documents are
  the source of the v1 scope, guardrails, and the three-tier handoff protocol.
