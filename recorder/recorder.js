/* Title Agent Kit — injected page recorder.
 *
 * The desktop recorder injects this into every page it opens and reads state back
 * with `Runtime.evaluate`. No extension, no content-script permissions: the page
 * never talks to anything by itself, and nothing leaves the browser.
 *
 * Contract used by scripts/capture_daemon.py:
 *   window.__TAK_RECORDER__      true once installed
 *   window.__TAK_STATE()         {url, title, count}
 *   window.__TAK_DRAIN()         events recorded since the last drain
 *   window.__TAK_CAPTURE()       label/value pairs read off the current page
 */
(function () {
  "use strict";
  if (window.__TAK_RECORDER__) return;
  window.__TAK_RECORDER__ = true;

  var MAX_EVENTS = 400;
  // sessionStorage, not a module variable: a lookup navigates (search -> results ->
  // parcel), and each navigation throws away the page's JS. The owner's typed parcel
  // and Search click must survive that hop or the recipe has no steps.
  var KEY = "tak_events";

  function readEvents() {
    try {
      return JSON.parse(window.sessionStorage.getItem(KEY) || "[]");
    } catch (error) {
      return [];
    }
  }

  function writeEvents(list) {
    try {
      window.sessionStorage.setItem(KEY, JSON.stringify(list.slice(-MAX_EVENTS)));
    } catch (error) {
      /* storage blocked: the page still works, the capture just will not survive a nav */
    }
  }

  // ---------- selectors ----------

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
    var parts = [];
    var node = el;
    while (node && node.nodeType === 1 && node !== document.documentElement) {
      var part = node.tagName.toLowerCase();
      var parent = node.parentElement;
      if (parent) {
        var siblings = Array.prototype.filter.call(parent.children, function (child) {
          return child.tagName === node.tagName;
        });
        if (siblings.length > 1) part += ":nth-of-type(" + (siblings.indexOf(node) + 1) + ")";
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
      var byId = "#" + cssEscape(el.id);
      if (isUnique(byId)) return byId;
    }
    var name = el.getAttribute && el.getAttribute("name");
    if (name) {
      var byName = el.tagName.toLowerCase() + '[name="' + name.replace(/"/g, '\\"') + '"]';
      if (isUnique(byName)) return byName;
    }
    var aria = el.getAttribute && el.getAttribute("aria-label");
    if (aria) {
      var byAria = '[aria-label="' + aria.replace(/"/g, '\\"') + '"]';
      if (isUnique(byAria)) return byAria;
    }
    var placeholder = el.getAttribute && el.getAttribute("placeholder");
    if (placeholder) {
      var byPlaceholder = 'input[placeholder="' + placeholder.replace(/"/g, '\\"') + '"]';
      if (isUnique(byPlaceholder)) return byPlaceholder;
    }
    return domPath(el);
  }

  function labelFor(el) {
    try {
      if (el.labels && el.labels[0]) return el.labels[0].innerText.trim().slice(0, 60);
    } catch (error) {
      /* not a labellable element */
    }
    var aria = el.getAttribute && el.getAttribute("aria-label");
    if (aria) return aria.trim().slice(0, 60);
    var placeholder = el.getAttribute && el.getAttribute("placeholder");
    if (placeholder) return placeholder.trim().slice(0, 60);
    var wrapping = el.closest && el.closest("label");
    if (wrapping) return wrapping.innerText.trim().slice(0, 60);
    return "";
  }

  function record(type, el) {
    var events = readEvents();
    if (events.length >= MAX_EVENTS) return;
    events.push({
      type: type,
      tag: el.tagName,
      el_id: el.id || "",
      name: (el.getAttribute && el.getAttribute("name")) || "",
      label: labelFor(el),
      text: (el.innerText || el.value || "").toString().trim().slice(0, 80),
      selector: selectorFor(el),
      value: el.value !== undefined && el.value !== null ? String(el.value).slice(0, 200) : "",
      page_url: window.location.href,
      ts_utc: new Date().toISOString()
    });
    writeEvents(events);
  }

  // The instructions panel lives inside the page, so its own clicks and typing must
  // never become recorded steps. Shadow DOM retargets events to the host element.
  var PANEL_ID = "__tak-panel-host";

  function fromPanel(event) {
    var path = event.composedPath ? event.composedPath() : [];
    for (var index = 0; index < path.length; index += 1) {
      if (path[index] && path[index].id === PANEL_ID) return true;
    }
    return event.target && event.target.id === PANEL_ID;
  }

  document.addEventListener("input", function (event) {
    if (fromPanel(event)) return;
    var el = event.target;
    if (!el || !/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) return;
    if (el.type === "checkbox" || el.type === "radio") return;
    record("input", el);
  }, true);

  document.addEventListener("change", function (event) {
    if (fromPanel(event)) return;
    var el = event.target;
    if (!el) return;
    record("change", el);
  }, true);

  document.addEventListener("click", function (event) {
    if (fromPanel(event)) return;
    var el = event.target;
    if (!el) return;
    var target = el.closest && el.closest("button, a, input[type=submit], input[type=button], [role=button]");
    if (target) record("click", target);
  }, true);

  document.addEventListener("submit", function (event) {
    if (fromPanel(event)) return;
    var events = readEvents();
    if (events.length >= MAX_EVENTS) return;
    var form = event.target;
    events.push({
      type: "submit",
      tag: "FORM",
      selector: selectorFor(form),
      text: "form submit",
      page_url: window.location.href,
      ts_utc: new Date().toISOString()
    });
    writeEvents(events);
  }, true);

  window.__TAK_STATE = function () {
    return { url: window.location.href, title: document.title, count: readEvents().length };
  };

  window.__TAK_DRAIN = function () {
    var drained = readEvents();
    try {
      window.sessionStorage.removeItem(KEY);
    } catch (error) {
      /* nothing to clear */
    }
    return drained;
  };

  // ---------- results-page capture ----------

  var SENSITIVE_LABEL = /(social security|\bssn\b|date of birth|\bdob\b|account (number|no)|loan (number|no)|driver'?s licen[cs]e)/i;
  var SSN_VALUE = /\b\d{3}-\d{2}-\d{4}\b/;

  function redactValue(label, value) {
    if (SENSITIVE_LABEL.test(label) || SSN_VALUE.test(value)) return "[redacted]";
    return value;
  }

  function pushPair(out, seen, label, value) {
    var cleanLabel = String(label || "").replace(/\s+/g, " ").replace(/:\s*$/, "").trim().slice(0, 80);
    var cleanValue = String(value || "").replace(/\s+/g, " ").trim().slice(0, 200);
    if (cleanLabel.length < 2 || !cleanValue) return;
    cleanValue = redactValue(cleanLabel, cleanValue);
    var key = cleanLabel.toLowerCase();
    if (seen.has(key)) return;
    seen.add(key);
    out.push({ label: cleanLabel, value: cleanValue });
  }

  function capturePageFields() {
    var out = [];
    var seen = new Set();
    var body = document.body;
    if (!body) return out;

    Array.prototype.forEach.call(body.querySelectorAll("dl"), function (list) {
      var children = Array.prototype.slice.call(list.children);
      children.forEach(function (node, index) {
        if (node.tagName !== "DT") return;
        var dd = children[index + 1];
        if (dd && dd.tagName === "DD") pushPair(out, seen, node.innerText, dd.innerText);
      });
    });

    Array.prototype.forEach.call(body.querySelectorAll("table tr"), function (row) {
      var cells = Array.prototype.filter.call(row.children, function (cell) {
        return cell.tagName === "TH" || cell.tagName === "TD";
      });
      if (cells.length < 2) return;
      // All-TH is a header row; TH + TD is a label/value row (Beacon, GCS, Aumentum).
      if (cells.every(function (cell) { return cell.tagName === "TH"; })) return;
      var rest = cells.slice(1).map(function (cell) { return cell.innerText; }).join(" ");
      pushPair(out, seen, cells[0].innerText, rest);
    });

    Array.prototype.forEach.call(body.querySelectorAll("label[for]"), function (label) {
      var target = document.getElementById(label.getAttribute("for"));
      if (!target || !target.value) return;
      // A control the owner can still type into is the query, not a record: MCRO's
      // Done on its search page saved "Aitkin = 173" for 87 counties and the business
      // name as if they were case data, and that trace was refused downstream anyway.
      // Only a value the page is showing (read only or disabled) counts as data.
      var editable = /^(INPUT|TEXTAREA|SELECT|OPTION)$/.test(target.tagName)
        && !target.readOnly && !target.disabled;
      if (editable) return;
      pushPair(out, seen, label.innerText, target.value);
    });

    var lines = (body.innerText || "").split("\n").map(function (line) {
      return line.trim();
    }).filter(Boolean);
    for (var i = 0; i < lines.length - 1 && out.length < 250; i += 1) {
      var match = lines[i].match(/^([A-Za-z][A-Za-z0-9 &/()'.,-]{1,60}):$/);
      if (!match) continue;
      var next = lines[i + 1];
      if (!next || /^[A-Za-z][A-Za-z0-9 &/()'.,-]{1,60}:$/.test(next)) continue;
      pushPair(out, seen, match[1], next);
    }
    return out.slice(0, 250);
  }

  window.__TAK_CAPTURE = capturePageFields;

  // ---------- docked instructions panel ----------
  //
  // One window: the portal is the page and the steps sit beside it. The owner never
  // has to find a second window, press Start, or leave the tab to press Done — the
  // panel posts to the local daemon, which writes the trace, closes Chrome and exits.
  //
  // `window.__TAK_SITE` is injected by scripts/capture_daemon.py above this file, so
  // every page has it (the init script runs before the portal's own scripts).

  var DAEMON = window.__TAK_DAEMON || "http://127.0.0.1:8766";
  var PANEL_WIDTH = 324;

  function post(path, body) {
    return fetch(DAEMON + path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept": "application/json" },
      body: JSON.stringify(body || {})
    }).then(function (response) { return response.json(); });
  }

  function escapeHtml(text) {
    return String(text == null ? "" : text)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function mountPanel() {
    var site = window.__TAK_SITE;
    if (!site || document.getElementById(PANEL_ID) || !document.body) return;

    // A batch records several portals back to back; each Done saves this county
    // and opens the next one in the same window.
    var queue = site.queue || null;
    var lastInQueue = !queue || queue.index >= queue.total;
    var brand = queue ? "Recorder · " + queue.index + " of " + queue.total : "Recorder";
    var doneLabel = lastInQueue ? "Done — save recording" : "Done — save and continue";

    var host = document.createElement("div");
    host.id = PANEL_ID;
    var shadow = host.attachShadow({ mode: "open" });

    var steps = (site.steps || []).map(function (step, index) {
      return "<li><span class='n'>" + (index + 1) + "</span>" + escapeHtml(step) + "</li>";
    }).join("");

    shadow.innerHTML = [
      "<style>",
      ":host{all:initial}",
      "*{box-sizing:border-box;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif}",
      ".panel{position:fixed;top:0;right:0;bottom:0;width:324px;max-width:100%;z-index:2147483647;display:flex;",
      "flex-direction:column;gap:10px;padding:14px 14px 12px;background:#0f1620;color:#e8eef5;",
      "font-size:13px;line-height:1.45;border-left:1px solid #2a3a4d;box-shadow:-8px 0 24px rgba(0,0,0,.35);",
      "overflow:auto}",
      ".bar{display:flex;align-items:center;justify-content:space-between;gap:8px}",
      ".brand{font-size:11px;letter-spacing:.14em;text-transform:uppercase;color:#84cc16;font-weight:700}",
      ".hide{all:unset;cursor:pointer;color:#8fa3b8;font-size:11px;padding:4px 6px;border-radius:5px}",
      ".hide:hover{background:#1a2431;color:#e8eef5}",
      ".portal{font-size:15px;font-weight:650;color:#fff}",
      ".lm{background:#16202c;border:1px solid #26364a;border-radius:8px;padding:8px 10px;font-size:12px}",
      ".lm b{color:#8fa3b8;font-weight:600;display:block;font-size:10px;letter-spacing:.1em;text-transform:uppercase;margin-bottom:2px}",
      "ol{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:6px}",
      "li{display:flex;gap:8px;align-items:flex-start}",
      "li .n{flex:0 0 18px;height:18px;border-radius:50%;background:#243447;color:#cfe0f2;font-size:10px;",
      "display:flex;align-items:center;justify-content:center;margin-top:1px;font-weight:700}",
      ".note{font-size:11.5px;color:#f5c86b;background:rgba(245,200,107,.08);border:1px solid rgba(245,200,107,.28);",
      "border-radius:8px;padding:7px 9px}",
      ".counts{font-size:12px;color:#a9bccf;background:#16202c;border:1px solid #26364a;border-radius:8px;padding:8px 10px}",
      ".counts b{color:#fff;font-size:14px}",
      ".grow{flex:1}",
      "button.done{all:unset;display:block;text-align:center;cursor:pointer;background:#84cc16;color:#0b1206;",
      "font-weight:750;font-size:14px;padding:12px;border-radius:9px}",
      "button.done:hover{background:#9ae22c}",
      "button.done[disabled]{opacity:.55;cursor:progress}",
      ".quit{all:unset;display:block;text-align:center;cursor:pointer;color:#8fa3b8;font-size:11.5px;padding:6px}",
      ".quit:hover{color:#e8eef5}",
      ".msg{font-size:12px;min-height:16px}",
      ".msg.ok{color:#9ae22c}",
      ".msg.warn{color:#f5c86b}",
      "</style>",
      "<div class='panel'>",
      "<div class='bar'><span class='brand'>" + escapeHtml(brand) + "</span><button class='hide' id='hide'>Hide ‹</button></div>",
      "<div class='portal'>" + escapeHtml(site.label || site.id) + "</div>",
      site.landmark ? "<div class='lm'><b>Search this</b>" + escapeHtml(site.landmark) + "</div>" : "",
      "<ol>" + steps + "</ol>",
      site.notes ? "<div class='note'>" + escapeHtml(site.notes) + "</div>" : "",
      "<div class='counts'><b id='events'>0</b> actions · <b id='pages'>0</b> pages · <b id='fields'>0</b> result fields</div>",
      "<div class='grow'></div>",
      "<button class='done' id='done'>" + escapeHtml(doneLabel) + "</button>",
      "<div class='msg' id='msg'></div>",
      "<button class='quit' id='quit'>Quit without saving</button>",
      "</div>"
    ].join("");

    document.documentElement.appendChild(host);

    // Reserve the panel's width on the document so the portal reflows beside it
    // instead of running underneath it (the search button was hidden before).
    function setReserved(on) {
      var doc = document.documentElement;
      if (on) {
        if (doc.getAttribute("data-tak-margin") === null) {
          doc.setAttribute("data-tak-margin", doc.style.marginRight || "");
        }
        doc.style.marginRight = PANEL_WIDTH + "px";
      } else {
        doc.style.marginRight = doc.getAttribute("data-tak-margin") || "";
        doc.removeAttribute("data-tak-margin");
      }
    }

    setReserved(true);

    var eventsEl = shadow.getElementById("events");
    var pagesEl = shadow.getElementById("pages");
    var fieldsEl = shadow.getElementById("fields");
    var msgEl = shadow.getElementById("msg");
    var doneEl = shadow.getElementById("done");

    function message(text, kind) {
      msgEl.textContent = text || "";
      msgEl.className = "msg" + (kind ? " " + kind : "");
    }

    var fieldTimer = null;

    function refresh() {
      var recorded = readEvents();
      eventsEl.textContent = recorded.length;
      var urls = {};
      recorded.forEach(function (event) { urls[event.page_url || ""] = true; });
      pagesEl.textContent = Math.max(1, Object.keys(urls).length);
      clearTimeout(fieldTimer);
      fieldTimer = setTimeout(function () {
        try {
          var pairs = window.__TAK_CAPTURE ? window.__TAK_CAPTURE() : [];
          fieldsEl.textContent = pairs.length;
        } catch (error) {
          fieldsEl.textContent = "?";
        }
      }, 350);
      // A refusal has to reach the panel even when the panel's request never got
      // through: the recorder leaves the reason on the page instead. Re-enable Done
      // with it, or a refused recording has no way to try again.
      if (window.__TAK_NOTE) {
        doneEl.disabled = false;
        message(window.__TAK_NOTE, "warn");
      }
    }

    refresh();
    setInterval(refresh, 2500);

    doneEl.addEventListener("click", function () {
      doneEl.disabled = true;
      window.__TAK_NOTE = null;
      message("Saving…", "");
      // This page is the one being read, whatever tab the recorder last attached to:
      // the panel says where it is and what it can see.
      var here = { url: window.location.href, title: document.title, fields: [] };
      try {
        here.fields = window.__TAK_CAPTURE ? window.__TAK_CAPTURE() : [];
      } catch (error) {
        here.fields = [];
      }
      // The recorder reads this flag off the page every second or two. Some portals
      // refuse this page's own request (local-network permission, connect-src, mixed
      // content), and then Done used to do nothing at all: MCRO lost a recording that
      // way. The fetch below is only for the message the panel shows.
      window.__TAK_FINISH = here;
      post("/done", here).then(function (state) {
        if (state && state.error) {
          doneEl.disabled = false;
          message(state.error, "warn");
          return;
        }
        window.__TAK_FINISH = null;
        var saved = "Saved " + (state.steps || 0) + " step(s) and " + (state.fields || 0) +
                    " result field(s). ";
        if (state.next) {
          message(saved + "Next: " + state.next + " — opening…", "ok");
        } else if (state.complete && (state.saved || []).length > 1) {
          message("All " + state.saved.length + " saved — ready for review. Closing…", "ok");
        } else {
          message(saved + "Closing…", "ok");
        }
      }).catch(function () {
        // Stay disabled: the recorder is taking this recording itself, and a second
        // press would save the same county twice. It opens the next portal or closes
        // this window as soon as it has the trace.
        message("Saving through the recorder…", "");
      });
    });

    shadow.getElementById("quit").addEventListener("click", function () {
      // Quit throws the work away. Ask first: a misclick here costs a whole county.
      if (!window.confirm("Discard this recording? Nothing will be saved.")) return;
      message("Discarding this recording…", "warn");
      post("/cancel", {}).catch(function () { /* the app is closing anyway */ });
    });

    shadow.getElementById("hide").addEventListener("click", function () {
      host.style.display = "none";
      setReserved(false);
      var tab = document.createElement("div");
      tab.id = PANEL_ID + "-tab";
      tab.textContent = "Recorder";
      tab.style.cssText = "position:fixed;right:0;top:120px;z-index:2147483647;background:#84cc16;" +
        "color:#0b1206;font:700 12px -apple-system,sans-serif;padding:10px 8px;border-radius:8px 0 0 8px;" +
        "cursor:pointer;box-shadow:-4px 0 12px rgba(0,0,0,.3)";
      tab.addEventListener("click", function () {
        tab.remove();
        host.style.display = "";
        setReserved(true);
      });
      document.documentElement.appendChild(tab);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mountPanel);
  } else {
    mountPanel();
  }
})();
