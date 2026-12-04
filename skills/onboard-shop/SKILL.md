# Skill: onboard-shop

> `AUTOMATED PRE-CHECK ONLY — NOT A TITLE SEARCH, COMMITMENT, OR LEGAL OPINION. VERIFY ALL PUBLIC RECORDS DIRECTLY BEFORE CLOSING OR INSURING.`

Sets up a shop in under five minutes, with no git and no terminal work from the
human. Runs on first session, or whenever `config/workspace.local.json` is
missing or its `config_version` is behind `config/workspace.schema.json`.

## Step 0 — environment probe (do this first, do not skip)

Check, in order, and report findings in one short block:

1. **Filesystem write access.** Create and delete `config/.probe`. If it fails,
   stop: "This AI tool cannot write files, so the kit cannot hold your config or
   orders. Open the folder in a desktop agent (Claude Code, Cowork, Cursor,
   Freebuff) and paste the same setup prompt." Do not continue.
2. **Host OS.** Linux / macOS / Windows, and whether this is a sandbox or VM
   (a VM is fine; it only changes which browser path works).
3. **Browser.** Find Chrome/Edge:
   `python3 -c "import sys; sys.path.insert(0,'app/packs/mn/rpa'); from cdp import find_browser; print(find_browser())"`
   Also ask whether a browser MCP/extension is already connected to this tool.
4. **Email/chat MCPs.** Gmail, Outlook, Slack connected? This decides draft mode.
5. **Version.** Read `config/workspace.default.json` → `versions.kit_version`.

Record findings in the Start handoff. Never promise automation before Step 0
passes.

## Step 1 — shop & jurisdiction (batch 1)

Ask for, in one message:

- company name
- processor name + signature block (3–5 lines, as it should appear on emails)
- contact email for defect outreach
- priority counties (default: the 7-county metro)
- statewide checks on/off (MCRO, MNSOS — default on)

Do not ask for anything already present on disk.

## Step 2 — intake, handoffs & email (batch 2)

- **How do orders arrive?** chat paste, drop folder `orders/inbox/`, or an
  existing Gmail/Outlook/Slack MCP. Multi-select is fine.
- **Where should Start / Stuck / Finish go?** `chat`, `local_report`,
  `email_mcp`, or `slack_mcp`.
- **Email drafting:** if an email MCP is connected, use `email_mcp` (drafts
  only). Otherwise `web_builder` plus a provider: `gmail_web`, `m365_outlook`,
  `outlook_live`, or `mailto`.
- Confirm the privacy note out loud: files stay local, but anything read into the
  agent's context passes through the user's chosen LLM provider.

## Step 3 — browser setup (batch 3, confirmation required)

- If a browser MCP is connected: propose `existing_mcp`, explain that the agent
  will follow `packs/mn/playbooks/*.md` inside it, and **wait for a yes**.
- Otherwise, if Chrome/Edge exists: explain Path B in one paragraph — a dedicated
  profile in `browser-profile/`, a visible window, no second browser download —
  and **wait for a yes** before launching anything.
- If neither: set `manual_only`, generate manual cards, and say plainly that
  portal checks will be human lookups until they install a browser.
- If the user wants a new MCP, warn that the AI client usually needs a restart
  before the tools appear.

Never start a browser, install an extension, or change the mode without explicit
confirmation.

## Step 4 — write config

Copy `config/workspace.default.json` → `config/workspace.local.json`, fill it,
set `browser.confirmed_by_user`, then validate:

```bash
python3 app/scripts/validate.py
```

Fix every reported problem before continuing. If the schema file itself is
missing, stop — the install is incomplete.

## Step 5 — zero-PII canary (30 seconds)

Purpose: prove the browser path works without touching client data. Use a public
building:

- **Hennepin:** PID `22-029-24-42-0128` (350 5th St N, Minneapolis) — verified
  working recipe.
- **Ramsey:** `15 Kellogg Blvd W, Saint Paul` — parcel `062822130220`.
- **MNSOS:** business name `Target Corporation` — status `Active`.

Run:

```bash
python3 app/scripts/verify_live_adapters.py --only hennepin_tax --artifacts /tmp/tak-canary
```

This drives the shipped Hennepin adapter through the real runner and compares the
result with a zero-PII baseline, so it checks the whole path, not just that a
browser opened. Exit `0` prints `PASS` with the owner name, parcel ID and total
tax; exit `4` prints the Stuck reason (no browser, portal blocked, connection
refused). Report which one happened and never describe a Stuck as a pass.

Then send one Finish handoff confirming the canary and stating that no client
data was used.

If the canary fails: report the exact error, do **not** silently fall back to
manual mode, and offer to record the portal with the helper extension.

## Step 6 — hand off

- Summarise: versions, mode, channels, counties, what is automated vs manual.
- Point at `extension/RECORDING_CHECKLIST.md` and explain that recording a county
  portal is what turns it from manual into automatic.
- Say how to start the first order: paste it in chat or drop it in
  `orders/inbox/`, then "run the pre-check".
- Exit criteria: config validates, canary passed or explicitly deferred, no
  promises made about unpaid portals.
