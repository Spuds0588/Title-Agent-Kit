# Title Agent Kit Recorder (Chrome / Edge extension)

A small MV3 extension with two jobs:

1. **Record** a lookup you already do by hand on a county portal, and export a
   JSON recipe the kit can replay.
2. **Run** an existing recipe on the tab you are looking at, and show the
   extracted fields so you can confirm the selectors before trusting them.

It exists because Minnesota county portals cannot be reliably scraped from
scripts: Beacon sits behind a terms modal and a WAF, Dakota and Carver are WebGL
mapping apps, Anoka and Washington are session/postback SPAs. One recorded human
session is the fastest honest way to make those portals automatic.

## Install (30 seconds, unpacked)

1. Open `chrome://extensions` (or `edge://extensions`).
2. Turn on **Developer mode**.
3. Click **Load unpacked** and select this `extension/` folder.
4. Pin the extension so you can see the **REC** badge.

Updates: after `app/` is replaced by a kit update, click **Reload** on the
extension card. No store, no review, no account.

## Record a portal

1. Open the portal and get to the page where you would normally type the parcel
   ID or address.
2. Click the extension → **Start recording** (badge turns red).
3. Do the lookup exactly as you normally would: type the ID or address, click
   Search, open the parcel, scroll to the tax section.
4. Click **Stop**.
5. **Copy recipe JSON** or **Download .json**.

What gets captured: the URL of each page, the label/field/selector/value of every
input you touched, and every button you clicked. What does **not** get captured:
cookies, passwords, network traffic, anything from other tabs, or anything you
did while not recording.

## Fill in the extract block

The recorder can see your inputs but not what you consider important in the
results. Open the JSON and set the `extract` block from the labels printed on the
results page:

```json
"extract": {
  "strategy": "labeled_lines",
  "labels": {
    "owner_name": "Owner name",
    "land_system": "Abstract or Torrens",
    "total_tax": "Total Tax"
  }
}
```

`labeled_lines` is the default because parcel pages are usually label/value text,
which survives CSS redesigns. Use `"strategy": "css"` with a `selectors` map, or
`"strategy": "table_rows"` for result tables.

Then set `verified_utc` to the date you confirmed it and add
`verification_evidence` (which parcel/address you used — always a public
landmark, never a client file).

## Save it into the kit

```
app/packs/mn/rpa/adapters/<county>_tax.json
```

Update `app/packs/mn/counties.json` for that county: `tier:
"recipe_unverified"`, `adapter: "<county>_tax.json"`, `portal_url`, `search_by`,
and delete `needs_recording`. Then:

```bash
python3 scripts/validate.py
python3 packs/mn/rpa/runner.py --county <County> --parcel <landmark PID> --headed --json
```

One clean run promotes it from `recipe_unverified` to `automated`.

## Run a recipe here

**Run a recipe** loads a JSON file, fills in parcel/address/entity, and executes
it in the current tab using the same step semantics as the Python runner:
`fill`, `click`, `press`, `wait`, `waitFor`, `dismiss`, `extract`.

Useful when you want to test selectors in the real browser before touching the
command-line runner.

## Permissions, honestly

- `host_permissions: <all_urls>` — the recorder has to work on whichever county
  portal you are on, and county URLs change. It only reads pages while a
  recording session is active or when you click **Run**.
- `storage` — the session lives in `chrome.storage.local` on your machine.
- `downloads` — to save the recipe JSON.
- `activeTab`, `scripting` — to re-attach after a reload.

There is no analytics, no remote endpoint, and no network code in the extension.
`grep -r "fetch(" extension/` returns nothing.

## Troubleshooting

- **"No response" when running a recipe:** reload the portal tab. A page loaded
  before the extension was installed has no content script.
- **Session modal blocks everything** (Beacon): click Agree first; record that
  click so the recipe dismisses it with `{"action":"dismiss","text":"Agree"}`.
- **Inputs not captured:** some apps replace the DOM on every keystroke. Record
  again after the field settles, or hand-write that `fill` step.
- **Recipe works in the popup but not in the runner:** compare selectors — the
  popup may have matched inside a different frame. Set `"all_frames": true` in
  the manifest only if you know the portal is framed.
