# TODO — Title Agent Kit

Living task board. `HISTORY.md` records what is done and what was learned; this
file records what is left, in priority order. Update both at the end of a session.

**State as of 2026-12-05:** v1.0.0 built and tested (71 tests). Hennepin (parcel +
delinquency) and MNSOS are **proven through the shipped runner** by
`scripts/verify_live_adapters.py` (3/3 pass, `live_checks.json` baselines).
6 of 7 metro counties + MCRO remain `recipe_unverified` (mapped, one recorded
session needed each); 80 counties manual.

A recording is now one command away from an adapter
(`scripts/recording_to_adapter.py`), and the recorder captures the results-page
labels that the converter needs. **The only thing still blocking more automation
is the recordings themselves**, plus one smoke test of the recorder's new capture
(P0-11).

---

## P0 — Needs a recorded portal session (the only thing blocking more automation)

Record once with `app/extension/` (see `extension/RECORDING_CHECKLIST.md`), then
promote the adapter from `recipe_unverified` to `automated`.

| # | Portal | What the recording must capture | Blocks |
|---|---|---|---|
| P0-1 | **Ramsey** (Beacon) | property detail page + tax section labels | 1 metro county |
| P0-2 | **Anoka** (GCS Public Access) | result page + tax tab (portal was down 2026-12-04) | 1 metro county |
| P0-3 | **Scott** (GCS PropertyInfo) | result page + valuation/tax labels | 1 metro county |
| P0-4 | **Washington** (Aumentum) | result page for a valid PIN | 1 metro county |
| P0-5 | **MCRO** | results table + a case-detail header | statewide court check |
| P0-6 | **Dakota** (Esri) | suggestion-select + info panel | 1 metro county |
| P0-7 | **Carver** (Esri) | suggestion-select + tax summary | 1 metro county |

Each recording: 2 minutes, public landmark only, export JSON, merge into
`packs/mn/rpa/adapters/<county>_tax.json`, set `verified_utc`, run
`scripts/validate.py`, then one real lookup to confirm.

## P0 — Live verification follow-ups

- [x] **P0-0** Adapters executed through the real runner against live portals
      (`hennepin_tax`, `hennepin_tax_due`, `mnsos_entities`) — see `HISTORY.md`
      2026-12-04 (later). Three extraction bugs found and fixed.
- [x] **P0-0a Baseline currency.** Policy: a moved value is `data_drift`, never an
      adapter failure, and the verifier now prints the exact replacement lines
      (`baseline_suggestion`) to paste into `live_checks.json`. Refreshing a
      baseline is a deliberate edit in the same commit that documents it — the
      verifier still exits `1` until someone does it.
- [ ] **P0-11 Recorder field capture smoke test.** The extension now reads
      label/value pairs off the results page when you press Stop. That code is
      syntax-checked only; it has not run in a real browser. Record one portal and
      confirm the export contains a non-empty `page_fields` array.
- [ ] **P0-0b The verifier is not in CI**, by design (no government traffic from
      shared runners). Consider a `workflow_dispatch`-only job with a manual
      trigger, or leave it local. Do not put it on a schedule.
- [ ] **P0-0c** Add a live baseline for each adapters promoted from a recording,
      in the same PR that promotes it.

## P0 — Correctness gaps found during the build

- [ ] **P0-8 Delinquency for non-Hennepin counties.** Hennepin delinquency is now
      automated and proven (`hennepin_tax_due`). Ramsey/Scott/Anoka portals show
      prior-year lines somewhere — capture that in their recordings and add a
      `*_tax_due.json` adapter or extend `extract.labels`.
- [ ] **P0-9 Land system outside Hennepin.** `land_system` is proven only for
      Hennepin (`Abstract or Torrens: TORRENS`). Elsewhere keep returning
      `Unknown` and flagging `LAND_SYSTEM_UNKNOWN` — honest, but weak. Find the
      Torrens marker per portal when its recording lands.
- [ ] **P0-10 Municipal assessment list.** `rails.municipal_assessment_cities` is
      a short hardcoded list. Minnesota has ~100 cities with separate assessment
      rolls; source a real list or narrow the claim in `PACK.md`.

## P1 — Product completeness

- [ ] **P1-1 Cloudflare Worker relay** (`worker/`): field whitelist, 8 KB cap, IP
      rate limit, second-pass PII scrub, server-side GitHub PAT, then set
      `diagnostics.issue_worker_url`. Client half (`scrub_and_report.py`) is done.
- [ ] **P1-2 Release pipeline**: tag `v1.0.0`, build the zip that
      `update_kit.py` expects (`app/` layout), verify `install --tag` on a clean
      folder.
- [ ] **P1-3 Email MCP path**: `skills/defect-outreach/SKILL.md` describes it;
      no adapter code exists because MCPs are client-specific. Document one
      worked Gmail-MCP example.
- [x] **P1-4 Canary harness.** No separate `canary.py`: onboarding Step 5 now runs
      `scripts/verify_live_adapters.py --only hennepin_tax`, which already drives the
      real runner and diffs against a zero-PII baseline. One command, one truth.
- [ ] **P1-5 First real order walkthrough** with a title processor: intake →
      pre-check → defect draft, timed. The `<5 min setup` / `<2 min per order`
      metrics in the master doc are unproven until this happens.

## P2 — Coverage expansion

- [ ] **P2-1** Recorder-driven batch: convert the 10 highest-volume outstate
      counties (St. Louis, Stearns, Olmsted, Sherburne, Wright, Rice, Blue Earth,
      Clay, Crow Wing, Otter Tail) from manual to recipe.
- [ ] **P2-2** `counties.json` manual entries: add county website domains from a
      verified source. Deliberately `null` today rather than guessed.
- [ ] **P2-3** Beacon reuse: Ramsey and Scott both run Schneider Geospatial
      products; factor a shared extractor instead of two copies.
- [ ] **P2-4** GCS reuse: Anoka and Scott share the vendor family; one adapter
      template with per-county selector overrides.

## P2 — Engineering hygiene

- [ ] **P2-5** `pytest`-free but parallel: current suite runs in ~1.2 s without
      Chrome; the e2e test adds ~4 s. Keep it that way.
- [ ] **P2-6** Windows path audit for `update_kit.py` and the runner profile dir
      (untested — no Windows host available during the build).
- [x] **P2-7** `state_manager.py diff` now flattens record lists per item
      (`flags[0].code`, `checks.<parcel>…`) instead of one before/after blob, and
      volatile keys are skipped at every depth.
- [ ] **P2-8** Extension: optional `all_frames` manifest variant for portals that
      embed their search in an iframe (Washington is a candidate).

## Done (do not redo)

See `HISTORY.md`. Highlights: 87-county registry, 9 adapters, CDP runner with
circuit breaker, 5 skills, defect builder + vendored composer, PII scrubber,
schema validator, updater with zip-slip protection, MV3 recorder extension with
results-page label capture, recording→adapter converter, live adapter verifier
with baselines, 71 passing tests, CI + Pages workflows.

## Explicitly out of scope for v1 (do not build)

Paid recorder portals, OCR pipelines, Schedule A/B drafting, historical deed
chains, auto-send email, background inbox daemons, all 50 states. See the master
development document in the repo root.
