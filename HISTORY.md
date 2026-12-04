# HISTORY — Title Agent Kit

What was built, what was verified, and what the portals actually do. Newest first.
Every entry should say *how* something was checked, not just that it was done.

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
