# Portal-issue relay (Cloudflare Worker)

`scripts/scrub_and_report.py` scrubs a portal-issue report on the user's machine and
can POST it to a worker. This directory is that worker: a second gate, because a
local script can be old, edited, or skipped.

It is deliberately small and dependency-free:

- **Field whitelist** — only `kit_version`, `state`, `county`, `portal_host`,
  `failing_step`, `error_summary`, `proposed_selector_fix` survive. Anything else
  is dropped before it can be logged.
- **8 KB cap** — checked on the declared length, the raw body, and the sanitized
  JSON.
- **Two-pass PII scrub** — pass one redacts (SSN, email, phone, account runs,
  street addresses, parcel ids, DOB, long blobs); pass two refuses to send a body
  that still matches any of those shapes.
- **Per-IP rate limit** — 10/hour. With a `RATE_KV` namespace bound it holds across
  isolates; without it the counter is per isolate, which is a speed bump and is
  described as such rather than claimed as a guarantee.
- **GitHub token stays server-side** — a worker secret. It never reaches the kit,
  the browser, or the issue body.

No screenshots, DOM dumps, parcel ids, addresses or party names are accepted, by
shape — not by trusting the sender.

## Run the tests (no account needed)

```bash
cd worker && node --test issue-worker.test.mjs
```

They exercise the whitelist, both size caps, redaction, the residual-PII refusal,
the rate limit, the misconfiguration path, and the GitHub call (with `fetch`
stubbed), so the contract is verified locally. `tests/test_issue_worker.py` runs
the same script from the Python suite, so CI covers it.

## Deploy (owner step)

Deploying needs a Cloudflare account and a GitHub token — that is why the kit
ships the code but not a live URL:

1. `npx wrangler login` (or `CLOUDFLARE_API_TOKEN` in your environment).
2. `cd worker && npx wrangler deploy`. Note the printed `*.workers.dev` URL.
3. Create a **fine-grained** GitHub PAT limited to this repository with
   **Issues: write** only. Do not reuse a classic token.
4. ```bash
   npx wrangler secret put GITHUB_TOKEN   # paste the PAT
   npx wrangler secret put GITHUB_REPO    # e.g. Spuds0588/Title-Agent-Kit
   ```
5. Optional: `npx wrangler secret put ALLOWED_ORIGIN` to restrict CORS.
6. Optional but recommended: create a KV namespace and uncomment the binding in
   `wrangler.toml`, so the rate limit is global instead of per isolate.
7. In `config/workspace.local.json`, set
   `diagnostics.issue_worker_url` to the deployed URL, then
   `python3 scripts/validate.py`.

Until step 7 exists, the kit's fallback is unchanged and correct: show the exact
scrubbed JSON and let the human paste it into an issue by hand.

## Why the worker cannot be "finished" from here

The code, its tests and its contract are in the repository. What is missing is an
account to deploy it to and a token to file issues with. No amount of local work
substitutes for that: a worker with no deployed URL changes nothing for the user,
and a token committed to the repo would be a credential leak.
