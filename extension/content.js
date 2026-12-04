/* Title Agent Kit Recorder — content script.
 *
 * Two jobs:
 *   1. While a recording session is active, describe every field the human
 *      touches and every button they press, with a selector good enough to
 *      replay it.
 *   2. Run a recipe on request: fill / click / press / wait / dismiss / extract,
 *      returning structured fields the agent can record as evidence.
 */
(function () {
  "use strict";
  if (window.__titleAgentKitLoaded) return;
  window.__titleAgentKitLoaded = true;

  // ---------- selector construction ----------

  function cssEscape(value) {
    if (window.CSS && CSS.escape) return CSS.escape(value);
    return String(value).replace(/[^a-zA-Z0-9_-]/g, function (char) {
      return "\\" + char;
    });
  }

  function isUnique(selector) {
    try {
      return document.querySelectorAll(selector).length === 1;
    } catch (error) {
      return false;
    }
  }

  function domPath(el) {
    const parts = [];
    let node = el;
    while (node && node.nodeType === 1 && node !== document.documentElement) {
      let part = node.tagName.toLowerCase();
      const parent = node.parentElement;
      if (parent) {
        const siblings = Array.from(parent.children).filter(
          (child) => child.tagName === node.tagName
        );
        if (siblings.length > 1) {
          part += `:nth-of-type(${siblings.indexOf(node) + 1})`;
        }
      }
      parts.unshift(part);
      if (isUnique(parts.join(" > "))) break;
      node = parent;
    }
    return parts.join(" > ");
  }

  function selectorFor(el) {
    if (!el || el.nodeType !== 1) return "";
    if (el.id) {
      const byId = `#${cssEscape(el.id)}`;
      if (isUnique(byId)) return byId;
    }
    const name = el.getAttribute && el.getAttribute("name");
    if (name) {
      const byName = `${el.tagName.toLowerCase()}[name="${name.replace(/"/g, '\\"')}"]`;
      if (isUnique(byName)) return byName;
    }
    const aria = el.getAttribute && el.getAttribute("aria-label");
    if (aria) {
      const byAria = `[aria-label="${aria.replace(/"/g, '\\"')}"]`;
      if (isUnique(byAria)) return byAria;
    }
    const placeholder = el.getAttribute && el.getAttribute("placeholder");
    if (placeholder) {
      const byPlaceholder = `input[placeholder="${placeholder.replace(/"/g, '\\"')}"]`;
      if (isUnique(byPlaceholder)) return byPlaceholder;
    }
    if (el.type === "submit" || el.tagName === "BUTTON") {
      const text = (el.innerText || el.value || "").trim();
      if (text && text.length < 40) {
        const candidates = Array.from(document.querySelectorAll("button, input[type=submit]"))
          .filter((node) => (node.innerText || node.value || "").trim() === text);
        if (candidates.length === 1) {
          return el.id ? `#${cssEscape(el.id)}` : domPath(el);
        }
      }
    }
    return domPath(el);
  }

  function labelFor(el) {
    try {
      if (el.labels && el.labels[0]) return el.labels[0].innerText.trim().slice(0, 60);
    } catch (error) {
      /* labels not supported on this element */
    }
    const aria = el.getAttribute && el.getAttribute("aria-label");
    if (aria) return aria.trim().slice(0, 60);
    const placeholder = el.getAttribute && el.getAttribute("placeholder");
    if (placeholder) return placeholder.trim().slice(0, 60);
    const wrapping = el.closest && el.closest("label");
    if (wrapping) return wrapping.innerText.trim().slice(0, 60);
    return "";
  }

  // ---------- recording ----------

  function send(message) {
    try {
      chrome.runtime.sendMessage(message, function () {
        // Opening the popup closes channels; ignore "no receiver" noise.
        void chrome.runtime.lastError;
      });
    } catch (error) {
      /* extension reloaded mid-session */
    }
  }

  function describe(el) {
    return {
      type: "event",
      el_id: el.id || "",
      name: (el.getAttribute && el.getAttribute("name")) || "",
      tag: el.tagName,
      input_type: el.type || "",
      label: labelFor(el),
      text: (el.innerText || el.value || "").trim().slice(0, 80),
      selector: selectorFor(el),
      value: el.value !== undefined && el.value !== null ? String(el.value).slice(0, 200) : ""
    };
  }

  let recording = false;
  function refreshRecordingState() {
    send({ type: "tak:get" });
    chrome.runtime.sendMessage({ type: "tak:get" }, function (response) {
      if (!response || !response.session) return;
      recording = !!response.session.recording;
      void chrome.runtime.lastError;
    });
  }
  refreshRecordingState();

  document.addEventListener(
    "change",
    function (event) {
      const el = event.target;
      if (!el || !recording) return;
      const info = describe(el);
      info.type = "change";
      info.value = String(el.value || "").slice(0, 200);
      send({ type: "tak:event", event: info });
    },
    true
  );

  document.addEventListener(
    "input",
    function (event) {
      const el = event.target;
      if (!el || !recording) return;
      if (!/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) return;
      if (el.type === "checkbox" || el.type === "radio") return;
      const info = describe(el);
      info.type = "input";
      info.value = String(el.value || "").slice(0, 200);
      send({ type: "tak:event", event: info });
    },
    true
  );

  document.addEventListener(
    "click",
    function (event) {
      const el = event.target;
      if (!el || !recording) return;
      const target = el.closest && el.closest("button, a, input[type=submit], input[type=button], [role=button]");
      if (!target) return;
      const info = describe(target);
      info.type = "click";
      send({ type: "tak:event", event: info });
    },
    true
  );

  document.addEventListener(
    "submit",
    function (event) {
      if (!recording) return;
      const form = event.target;
      send({
        type: "tak:event",
        event: {
          type: "submit",
          selector: selectorFor(form),
          tag: "FORM",
          text: "form submit"
        }
      });
    },
    true
  );

  // ---------- recipe execution ----------

  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function waitFor(selector, timeout) {
    const deadline = Date.now() + (timeout || 10000);
    return new Promise((resolve) => {
      (function poll() {
        let found = null;
        try {
          found = document.querySelector(selector);
        } catch (error) {
          found = null;
        }
        if (found) return resolve(true);
        if (Date.now() > deadline) return resolve(false);
        setTimeout(poll, 200);
      })();
    });
  }

  function setValue(el, value) {
    const proto =
      el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value");
    if (setter && setter.set) setter.set.call(el, value);
    else el.value = value;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    el.dispatchEvent(new KeyboardEvent("keyup", { bubbles: true }));
  }

  function interpolate(text, input) {
    if (typeof text !== "string") return text;
    return text.replace(/\{\{\s*([a-zA-Z0-9_.]+)\s*\}\}/g, function (_, key) {
      return input && input[key] !== undefined ? String(input[key]) : "";
    });
  }

  function dismissByText(text) {
    const want = String(text || "").toLowerCase();
    const nodes = Array.from(
      document.querySelectorAll("button, a, input[type=button], input[type=submit]")
    );
    let hit = nodes.find((node) => (node.innerText || node.value || "").trim().toLowerCase() === want);
    if (!hit) {
      hit = nodes.find((node) =>
        (node.innerText || node.value || "").trim().toLowerCase().includes(want)
      );
    }
    if (!hit) return false;
    hit.scrollIntoView({ block: "center" });
    hit.click();
    return true;
  }

  function extractLabels(spec) {
    const text = document.body ? document.body.innerText : "";
    const lines = text
      .split("\n")
      .map((line) => line.trim())
      .filter(Boolean);
    const labels = spec.labels || {};
    const multiline = spec.multiline || [];
    const output = {};
    Object.keys(labels).forEach((field) => {
      const needle = String(labels[field]).replace(/:$/, "").toLowerCase();
      let value = null;
      for (let i = 0; i < lines.length; i += 1) {
        const line = lines[i];
        const low = line.toLowerCase();
        if (low === needle || low === needle + ":" || low.startsWith(needle + ":")) {
          const inline = line.slice(needle.length).replace(/^[:\s]+/, "");
          if (inline) {
            value = inline;
            break;
          }
          for (let offset = 1; offset <= 4; offset += 1) {
            const candidate = lines[i + offset];
            if (!candidate) break;
            // A short line ending in ':' is the next label, not this field's
            // value: the field is blank on this page.
            if (/^[A-Za-z][A-Za-z &/()'.,-]{1,40}:$/.test(candidate)) break;
            value = candidate;
            break;
          }
          if (multiline.indexOf(field) >= 0 && value) {
            const collected = [value];
            const start = lines.indexOf(value);
            for (let k = start + 1; k < Math.min(start + 4, lines.length); k += 1) {
              if (/^[A-Z][A-Za-z &/()'-]{2,40}:$/.test(lines[k])) break;
              collected.push(lines[k]);
            }
            value = collected.join(" ");
          }
          break;
        }
      }
      output[field] = value;
    });
    return output;
  }

  function extractCss(spec) {
    const output = {};
    Object.keys(spec.selectors || {}).forEach((field) => {
      const selection = spec.selectors[field];
      const selector = typeof selection === "object" ? selection.selector : selection;
      const attribute = typeof selection === "object" ? selection.attribute : null;
      let el = null;
      try {
        el = document.querySelector(selector);
      } catch (error) {
        el = null;
      }
      if (!el) {
        output[field] = null;
        return;
      }
      if (attribute) {
        output[field] = el.getAttribute(attribute);
        return;
      }
      output[field] =
        el.value !== undefined && el.value !== "" ? el.value : el.innerText.trim();
    });
    return output;
  }

  function extractRegex(spec) {
    const text = document.body ? document.body.innerText : "";
    const output = {};
    Object.keys(spec.patterns || {}).forEach((field) => {
      try {
        const match = text.match(new RegExp(spec.patterns[field], "i"));
        output[field] = match ? (match[1] || match[0]).trim() : null;
      } catch (error) {
        output[field] = null;
      }
    });
    return output;
  }

  function extractRows(spec) {
    const rows = Array.from(document.querySelectorAll(spec.row_selector || "table tbody tr"))
      .slice(0, spec.max_rows || 50)
      .map((row) => row.innerText.replace(/\s+/g, " ").trim())
      .filter(Boolean);
    return { row_count: rows.length, rows: rows };
  }

  function extract(spec) {
    if (!spec) return {};
    const strategy = spec.strategy || "labeled_lines";
    if (strategy === "css") return extractCss(spec);
    if (strategy === "regex") return extractRegex(spec);
    if (strategy === "table_rows") return extractRows(spec);
    return extractLabels(spec);
  }

  async function runRecipe(recipe, input) {
    const log = [];
    for (const step of recipe.steps || []) {
      const action = step.action;
      const selector = step.selector ? interpolate(step.selector, input) : "";
      try {
        if (action === "navigate" && step.url) {
          log.push({ step: action, url: interpolate(step.url, input) });
          window.location.href = interpolate(step.url, input);
          return { ok: true, navigated: true, log };
        }
        if (action === "fill") {
          const el = document.querySelector(selector);
          if (!el) throw new Error("no element: " + selector);
          el.scrollIntoView({ block: "center" });
          el.focus();
          setValue(el, interpolate(step.value || "", input));
        } else if (action === "click") {
          const el = document.querySelector(selector);
          if (!el) throw new Error("no element: " + selector);
          el.scrollIntoView({ block: "center" });
          el.click();
        } else if (action === "dismiss") {
          if (selector) {
            const el = document.querySelector(selector);
            if (el) {
              el.click();
              await sleep(step.settle || 600);
            } else if (!step.optional) {
              throw new Error("no dismiss target: " + selector);
            }
          } else if (step.text) {
            if (!dismissByText(interpolate(step.text, input)) && !step.optional) {
              throw new Error("no dismiss text: " + step.text);
            }
            await sleep(step.settle || 600);
          }
        } else if (action === "wait") {
          await sleep((step.seconds || 1) * 1000);
        } else if (action === "waitFor" || action === "waitfor") {
          const ok = await waitFor(selector, (step.timeout || 15) * 1000);
          if (!ok && !step.optional) throw new Error("never appeared: " + selector);
        } else if (action === "press") {
          const key = step.key || "Enter";
          const el = selector ? document.querySelector(selector) : document.activeElement;
          if (!el) throw new Error("no press target");
          el.focus();
          const options = {
            key: key,
            code: key,
            keyCode: key === "Enter" ? 13 : key === "Tab" ? 9 : 27,
            which: key === "Enter" ? 13 : key === "Tab" ? 9 : 27,
            bubbles: true
          };
          el.dispatchEvent(new KeyboardEvent("keydown", options));
          el.dispatchEvent(new KeyboardEvent("keypress", options));
          el.dispatchEvent(new KeyboardEvent("keyup", options));
          if (key === "Enter" && el.form) {
            if (typeof el.form.requestSubmit === "function") el.form.requestSubmit();
            else el.form.submit();
          }
        }
        log.push({ step: action, selector, ok: true });
        await sleep(step.settle ? step.settle * 1000 : 150);
      } catch (error) {
        log.push({ step: action, selector, ok: false, error: String(error.message || error) });
        if (!step.optional) {
          return { ok: false, error: String(error.message || error), log, fields: extract(recipe.extract) };
        }
      }
    }

    await sleep(500);
    const fields = extract(recipe.extract);
    const missing = Object.keys(fields).filter(function (key) {
      const value = fields[key];
      return value === null || value === undefined || value === "" ||
        (Array.isArray(value) && value.length === 0);
    });
    return {
      ok: missing.length === 0,
      status: missing.length === 0 ? "ok" : missing.length === Object.keys(fields).length ? "error" : "partial",
      missing_fields: missing,
      fields: fields,
      url: window.location.href,
      title: document.title,
      log: log
    };
  }

  // ---------- results-page field capture ----------

  // A recorded export must never carry an identifier that has no business in a
  // recipe. Label-based redaction covers fields whose value looks ordinary, and
  // the SSN pattern covers a value that is obviously an identifier.
  const SENSITIVE_LABEL = /(social security|\bssn\b|date of birth|\bdob\b|account (number|no)|loan (number|no)|driver'?s licen[cs]e)/i;
  const SSN_VALUE = /\b\d{3}-\d{2}-\d{4}\b/;

  function redactValue(label, value) {
    if (SENSITIVE_LABEL.test(label) || SSN_VALUE.test(value)) return "[redacted]";
    return value;
  }

  function pushPair(out, seen, label, value) {
    const cleanLabel = String(label || "")
      .replace(/\s+/g, " ")
      .replace(/:\s*$/, "")
      .trim()
      .slice(0, 80);
    let cleanValue = String(value || "").replace(/\s+/g, " ").trim().slice(0, 200);
    if (cleanLabel.length < 2 || !cleanValue) return;
    cleanValue = redactValue(cleanLabel, cleanValue);
    const key = cleanLabel.toLowerCase();
    if (seen.has(key)) return;
    seen.add(key);
    out.push({ label: cleanLabel, value: cleanValue });
  }

  /* What the results page actually prints, as label/value pairs, so a recorded
   * session can seed an adapter's extraction instead of the human hand-copying
   * labels. Read-only: nothing here changes the page. */
  function capturePageFields() {
    const out = [];
    const seen = new Set();
    const body = document.body;
    if (!body) return out;

    Array.from(body.querySelectorAll("dl")).forEach(function (list) {
      const children = Array.from(list.children);
      children.forEach(function (node, index) {
        if (node.tagName !== "DT") return;
        const dd = children[index + 1];
        if (dd && dd.tagName === "DD") pushPair(out, seen, node.innerText, dd.innerText);
      });
    });

    Array.from(body.querySelectorAll("table tr")).forEach(function (row) {
      const cells = Array.from(row.children).filter(function (cell) {
        return cell.tagName === "TH" || cell.tagName === "TD";
      });
      if (cells.length < 2) return;
      // A header row is *all* TH (column names). A row whose first cell is TH and
      // whose rest are TD is a label/value pair — that is how Beacon, GCS and
      // Aumentum print parcel fields, and skipping those lost every Ramsey field.
      if (cells.every(function (cell) {
        return cell.tagName === "TH";
      })) return;
      const rest = cells
        .slice(1)
        .map(function (cell) {
          return cell.innerText;
        })
        .join(" ");
      pushPair(out, seen, cells[0].innerText, rest);
    });

    Array.from(body.querySelectorAll("label[for]")).forEach(function (label) {
      const target = document.getElementById(label.getAttribute("for"));
      if (!target || !target.value) return;
      pushPair(out, seen, label.innerText, target.value);
    });

    // Last resort for label-on-its-own-line layouts.
    const lines = (body.innerText || "")
      .split("\n")
      .map(function (line) {
        return line.trim();
      })
      .filter(Boolean);
    for (let i = 0; i < lines.length - 1 && out.length < 250; i += 1) {
      const match = lines[i].match(/^([A-Za-z][A-Za-z0-9 &/()'.,-]{1,60}):$/);
      if (!match) continue;
      const next = lines[i + 1];
      if (!next || /^[A-Za-z][A-Za-z0-9 &/()'.,-]{1,60}:$/.test(next)) continue;
      pushPair(out, seen, match[1], next);
    }
    return out.slice(0, 250);
  }

  // Debug/test hook: lets a harness call the capture that the popup calls, over a
  // page it did not have to grow through the popup UI. Read-only.
  try {
    window.__takCaptureFields = capturePageFields;
  } catch (error) {
    /* window locked down by the page; the popup path still works */
  }

  chrome.runtime.onMessage.addListener(function (message, sender, sendResponse) {
    if (!message) return;
    if (message.type === "tak:state") {
      recording = !!message.recording;
      sendResponse({ ok: true, recording: recording });
      return;
    }
    if (message.type === "tak:run-recipe") {
      runRecipe(message.recipe || {}, message.input || {})
        .then(sendResponse)
        .catch(function (error) {
          sendResponse({ ok: false, error: String(error.message || error) });
        });
      return true;
    }
    if (message.type === "tak:capture-fields") {
      try {
        const fields = capturePageFields();
        // Persist through the service worker so the export carries them.
        send({ type: "tak:page-fields", fields: fields });
        sendResponse({ ok: true, count: fields.length });
      } catch (error) {
        sendResponse({ ok: false, error: String(error.message || error) });
      }
      return;
    }
    if (message.type === "tak:ping") {
      sendResponse({ ok: true, url: window.location.href });
    }
  });

  send({ type: "tak:page", page: { url: window.location.href, title: document.title } });
})();
