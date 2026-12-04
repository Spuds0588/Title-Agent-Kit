/*!
 * maillayer.js — tiny, dependency-free email compose deep-link builder.
 * @version 1.0.0
 *
 * Vendored into Title Agent Kit on purpose: pages that decode #hash payloads
 * must never execute a third-party CDN script. Load this file locally.
 *
 *   MailLayer.composeUrl('gmail_web', {to, cc, subject, body})
 *   MailLayer.buildMessage(defects, context)
 *   MailLayer.providers  // labels for UI
 */
(function (root, factory) {
  if (typeof module === "object" && module.exports) {
    module.exports = factory();
  } else {
    root.MailLayer = factory();
  }
})(typeof self !== "undefined" ? self : this, function () {
  "use strict";

  var PROVIDERS = {
    gmail_web: {
      label: "Gmail (web)",
      limit: 7500,
      build: function (msg) {
        return (
          "https://mail.google.com/mail/?view=cm&fs=1" +
          "&to=" + enc(msg.to) +
          "&su=" + enc(msg.subject) +
          "&body=" + enc(msg.body)
        );
      }
    },
    m365_outlook: {
      label: "Microsoft 365 Outlook",
      limit: 7000,
      build: function (msg) {
        return (
          "https://outlook.office.com/mail/deeplink/compose" +
          "?to=" + enc(msg.to) +
          "&subject=" + enc(msg.subject) +
          "&body=" + enc(msg.body)
        );
      }
    },
    outlook_live: {
      label: "Outlook.com",
      limit: 7000,
      build: function (msg) {
        return (
          "https://outlook.live.com/mail/0/deeplink/compose" +
          "?to=" + enc(msg.to) +
          "&subject=" + enc(msg.subject) +
          "&body=" + enc(msg.body)
        );
      }
    },
    mailto: {
      label: "Desktop mail app",
      limit: 1800,
      build: function (msg) {
        return (
          "mailto:" + addressSafe(msg.to) +
          "?subject=" + enc(msg.subject) +
          "&body=" + enc(msg.body)
        );
      }
    }
  };

  function enc(value) {
    return encodeURIComponent(value == null ? "" : String(value)).replace(/%20/g, "%20");
  }

  function recipients(list) {
    if (!list) return "";
    if (typeof list === "string") return list;
    return list
      .map(function (item) {
        return typeof item === "string" ? item : item && item.email;
      })
      .filter(Boolean)
      .join(",");
  }

  /**
   * Address-safe encoding for the mailto: address part only. `@`, `.`, `+` and
   * `-` must survive: encoding them to %40/%2B makes several desktop clients
   * show or deliver the address literally. Subject and body are still fully
   * encoded.
   */
  function addressSafe(value) {
    return String(value || "")
      .split(",")
      .map(function (part) {
        return part.trim();
      })
      .filter(Boolean)
      .map(function (addr) {
        return addr.replace(/[^A-Za-z0-9@._+-]/g, function (char) {
          return encodeURIComponent(char);
        });
      })
      .join(",");
  }

  function normalizeMessage(message) {
    return {
      to: recipients(message.to || message.recipients),
      cc: recipients(message.cc),
      subject: (message.subject || "").replace(/[\r\n]+/g, " ").slice(0, 250),
      body: message.body || ""
    };
  }

  /** Build a compose URL. Returns {url, provider, tooLong, length, limit}. */
  function composeUrl(provider, message) {
    var key = PROVIDERS[provider] ? provider : "gmail_web";
    var msg = normalizeMessage(message);
    var url = PROVIDERS[key].build(msg);
    var limit = PROVIDERS[key].limit;
    return {
      url: url,
      provider: key,
      length: url.length,
      limit: limit,
      tooLong: url.length > limit
    };
  }

  /** Compose the body from selected defects. Deterministic; no LLM. */
  function buildMessage(defects, context) {
    context = context || {};
    var selected = (defects || []).filter(function (d) {
      return d && d.include !== false;
    });
    var lines = [];
    lines.push("Hello,");
    lines.push("");
    lines.push(
      context.intro ||
        "While reviewing the file for the property below, our public-record pre-check raised the following item(s). Could you help us clear them up?"
    );
    lines.push("");
    if (context.order_id || context.address) {
      lines.push("Order: " + (context.order_id || "(none)"));
      lines.push("Property: " + (context.address || "(not provided)"));
      lines.push("");
    }
    selected.forEach(function (defect, index) {
      lines.push(index + 1 + ". " + (defect.label || defect.id || "Item"));
      if (defect.detail) {
        String(defect.detail)
          .split(/\n+/)
          .forEach(function (part) {
            if (part.trim()) lines.push("   " + part.trim());
          });
      }
      lines.push("");
    });
    lines.push(
      "Please reply with the requested information or document. If any item below is already resolved, a copy of the satisfaction or receipt is perfect."
    );
    lines.push("");
    lines.push("Thank you,");
    lines.push(context.signature || "");
    if (context.attachment_note) {
      lines.push("");
      lines.push(context.attachment_note);
    }
    if (context.disclaimer) {
      lines.push("");
      lines.push(context.disclaimer);
    }
    return {
      subject:
        context.subject ||
        "Pre-check items — " + (context.address || context.order_id || "property file"),
      body: lines.join("\n").replace(/\n{3,}/g, "\n\n"),
      count: selected.length
    };
  }

  function copyText(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text);
    }
    return Promise.reject(new Error("clipboard unavailable"));
  }

  return {
    version: "1.0.0",
    providers: PROVIDERS,
    composeUrl: composeUrl,
    buildMessage: buildMessage,
    copyText: copyText,
    normalizeMessage: normalizeMessage,
    addressSafe: addressSafe
  };
});
