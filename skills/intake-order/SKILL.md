# Skill: intake-order

Turns an order into a deterministic deal folder. Header inputs only — no deed
chain, no commitment drafting.

## Sources (only when the user asks)

1. **Chat paste** — the order text inline.
2. **`orders/inbox/`** — any file dropped there. Read it when invoked; do not
   watch the folder in the background.
3. **Connected MCP** (Gmail/Outlook/Slack) — read the specific message the user
   names. Never roam a mailbox.

## Extract exactly these fields

| Field | Notes |
|---|---|
| `order_id` | order/file number as written. Primary key. |
| `property_address` | full street address, city, ZIP if present |
| `county` | Minnesota county; if absent, infer from city **and say you inferred it** |
| `parcel_ids[]` | every PID on the sheet. Multiple parcels are normal (split Abstract/Torrens). Keep the county's formatting; the runner strips punctuation. |
| `sellers[]` | names + `type` (`individual` / `entity` / `trust` / `estate`) |
| `buyers[]` | same shape |
| `lender_or_hoa_notes` | payoff contact, HOA name, loan number **without** the account digits |

Do **not** extract: legal descriptions to interpret, vesting history, lien
amounts from the contract, or anything that requires reading recorded documents.

If a field is missing, leave it `null` and list it in `INTAKE_INCOMPLETE`. Ask at
most one grouped question; never stall the whole intake on a missing HOA name.

## Steps

1. Write the raw source into `orders/<key>/01_intake/` before parsing (PDF as-is,
   pasted text as `order.md`). Provenance first.
2. Build `order.json`:

```json
{
  "order_id": "2026-0417",
  "property_address": "1234 Main St, Anoka, MN 55303",
  "county": "Anoka",
  "state": "MN",
  "parcel_ids": ["12-34-56-78-0001"],
  "sellers": [{"name": "Jane Q Seller", "type": "individual"}],
  "buyers": [{"name": "Acme Holdings LLC", "type": "entity"}],
  "lender_or_hoa_notes": "Payoff: First Bank; HOA: none known"
}
```

3. Create or update the deal folder:

```bash
python3 app/scripts/state_manager.py init --order orders/<key>/order.json
```

The command prints `order_key`, `path` and `created`. If `created` is `false`,
this is a **re-run** — snapshot before overwriting anything:

```bash
python3 app/scripts/state_manager.py snapshot --key <key> --reason pre-rerun
```

4. Send the **Start handoff**: order key, county, parcels, parties, and the exact
   checks about to run (county tax per parcel, MCRO per party, MNSOS per entity).
5. Stop. Pre-checks are a separate skill the user triggers.

## Keying rules

- `order_id` present → key is the slugified order ID.
- Otherwise `county-address-hash` from the normalized address, so "350 5th Street
  North" and "350 5TH ST N" land in the same folder.
- Never key on seller name, date received, or a random suffix.

## Guardrails

- One order per invocation. If the user pastes five orders, ask whether to
  process them one at a time (recommended) or queue them, then do that.
- Personal data stays in `orders/`, never in `config/`, never in a commit.
- If the paste contains SSNs or full account numbers, say so and do not copy them
  into `order.json` — put a placeholder and ask the human to keep the source file
  in `01_intake/`.
