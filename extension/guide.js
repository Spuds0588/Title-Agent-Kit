/* Title Agent Kit — guide side panel.
 *
 * Shows the per-portal walkthrough generated from packs/mn/coverage.json
 * (`walkthroughs.json`) and drives the same recorder messages the popup uses.
 * Nothing leaves the browser; nothing here visits a portal without a click.
 */
"use strict";

const $ = (id) => document.getElementById(id);
const STORE_SITE = "tak_guide_site";
const STORE_STEPS = "tak_guide_steps";

let data = { sites: [], disclaimer: "" };
let current = null;
let done = {};

function send(message) {
  return new Promise((resolve) => {
    chrome.runtime.sendMessage(message, (response) => {
      void chrome.runtime.lastError;
      resolve(response || { ok: false });
    });
  });
}

function activeTab() {
  return new Promise((resolve) => {
    chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
      resolve(tabs && tabs[0] ? tabs[0] : null);
    });
  });
}

const storageGet = (keys) => new Promise((resolve) => chrome.storage.local.get(keys, resolve));
const storageSet = (value) => new Promise((resolve) => chrome.storage.local.set(value, resolve));

function isPortalTab(tab, site) {
  if (!tab || !tab.url || !site || !site.entry_url) return false;
  try {
    return new URL(tab.url).host === new URL(site.entry_url).host;
  } catch (error) {
    return false;
  }
}

/* The panel runs in a side panel or in a normal tab. In a tab, the active tab IS the
 * panel, so "start on the active tab" can never work. Resolve the portal tab by
 * host instead, preferring whichever one the owner is looking at. */
async function portalTab(site) {
  if (!site || !site.entry_url) return null;
  const tabs = await new Promise((resolve) => chrome.tabs.query({}, (found) => resolve(found || [])));
  const matches = tabs.filter((tab) => isPortalTab(tab, site));
  const tab = matches.find((item) => item.active) || matches[0];
  return tab || null;
}

/* A tab that was open before the extension attached has no content script, which is
 * exactly the state that makes Start do nothing. Inject it on demand. */
async function ensureContentScript(tabId) {
  const alive = await new Promise((resolve) => {
    chrome.tabs.sendMessage(tabId, { type: "tak:ping" }, (response) => {
      void chrome.runtime.lastError;
      resolve(!!(response && response.ok));
    });
  });
  if (alive) return true;
  try {
    await chrome.scripting.executeScript({ target: { tabId }, files: ["content.js"] });
    await new Promise((resolve) => setTimeout(resolve, 250));
    return true;
  } catch (error) {
    return false;
  }
}

function setRecStatus(text, warn) {
  const status = $("recStatus");
  status.className = warn ? "status warn" : "status";
  status.textContent = text;
}

function statusClass(status) {
  return `pill ${status || "manual"}`;
}

function renderSiteList() {
  const select = $("site");
  select.innerHTML = "";
  const order = { needs_recording: 0, recorded: 1, automated: 2 };
  const sites = data.sites
    .slice()
    .sort((a, b) => (order[a.status] ?? 3) - (order[b.status] ?? 3));
  for (const site of sites) {
    const option = document.createElement("option");
    option.value = site.id;
    option.textContent = `${site.label}${site.status === "needs_recording" ? "" : ` · ${site.status}`}`;
    select.appendChild(option);
  }
}

function renderSteps(site) {
  const list = $("steps");
  list.innerHTML = "";
  const completed = new Set(done[site.id] || []);
  if (!site.steps.length) {
    const item = document.createElement("li");
    item.textContent = "No per-site steps in the data file yet.";
    list.appendChild(item);
    return;
  }
  site.steps.forEach((step, index) => {
    const item = document.createElement("li");
    if (completed.has(index)) item.classList.add("done");
    const label = document.createElement("label");
    const box = document.createElement("input");
    box.type = "checkbox";
    box.checked = completed.has(index);
    box.addEventListener("change", async () => {
      const set = new Set(done[site.id] || []);
      if (box.checked) set.add(index);
      else set.delete(index);
      done[site.id] = [...set];
      item.classList.toggle("done", box.checked);
      await storageSet({ [STORE_STEPS]: done });
    });
    label.appendChild(box);
    label.appendChild(document.createTextNode(step));
    item.appendChild(label);
    list.appendChild(item);
  });
}

async function selectSite(id) {
  current = data.sites.find((site) => site.id === id) || data.sites[0] || null;
  if (!current) return;
  $("site").value = current.id;
  await storageSet({ [STORE_SITE]: current.id });

  const pill = document.createElement("span");
  pill.className = statusClass(current.status);
  pill.textContent = (current.status || "unknown").replace(/_/g, " ");
  $("subtitle").innerHTML = "";
  $("subtitle").appendChild(pill);
  $("subtitle").appendChild(
    document.createTextNode(current.county ? `  ${current.county} County` : "  Statewide (MNSOS)")
  );

  $("landmark").textContent = current.landmark || "No landmark recorded in the data file.";
  $("notes").textContent = current.notes || "";
  renderSteps(current);
  $("download").disabled = true;
  $("copySendback").disabled = true;
  await refreshRecording();
}

async function refreshRecording() {
  const { session } = await send({ type: "tak:get" });
  if (!session) return;
  const recording = !!session.recording;
  $("start").disabled = recording;
  $("stop").disabled = !recording;
  const status = $("recStatus");
  const events = (session.events || []).length;
  const pages = (session.pages || []).length;
  const fields = (session.page_fields || []).length;
  if (recording) {
    status.className = "status recording";
    status.textContent = `Recording — ${events} event(s), ${pages} page(s).`;
  } else if (session.stopped_utc) {
    status.className = fields ? "status" : "status warn";
    status.textContent = fields
      ? `Stopped. ${events} event(s), ${pages} page(s), ${fields} result-field(s).`
      : `Stopped with 0 result fields — you stopped on the search form. Re-record and stop on the results page.`;
    $("download").disabled = false;
    $("copySendback").disabled = false;
  } else {
    status.className = "status";
    status.textContent = "Idle.";
  }
}

$("site").addEventListener("change", (event) => selectSite(event.target.value));

$("open").addEventListener("click", async () => {
  if (!current || !current.entry_url) return;
  if (current.status !== "needs_recording") {
    $("status").textContent = `This portal is ${current.status}; the entry URL opens for reference.`;
  }
  await chrome.tabs.create({ url: current.entry_url });
  $("status").textContent = "Portal opened. Start the recorder, then follow the steps.";
});

$("copyLandmark").addEventListener("click", async () => {
  if (!current) return;
  try {
    await navigator.clipboard.writeText(current.landmark || "");
    $("status").textContent = "Landmark copied — paste it into the portal's search box.";
  } catch (error) {
    $("status").className = "status warn";
    $("status").textContent = "Clipboard blocked — copy the landmark text manually.";
  }
});

$("start").addEventListener("click", async () => {
  if (!current) return;
  const tab = await portalTab(current);
  if (!tab || !tab.id) {
    setRecStatus("No " + (current.county || current.label) + " tab is open. Click Open portal first.", true);
    return;
  }
  const injected = await ensureContentScript(tab.id);
  if (!injected) {
    setRecStatus("Could not attach the recorder to that tab. Reload the portal tab and try again.", true);
    return;
  }
  await chrome.tabs.update(tab.id, { active: true });
  await send({ type: "tak:start", tab });
  chrome.tabs.sendMessage(tab.id, { type: "tak:state", recording: true }, () => {
    void chrome.runtime.lastError;
  });
  $("captureHint").textContent =
    "Recording. Do the steps, then Stop on the results page (not the search form).";
  setRecStatus("Recording on " + new URL(tab.url).host + " — do the steps in that tab.");
  await refreshRecording();
});

$("stop").addEventListener("click", async () => {
  await send({ type: "tak:stop" });
  const tab = (await portalTab(current)) || (await activeTab());
  if (tab && tab.id) {
    chrome.tabs.sendMessage(tab.id, { type: "tak:state", recording: false }, () => {
      void chrome.runtime.lastError;
    });
    chrome.tabs.sendMessage(tab.id, { type: "tak:capture-fields" }, () => {
      void chrome.runtime.lastError;
    });
    await new Promise((resolve) => setTimeout(resolve, 400));
  } else {
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
  await refreshRecording();
  if (!$("download").disabled) {
    setRecStatus(
      "Stopped. If that count is above zero, Download .json next; if it is zero, re-record and stop on the parcel page.",
      true
    );
  }
});

$("clear").addEventListener("click", async () => {
  await send({ type: "tak:clear" });
  $("download").disabled = true;
  $("copySendback").disabled = true;
  await refreshRecording();
});

$("download").addEventListener("click", async () => {
  const response = await send({ type: "tak:download" });
  $("recStatus").textContent = response.ok
    ? `Saved ${response.filename} — then run: python3 scripts/ingest_recording.py --trace <that file>`
    : "Download was cancelled.";
});

$("copySendback").addEventListener("click", async () => {
  const response = await send({ type: "tak:recipe" });
  const recipe = response.recipe || {};
  const pages = recipe.pages || [];
  const lines = [
    `site: ${current ? current.id : "unknown"}`,
    `portal_host: ${recipe.portal_host || "unknown"}`,
    `landmark used: ${current ? current.landmark : "unknown"}`,
    `steps recorded: ${(recipe.steps || []).length}`,
    `result fields captured: ${(recipe.page_fields || []).length}`,
    `entry url: ${pages[0] ? pages[0].url : "unknown"}`,
    "anything surprising: "
  ];
  try {
    await navigator.clipboard.writeText(lines.join("\n"));
    $("recStatus").textContent = "Send-back note copied.";
  } catch (error) {
    $("recStatus").textContent = "Clipboard blocked — the note is in the recorder popup instead.";
  }
});

$("popup").addEventListener("click", async () => {
  const { session } = await send({ type: "tak:get" });
  const lines = [
    "Clipboard and recipe JSON live in the toolbar popup.",
    session ? `Session: ${session.recording ? "recording" : "idle"}.` : ""
  ];
  $("recStatus").textContent = lines.filter(Boolean).join(" ");
});

(async function init() {
  const response = await fetch(chrome.runtime.getURL("walkthroughs.json"));
  data = await response.json();
  const stored = await storageGet([STORE_SITE, STORE_STEPS]);
  done = stored[STORE_STEPS] || {};
  $("disclaimer").textContent = data.disclaimer || "";
  renderSiteList();
  const preferred = stored[STORE_SITE] && data.sites.some((site) => site.id === stored[STORE_SITE])
    ? stored[STORE_SITE]
    : (data.sites.find((site) => site.status === "needs_recording") || data.sites[0] || {}).id;
  await selectSite(preferred);
  setInterval(refreshRecording, 2000);
})();
