/* Title Agent Kit Recorder — service worker.
 *
 * Holds the recording session and turns raw page events into a recipe-shaped
 * export. All state is chrome.storage.local; nothing is uploaded anywhere.
 */

const STORAGE_KEY = "tak_session";
const MAX_EVENTS = 400;

const emptySession = () => ({
  recording: false,
  started_utc: null,
  stopped_utc: null,
  events: [],
  pages: [],
  page_fields: []
});

async function getSession() {
  const stored = await chrome.storage.local.get(STORAGE_KEY);
  return stored[STORAGE_KEY] || emptySession();
}

async function setSession(session) {
  await chrome.storage.local.set({ [STORAGE_KEY]: session });
  await updateBadge(session);
  return session;
}

async function updateBadge(session) {
  const recording = !!(session && session.recording);
  try {
    await chrome.action.setBadgeText({ text: recording ? "REC" : "" });
    if (recording) {
      await chrome.action.setBadgeBackgroundColor({ color: "#b3261e" });
    }
  } catch (error) {
    // Badge APIs can be unavailable during shutdown; recording still works.
  }
}

function hostOf(url) {
  try {
    return new URL(url).host;
  } catch (error) {
    return "";
  }
}

/** Collapse raw events into ordered steps an adapter can replay. */
function buildRecipe(session) {
  const steps = [];
  const seenInputs = new Map();

  for (const event of session.events) {
    if (event.type === "input" || event.type === "change") {
      if (!event.selector || event.value === undefined || event.value === "") continue;
      // Keep the last value typed into a given field (typing fires many events).
      seenInputs.set(event.selector, {
        action: "fill",
        selector: event.selector,
        value: event.value,
        note: event.label ? `field: ${event.label}` : undefined
      });
      continue;
    }
    if (event.type === "click" && event.selector) {
      steps.push({ action: "click", selector: event.selector, note: event.text || undefined });
      continue;
    }
    if (event.type === "submit" && event.selector) {
      steps.push({ action: "click", selector: event.selector, note: "form submit" });
    }
  }

  // Inputs first, in the order they appear on the page, then clicks in the
  // order they happened — that is how a real lookup reads.
  const fills = Array.from(seenInputs.values());
  const clicks = steps.filter((step) => step.action === "click");
  const merged = [];
  const liveFields = new Set();

  for (const event of session.events) {
    if ((event.type === "input" || event.type === "change") && event.selector) {
      if (liveFields.has(event.selector)) continue;
      liveFields.add(event.selector);
      const fill = seenInputs.get(event.selector);
      if (fill) merged.push(fill);
      continue;
    }
    if (event.type === "click" && event.selector) {
      const duplicate = clicks.indexOf(
        clicks.find((step) => step.selector === event.selector)
      );
      merged.push({ action: "click", selector: event.selector, note: event.text || undefined });
      if (duplicate >= 0) clicks.splice(duplicate, 1);
    }
  }

  // A recipe describes the portal, not the panel: an extension tab was being
  // recorded as the portal and became the recipe id.
  const pages = session.pages
    .filter((page) => /^https?:/i.test(page.url || ""))
    .map((page) => ({
      url: page.url,
      title: page.title,
      captured_utc: page.captured_utc
    }));

  return {
    schema_version: 1,
    id: suggestId(hostOf(pages[0] && pages[0].url) || ""),
    portal_host: hostOf((pages[0] && pages[0].url) || ""),
    recorded_utc: session.stopped_utc || new Date().toISOString(),
    recorded_by: "title-agent-kit-recorder/1.0.0",
    verified_utc: null,
    verification_evidence: null,
    target_kind: "parcel",
    start_url: (pages[0] && pages[0].url) || "",
    steps: merged.filter((step) => step.action),
    extract: {
      strategy: "labeled_lines",
      labels: {},
      note:
        "Fill this in from a results page: map each field you care about to the label printed next to its value, e.g. \"owner_name\": \"Owner name\". No guessing."
    },
    pages,
    // Label/value pairs read off the results page when recording stopped. They
    // become the adapter's extraction labels via recording_converter.py.
    page_fields: Array.isArray(session.page_fields) ? session.page_fields.slice(0, 250) : [],
    captured_fields: session.events
      .filter((event) => event.type === "input" || event.type === "change")
      .map((event) => ({
        label: event.label || "",
        selector: event.selector || "",
        value: event.value || "",
        name: event.name || "",
        id: event.el_id || ""
      }))
  };
}

function suggestId(host) {
  if (!host) return "unrecorded_portal";
  const base = host
    .replace(/^www\d*\./, "")
    .split(".")[0]
    .replace(/[^a-z0-9]+/g, "_");
  return `${base}_tax`;
}

async function appendEvent(event) {
  const session = await getSession();
  if (!session.recording) return { ok: false, reason: "not recording" };
  if (session.events.length >= MAX_EVENTS) {
    return { ok: false, reason: "event cap reached; stop and export" };
  }
  session.events.push({ ...event, ts_utc: new Date().toISOString() });
  await setSession(session);
  return { ok: true, count: session.events.length };
}

async function notePage(page) {
  const session = await getSession();
  if (!session.recording) return { ok: false };
  // chrome-extension:// and chrome:// tabs are the panel and the browser, not portals.
  if (!/^https?:/i.test(page.url || "")) return { ok: false, ignored: true };
  const exists = session.pages.some((item) => item.url === page.url);
  if (!exists) {
    session.pages.push({ ...page, captured_utc: new Date().toISOString() });
    await setSession(session);
  }
  return { ok: true, pages: session.pages.length };
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  (async () => {
    try {
      switch (message && message.type) {
        case "tak:event": {
          const payload = { ...message.event };
          if (sender && sender.tab && sender.tab.url) payload.page_url = sender.tab.url;
          sendResponse(await appendEvent(payload));
          break;
        }
        case "tak:page": {
          sendResponse(await notePage({ ...message.page, tab_id: sender?.tab?.id }));
          break;
        }
        case "tak:page-fields": {
          const session = await getSession();
          const fields = Array.isArray(message.fields) ? message.fields.slice(0, 250) : [];
          // Keep the newest capture; it is the results page, not the search form.
          if (fields.length) session.page_fields = fields;
          await setSession(session);
          sendResponse({ ok: true, count: (session.page_fields || []).length });
          break;
        }
        case "tak:start": {
          const session = emptySession();
          session.recording = true;
          session.started_utc = new Date().toISOString();
          // The side panel has no sender.tab; it names the portal tab explicitly.
          const tab = (sender && sender.tab) || message.tab;
          if (tab && tab.url) {
            session.pages.push({ url: tab.url, title: tab.title || "", captured_utc: session.started_utc });
          }
          await setSession(session);
          sendResponse({ ok: true, session });
          break;
        }
        case "tak:stop": {
          const session = await getSession();
          session.recording = false;
          session.stopped_utc = new Date().toISOString();
          await setSession(session);
          sendResponse({ ok: true, session });
          break;
        }
        case "tak:clear": {
          await setSession(emptySession());
          sendResponse({ ok: true });
          break;
        }
        case "tak:get": {
          sendResponse({ ok: true, session: await getSession() });
          break;
        }
        case "tak:recipe": {
          sendResponse({ ok: true, recipe: buildRecipe(await getSession()) });
          break;
        }
        case "tak:download": {
          const recipe = buildRecipe(await getSession());
          const name = `${recipe.id || "recording"}.json`;
          const url = "data:application/json;charset=utf-8," + encodeURIComponent(JSON.stringify(recipe, null, 2));
          // saveAs opened a native dialog that could sit behind the window and look
          // like a hang. Save straight to Downloads and say where it went.
          const id = await chrome.downloads.download({ url, filename: name, saveAs: false });
          sendResponse({ ok: true, filename: name, download_id: id });
          break;
        }
        default:
          sendResponse({ ok: false, reason: "unknown message" });
      }
    } catch (error) {
      sendResponse({ ok: false, reason: String(error && error.message ? error.message : error) });
    }
  })();
  return true; // async response
});

chrome.runtime.onInstalled.addListener(async () => {
  await setSession(emptySession());
});

chrome.tabs.onUpdated.addListener(async (tabId, info, tab) => {
  if (info.status !== "complete" || !tab.url) return;
  const session = await getSession();
  if (!session.recording) return;
  await notePage({ url: tab.url, title: tab.title || "", tab_id: tabId });
});
