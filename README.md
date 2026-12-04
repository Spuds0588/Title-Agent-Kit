# Title Agent Kit

An open-source, **copy-paste-to-setup** agent kit for title processors. Paste one
prompt into a desktop AI tool, answer a short interview, and get an automated
**Pre-Check Copilot** that pulls free public records, flags discrepancies early
with saved evidence, and prepares defect follow-up drafts.

> **AUTOMATED PRE-CHECK ONLY — NOT A TITLE SEARCH, COMMITMENT, OR LEGAL OPINION.**
> This kit reduces portal clicking and surfaces problems early. It does not
> examine title, cure defects, or clear anything for closing or insuring.

**Plain-English site:** <https://spuds0588.github.io/Title-Agent-Kit/> — what it
does, three-step setup with the copy-paste prompt, coverage by county, and FAQ.
Built by [Corey Burns](https://www.linkedin.com/in/coreytburns/).

- **No git, no terminal, no API keys.** Zip download + local AI tool.
- **No paid records.** Free public portals only, sequential and rate-limited.
- **No auto-send.** Every email is a draft a human reviews.
- **v1 jurisdiction:** Minnesota — 7-county metro tax portals, statewide MCRO
  court records and MNSOS entity standing.

## What v1 actually does

| Capability | Status in v1 |
| :--- | :--- |
| Order intake from chat paste or `orders/inbox/` drop, deterministic deal folders, re-run diffs | **Working** — `scripts/state_manager.py`, tested |
| County tax pre-check, 7 metro counties (Hennepin, Ramsey, Dakota, Anoka, Washington, Scott, Carver) | **Three live-verified, five awaiting a recording** — Hennepin (parcel + taxes due), MNSOS entity standing, and Ramsey all run through the shipped runner against the live portals and pass their committed `live_checks.json` baselines; all three were re-verified on 2026-12-04 in one cold-profile run. Ramsey reads owner, address, tax year, total tax and estimated market value. The other five metro recipes ship with fields mapped but selectors that need one recorded session each; playbooks let a browser MCP do it today with no recipe at all. |
| Statewide MCRO case search (with common-name circuit breaker) | **Playbook + recipe, unverified selectors** |
| Statewide MNSOS entity standing | **Playbook + recipe, unverified selectors** |
| Remaining 80 MN counties | **Manual lookup cards** generated from `packs/mn/counties.json`; no automation until a contributor records the portal |
| Cross-check flags (owner mismatch, delinquency, split parcels, Torrens, entity inactive, open cases) | **Working** — pure Python, tested |
| Defect emails: drafts via email MCP, or `#hash` Defect Builder page with Gmail / M365 / Outlook / mailto / copy | **Working** — local page + vendored composer, no CDN |
| Follow-up due tracking | **Working** — `state_manager.py followups --due` |
| Sanitized portal bug relay | **Working client**, Cloudflare Worker deploy is a documented Phase 4 step |
| Helper Chrome extension to record a portal's inputs/pages into a reusable recipe | **Working** — `extension/` |

Why the county rows say *unverified selectors*: those portals sit behind
session cookies, WAFs, and WebGL GIS apps. Beacon returns HTTP 403 to plain
requests; Hennepin/Anoka/Washington/MNSOS redirect into session flows. Any claim
of hands-off scraping would be a lie, so the kit ships (a) human/agent playbooks
that work in any browser MCP today, (b) a CDP runner that drives the user's real
Chrome, and (c) a recorder extension so a real session turns into a verified
recipe in about two minutes. See `extension/RECORDING_CHECKLIST.md` for the exact
pages to record.

## Quickstart

Give a desktop AI agent that can read and write files (Claude Code, Cowork,
Cursor, Freebuff, etc.) one prompt. The agent downloads the latest release,
unpacks it, and sets itself up; you never download a ZIP by hand. **A web-only
chat cannot write files and will stop at Step 0.**

```text
Download https://github.com/Spuds0588/Title-Agent-Kit/releases/latest/download/Title-Agent-Kit.zip
and unzip it into ~/TitleAgentKit. The archive has no wrapper folder, so AGENTS.md
lands directly in ~/TitleAgentKit. Then open ~/TitleAgentKit, read AGENTS.md, and run
skills/onboard-shop/SKILL.md starting with the Step-0 environment probe. Interview me
in the 3 batches it describes, write my answers to config/workspace.local.json per
config/workspace.schema.json, and finish with the zero-PII landmark canary test. Do
not run any county portal check until I confirm the browser setup.
```

The asset is `Title-Agent-Kit.zip`, built by `.github/workflows/release.yml` on
every `v*` tag with the kit files at the archive root. `.gitattributes` keeps
repository-only files (CI config, the test suite, the Pages site, scratch exports) out
of that archive, and `scripts/check_release_archive.py` fails the release if anything
unexpected would ship.

Then give it your first order (paste text or drop a 1–3 page order sheet in
`orders/inbox/`) and say *"run the pre-check"*.

## Your first order

```
orders/<order_key>/
├── order_state.json        # checks, parcels, flags, follow-ups, run history
├── precheck_summary.md     # evidence-backed report with the disclaimer
├── 01_intake/              # the order sheet as received
├── 02_public_checks/       # tax PDFs/screenshots, MCRO/MNSOS captures, JSON
├── runs/<timestamp>/       # prior snapshots used for "Changes Since Last Check"
└── logs/audit.jsonl        # every step, in order
```

Re-running an order snapshots the previous state first, so the Finish handoff can
lead with what changed.

## Recorder app (one lookup, one window)

County portals change, so the kit records one real lookup instead of guessing
selectors. There is no browser extension to install: the app opens the portal in
Chrome and docks the steps, landmark and live counters **beside the page**, in that
same window, so there is no second app to find and no Start button to press.

```bash
python3 scripts/capture_daemon.py --site scott_tax     # or: --list; no --site picks the next portal
```

Recording begins as soon as the app opens. Then:

1. Read the docked panel on the right: the landmark and the numbered steps. It
   reserves its own width, so the portal reflows beside it instead of running under it;
   *Hide* gives the space back.
2. Do the lookup in the page.
3. Press **Done — save recording** in the panel while the parcel/results page is on screen.
4. The trace is written to `recordings/<site>-<utc>.json`, Chrome closes, and the app exits.

### Queue several counties in one sitting

```bash
python3 scripts/capture_daemon.py --site dakota_tax --queue carver_tax --queue mcro_courts
# or: --queue dakota_tax,carver_tax,mcro_courts
```

Each portal is its own recording and its own trace. The panel header reads
`Recorder · 2 of 3`, the button becomes **Done — save and continue**, and Done saves
this county, closes its tabs and opens the next portal in the same window with that
county's landmark and steps. The last Done closes the app and writes
`recordings/batch-<utc>.json`, which lists the traces the sitting produced and points
at the pipeline, so a whole sitting is reviewed in one place.

```bash
python3 scripts/process_recordings.py     # ingest -> baseline -> verify -> promote -> coverage
python3 scripts/validate.py
```

`process_recordings.py` finds the newest usable trace for every county that is not
`automated` yet (result fields, a fill, a click), ingests it, reads the portal once to
write the `live_checks` baseline, verifies the adapter against that baseline with
`verify_live_adapters.py`, promotes only on a pass, and regenerates the coverage page
and docs. Re-running is safe: a promoted county is skipped, an existing baseline is
reused, and a failed verify leaves the county at `recorded` with the verifier's reason
and no half-written baseline. Use `--only <site>`, `--dry-run`, `--headless`, or
`--force` (re-record an automated county) or `--refresh-baseline` (re-read the portal
and replace the `live_checks` snapshot without touching the adapter) as needed.

One batch is reviewed by one pipeline run: every trace in it is ingested, baselined,
verified and promoted (or refused with the verifier's own reason) county by county.

A good capture has one `fill` for the search box, one `click` for the search button,
and three or more result fields. The panel counts all three live, and a capture with
zero result fields is refused (recording simply continues) — that is the search page,
not the parcel. Steps and fields survive page navigations (the recorder keeps them in
the tab's `sessionStorage`).

`127.0.0.1:8766` still serves a status page and the JSON the panel uses; open it with
`--panel` when diagnosing. `--url` points the recorder at a mock page for tests.

### Desktop build (Tauri)

The same engine, wrapped in a native shell that starts it for you (the panel is still
docked inside the portal window):

```bash
cd recorder-app/src-tauri && cargo build --release
./target/release/tak-recorder
```

It needs Rust plus `webkit2gtk-4.1`/GTK3 (normal Tauri prerequisites); it finds the kit
by walking up from the binary to `scripts/capture_daemon.py`, or set `TAK_KIT_ROOT`.
Nothing leaves this machine: the daemon binds `127.0.0.1`, and Chrome speaks CDP on
`127.0.0.1`.

## Repository layout

```
config/     workspace.schema.json, workspace.default.json
skills/     onboard-shop, intake-order, precheck-mn, defect-outreach, report-portal-issue
packs/      _template/ and mn/ (PACK.md, counties.json, playbooks/, rpa/)
scripts/    state_manager.py, update_kit.py, scrub_and_report.py, validate.py,
            build_coverage.py, ingest_recording.py, promote_coverage.py
templates/  defect_builder.html, four outreach drafts
vendor/     maillayer.js (vendored composer, no CDN)
worker/     portal-issue relay (Cloudflare Worker): code + 15 contract tests; deploying
            it is an owner step (account + GitHub PAT), documented in worker/README.md
extension/  MV3 Chrome/Edge recorder + recipe runner
tests/      stdlib unittest suite, no third-party deps (repository only; the release
            zip ships the kit without the suite)
```

All Python is **standard library only** (3.10+), and the browser runner speaks the
Chrome DevTools Protocol directly — no Playwright download, no pip install.

## Develop

```bash
python3 -m unittest discover -s tests -v      # full suite (offline, ~2 s)
python3 scripts/validate.py                   # config, counties, adapters in sync
python3 packs/mn/rpa/runner.py --help         # CDP runner
```

Verify the shipped adapters against the live portals, through the same runner the
skills use:

```bash
python3 scripts/verify_live_adapters.py            # headed, all baselines
python3 scripts/verify_live_adapters.py --only mnsos_entities --headless
TAK_LIVE=1 python3 -m unittest tests.test_live_adapters -v
```

Baselines are landmark-only and live in `packs/mn/rpa/live_checks.json`. Exit `0`
means every required value matched; `1` means an adapter produced wrong or
missing values; `4` means Stuck (portal blocked, down, or no browser) and prints
the reason. The verifier refuses to contact counties marked `recipe_unverified`,
because they have no baseline and a "pass" would be meaningless.

Turn a recorded portal session into an adapter:

```bash
python3 scripts/recording_to_adapter.py --recording ramsey_tax.json --county Ramsey
python3 scripts/recording_to_adapter.py --recording rec.json \
    --merge packs/mn/rpa/adapters/ramsey_tax.json --write packs/mn/rpa/adapters/ramsey_tax.json
```

The recorder (`extension/`) captures the fields you type into, the buttons you
press, and the label/value pairs printed on the results page. The converter
replaces your landmark values with `{{address}}` / `{{parcel_id}}` placeholders,
turns agreement dialogs into optional `dismiss` steps, maps the printed labels to
adapter fields, and refuses to overwrite an adapter that is already verified.
It never sets `verified_utc`: that only comes from the live verifier.

### Coverage is generated, not hand-edited

`packs/mn/coverage.json` is the single source of truth: all 87 counties plus every
portal site, each with a status (`automated`, `recorded`, `needs_recording`,
`manual`), recorder entry point, landmark and notes. Three files are generated
from it, and CI fails if they drift:

```bash
python3 scripts/build_coverage.py            # regenerate
python3 scripts/build_coverage.py --check    # what CI runs
```

- the coverage table on `index.html`
- `packs/mn/COVERAGE.md` — the county and site coverage doc
- `extension/RECORDING_GUIDE.md` — the per-site capture guide

A new recording becomes supported coverage by dropping in one file:

```bash
python3 scripts/ingest_recording.py --trace ~/Downloads/ramsey_tax.json
```

Ingest checks the trace against the schema (known portal host, replayable steps, a
`fill`, results-page labels, no client identifiers), writes the adapter into
`packs/mn/rpa/adapters/`, and flips that site to `recorded`. A malformed or
incomplete trace is refused with a message naming the step or field, and nothing is
written. `recorded` never means `automated`: that still requires
`scripts/verify_live_adapters.py` to pass against the live portal.

Sites marked `synthetic` in the data file are test fixtures. They are never
rendered on the page or in the docs (`--include-synthetic` exists only for tests),
so a fixture can never be mistaken for real coverage. The committed
`packs/mn/coverage.json` carries none: the test fixture lives in
`tests/fixtures/coverage_synthetic.json` and is injected into a temporary copy.

### `automated` is evidence, not an edit

```bash
python3 scripts/verify_live_adapters.py --json --report /tmp/live.json
python3 scripts/promote_coverage.py --report /tmp/live.json
```

Promotion requires a passing run for every adapter the site declares, read from the
site's own host, with every adapter label present and a fresh timestamp
(`--max-age-days`, default 30). It writes the baseline into
`packs/mn/rpa/live_checks.json` under `verification.<site>` — checked host, landmark
presence, labels read, timestamp, the report's SHA-256, and a result per adapter —
and only then flips `recorded -> automated`, regenerating the page and docs in the
same step. A failing run **demotes** an `automated` site back to `recorded` and
clears `verified_utc`, so the claim is revocable by the same tooling that granted it.

`python3 scripts/validate.py` fails if any `automated` site has no matching passing
baseline, if the baseline timestamp or host disagrees with the data file, or if a
site has a passing baseline but is still marked `recorded` — so hand-editing the
status cannot survive CI. Ingest still stops at `recorded`.

## Contributing

See `CONTRIBUTING.md`. Coverage work is tracked in `TODO.md`; what has been
verified, and how, is in `HISTORY.md`.

## License

MIT — see `LICENSE`.
