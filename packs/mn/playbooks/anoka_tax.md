# Anoka County — tax & parcel pre-check

- **Portal:** https://prtpublicweb.co.anoka.mn.us/search/commonsearch.aspx?mode=combined
- **Vendor:** GCS / Aumentum Public Access
- **Status:** 🟡 **recipe_unverified** — selectors confirmed live 2026-12-04;
  **the portal was returning "The System is currently unavailable due to
  maintenance" for every search that day**, so results are unverified
- **Automated by:** `packs/mn/rpa/adapters/anoka_tax.json`

## Steps

1. Open the search URL. You are redirected to
   `/Search/Disclaimer.aspx?FromUrl=…` — click **Agree** (`#btAgree`).
2. You land on **Basic Search**. Two ways in:
   - **Parcel ID:** `#inpParid` (no dashes), then `#btSearch`.
   - **Address:** `#inpNumber` (house number) + `#inpStreet` (street name only,
     no type suffix), then `#btSearch`.
3. Results are a list. Open the parcel row, then read the tax/assessment tabs.
4. **Also check `Multi Year Search`** when the order needs history — it shows
   prior-year statements, which is how you see a delinquency pattern rather than
   a single bad year.

## Data freshness

The search page prints **`Data Current as of <date>`** (e.g. December 04, 2026).
Use that as `data_as_of`.

## Maintenance mode

If the page contains **"The System is currently unavailable due to
maintenance."**, stop immediately:

- Do **not** retry more than the circuit breaker allows.
- Emit a Stuck handoff: "Anoka's public portal is down for maintenance as of
  <time>. I can retry later, or you can read it at the counter / county site."
- Never report Anoka taxes as clear when this text is present.

## Gotchas

- Anoka's disclaimer is legally meaningful; the human accepted it in their own
  browser session, which is why the kit drives a visible window rather than
  posting forms server-side.
- The same vendor (GCS Public Access) runs Scott County, so fixes here often
  transfer there.
- `Sales Search` and `Map Search` are separate tabs; sales history is useful
  context but is not part of the v1 flag set.
