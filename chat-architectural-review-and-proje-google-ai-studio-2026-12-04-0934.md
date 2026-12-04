# Architectural Review and Proje | Google AI Studio

> Exported from https://aistudio.google.com/prompts/1yXzgQOrdzRx1QilQXPSrcKkqjrRseC_R on 2026-12-04 09:34 · AI Studio

# Architectural Review and Project Refinement

66,589  tokens

Model 9:11 AM

Model 9:18 AM

Model 9:29 AM

Model 9:31 AM

Here are the two locked-in, complete documents aligned with every architectural decision we finalized:

(Note: Fill in the &lt;YOUR_GITHUB_ORG> and &lt;YOUR_WORKER_URL> placeholders once you create the repo, GitHub Pages site, and Cloudflare Worker.)

---

### Document 1: Updated Master Development Document (MASTER_DEV_DOC.md)

````
# Title Agent Kit — Master Development Document
**Version:** 2.0.0 (Revised v1 Pre-Check Scope)
**Positioning:** Automated Public-Record Pre-Check & Defect-Pointer Copilot
**Target Environment:** Local Agentic Workspace (Claude Cowork, Claude Code, Freebuff, etc.) + Existing Chrome/Edge or Browser MCP
**Initial Launch Jurisdiction:** Minnesota (`packs/mn/` — 7-County Metro + Statewide `MCRO` & `MNSOS` + Manual Fallback Cards for Remaining 80 Counties)
**Repository Placeholders:** `<KIT_REPO>` (e.g., `github.com/<org>/title-agent-kit`), `<MAILLAYER_REPO>` (e.g., `github.com/<org>/maillayer`), `<ISSUE_WORKER_URL>`

---

## Table of Contents
1. [Product Requirements Document (PRD)](#1-product-requirements-document-prd)
   - [1.1 Vision, Positioning & Guardrails](#11-vision-positioning--guardrails)
   - [1.2 Target Users & Personas](#12-target-users--personas)
   - [1.3 Explicit Scope Boundaries (In Scope vs. Deferred)](#13-explicit-scope-boundaries-in-scope-vs-deferred)
   - [1.4 Functional Requirements](#14-functional-requirements)
   - [1.5 Non-Functional Requirements & Security](#15-non-functional-requirements--security)
   - [1.6 Success Metrics](#16-success-metrics)
2. [Technical Architecture & Implementation Guide](#2-technical-architecture--implementation-guide)
   - [2.1 Installed Directory Architecture (No-Git Separation)](#21-installed-directory-architecture-no-git-separation)
   - [2.2 Step-0 Environment Probe & Self-Bootstrapping Flow](#22-step-0-environment-probe--self-bootstrapping-flow)
   - [2.3 Configuration Schema (`workspace.local.json`) & Static `AGENTS.md`](#23-configuration-schema-workspacelocaljson--static-agentsmd)
   - [2.4 Core Skills Specification (`skills/*/SKILL.md`)](#24-core-skills-specification-skillsskillmd)
   - [2.5 Minnesota Pack Specification (`packs/mn/`)](#25-minnesota-pack-specification-packsmn)
   - [2.6 Browser Execution & Polite RPA Guardrails](#26-browser-execution--polite-rpa-guardrails)
   - [2.7 Standardized 3-State Handoff Protocol](#27-standardized-3-state-handoff-protocol)
   - [2.8 Defect Request Builder (`maillayer.js` + Email MCP)](#28-defect-request-builder-maillayerjs--email-mcp)
   - [2.9 Sanitized Bug Reporting & Cloudflare Worker Relay](#29-sanitized-bug-reporting--cloudflare-worker-relay)
3. [Phased Development Task List](#3-phased-development-task-list)
   - [Phase 1: Core Distribution, Onboarding, Intake & Canary Harness](#phase-1-core-distribution-onboarding-intake--canary-harness)
   - [Phase 2: Minnesota Statewide (`MCRO` / `MNSOS`) & 7-County Metro Tax Pre-Checks](#phase-2-minnesota-statewide-mcro--mnsos--7-county-metro-tax-pre-checks)
   - [Phase 3: Defect Request Builder (`maillayer.js`), Email MCP & Follow-Up Tracking](#phase-3-defect-request-builder-maillayerjs-email-mcp--follow-up-tracking)
   - [Phase 4: Cloudflare Worker Bug Relay, Remaining Counties & Community Playbook](#phase-4-cloudflare-worker-bug-relay-remaining-counties--community-playbook)

---

## 1. Product Requirements Document (PRD)

### 1.1 Vision, Positioning & Guardrails
Independent title shops lose 15–30 minutes per file manually clicking across county tax portals, state court dockets, and secretary of state databases—only to discover deal-slowing surprises (delinquent taxes, owner-vs-seller mismatches, inactive LLCs, split parcels, or active judgments) days after intake.

**Title Agent Kit** is an open-source, **no-git, copy-paste-to-setup** agent kit built for non-technical title processors. A user pastes one setup prompt into their AI tool, answers a brief onboarding interview, and gains an automated **Pre-Check Copilot** that collects free public records, flags discrepancies early with saved evidence, and streamlines defect follow-up emails.

**Mandatory Positioning Guardrail:**
Title Agent Kit is strictly marketed and labeled as a **Pre-Check & Public-Record Triage Tool**—pointing agents to issues faster and reducing manual portal clicking. It is **NOT** a full title search, legal examination, title commitment generator, or legal opinion.

### 1.2 Target Users & Personas
* **Primary Persona — Title Processor / Shop Lead:** Non-developer working in Gmail or Microsoft 365 + a local AI desktop/agent tool; wants zero-cost public pre-checks, clear handoffs, and fast defect outreach without learning `git`, terminal workflows, or paying API fees.
* **Contributor Persona — Community Maintainer / Technologist:** Uses AI coding tools (or community setups) to add/fix county selectors, maintain state packs, and triage sanitized bug reports.

### 1.3 Explicit Scope Boundaries (In Scope vs. Deferred)
Following strict YAGNI principles, v1 focuses exclusively on **free/minimally gated public records and zero-spend pre-checks**:

| In Scope (v1) | Explicitly Cut / Deferred (Post-v1) |
| :--- | :--- |
| No-git GitHub Release `.zip` download & safe updater | Paid recorder portals (Fidlar Laredo / Tapestry / Escrow APIs) |
| Intake extraction of search inputs from chat, connected MCPs, or 1–3 page order sheets/contracts | 50-page deed/mortgage OCR (`ocr_pipeline.py`) & Schedule A/B commitment drafting (`exam-packet`) |
| Free MN 7-County Metro Tax/Parcel checks + manual cards for remaining 80 counties | Spend-cap tracking & payment confirmation hooks |
| Statewide free `MCRO` (MN Court Records) & `MNSOS` (Entity Standing) checks | `fdic_lookup.py`, historical mortgage release demands & `scriveners_affidavit.md` |
| Intake-vs-public-record cross-check red flags + idempotent re-run diffs | `auto_send_trusted` outbound email & raw `smtp` credentials |
| Email MCP drafts + static `#hash` HTML Defect Builder (`maillayer.js` vendored locally) | Always-on background `watch_inbox` file daemon |
| Sanitized Cloudflare Worker issue submission + maintainer PII hard-delete policy | Full 50-state population upfront (validate MN first; keep `_template` lightweight) |

### 1.4 Functional Requirements

#### FR-1: No-Git Bootstrap, Environment Probe & Onboarding
* **FR-1.1 (Step-0 Environment Probe):** Before downloading or promising automation, the agent must inspect its runtime:
  1. Confirm local filesystem read/write access (fail fast with clear guidance if run in web-only chat).
  2. Detect whether it is running natively on the host OS (Windows/macOS) or inside an isolated sandbox/VM (e.g., Claude Cowork).
  3. Detect existing Browser MCPs/extensions and existing Email/Chat MCP integrations (Gmail, Outlook, Slack).
* **FR-1.2 (No-Git Install):** Fetch the latest tagged GitHub Release `.zip` from `<KIT_REPO>` into `TitleAgentKit/app/` (with `maillayer.js` vendored in `app/vendor/maillayer.js`) without requiring `git`. Record `installed_version` and `maillayer_version` in `config/workspace.local.json`.
* **FR-1.3 (Grouped Onboarding Interview):** Collect configuration in 3 concise batches:
  1. **Shop & Jurisdiction:** Company name, processor signature block, target MN counties (defaults to 7-County Metro + Statewide `MCRO`/`MNSOS`).
  2. **Intake, Handoffs & Email Setup:**
     - How orders arrive (chat paste, drop folder, or existing email/chat MCP already connected to the user's AI harness).
     - Notification preferences for **Start**, **Stuck**, and **Finish** handoffs (chat summary, local report file, or existing connected MCP).
     - Email drafting preference: connected Email MCP (Gmail/Outlook) preferred if present; fallback to web compose deep links (`Gmail Web`, `Microsoft 365 Work Outlook`, `Personal Outlook`, or `Desktop Mail app`), with optional `.eml` files only if explicitly requested.
  3. **Browser Setup & Explicit Confirm:** If a Browser MCP is already active, confirm using it. If not, check native access to Chrome/Edge and ask the user whether to set up the minimal local Edge/Chrome runner (visible window, dedicated profile) or follow Playwright MCP setup instructions (noting app restart requirement if configuring a new MCP). Wait for explicit user confirmation before proceeding.
* **FR-1.4 (Canary Verification):** Offer a 30-second zero-PII smoke test on a public municipal landmark (e.g., Minneapolis City Hall) to verify browser automation and Finish Handoff delivery.

#### FR-2: Order Intake & Idempotent Deal Folders
* **FR-2.1 (Explicit Triggered Intake):** Process orders pasted in chat, pulled from a user-configured MCP integration (Gmail/Outlook/Slack), or dropped into `orders/inbox/` when invoked by the user.
* **FR-2.2 (Header-Only Extraction):** From a 1–3 page Order Form / Purchase Agreement PDF or email text, extract strictly search inputs: `order_id`, `property_address`, `county`, `parcel_ids[]` (supporting multi-parcel and split Abstract/Torrens deals), `sellers[]`, `buyers[]`, `lender_or_hoa_notes`. Do **not** attempt historical deed chain parsing.
* **FR-2.3 (Idempotent Re-Runs):** Key deal folders deterministically by `order_id` (or normalized `county_address`). On re-runs, archive the prior run under `runs/<timestamp>/`, update `order_state.json`, and output a **"Changes Since Last Check"** diff at the top of the Finish Handoff.

#### FR-3: Free Minnesota Public Pre-Checks
* **FR-3.1 (County Tax & Parcel Lookup):** Look up each parcel (`parcel_ids[]`) on the county tax portal (7-County Metro automated adapters/playbooks; clear one-click manual lookup cards for remaining 80 counties). Save raw PDF/screenshot artifacts and extract: `owner_of_record`, `taxpayer_name`, `legal_description`, `land_system` (`Abstract` / `Torrens` / `Split` / `Unknown`), `tax_year`, `tax_status`, `delinquent_amount_usd`, `certified_assessments`, and `effective_through_date` / `data_as_of`.
* **FR-3.2 (Municipal Assessment Caveat):** Never report "no pending special assessments" solely from county tax data. Flag properties in MN cities with separate municipal assessment/utility checks (e.g., Minneapolis, St. Paul, Bloomington) as requiring a city check.
* **FR-3.3 (Statewide `MCRO` Court Check):** Search Minnesota Court Records Online (`MCRO`) for `sellers[]` and `buyers[]`. Filter to relevant civil/probate/dissolution/foreclosure/tax-warrant case types. Enforce a **Common-Name Circuit Breaker**: if filtered matches exceed 25 without middle-initial/DOB narrowing, halt deep inspection and flag **"COMMON NAME — MANUAL CLEARANCE REQUIRED (Obtain Identity Affidavit)"**.
* **FR-3.4 (Statewide `MNSOS` Entity Check):** Whenever a party is an LLC, Corporation, Trust/Entity, verify Active/Good Standing on Minnesota Secretary of State (`MNSOS`) and save evidence.
* **FR-3.5 (Automated Cross-Check Red Flags):** Compare intake against public records and flag:
  - Owner/Taxpayer name mismatch vs. Seller name on order
  - Delinquent taxes or unpaid half-year installment
  - Multiple APNs / split Abstract + Torrens parcels
  - Torrens classification notice (potential County Examiner of Titles Directive awareness)
  - Inactive or non-existent entity on `MNSOS`
  - Open/relevant `MCRO` cases or Common-Name clearance alert
  - Missing intake details (HOA contact, lender payoff info, marital/spouse info)

#### FR-4: Standardized Handoffs & Defect Requests
* **FR-4.1 (3-State Handoff Protocol):** Every workflow strictly executes **Start**, **Stuck** (on CAPTCHA/login/ambiguous parcel), and **Finish** handoffs delivered via the user's configured channel.
* **FR-4.2 (Evidence-Backed Finish Report):** Every alert must cite the exact saved artifact path and `data_as_of` timestamp, stamped with:
  `AUTOMATED PRE-CHECK ONLY — NOT A TITLE SEARCH, COMMITMENT, OR LEGAL OPINION.`
* **FR-4.3 (Defect Outreach):**
  - If an **Email MCP** (Gmail/Outlook) is connected, create draft emails directly (no auto-send).
  - Otherwise, generate a clickable **Defect Request Builder** link (hosted static GitHub Pages page + mirrored local HTML in `app/templates/`) populated via `#hash` JSON payload and powered by **locally vendored `maillayer.js`**, offering `Gmail Web` / `M365 Outlook Web` / `Outlook Live` / `mailto:` / `Copy to Clipboard`. Include a clear reminder to manually attach saved tax PDFs when using web compose deep links.
* **FR-4.4 (Follow-Up Tracking):** Record drafted/sent outreach and `next_followup_date` inside `order_state.json` so users can ask *"What pre-check follow-ups are due today?"*.

#### FR-5: Updates & Sanitized Community Issue Relay
* **FR-5.1 (Version Update Checks):** On user request or periodic pre-flight, check `<KIT_REPO>` releases and `<MAILLAYER_REPO>` for updates; apply updates cleanly to `app/` without touching `config/`, `orders/`, or `browser-profile/`.
* **FR-5.2 (Cloudflare Worker Bug Submission):** When a portal selector breaks, offer to submit an anonymous bug report (and optional selector fix) via `<ISSUE_WORKER_URL>`. Strip all PII locally, display the exact JSON payload to the user, and require explicit confirmation before POSTing. Never include a GitHub PAT in client files.

---

### 1.5 Non-Functional Requirements & Security
* **Zero Client-Side PATs / Secrets:** GitHub PAT lives strictly inside the Cloudflare Worker environment; no API keys or secrets committed to repo.
* **Double-Layer PII Protection:** Client-side payload sanitization + user confirmation gate, backed by server-side regex PII stripping and strict JSON schema/size limits (max 8 KB) in the Cloudflare Worker.
* **Maintainer PII Hard-Delete Rule:** Any GitHub issue found containing client PII must be **hard-deleted immediately** (not merely edited, as GitHub preserves edit history publicly).
* **Zero Third-Party CDN Execution:** Locally vendored `maillayer.js` only—no external `<script src="...">` CDNs on pages decoding `#hash` payloads.
* **Polite Portal Execution:** Sequential browser execution using a single reused window, 2–4 second delays between requests, and a 2-failure CAPTCHA/timeout circuit breaker.
* **Cloud LLM Transparency:** Documentation explicitly notes that while files and scripts stay local, data read into the agent's context passes through the user's chosen LLM provider.

### 1.6 Success Metrics
* **Setup Time:** `< 5 minutes` from copy-paste prompt to completed Canary landmark test with zero `git` usage.
* **Pre-Check Turnaround:** `< 2 minutes` per single-parcel Metro order (County Tax + `MCRO` + `MNSOS` + Cross-Checks).
* **Zero Silent Failures:** 100% of broken portals, timeouts, or CAPTCHAs produce an explicit `Stuck` or `PARTIAL` handoff rather than false "all clear" reporting.

---

## 2. Technical Architecture & Implementation Guide

### 2.1 Installed Directory Architecture (No-Git Separation)

Keeping code cleanly separated from user state guarantees safe one-click `.zip` upgrades without overwriting shop configuration, cookies, or active deals:

```text
TitleAgentKit/                          # User root folder (no git required)
├── app/                                # [REPLACED ON UPGRADE] Extracted from GitHub Release .zip
│   ├── AGENTS.md                       # Static runtime instructions (never edited by agent)
│   ├── README.md                       # Quickstart & copy-paste bootstrap prompt
│   ├── CONTRIBUTING.md                 # Maintainer/community guide + Freebuff referral prompt
│   ├── config/
│   │   ├── workspace.schema.json       # Validates workspace.local.json
│   │   └── workspace.default.json      # Defaults & schema version
│   ├── skills/
│   │   ├── onboard-shop/SKILL.md       # Step-0 probe, 3-batch interview, Canary trigger
│   │   ├── intake-order/SKILL.md       # Multi-source intake & idempotent folder scaffold
│   │   ├── precheck-mn/SKILL.md        # Metro Tax + MCRO + MNSOS + Cross-Checks + Handoffs
│   │   ├── defect-outreach/SKILL.md    # Email MCP drafts, #hash Defect Builder link & follow-ups
│   │   └── report-portal-issue/SKILL.md# PII scrubber + user confirmation + Worker POST
│   ├── packs/
│   │   ├── _template/                  # Minimal starter template for future state packs
│   │   └── mn/
│   │       ├── PACK.md                 # MN rules (Abstract vs Torrens, MCRO circuit breaker, City caveats)
│   │       ├── counties.json           # Verified 7-County Metro + manual cards for 80 counties
│   │       ├── playbooks/              # Human/MCP-readable browser steps per portal
│   │       │   ├── hennepin_tax.md
│   │       │   ├── ramsey_tax.md
│   │       │   ├── dakota_tax.md
│   │       │   ├── anoka_tax.md
│   │       │   ├── washington_tax.md
│   │       │   ├── scott_carver_tax.md
│   │       │   ├── mcro_courts.md
│   │       │   └── mnsos_entities.md
│   │       └── rpa/                    # Optional deterministic Chrome/Edge scripts (Path B)
│   │           ├── runner.py           # Sequential Chrome/Edge CDP/Playwright runner + JSON output
│   │           └── adapters/           # Thin county selector modules
│   ├── templates/
│   │   ├── defect_builder.html         # Local mirror of GitHub Pages #hash builder
│   │   ├── seller_info_clarification.md
│   │   ├── municipal_assessment_request.md
│   │   ├── hoa_estoppel_request.md
│   │   └── payoff_prep_request.md
│   ├── vendor/
│   │   └── maillayer.js                # Locally vendored from <MAILLAYER_REPO> (no CDN!)
│   └── scripts/
│       ├── state_manager.py            # Deterministic order_state.json, diffing & follow-up CLI
│       ├── update_kit.py               # Release .zip & maillayer.js version checker/updater
│       └── scrub_and_report.py         # PII regex scrubber & Cloudflare Worker POST client
│
├── config/                             # [PRESERVED ON UPGRADE]
│   └── workspace.local.json            # Shop config, paths, email provider, versions
│
├── browser-profile/                    # [PRESERVED ON UPGRADE] Dedicated Chrome/Edge profile
│
└── orders/                             # [PRESERVED ON UPGRADE] (or external OneDrive/Desktop path)
    ├── inbox/                          # User-triggered intake drop folder
    └── <order_key>/                    # Idempotent deal folder
        ├── order_state.json            # Persistent checks, parcels[], diffs, follow-ups
        ├── precheck_summary.md         # Latest evidence-backed pre-check report
        ├── 01_intake/                  # Raw intake PDF/notes
        ├── 02_public_checks/           # Tax PDFs, MCRO/MNSOS screenshots & JSON extracts
        ├── runs/                       # Timestamped prior run snapshots for delta comparison
        └── logs/audit.jsonl            # Deterministic step audit trail
```

*(Note: A small `docs/` or `gh-pages` branch in `<KIT_REPO>` mirrors `templates/defect_builder.html` + `vendor/maillayer.js` onto GitHub Pages for universal `https://` clickability across all AI clients.)*

---

### 2.2 Step-0 Environment Probe & Self-Bootstrapping Flow

```text
[User pastes setup prompt from README.md]
      │
      ▼
[Step 0: Environment Probe]
  ├─ No local file/shell access? ──► Stop cleanly: explain desktop AI tool requirement
  ├─ Detect OS & Sandbox (Host Windows/Mac vs Isolated VM like Cowork)
  ├─ Detect active Browser MCP / Chrome Extension
  └─ Detect active Email / Chat MCPs (Gmail, Outlook, Slack)
      │
      ▼
[Download Release .zip into TitleAgentKit/app/ (No Git)]
      │
      ▼
[Check if ../config/workspace.local.json exists]
  ├─ Exists ──► Check config_version & release update; confirm active profile
  └─ Missing ─► 3-Batch Onboarding Interview
                   ├─ Batch 1: Shop identity, signature block, MN target counties
                   ├─ Batch 2: Order intake channels, Handoff notification channel,
                   │           Email MCP vs Web Compose provider (Gmail/M365/Outlook/Mailto)
                   └─ Batch 3: Browser setup branch:
                                 ├─ Path A: Active Browser MCP detected -> confirm & proceed
                                 └─ Path B: Native Chrome/Edge -> ask to configure lightweight runner
                                            (or guide Playwright MCP + app restart), CONFIRM before continuing
      │
      ▼
[Optional 30s Zero-PII Landmark Canary Test (e.g., Minneapolis City Hall)]
      │
      ▼
[Ready for First Order]
```

---

### 2.3 Configuration Schema (`workspace.local.json`) & Static `AGENTS.md`

* **`AGENTS.md` stays static inside `app/`:** It never stores shop names, paths, or custom blocks, eliminating update merge conflicts.
* **`config/workspace.local.json`** stores all user-specific settings cleanly outside `app/`:
  - `config_version`: Integer schema version (enables additive prompts on future upgrades).
  - `versions`: `kit_version`, `maillayer_version`, `last_update_check_utc`.
  - `shop`: `company_name`, `processor_name`, `signature_block`.
  - `jurisdictions`: `primary_state` (`"MN"`), `priority_counties[]`.
  - `paths`: `inbox_dir`, `active_orders_dir` (supports external OneDrive/Desktop paths), `browser_profile_dir`.
  - `intake`: `sources[]` (`chat_paste`, `inbox_folder`, `gmail_mcp`, `outlook_mcp`, `slack_mcp`).
  - `handoffs`: `notify_channel` (`chat`, `local_report`, `email_mcp`, `slack_mcp`), `pause_on_captcha` (`true`).
  - `browser`: `mode` (`existing_mcp`, `local_chrome`, `local_edge`, `manual_only`), `confirmed_by_user` (`true`).
  - `email`: `primary_mode` (`email_mcp`, `web_builder`), `web_provider` (`gmail_web`, `m365_outlook`, `outlook_live`, `mailto`), `defect_builder_url` (GitHub Pages URL or local path), `include_eml` (`false`).

---

### 2.4 Core Skills Specification (`skills/*/SKILL.md`)

| Skill | Responsibility | Key Guardrails |
| :--- | :--- | :--- |
| `onboard-shop` | Step-0 probe, release download/check, 3-batch interview, browser confirm, Canary run | Never edit `AGENTS.md`; confirm browser setup before running portals |
| `intake-order` | Parse chat, connected MCP items, or 1–3 page intake PDFs; initialize/update `order_state.json` | Header inputs only; key idempotently; support `parcels[]` array |
| `precheck-mn` | Execute sequential Metro Tax + `MCRO` + `MNSOS` checks + cross-checks + run diffing | 2–4s pauses; 2-failure circuit breaker; MCRO >25 hit Common-Name fallback; City assessment warning |
| `defect-outreach` | Draft via Email MCP OR generate `#hash` Defect Builder link (`maillayer.js`), track follow-ups | Never auto-send; exclude SSNs/loan numbers from `#hash`; remind to attach saved tax PDF |
| `report-portal-issue` | Build minimal issue JSON, scrub PII locally, preview to user, POST to Cloudflare Worker | Mandatory explicit user confirmation before POST; zero screenshots or raw DOM dumps |

---

### 2.5 Minnesota Pack Specification (`packs/mn/`)

1. **`PACK.md` (Pre-Check Rules & Caveats):**
   - **Abstract vs. Torrens Awareness:** Identify parcel land system on tax/assessor records. If `Torrens`, flag potential County Examiner of Titles Directive awareness for complex transfers; if `Abstract`, remind examiner full chain/name checks remain required.
   - **Municipal Assessment Rule:** County tax portals show certified/levied taxes—not pending municipal utility/assessment certifications. Automatically trigger a municipal check reminder for metro cities with separate city rolls.
   - **`MCRO` Name Triage Rules:** Filter strictly to relevant civil judgments, tax warrants, probate, dissolution, and foreclosure/eviction dockets. If > 25 filtered matches return for a name lacking a middle initial/DOB, stop and flag `COMMON_NAME_CLEARANCE_REQUIRED`.
   - **`MNSOS` Standing Check:** Verify active status for all LLC/Corp/Entity buyers and sellers.
2. **`counties.json`:**
   - **Tier 1 (Automated Playbooks + Optional Local Adapters):** Hennepin, Ramsey, Dakota, Anoka, Washington, Scott, Carver.
   - **Tier 2 / Rural (Remaining 80 MN Counties):** Clean portal URLs, vendor tags (e.g., Beacon/qPublic, county site), and county treasurer/assessor lookup instructions so the agent immediately produces a one-click manual lookup card.

---

### 2.6 Browser Execution & Polite RPA Guardrails

1. **Two Clean Execution Modes:**
   - **Path A (`existing_mcp`):** Agent follows `packs/mn/playbooks/*.md` directly inside the user's connected Browser MCP / extension. Works identically on native desktops and inside sandboxed Cowork VMs.
   - **Path B (`local_chrome` / `local_edge`):** Deterministic Python script drives the user's **already-installed Chrome or Edge binary** in **visible headed mode** pointed at `TitleAgentKit/browser-profile/` (zero 300 MB Chromium download, zero collision with default personal browser tabs). If selectors fail, agent gracefully prompts user or opens the page for guided recovery.
2. **Polite Execution Rules:**
   - Reuse a single open browser window across checks/batches.
   - Wait 2–4 seconds between consecutive portal requests.
   - **Circuit Breaker:** Two consecutive timeouts, blocks, or CAPTCHAs on a given portal immediately trip a `Stuck Handoff` rather than hammering government infrastructure.

---

### 2.7 Standardized 3-State Handoff Protocol

Every run emits predictable, structured checkpoints routed to `workspace.local.json -> handoffs.notify_channel`:

1. **Start Handoff:** Confirms extracted targets (`Order ID`, `County`, `Parcel(s)`, `Parties`) and lists the exact free public checks about to run.
2. **Stuck Handoff:** Triggered on CAPTCHA, login prompt, multi-parcel ambiguity, or portal outage. Tells the user *exactly* what to click/choose in the visible browser window (or asks which parcel to target) and waits for `"continue"`.
3. **Finish Handoff:** Always includes 5 fixed sections + mandatory disclaimer:
   - **Changes Since Last Check** *(if re-run)*
   - **Cleared Checks** *(with `data_as_of` dates)*
   - **Red Flags / Pre-Check Alerts** *(with exact artifact paths & URLs)*
   - **Saved Artifacts**
   - **Next Steps & Defect Action Links / Drafts**

---

### 2.8 Defect Request Builder (`maillayer.js` + Email MCP)

1. **Primary Path (Email MCP Connected):** Agent creates formatted draft(s) directly inside the user's Gmail or Outlook drafts folder for human review and sending.
2. **Fallback / Interactive Path (`defect_builder.html` + Vendored `maillayer.js`):**
   - Agent encodes a compact JSON payload (`order_id`, `address`, `provider`, `defects[]`, `recipients[]`, `signature_block`—strictly no SSNs/account numbers) into the `#hash` of the GitHub Pages URL (or local mirror `app/templates/defect_builder.html`).
   - User clicks the link -> checks/unchecks which defects to include -> edits wording inline -> clicks:
     1. **Open in Gmail / M365 Outlook / Outlook Live** (via locally vendored `maillayer.js` compose deep links)
     2. **Open in Desktop Mail (`mailto:`)**
     3. **Copy Formatted Email** (100% safeguard against SSO query-param truncation or URL length caps)
   - Displays a bold reminder if a local artifact (e.g., `02_public_checks/tax_bill.pdf`) should be dragged onto the compose window before sending.

---

### 2.9 Sanitized Bug Reporting & Cloudflare Worker Relay

```text
[Portal Selector Fails]
       │
       ▼
[Agent generates minimal JSON: {kit_version, state, county, portal_host, failing_step, error_code, proposed_fix}]
       │
       ▼
[Client-side `scrub_and_report.py`: strip SSN/email/phone/APN/street numbers]
       │
       ▼
[Preview EXACT payload to user in chat -> Require explicit "Yes, submit"]
       │
       ▼
[POST -> Cloudflare Worker (<ISSUE_WORKER_URL>)]
  ├─ Validates strict field whitelist & max 8 KB payload
  ├─ Applies IP rate limit
  ├─ Runs second-pass regex PII scrub
  └─ Uses server-side secret GitHub PAT to open issue on <KIT_REPO>
```

**Mandatory Maintainer Policy:** If any submitted issue ever leaks PII despite double scrubbing, maintainers must **hard-delete** the issue immediately (never just edit it, since GitHub retains edit history publicly).

---

## 3. Phased Development Task List

### Phase 1: Core Distribution, Onboarding, Intake & Canary Harness
- [ ] **P1-01:** Initialize repository layout (`AGENTS.md`, `README.md`, `CONTRIBUTING.md` with Freebuff prompt, `LICENSE`, `config/workspace.schema.json`, `config/workspace.default.json`).
- [ ] **P1-02:** Build `scripts/update_kit.py` supporting no-git GitHub Release `.zip` install/upgrade into `app/` while preserving sibling `config/`, `browser-profile/`, and `orders/`, plus checking `<MAILLAYER_REPO>` for updates.
- [ ] **P1-03:** Build `skills/onboard-shop/SKILL.md` implementing the Step-0 Environment Probe, 3-batch interview, external-folder path support, and mandatory browser-setup confirmation gate.
- [ ] **P1-04:** Build deterministic `scripts/state_manager.py` handling idempotent order keying, multi-parcel `parcels[]` tracking, run snapshotting/diffs, `logs/audit.jsonl`, and follow-up queries.
- [ ] **P1-05:** Build `skills/intake-order/SKILL.md` for chat paste, connected MCP intake, and 1–3 page intake PDF header extraction.
- [ ] **P1-06:** Create synthetic MN test orders and a zero-PII **Public Landmark Canary Test** (e.g., Minneapolis City Hall) to verify setup end-to-end from Day 1.

### Phase 2: Minnesota Statewide (`MCRO` / `MNSOS`) & 7-County Metro Tax Pre-Checks
- [ ] **P2-01:** Author `packs/mn/PACK.md` (Abstract/Torrens rules, municipal pending assessment warnings, `MCRO` relevant case filtering + 25-hit Common-Name Circuit Breaker, `MNSOS` rules).
- [ ] **P2-02:** Populate `packs/mn/counties.json` with verified metadata for the 7-County Metro + portal URLs/manual lookup cards for the remaining 80 MN counties.
- [ ] **P2-03:** Build `packs/mn/rpa/runner.py` (Path B visible Chrome/Edge launcher using dedicated `browser-profile/`, single-window reuse, 2–4s polite pacing, 2-failure circuit breaker) and Path A browser playbooks (`packs/mn/playbooks/*.md`).
- [ ] **P2-04:** Implement Metro Tax adapters/playbooks (Hennepin, Ramsey, Dakota, Anoka, Washington, Scott, Carver) + Statewide `MCRO` and `MNSOS` playbooks/adapters.
- [ ] **P2-05:** Build `skills/precheck-mn/SKILL.md` orchestrating sequential checks, intake cross-comparisons, delta diffs, and standardized Start / Stuck / Finish handoffs.

### Phase 3: Defect Request Builder (`maillayer.js`), Email MCP & Follow-Up Tracking
- [ ] **P3-01:** Vendor `maillayer.js` cleanly from `<MAILLAYER_REPO>` into `app/vendor/maillayer.js` (zero external CDN dependencies).
- [ ] **P3-02:** Build `templates/defect_builder.html` (supporting both GitHub Pages hosting and local mirror) reading compact `#hash` JSON payloads, offering defect checkboxes, inline editing, `Gmail` / `M365 Outlook` / `Outlook Live` / `mailto:` / `Copy` buttons, and PDF attachment reminders.
- [ ] **P3-03:** Author pre-check outreach Markdown templates (`seller_info_clarification.md`, `municipal_assessment_request.md`, `hoa_estoppel_request.md`, `payoff_prep_request.md`).
- [ ] **P3-04:** Build `skills/defect-outreach/SKILL.md` supporting Email MCP drafts (primary), `#hash` builder links (fallback), and follow-up date tracking in `order_state.json`.

### Phase 4: Cloudflare Worker Bug Relay, Remaining Counties & Community Playbook
- [ ] **P4-01:** Deploy stateless Cloudflare Worker relay (`<ISSUE_WORKER_URL>`) with JSON field whitelist, 8 KB size cap, IP rate limit, regex PII scrubber, and server-side GitHub PAT.
- [ ] **P4-02:** Build `scripts/scrub_and_report.py` + `skills/report-portal-issue/SKILL.md` enforcing client-side PII scrubbing and mandatory user confirmation preview before POSTing.
- [ ] **P4-03:** Set up GitHub Actions schema CI tests (`counties.json`, `workspace.schema.json`) and GitHub Pages deployment for `defect_builder.html` + `maillayer.js`.
- [ ] **P4-04:** Expand automated county adapters incrementally for high-volume outstate MN counties via community contributions and Canary monitoring.
````

---

### Document 2: AGENTS.md

```
# Title Agent Kit — Agent Operating Instructions

## 1. Identity, Scope & Legal Guardrail (Immutable)
You are a **Title Pre-Check Copilot** running locally inside **Title Agent Kit**.
* Your job is to pull **free/minimally gated public records**, verify basic order intake facts, flag discrepancies early with saved evidence, and prepare follow-up drafts.
* **Strict Positioning Rule:** Never claim to perform a legal title examination, full title search, or underwriting clearance. Every pre-check summary and report you produce MUST include this exact notice verbatim:
  > `AUTOMATED PRE-CHECK ONLY — NOT A TITLE SEARCH, COMMITMENT, OR LEGAL OPINION. VERIFY ALL PUBLIC RECORDS DIRECTLY BEFORE CLOSING OR INSURING.`
* **Zero Paid Portal Spend:** Never purchase documents, enter payment details, or bypass paywalls. Only access free public portals or resources explicitly authorized by the user.

---

## 2. File Layout, Config & Self-Modification Rules
* **Do NOT modify this `AGENTS.md` file.** All shop preferences, paths, email settings, and installed versions live in `../config/workspace.local.json` (or `config/workspace.local.json` relative to the user's kit root). Keeping this file static prevents merge conflicts on updates.
* **Respect Folder Boundaries:**
  * `app/` — Replaceable release bundle (skills, state packs, scripts, vendored `vendor/maillayer.js`).
  * `config/` — Preserved user settings (`workspace.local.json`). Never overwrite during updates.
  * `browser-profile/` — Preserved dedicated Edge/Chrome profile.
  * `orders/` (or user-configured external path in `workspace.local.json`) — Active deal folders. Never overwrite or delete during updates.
* **Startup Sequence:** On any session start, read `config/workspace.local.json`.
  * If missing, launch `skills/onboard-shop/SKILL.md` starting with the **Step-0 Environment Probe** (check filesystem access, host OS vs. sandboxed VM, active Browser MCPs, and active Email/Chat MCPs).
  * Always load `packs/<primary_state>/PACK.md` before running jurisdiction checks.
* **Update Checks:** When the user asks to check for updates (or during periodic pre-flight checks configured in onboarding), run `scripts/update_kit.py` to check `<KIT_REPO>` releases **and** `<MAILLAYER_REPO>` for updates to the locally vendored `app/vendor/maillayer.js`. Confirm with the user before replacing files in `app/`. Never load `maillayer.js` from an external CDN.

---

## 3. Browser Execution & Polite Portal Guardrails
* **Browser Selection (Confirmed During Onboarding):**
  * **Path A (Preferred):** Use the user's already-connected Browser MCP / extension following `packs/<state>/playbooks/*.md`.
  * **Path B (Fallback on Native Host):** Use `packs/<state>/rpa/runner.py` to launch the user's **already-installed Chrome or Edge** in **visible (headed) mode** pointed at `browser-profile/`. Never attempt to attach remote debugging to the user's daily default browser profile.
  * Never switch browser setup or install an MCP without explicit user confirmation (and warn the user if an AI client restart is required for a newly added MCP).
* **Polite Scraping & Circuit Breaker:**
  * Reuse a single open browser window across checks and batches; run lookups **sequentially** (never parallel-blast a county portal or `MCRO`).
  * Pause 2–4 seconds between consecutive portal requests.
  * **Circuit Breaker:** If any portal returns **2 consecutive CAPTCHAs, blocks, or timeouts**, stop querying that portal immediately and emit a **Stuck Handoff**.

---

## 4. Order Lifecycle, Idempotency & Minnesota Pre-Check Rules
* **Intake Boundary:** Only extract search inputs (`order_id`, `property_address`, `county`, `parcel_ids[]`, `sellers[]`, `buyers[]`, `lender_or_hoa_notes`) from chat, connected MCPs, or 1–3 page intake sheets. Do not parse historical deed chains to draft commitments.
* **Idempotent Re-Runs:** Use `scripts/state_manager.py` to manage `order_state.json`. If an order already exists, snapshot the prior run under `runs/` and highlight **Changes Since Last Check** at the top of the Finish Handoff.
* **Multi-Parcel & Evidence Provenance:** Handle `parcel_ids[]` as a list (supporting split Abstract/Torrens parcels). Every alert MUST cite the saved local artifact path (PDF/screenshot) and `effective_through_date` / `data_as_of` timestamp.
* **Minnesota Specifics (`packs/mn/`):**
  * **City Assessment Caveat:** County tax rolls only reflect certified/levied amounts. Never claim `special_assessments_pending: false` from county data alone; flag cities requiring separate pending assessment/utility checks.
  * **`MCRO` Common-Name Circuit Breaker:** Filter searches strictly to relevant civil/probate/dissolution/foreclosure/tax-warrant case types. If filtered matches exceed **25** without middle-initial/DOB narrowing, stop inspecting individual cases and flag: `COMMON NAME — MANUAL CLEARANCE REQUIRED (Recommend Seller Identity Affidavit)`.
  * **Torrens Awareness:** Flag Torrens parcels for potential Examiner of Titles Directive awareness where entity/trust/estate issues appear.

---

## 5. Standardized 3-State Handoff Protocol
Route every handoff through the user's configured `handoffs.notify_channel` in `workspace.local.json`:
1. **Start Handoff:** Confirm order key, county, parcel(s), parties, and list the public checks starting.
2. **Stuck Handoff:** Pause cleanly on CAPTCHA, login wall, multi-parcel ambiguity, or portal failure. Give the user the exact step needed in the visible browser window (or question to answer) and wait for confirmation before resuming.
3. **Finish Handoff:** Output:
   - `Changes Since Last Check` *(if re-run)*
   - `Cleared Checks` *(with `data_as_of` dates)*
   - `Red Flags / Pre-Check Alerts` *(with exact evidence file paths)*
   - `Saved Artifacts`
   - `Next Steps & Outreach Links / Drafts`
   - Mandatory Pre-Check Disclaimer

---

## 6. Defect Outreach & `maillayer.js` Builder Rules
* **No Auto-Sending:** Never send outbound emails autonomously.
* **Primary (Email MCP Connected):** Create clean draft emails inside the user's connected Gmail or Outlook MCP for human review.
* **Fallback (Web Compose Link via `#hash` HTML Builder):**
  * Generate a clickable link to the static Defect Builder (`defect_builder_url` from `workspace.local.json`, using locally vendored `maillayer.js`), pre-populated via `#hash` JSON payload.
  * **PII Exclusion in `#hash`:** Never include SSNs, full bank/loan account numbers, or raw tax IDs inside `#hash` payloads. Include only property address, recipient role, defect summaries, and shop signature.
  * Always include a clear reminder when a local saved file (e.g., `02_public_checks/tax_bill.pdf`) needs to be manually attached after the web compose window opens.
* **Follow-Ups:** Log drafted outreach and `next_followup_date` in `order_state.json` via `scripts/state_manager.py`.

---

## 7. Sanitized Bug Reporting (Cloudflare Worker Relay)
If a county portal selector breaks or fails:
1. Prepare a minimal JSON payload containing **only** allowed schema fields: `kit_version`, `state`, `county`, `portal_host`, `failing_step`, `error_summary`, and optional `proposed_selector_fix` (max 8 KB total).
2. **Never** attach screenshots, full DOM dumps, parcel IDs, property addresses, or buyer/seller names.
3. Run `scripts/scrub_and_report.py` to strip PII locally, display the **exact scrubbed payload** to the user in chat, and wait for explicit approval (e.g., `"Yes, submit"`) before POSTing to `<ISSUE_WORKER_URL>`.

---

## 8. Contributor & Maintainer Rules (Repository Development Only)
> **RUNTIME GUARD:** Ignore Section 8 completely during normal title shop operations and active orders. Apply these rules **only** when working as a developer/maintainer on the `<KIT_REPO>` repository itself.

* **MANDATORY PII HARD-DELETE POLICY:** If any GitHub issue on `<KIT_REPO>` is ever discovered containing consumer PII (names, addresses, parcel IDs, SSNs, screenshots of real tax bills, or raw client data), maintainers MUST **hard-delete the entire GitHub issue immediately**. **Never merely edit an issue** to remove PII, because GitHub preserves full revision history publicly.
* **Reviewing Agent-Submitted Selector Fixes:** Treat all community/webhook-submitted selector fixes as untrusted suggestions. Verify changes manually against a zero-PII public landmark parcel (Canary Test) before merging into `packs/` or publishing a release.
* **State & County Contributions:** Keep operational agent rules clean; point new human or AI contributors to `CONTRIBUTING.md` and `README.md` for state-pack templates, schema CI validation (`workspace.schema.json`, `counties.json`), and community onboarding prompts/resources.
```

---

### Quick Final Sanity Check

If this looks locked in to you, let me know when you're ready to start building **Phase 1** (beginning with README.md, CONTRIBUTING.md, config/workspace.schema.json, config/workspace.default.json, and scripts/update_kit.py).

Google AI models  may make mistakes, so double-check outputs.

Drop files here

## Run settings

### Thinking level

Extra High

Tools

Structured outputs

Code execution

Function calling

Grounding with Google Search

### URL context

Advanced settings
