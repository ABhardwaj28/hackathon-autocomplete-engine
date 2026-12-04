"""DOM, personalization, and universal-field tests for the Chrome MV3 extension."""

from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

NODE = shutil.which("node")

JS_HARNESS = r"""
const fs = require("fs");
const assert = require("assert");
const Personalizer = require("./extension/personalizer.js");

// 1. Personalizer consent, prototype safety, learning, merging, and reset
const disabled = Personalizer.createModel(false);
Personalizer.learnText(disabled, "hackathon project");
assert.deepStrictEqual(disabled.words, {});
assert.deepStrictEqual(Personalizer.suggestLocal(disabled, "hac", "", "include-next"), []);

const model = Personalizer.createModel(true);
Personalizer.learnText(model, "constructor toString hackathon project hackathon project");
assert.strictEqual(model.words.constructor, 1);
assert.strictEqual(model.words.hackathon, 2);
assert.strictEqual(Personalizer.suggestLocal(model, "con", "", "include-next")[0].text, "constructor");
assert.strictEqual(Personalizer.suggestLocal(model, "", "hackathon", "include-next")[0].text, "project");
const merged = Personalizer.mergeSuggestions(
  [{ text: "hackathon", confidence: null, source: "personal" }],
  [
    { text: "hackathon", confidence: null, source: "trie" },
    { text: "hack", confidence: null, source: "trie" },
  ],
  5,
);
assert.deepStrictEqual(merged.map((m) => m.text), ["hackathon", "hack"]);

// 2. Content script DOM, popup/ghost modes, security exclusions, and universal fields
function makeEl(tag, extra = {}) {
  return {
    tagName: tag.toUpperCase(),
    nodeType: 1,
    children: [],
    style: {},
    dataset: {},
    attrs: {},
    listeners: {},
    hidden: false,
    textContent: "",
    className: "",
    classList: { add() {} },
    getAttribute(k) { return this.attrs[k] ?? null; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    appendChild(c) { this.children.push(c); return c; },
    replaceChildren(...nodes) { this.children = [...nodes]; },
    addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); },
    dispatchEvent(ev) { for (const fn of this.listeners[ev.type] || []) fn(ev); },
    getBoundingClientRect() {
      return { top: 20, left: 20, bottom: 320, right: 720, width: 700, height: 300 };
    },
    contains() { return true; },
    ...extra,
  };
}

const editor = makeEl("textarea");
editor.id = "editor";
editor.value = "";
editor.selectionStart = 0;
editor.selectionEnd = 0;
editor.scrollTop = 40;
editor.scrollLeft = 0;
editor.setRangeText = (rep, start, end) => {
  editor.value = editor.value.slice(0, start) + rep + editor.value.slice(end);
  editor.selectionStart = editor.selectionEnd = start + rep.length;
};

const passwordInput = makeEl("input", { type: "password", value: "sec", selectionStart: 3, selectionEnd: 3 });
const ccInput = makeEl("input", {
  type: "text",
  attrs: { autocomplete: "section-1 cc-number" },
  value: "4111",
  selectionStart: 4,
  selectionEnd: 4,
});
const emailInput = makeEl("input", { type: "email", value: "ap", selectionStart: 2, selectionEnd: 2 });
const richDiv = makeEl("div", { isContentEditable: true });
const body = makeEl("body");
body.appendChild(editor);

const storageListeners = [];
const docEl = makeEl("html");
const docListeners = {};

global.Personalizer = Personalizer;
global.window = {
  location: { origin: "http://127.0.0.1:8765" },
  innerWidth: 1200,
  innerHeight: 900,
  listeners: {},
  addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); },
  dispatchEvent(ev) { for (const fn of this.listeners[ev.type] || []) fn(ev); },
};
global.document = {
  documentElement: docEl,
  body,
  activeElement: editor,
  getElementById: (id) => (id === "editor" ? editor : null),
  createElement: (tag) => makeEl(tag),
  createTextNode: (t) => ({ nodeType: 3, textContent: t }),
  addEventListener(ev, fn) { (docListeners[ev] ||= []).push(fn); },
};
global.getComputedStyle = () => ({ position: "relative", lineHeight: "24px" });
global.Event = class { constructor(type, opts) { this.type = type; this.opts = opts; } };
global.AbortController = class { constructor() { this.signal = {}; } abort() {} };

const seenDebugFlags = [];
const smartCalls = [];
async function mockFetch(url) {
  if (url.includes("/smart-")) {
    smartCalls.push(url);
  }
  if (url.endsWith("/settings")) {
    return {
      ok: true,
      body: {
        topic: "general",
        formality: "formal",
        scope: "include-next",
        presentation: "popup",
      },
    };
  }
  const u = new URL(url);
  seenDebugFlags.push(u.searchParams.get("debug"));
  const q = u.searchParams.get("q");
  if (q === "ap") {
    return {
      ok: true,
      body: {
        suggestions: [
          { text: "apple", confidence: null, source: "trie" },
          { text: "apply", confidence: null, source: "trie" },
        ],
      },
    };
  }
  return {
    ok: true,
    body: {
      suggestions: [{ text: "of the", confidence: 0.34, source: "ngram:2" }],
    },
  };
}

global.SmartClient = {
  available: () => false,
  createSession: async () => null,
  complete: async () => null,
  merge: (_smart, fallback) => fallback || [],
};

global.chrome = {
  runtime: {
    id: "test-ext-id",
    sendMessage: async (msg) => (msg.type === "aa-fetch" ? mockFetch(msg.url) : { ok: true }),
    onMessage: { addListener() {} },
  },
  storage: {
    local: {
      get: async (d) => ({ ...d, debug: false }),
      set: async () => {},
    },
    onChanged: { addListener: (fn) => storageListeners.push(fn) },
  },
};

eval(fs.readFileSync("extension/content.js", "utf8"));

(async () => {
  await new Promise((r) => setTimeout(r, 20));
  assert.strictEqual(docEl.dataset.autocompleteExt, "1");

  const popup = body.children.find((c) => c.className === "aa-popup");
  const mirror = body.children.find((c) => c.className === "aa-mirror");
  const hint = body.children.find((c) => c.className === "aa-ghost-hint");

  // Popup mode + ArrowDown + Tab
  editor.value = "ap";
  editor.selectionStart = editor.selectionEnd = 2;
  editor.dispatchEvent(new Event("input"));
  await new Promise((r) => setTimeout(r, 60));
  assert.strictEqual(popup.hidden, false);
  assert.strictEqual(popup.children[0].children.length, 1);
  assert.strictEqual(seenDebugFlags[0], "false");

  editor.dispatchEvent({ type: "keydown", key: "ArrowDown", preventDefault() {} });
  editor.dispatchEvent({ type: "keydown", key: "Tab", preventDefault() {} });
  assert.strictEqual(editor.value, "apply");
  assert.strictEqual(popup.hidden, true);

  // Ghost mode preserves scrollTop and renders inline remainder + debug info
  for (const fn of storageListeners) {
    fn({
      settings: {
        newValue: {
          topic: "general",
          formality: "informal",
          scope: "include-next",
          presentation: "ghost",
        },
      },
      debug: { newValue: true },
    }, "local");
  }
  editor.value = "out ";
  editor.selectionStart = editor.selectionEnd = 4;
  editor.dispatchEvent(new Event("input"));
  await new Promise((r) => setTimeout(r, 60));
  assert.strictEqual(mirror.scrollTop, 40);
  const anchor = mirror.children.find((c) => c.className === "aa-anchor");
  assert.strictEqual(anchor.textContent, "of the");
  assert.ok(hint.textContent.includes("ngram:2 · 34%"));

  // Security exclusions: password (including show-password toggle), cc-number, vs email/contenteditable
  for (const fn of docListeners.focusin || []) fn({ target: passwordInput });
  assert.strictEqual(passwordInput.dataset.aaBlocked, "1");
  passwordInput.type = "text";
  for (const fn of docListeners.focusin || []) fn({ target: passwordInput });
  assert.notStrictEqual(passwordInput.dataset.aaListening, "1");

  for (const fn of docListeners.focusin || []) fn({ target: ccInput });
  assert.notStrictEqual(ccInput.dataset.aaListening, "1");

  for (const fn of docListeners.focusin || []) fn({ target: emailInput });
  assert.strictEqual(emailInput.dataset.aaListening, "1");

  for (const fn of docListeners.focusin || []) fn({ target: richDiv });
  assert.strictEqual(richDiv.dataset.aaListening, "1");
  assert.strictEqual(smartCalls.length, 0);
})();
"""


STANDALONE_PAD_HARNESS = r"""
const fs = require("fs");
const assert = require("assert");
const editor = {
  tagName: "TEXTAREA", nodeType: 1, id: "editor", value: "ap", selectionStart: 2, selectionEnd: 2,
  scrollTop: 0, scrollLeft: 0, readOnly: false, disabled: false, dataset: {}, attrs: {},
  listeners: {},
  getAttribute() { return null; },
  addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); },
  dispatchEvent(ev) { for (const fn of this.listeners[ev.type] || []) fn(ev); },
  getBoundingClientRect() { return { top: 0, left: 0, bottom: 200, right: 400, width: 400, height: 200 }; },
};
const makeNode = (tag) => ({
  tagName: tag.toUpperCase(), nodeType: 1, children: [], style: {}, dataset: {},
  setAttribute() {}, appendChild(c) { this.children.push(c); return c; }, replaceChildren() {},
  addEventListener() {}, getBoundingClientRect() { return { top: 0, left: 0, bottom: 20, right: 20 }; },
});
const body = makeNode("body");
body.appendChild(editor);
const docEl = makeNode("html");
global.AA_API_BASE = "https://autocomplete-writing-assistant.onrender.com";
global.window = {
  location: { origin: "https://abhardwaj28.github.io" },
  innerWidth: 1200,
  innerHeight: 900,
  addEventListener() {},
  dispatchEvent() {},
};
global.document = {
  documentElement: docEl, body, activeElement: editor,
  getElementById: (id) => (id === "editor" ? editor : null),
  createElement: makeNode, createTextNode: (t) => ({ nodeType: 3, textContent: t }), addEventListener() {},
};
global.getComputedStyle = () => ({ position: "relative", lineHeight: "24px" });
global.Event = class { constructor(type) { this.type = type; } };
global.AbortController = class { constructor() { this.signal = {}; } abort() {} };

const fetched = [];
global.fetch = async (url) => {
  fetched.push(url);
  if (url.endsWith("/settings")) {
    return {
      ok: true,
      json: async () => ({
        topic: "general", formality: "formal", scope: "include-next", presentation: "popup",
      }),
    };
  }
  return {
    ok: true,
    json: async () => ({ suggestions: [{ text: "apple", confidence: null, source: "trie" }] }),
  };
};
global.SmartClient = {
  available: () => false,
  createSession: async () => null,
  complete: async () => null,
  merge: (_smart, fallback) => fallback || [],
};

eval(fs.readFileSync("extension/content.js", "utf8"));
(async () => {
  await new Promise((r) => setTimeout(r, 20));
  editor.dispatchEvent(new Event("input"));
  await new Promise((r) => setTimeout(r, 60));
  assert.ok(fetched.some((u) => u.startsWith("https://autocomplete-writing-assistant.onrender.com/settings")));
  assert.ok(fetched.some((u) => u.startsWith("https://autocomplete-writing-assistant.onrender.com/suggest?")));
})();
"""


SMART_CLIENT_HARNESS = r"""
const assert = require("assert");
const Smart = require("./extension/smart-client.js");
const request = {
  prefix: "ap", context: "the history of", topic: "general",
  formality: "formal", scope: "include-next", k: 2,
};
assert.ok(Smart.buildPrompt(request).includes("Typed prefix: ap"));
assert.deepStrictEqual(
  Smart.validate('["apple", "apricot", "banana"]', request).map((s) => s.text),
  ["apple", "apricot"],
);
assert.deepStrictEqual(
  Smart.merge(
    [{ text: "apple", source: "smart:local" }],
    [{ text: "APPLE" }, { text: "apply" }],
    2,
  ).map((s) => s.text),
  ["apple", "apply"],
);
(async () => {
  const session = { prompt: async () => '["apply", "apple"]' };
  const result = await Smart.complete(session, request, "", {}, {});
  assert.deepStrictEqual(result.suggestions.map((s) => s.text), ["apply", "apple"]);
})();
"""


@unittest.skipIf(NODE is None, "node is required for JS DOM tests")
class ExtensionTests(unittest.TestCase):
    def test_smart_client_contract(self) -> None:
        result = subprocess.run(
            [NODE, "-e", SMART_CLIENT_HARNESS],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_personalizer_and_universal_content_script(self) -> None:
        root = Path(__file__).resolve().parents[1]
        for script in (JS_HARNESS, STANDALONE_PAD_HARNESS):
            result = subprocess.run(
                [NODE, "-e", script],
                cwd=root,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
