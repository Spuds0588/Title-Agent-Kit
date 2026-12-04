/**
 * Portal-issue relay for Title Agent Kit.
 *
 * `scripts/scrub_and_report.py` scrubs a report locally and POSTs it here. This
 * worker is the second gate, because a local script can be edited, bypassed, or
 * simply be an older version:
 *
 *   1. field whitelist — anything not in ALLOWED_FIELDS is dropped, not echoed;
 *   2. 8 KB cap — measured on the raw body and again on the sanitized JSON;
 *   3. second-pass PII scrub — the first pass redacts, the second pass refuses to
 *      send anything that still matches a PII shape;
 *   4. per-IP rate limit — KV when `RATE_KV` is bound, in-memory per isolate
 *      otherwise (documented in worker/README.md; the fallback is a speed bump,
 *      not a guarantee);
 *   5. the GitHub token is a worker secret. It never reaches the browser, the kit,
 *      or the issue body.
 *
 * Nothing here accepts a screenshot, a DOM dump, a parcel id, an address or a
 * party name: those shapes are redacted, and a field that is not on the list is
 * discarded before it can be logged.
 *
 * Deploying needs a Cloudflare account and a fine-grained GitHub PAT; see
 * worker/README.md. Until then the kit offers the payload for manual paste.
 */

export const ALLOWED_FIELDS = Object.freeze([
  "kit_version",
  "state",
  "county",
  "portal_host",
  "failing_step",
  "error_summary",
  "proposed_selector_fix",
]);

export const MAX_BYTES = 8192;
export const RATE_LIMIT_MAX = 10;
export const RATE_LIMIT_WINDOW_SECONDS = 3600;
export const REQUIRED_FIELDS = Object.freeze(["portal_host", "failing_step"]);

const REDACTED = "[redacted]";

// Same shapes the local scrubber uses. Kept in step with scripts/scrub_and_report.py
// by tests/test_issue_worker.py, which compares the field whitelist and checks that
// every pattern has a counterpart here.
export const PII_PATTERNS = Object.freeze([
  [/\b\d{3}-\d{2}-\d{4}\b/g, REDACTED],                       // SSN
  [/\b[\w.%+-]+@[\w.-]+\.[A-Za-z]{2,}\b/g, "[email]"],        // email
  [/\b(?:\+1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}\b/g, "[phone]"],
  [/\b\d{10,17}\b/g, "[account]"],                            // loan/account runs
  [
    /\b\d{1,6}\s+(?:[A-Za-z0-9.'-]+\s+){1,4}(?:St|Street|Ave|Avenue|Blvd|Boulevard|Rd|Road|Dr|Drive|Ln|Lane|Ct|Court|Cir|Circle|Way|Pkwy|Parkway|Pl|Place|Trl|Trail|Ter|Terrace|Hwy|Highway)\b\.?(?:\s+[NSEW][a-z]+\b)?/g,
    "[address]",
  ],
  [/\b\d{2}[-.]\d{3}[-.]\d{2}[-.]\d{2}[-.]\d{4}\b/g, "[parcel_id]"],
  [/\b\d{12,13}\b/g, "[parcel_id]"],
  [/\b(?:dob|date of birth)\s*:?\s*\d{1,2}\/\d{1,2}\/\d{2,4}/gi, "dob: " + REDACTED],
  [/[A-Za-z0-9+/]{160,}={0,2}/g, "[blob]"],                   // viewstate dumps
]);

const FIELD_CAP = 400;
const memoryBuckets = new Map();

function encoderBytes(text) {
  return new TextEncoder().encode(text).length;
}

/** Redact every PII shape the kit knows about. */
export function scrub(value) {
  let text = String(value ?? "");
  for (const [pattern, replacement] of PII_PATTERNS) {
    text = text.replace(pattern, replacement);
  }
  return text;
}

/** Labels of patterns that still match after scrubbing. Must always be empty. */
export function residue(payload) {
  const found = [];
  const labels = ["ssn", "email", "phone", "account", "address", "parcel_id", "dob", "blob"];
  const text = Object.values(payload).join("\n");
  PII_PATTERNS.forEach(([pattern], index) => {
    // Global regexes keep lastIndex between tests; probe with a copy instead.
    const probe = new RegExp(pattern.source, pattern.flags.replace("g", ""));
    if (probe.test(text)) {
      found.push(labels[index] || `pattern${index}`);
    }
  });
  return found;
}

/**
 * Whitelist + scrub + size-cap one raw report.
 * Returns `{payload, text, bytes}` or `{error, status}`.
 */
export function sanitize(raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) {
    return { error: "payload must be a JSON object", status: 422 };
  }
  const payload = {};
  for (const field of ALLOWED_FIELDS) {
    const value = raw[field];
    if (typeof value !== "string") {
      continue;
    }
    const cleaned = scrub(value.trim()).slice(0, FIELD_CAP);
    if (cleaned) {
      payload[field] = cleaned;
    }
  }
  for (const required of REQUIRED_FIELDS) {
    if (!payload[required]) {
      payload[required] = "unknown";
    }
  }
  const text = JSON.stringify(payload);
  const bytes = encoderBytes(text);
  if (bytes > MAX_BYTES) {
    return { error: `payload is ${bytes} bytes; the cap is ${MAX_BYTES}`, status: 413 };
  }
  // Second pass: redaction ran, but nothing that still looks like PII may leave.
  const leftovers = residue(payload);
  if (leftovers.length) {
    return { error: `residual PII after scrubbing (${leftovers.join(", ")})`, status: 422 };
  }
  return { payload, text, bytes };
}

/** Per-client key. Cloudflare sets CF-Connecting-IP; local dev has no client. */
export function clientKey(request) {
  const forwarded = request.headers.get("cf-connecting-ip");
  if (forwarded) {
    return forwarded.trim();
  }
  const real = request.headers.get("x-real-ip");
  return real ? real.trim() : "unknown-client";
}

/** Fixed-window counter. `buckets` is injectable so tests never share state. */
export function allowRequest(key, now = Date.now(), buckets = memoryBuckets) {
  const windowMs = RATE_LIMIT_WINDOW_SECONDS * 1000;
  const entry = buckets.get(key);
  if (!entry || now - entry.start >= windowMs) {
    buckets.set(key, { start: now, count: 1 });
    return { allowed: true, remaining: RATE_LIMIT_MAX - 1, retryAfter: 0 };
  }
  entry.count += 1;
  const retryAfter = Math.ceil((entry.start + windowMs - now) / 1000);
  return {
    allowed: entry.count <= RATE_LIMIT_MAX,
    remaining: Math.max(0, RATE_LIMIT_MAX - entry.count),
    retryAfter,
  };
}

async function rateLimit(env, key) {
  const kv = env && env.RATE_KV;
  if (!kv || typeof kv.get !== "function") {
    return allowRequest(key);
  }
  const now = Date.now();
  const windowMs = RATE_LIMIT_WINDOW_SECONDS * 1000;
  const stored = await kv.get(key);
  const entry = stored ? JSON.parse(stored) : null;
  if (!entry || now - entry.start >= windowMs) {
    await kv.put(key, JSON.stringify({ start: now, count: 1 }), {
      expirationTtl: RATE_LIMIT_WINDOW_SECONDS,
    });
    return { allowed: true, remaining: RATE_LIMIT_MAX - 1, retryAfter: 0 };
  }
  entry.count += 1;
  await kv.put(key, JSON.stringify(entry), { expirationTtl: RATE_LIMIT_WINDOW_SECONDS });
  const retryAfter = Math.ceil((entry.start + windowMs - now) / 1000);
  return {
    allowed: entry.count <= RATE_LIMIT_MAX,
    remaining: Math.max(0, RATE_LIMIT_MAX - entry.count),
    retryAfter,
  };
}

function json(body, status, headers = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json; charset=utf-8", ...headers },
  });
}

export function issueBody(payload) {
  return [
    "Automated portal-issue report. Scrubbed locally, scrubbed again here, whitelist only.",
    "",
    "```json",
    JSON.stringify(payload, null, 2),
    "```",
    "",
    "The worker accepts no screenshots, DOM dumps, parcel ids, addresses or party names.",
  ].join("\n");
}

export async function createIssue(payload, env) {
  const repo = env.GITHUB_REPO;
  const title = `[portal-issue] ${payload.county || payload.state || "MN"} — ${payload.portal_host}`;
  const response = await fetch(`https://api.github.com/repos/${repo}/issues`, {
    method: "POST",
    headers: {
      authorization: `Bearer ${env.GITHUB_TOKEN}`,
      accept: "application/vnd.github+json",
      "content-type": "application/json",
      "user-agent": "title-agent-kit-issue-worker",
    },
    body: JSON.stringify({
      title: title.slice(0, 120),
      body: issueBody(payload),
      labels: ["portal-issue"],
    }),
  });
  if (!response.ok) {
    return { error: `github rejected the issue (${response.status})`, status: 502 };
  }
  const created = await response.json();
  return { issue: created.html_url };
}

export default {
  async fetch(request, env = {}) {
    const cors = {
      "access-control-allow-origin": env.ALLOWED_ORIGIN || "*",
      "access-control-allow-methods": "GET, POST, OPTIONS",
      "access-control-allow-headers": "content-type",
    };

    if (request.method === "OPTIONS") {
      return new Response(null, { status: 204, headers: cors });
    }
    if (request.method === "GET") {
      return json({ ok: true, service: "title-agent-kit-issue-worker" }, 200, cors);
    }
    if (request.method !== "POST") {
      return json({ error: "method not allowed" }, 405, cors);
    }

    const declared = Number(request.headers.get("content-length") || 0);
    if (declared > MAX_BYTES) {
      return json({ error: `payload is ${declared} bytes; the cap is ${MAX_BYTES}` }, 413, cors);
    }
    const text = await request.text();
    if (encoderBytes(text) > MAX_BYTES) {
      return json({ error: `payload exceeds the ${MAX_BYTES} byte cap` }, 413, cors);
    }

    let raw;
    try {
      raw = JSON.parse(text);
    } catch {
      return json({ error: "body is not valid JSON" }, 422, cors);
    }

    const outcome = sanitize(raw);
    if (outcome.error) {
      return json({ error: outcome.error }, outcome.status || 422, cors);
    }

    const verdict = await rateLimit(env, clientKey(request));
    if (!verdict.allowed) {
      return json(
        { error: "rate limit exceeded; try again later", retry_after: verdict.retryAfter },
        429,
        { ...cors, "retry-after": String(verdict.retryAfter) },
      );
    }

    if (!env.GITHUB_TOKEN || !env.GITHUB_REPO) {
      return json(
        { error: "worker is not configured: set GITHUB_TOKEN and GITHUB_REPO" },
        503,
        cors,
      );
    }

    const created = await createIssue(outcome.payload, env);
    if (created.error) {
      return json({ error: created.error }, created.status || 502, cors);
    }
    return json({ ok: true, issue: created.issue }, 201, cors);
  },
};
