/**
 * Contract tests for the portal-issue relay.
 *
 * These need no Cloudflare account and no network: `fetch` is stubbed, and the
 * worker is exercised through its exported `fetch` handler, so what is tested is
 * what is deployed. Run with `node --test issue-worker.test.mjs`.
 */

import test from "node:test";
import assert from "node:assert/strict";

import worker, {
  ALLOWED_FIELDS,
  MAX_BYTES,
  RATE_LIMIT_MAX,
  sanitize,
  scrub,
  residue,
  issueBody,
} from "./issue-worker.js";

const CONFIGURED = {
  GITHUB_TOKEN: "test-token",
  GITHUB_REPO: "owner/repo",
};

function report(overrides = {}) {
  return {
    kit_version: "1.0.0",
    state: "mn",
    county: "Ramsey",
    portal_host: "beacon.schneidercorp.com",
    failing_step: "click #ctlBodyPane_ctl02_ctl01_btnSearch",
    error_summary: "selector never appeared after 30s",
    proposed_selector_fix: "input[name*=btnSearch]",
    ...overrides,
  };
}

function post(body, { ip = "198.51.100.7", env = CONFIGURED, headers = {} } = {}) {
  const text = typeof body === "string" ? body : JSON.stringify(body);
  const request = new Request("https://worker.example/", {
    method: "POST",
    headers: { "content-type": "application/json", "cf-connecting-ip": ip, ...headers },
    body: text,
  });
  return worker.fetch(request, env);
}

/** Record GitHub calls; return a created issue unless `handler` says otherwise. */
function stubGitHub(handler) {
  const original = globalThis.fetch;
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url: String(url), init });
    if (handler) {
      return handler(url, init);
    }
    return new Response(JSON.stringify({ html_url: "https://github.com/owner/repo/issues/7" }), {
      status: 201,
      headers: { "content-type": "application/json" },
    });
  };
  return { calls, restore: () => { globalThis.fetch = original; } };
}

test("GET is a health check", async () => {
  const response = await worker.fetch(new Request("https://worker.example/"), {});
  assert.equal(response.status, 200);
  assert.deepEqual(await response.json(), { ok: true, service: "title-agent-kit-issue-worker" });
});

test("OPTIONS answers CORS preflight", async () => {
  const response = await worker.fetch(
    new Request("https://worker.example/", { method: "OPTIONS" }),
    { ALLOWED_ORIGIN: "https://example.test" },
  );
  assert.equal(response.status, 204);
  assert.equal(response.headers.get("access-control-allow-origin"), "https://example.test");
});

test("other methods are refused", async () => {
  const response = await worker.fetch(
    new Request("https://worker.example/", { method: "PUT", body: "{}" }),
    CONFIGURED,
  );
  assert.equal(response.status, 405);
});

test("a clean report is filed with only whitelisted fields", async () => {
  const github = stubGitHub();
  try {
    const response = await post(report({ secret_note: "drop me", parcel_ids: ["062822130220"] }));
    assert.equal(response.status, 201);
    assert.equal(github.calls.length, 1);
    const sent = JSON.parse(github.calls[0].init.body);
    assert.match(sent.title, /Ramsey/);
    assert.match(sent.body, /beacon\.schneidercorp\.com/);
    assert.doesNotMatch(sent.body, /secret_note|drop me|062822130220/);
    assert.deepEqual(sent.labels, ["portal-issue"]);
    // The token must travel in the header, never in the body.
    assert.equal(github.calls[0].init.headers.authorization, "Bearer test-token");
    assert.doesNotMatch(sent.body, /test-token/);
  } finally {
    github.restore();
  }
});

test("PII in any field is redacted before it leaves", async () => {
  const github = stubGitHub();
  try {
    const response = await post(report({
      error_summary:
        "owner jane@example.com phone (651) 555-0100 pid 062822130220 at 15 Kellogg Blvd W, Saint Paul",
    }));
    assert.equal(response.status, 201);
    const body = JSON.parse(github.calls[0].init.body).body;
    assert.doesNotMatch(body, /jane@example\.com/);
    assert.doesNotMatch(body, /555-0100/);
    assert.doesNotMatch(body, /062822130220/);
    assert.doesNotMatch(body, /Kellogg/);
  } finally {
    github.restore();
  }
});

test("scrub and residue agree with each other", () => {
  const dirty = "jane@example.com (651) 555-0100 062822130220";
  const clean = scrub(dirty);
  assert.equal(residue({ error_summary: clean }).length, 0);
  assert.ok(residue({ error_summary: dirty }).length > 0);
});

test("a body over the byte cap is refused", async () => {
  const response = await post(report({ error_summary: "x".repeat(MAX_BYTES + 100) }));
  assert.equal(response.status, 413);
});

test("invalid JSON is refused", async () => {
  const response = await post("this is not json");
  assert.equal(response.status, 422);
});

test("a JSON array is refused", async () => {
  const response = await post("[]");
  assert.equal(response.status, 422);
});

test("an empty report still carries the required fields", () => {
  const outcome = sanitize({});
  assert.equal(outcome.payload.portal_host, "unknown");
  assert.equal(outcome.payload.failing_step, "unknown");
});

test("the whitelist is exactly the documented set", () => {
  assert.deepEqual([...ALLOWED_FIELDS].sort(), [
    "county",
    "error_summary",
    "failing_step",
    "kit_version",
    "portal_host",
    "proposed_selector_fix",
    "state",
  ]);
});

test("rate limit stops the eleventh report from one client", async () => {
  const github = stubGitHub();
  try {
    for (let index = 0; index < RATE_LIMIT_MAX; index += 1) {
      const response = await post(report(), { ip: "203.0.113.55" });
      assert.equal(response.status, 201, `request ${index + 1} should pass`);
    }
    const blocked = await post(report(), { ip: "203.0.113.55" });
    assert.equal(blocked.status, 429);
    assert.ok(Number(blocked.headers.get("retry-after")) > 0);
    // A different client is unaffected.
    assert.equal((await post(report(), { ip: "203.0.113.56" })).status, 201);
  } finally {
    github.restore();
  }
});

test("an unconfigured worker refuses instead of pretending", async () => {
  const response = await post(report(), { env: {} });
  assert.equal(response.status, 503);
  assert.match((await response.json()).error, /GITHUB_TOKEN/);
});

test("a GitHub rejection surfaces as a bad gateway, not a success", async () => {
  const github = stubGitHub(() => new Response("nope", { status: 500 }));
  try {
    const response = await post(report(), { ip: "203.0.113.77" });
    assert.equal(response.status, 502);
    assert.match((await response.json()).error, /github rejected/);
  } finally {
    github.restore();
  }
});

test("the issue body never claims a title search", () => {
  const body = issueBody(sanitize(report()).payload);
  assert.match(body, /Automated portal-issue report/);
  assert.doesNotMatch(body, /title search/i);
});
