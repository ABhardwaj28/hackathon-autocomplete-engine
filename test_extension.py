"""DOM and keyboard flow tests for the Chrome MV3 extension scripts."""

from __future__ import annotations

import shutil
import subprocess
import unittest
from pathlib import Path

NODE = shutil.which("node")

JS_HARNESS = r"""
const fs = require("fs");
const assert = require("assert");

function makeEl(tag) {
  return {
    tagName: tag.toUpperCase(),
    children: [],
    style: {},
    dataset: {},
    attrs: {},
    listeners: {},
    hidden: false,
    textContent: "",
    className: "",
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k]; },
    appendChild(c) { this.children.push(c); return c; },
    replaceChildren(...nodes) { this.children = [...nodes]; },
    addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); },
    dispatchEvent(ev) { for (const fn of this.listeners[ev.type] || []) fn(ev); },
  };
}

const editor = makeEl("textarea");
editor.id = "editor";
editor.value = "";
editor.selectionStart = 0;
editor.selectionEnd = 0;
editor.clientWidth = 700;
editor.clientHeight = 300;
editor.offsetTop = 0;
editor.offsetLeft = 0;
editor.scrollTop = 40;
editor.scrollLeft = 0;
editor.setRangeText = (rep, start, end) => {
  editor.value = editor.value.slice(0, start) + rep + editor.value.slice(end);
  editor.selectionStart = editor.selectionEnd = start + rep.length;
};

const shell = makeEl("section");
shell.appendChild(editor);
editor.parentElement = shell;

const storageListeners = [];
const docEl = makeEl("html");

global.window = {
  location: { origin: "http://127.0.0.1:8765" },
  listeners: {},
  addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); },
  dispatchEvent(ev) { for (const fn of this.listeners[ev.type] || []) fn(ev); },
};
global.document = {
  documentElement: docEl,
  activeElement: editor,
  getElementById: (id) => (id === "editor" ? editor : null),
  createElement: (tag) => makeEl(tag),
  createTextNode: (t) => ({ nodeType: 3, textContent: t }),
};
global.getComputedStyle = () => ({ position: "relative", lineHeight: "24px" });
global.Event = class { constructor(type, opts) { this.type = type; this.opts = opts; } };
global.AbortController = class { constructor() { this.signal = {}; } abort() {} };
global.chrome = {
  storage: {
    local: { get: async (d) => ({ ...d, debug: false }) },
    onChanged: { addListener: (fn) => storageListeners.push(fn) },
  },
};

const seenDebugFlags = [];
global.fetch = async (url) => {
  if (url.endsWith("/settings")) {
    return {
      ok: true,
      json: async () => ({
        topic: "general",
        formality: "formal",
        scope: "include-next",
        presentation: "popup",
      }),
    };
  }
  const u = new URL(url);
  seenDebugFlags.push(u.searchParams.get("debug"));
  const q = u.searchParams.get("q");
  if (q === "ap") {
    return {
      ok: true,
      json: async () => ({
        suggestions: [
          { text: "apple", confidence: null, source: "trie" },
          { text: "apply", confidence: null, source: "trie" },
        ],
      }),
    };
  }
  return {
    ok: true,
    json: async () => ({
      suggestions: [{ text: "of the", confidence: 0.34, source: "ngram:2" }],
    }),
  };
};

eval(fs.readFileSync("extension/content.js", "utf8"));

(async () => {
  await new Promise((r) => setTimeout(r, 20));
  assert.strictEqual(docEl.dataset.autocompleteExt, "1");

  const popup = shell.children.find((c) => c.className === "aa-popup");
  const mirror = shell.children.find((c) => c.className === "aa-mirror");
  const hint = shell.children.find((c) => c.className === "aa-ghost-hint");

  // 1. Popup mode with debug=false hides source/confidence
  editor.value = "ap";
  editor.selectionStart = editor.selectionEnd = 2;
  editor.dispatchEvent(new Event("input"));
  await new Promise((r) => setTimeout(r, 60));
  assert.strictEqual(popup.hidden, false);
  assert.strictEqual(popup.children[0].children.length, 1);
  assert.strictEqual(seenDebugFlags[0], "false");

  // 2. ArrowDown + Tab accepts "apply"
  editor.dispatchEvent({ type: "keydown", key: "ArrowDown", preventDefault() {} });
  editor.dispatchEvent({ type: "keydown", key: "Tab", preventDefault() {} });
  assert.strictEqual(editor.value, "apply");
  assert.strictEqual(popup.hidden, true);

  // 3. Moving caret dismisses active suggestions
  editor.value = "ap";
  editor.selectionStart = editor.selectionEnd = 2;
  editor.dispatchEvent(new Event("input"));
  await new Promise((r) => setTimeout(r, 60));
  assert.strictEqual(popup.hidden, false);
  editor.dispatchEvent({ type: "keydown", key: "ArrowLeft", preventDefault() {} });
  assert.strictEqual(popup.hidden, true);

  // 4. Ghost mode preserves scrollTop after render and shows debug info when enabled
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
  assert.strictEqual(anchor.children[0].textContent, "of the");
  assert.ok(hint.textContent.includes("ngram:2 · 34%"));
  assert.strictEqual(seenDebugFlags[seenDebugFlags.length - 1], "true");

  // 5. Trailing text after whitespace suppresses overlapping inline ghost span
  editor.value = "out  trailing";
  editor.selectionStart = editor.selectionEnd = 4;
  editor.dispatchEvent(new Event("input"));
  await new Promise((r) => setTimeout(r, 60));
  const anchor2 = mirror.children.find((c) => c.className === "aa-anchor");
  assert.strictEqual(anchor2.children.length, 0);
  assert.ok(hint.textContent.includes("of the"));
})();
"""


@unittest.skipIf(NODE is None, "node is required for JS DOM tests")
class ExtensionTests(unittest.TestCase):
    def test_content_script_popup_ghost_caret_and_debug(self) -> None:
        root = Path(__file__).resolve().parent
        result = subprocess.run(
            [NODE, "-e", JS_HARNESS],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
