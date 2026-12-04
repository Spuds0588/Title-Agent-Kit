/* Title Agent Kit Recorder — popup logic. */
"use strict";

const $ = (id) => document.getElementById(id);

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

async function refresh() {
  const { session } = await send({ type: "tak:get" });
  if (!session) return;
  const recording = !!session.recording;
  $("start").disabled = recording;
  $("stop").disabled = !recording;
  const status = $("status");
  if (recording) {
    status.className = "status recording";
    status.textContent = `Recording — ${session.events.length} event(s), ${session.pages.length} page(s).`;
  } else {
    status.className = "status";
    status.textContent = session.stopped_utc
      ? `Stopped. ${session.events.length} event(s), ${session.pages.length} page(s).`
      : "Idle.";
  }
  const list = $("events");
  list.innerHTML = "";
  session.events.slice(-12).forEach((event) => {
    const item = document.createElement("li");
    const value = event.value ? ` = ${event.value}` : "";
    item.textContent = `${event.type} ${event.selector || ""}${value}`;
    list.appendChild(item);
  });
}

$("guide").addEventListener("click", async () => {
  try {
    const current = await chrome.windows.getCurrent();
    await chrome.sidePanel.open({ windowId: current.id });
    window.close();
  } catch (error) {
    $("status").textContent =
      "Could not open the side panel: " + String(error && error.message ? error.message : error);
  }
});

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

$("start").addEventListener("click", async () => {
  const tab = await activeTab();
  if (tab && tab.id && !(await ensureContentScript(tab.id))) {
    $("status").textContent = "Could not attach the recorder to this tab. Reload it and retry.";
    return;
  }
  await send({ type: "tak:start", tab });
  if (tab && tab.id) {
    chrome.tabs.sendMessage(tab.id, { type: "tak:state", recording: true }, () => {
      void chrome.runtime.lastError;
    });
  }
  refresh();
});

$("stop").addEventListener("click", async () => {
  await send({ type: "tak:stop" });
  const tab = await activeTab();
  if (tab && tab.id) {
    chrome.tabs.sendMessage(tab.id, { type: "tak:state", recording: false }, () => {
      void chrome.runtime.lastError;
    });
    // Grab the results-page labels while the tab still shows them; the converter
    // turns them into the adapter's extraction block.
    chrome.tabs.sendMessage(tab.id, { type: "tak:capture-fields" }, () => {
      void chrome.runtime.lastError;
    });
    await new Promise((resolve) => setTimeout(resolve, 300));
  }
  const response = await send({ type: "tak:recipe" });
  if (response.recipe) {
    $("recipe").value = JSON.stringify(response.recipe, null, 2);
  }
  refresh();
});

$("clear").addEventListener("click", async () => {
  await send({ type: "tak:clear" });
  $("recipe").value = "";
  $("runResult").value = "";
  refresh();
});

$("copy").addEventListener("click", async () => {
  const response = await send({ type: "tak:recipe" });
  const text = JSON.stringify(response.recipe || {}, null, 2);
  $("recipe").value = text;
  try {
    await navigator.clipboard.writeText(text);
    $("status").textContent = "Recipe copied to clipboard.";
  } catch (error) {
    $("status").textContent = "Clipboard blocked — select the text and copy manually.";
  }
});

$("download").addEventListener("click", async () => {
  const response = await send({ type: "tak:download" });
  $("status").textContent = response.ok
    ? `Saved ${response.filename} to your Downloads folder.`
    : `Could not save: ${response.reason || "unknown error"}`;
});

$("recipeFile").addEventListener("change", (event) => {
  const file = event.target.files && event.target.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = () => {
    $("recipe").value = String(reader.result || "");
    $("runStatus").textContent = `Loaded ${file.name}.`;
  };
  reader.readAsText(file);
});

$("run").addEventListener("click", async () => {
  const text = $("recipe").value.trim();
  if (!text) {
    $("runStatus").textContent = "Load or record a recipe first.";
    return;
  }
  let recipe;
  try {
    recipe = JSON.parse(text);
  } catch (error) {
    $("runStatus").textContent = "Recipe is not valid JSON.";
    return;
  }
  const tab = await activeTab();
  if (!tab || !tab.id) {
    $("runStatus").textContent = "No active tab.";
    return;
  }
  const parcel = $("parcel").value.trim();
  const input = {
    parcel_id: parcel,
    parcel_id_stripped: parcel.replace(/[^0-9A-Za-z]/g, ""),
    parcel_id_hyphenated: parcel,
    address: $("address").value.trim(),
    entity: $("entity").value.trim()
  };
  const parts = input.address.replace(/[.,]/g, "").split(/\s+/);
  input.house_number = /^\d/.test(parts[0] || "") ? parts[0] : "";
  input.street = parts[1] || "";
  input.street_full = parts.slice(1).join(" ");

  $("runStatus").textContent = "Running…";
  chrome.tabs.sendMessage(tab.id, { type: "tak:run-recipe", recipe, input }, (response) => {
    void chrome.runtime.lastError;
    if (!response) {
      $("runStatus").textContent =
        "No response. Reload the portal tab so the recorder script re-attaches.";
      return;
    }
    $("runResult").value = JSON.stringify(response, null, 2);
    $("runStatus").textContent =
      response.status === "ok"
        ? "Recipe finished and found every field."
        : `Finished with status: ${response.status || "unknown"}.`;
  });
});

refresh();
