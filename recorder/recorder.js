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

  document.addEventListener("input", function (event) {
    var el = event.target;
    if (!el || !/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) return;
    if (el.type === "checkbox" || el.type === "radio") return;
    record("input", el);
  }, true);

  document.addEventListener("change", function (event) {
    var el = event.target;
    if (!el) return;
    record("change", el);
  }, true);

  document.addEventListener("click", function (event) {
    var el = event.target;
    if (!el) return;
    var target = el.closest && el.closest("button, a, input[type=submit], input[type=button], [role=button]");
    if (target) record("click", target);
  }, true);

  document.addEventListener("submit", function (event) {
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
      if (target && target.value) pushPair(out, seen, label.innerText, target.value);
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
})();
