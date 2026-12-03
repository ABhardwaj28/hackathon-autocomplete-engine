(() => {
  const editor = document.getElementById("editor");
  if (!editor || document.documentElement.dataset.autocompleteBound === "1") {
    return;
  }
  document.documentElement.dataset.autocompleteBound = "1";

  const hasExtensionStorage = typeof chrome !== "undefined" && Boolean(chrome.storage?.local);
  if (hasExtensionStorage) {
    document.documentElement.dataset.autocompleteExt = "1";
  }

  const API_BASE = window.location.origin;
  const DEBOUNCE_MS = 35;
  const MIRROR_STYLES = [
    "boxSizing",
    "fontFamily",
    "fontSize",
    "fontWeight",
    "fontStyle",
    "letterSpacing",
    "lineHeight",
    "paddingTop",
    "paddingRight",
    "paddingBottom",
    "paddingLeft",
    "borderTopWidth",
    "borderRightWidth",
    "borderBottomWidth",
    "borderLeftWidth",
    "borderTopStyle",
    "borderRightStyle",
    "borderBottomStyle",
    "borderLeftStyle",
    "textAlign",
    "wordSpacing",
  ];

  window.dispatchEvent(new Event("aa-settings-updated"));

  const shell = editor.parentElement;
  if (getComputedStyle(shell).position === "static") {
    shell.style.position = "relative";
  }

  const mirror = document.createElement("div");
  mirror.className = "aa-mirror";
  mirror.setAttribute("aria-hidden", "true");
  shell.appendChild(mirror);

  const popup = document.createElement("ul");
  popup.className = "aa-popup";
  popup.setAttribute("role", "listbox");
  popup.hidden = true;
  shell.appendChild(popup);

  const ghostHint = document.createElement("div");
  ghostHint.className = "aa-ghost-hint";
  ghostHint.hidden = true;
  shell.appendChild(ghostHint);

  let settings = {
    topic: "general",
    formality: "formal",
    scope: "include-next",
    presentation: "popup",
  };
  let debugMode = false;
  let suggestions = [];
  let activeIndex = 0;
  let activePrefix = "";
  let activeCaret = 0;
  let timerId = null;
  let inFlight = null;
  let suppressNextSuggest = false;

  function syncMirrorBox() {
    const cs = getComputedStyle(editor);
    for (const prop of MIRROR_STYLES) {
      mirror.style[prop] = cs[prop];
    }
    mirror.style.top = `${editor.offsetTop}px`;
    mirror.style.left = `${editor.offsetLeft}px`;
    mirror.style.width = `${editor.clientWidth}px`;
    mirror.style.height = `${editor.clientHeight}px`;
    mirror.scrollTop = editor.scrollTop;
    mirror.scrollLeft = editor.scrollLeft;
  }

  function extractQuery() {
    if (editor.selectionStart !== editor.selectionEnd) {
      return null;
    }
    const caret = editor.selectionStart;
    const after = editor.value[caret];
    if (after && !/\s/.test(after)) {
      return null;
    }
    const before = editor.value.slice(0, caret);
    const wordMatch = before.match(/([A-Za-z']+)$/);
    if (wordMatch) {
      return {
        q: wordMatch[1],
        context: before.slice(0, before.length - wordMatch[1].length),
      };
    }
    if (settings.scope === "include-next" && before.trim().length > 0 && /\s$/.test(before)) {
      return { q: "", context: before };
    }
    return null;
  }

  function hideOverlay() {
    popup.hidden = true;
    popup.replaceChildren();
    ghostHint.hidden = true;
    mirror.replaceChildren();
  }

  function clearSuggestions() {
    suggestions = [];
    activeIndex = 0;
    activePrefix = "";
    activeCaret = 0;
    hideOverlay();
  }

  function formatMeta(item) {
    if (!debugMode || !item.source) {
      return "";
    }
    if (item.confidence === null || item.confidence === undefined) {
      return item.source;
    }
    return `${item.source} · ${Math.round(item.confidence * 100)}%`;
  }

  function ghostRemainder(item) {
    if (!item) {
      return "";
    }
    if (activePrefix) {
      return item.text.toLowerCase().startsWith(activePrefix.toLowerCase())
        ? item.text.slice(activePrefix.length)
        : "";
    }
    return item.text;
  }

  function render() {
    if (!suggestions.length || editor.selectionStart !== activeCaret) {
      hideOverlay();
      return;
    }

    syncMirrorBox();
    const caret = editor.selectionStart;
    const before = editor.value.slice(0, caret);
    const hasTrailingText = /\S/.test(editor.value.slice(caret));
    const current = suggestions[activeIndex];

    mirror.replaceChildren();
    mirror.appendChild(document.createTextNode(before));
    const anchor = document.createElement("span");
    anchor.className = "aa-anchor";

    if (settings.presentation === "ghost") {
      const remainder = ghostRemainder(current);
      if (remainder && !hasTrailingText) {
        const ghostSpan = document.createElement("span");
        ghostSpan.className = "aa-ghost";
        ghostSpan.textContent = remainder;
        anchor.appendChild(ghostSpan);
      }
      mirror.appendChild(anchor);
      mirror.scrollTop = editor.scrollTop;
      mirror.scrollLeft = editor.scrollLeft;
      popup.hidden = true;

      const meta = formatMeta(current);
      const nav = suggestions.length > 1 ? `${activeIndex + 1}/${suggestions.length} · ` : "";
      const preview = hasTrailingText && remainder ? `${current.text} · ` : "";
      ghostHint.textContent = `${nav}${preview}Tab accept${meta ? ` · ${meta}` : ""}`;
      ghostHint.hidden = !remainder;
      return;
    }

    anchor.textContent = "\u200b";
    mirror.appendChild(anchor);
    mirror.scrollTop = editor.scrollTop;
    mirror.scrollLeft = editor.scrollLeft;
    ghostHint.hidden = true;

    const lineHeight = parseFloat(getComputedStyle(editor).lineHeight) || 24;
    const anchorTop = editor.offsetTop + anchor.offsetTop - editor.scrollTop + lineHeight;
    const rawLeft = editor.offsetLeft + anchor.offsetLeft - editor.scrollLeft;
    const maxLeft = Math.max(8, editor.clientWidth - 220);

    popup.style.top = `${Math.min(anchorTop, editor.offsetTop + editor.clientHeight - 20)}px`;
    popup.style.left = `${Math.max(8, Math.min(rawLeft, maxLeft))}px`;
    popup.replaceChildren();

    suggestions.forEach((item, idx) => {
      const li = document.createElement("li");
      li.className = "aa-item";
      li.setAttribute("role", "option");
      li.setAttribute("aria-selected", String(idx === activeIndex));

      const label = document.createElement("span");
      label.textContent = item.text;
      li.appendChild(label);

      const metaText = formatMeta(item);
      if (metaText) {
        const meta = document.createElement("span");
        meta.className = "aa-meta";
        meta.textContent = metaText;
        li.appendChild(meta);
      }

      li.addEventListener("mousedown", (event) => {
        event.preventDefault();
        activeIndex = idx;
        acceptSuggestion();
      });
      popup.appendChild(li);
    });
    popup.hidden = false;
  }

  function acceptSuggestion() {
    const item = suggestions[activeIndex];
    if (!item || editor.selectionStart !== activeCaret) {
      clearSuggestions();
      return;
    }
    const caret = editor.selectionStart;
    const start = caret - activePrefix.length;
    editor.setRangeText(item.text, start, caret, "end");
    clearSuggestions();
    suppressNextSuggest = true;
    editor.dispatchEvent(new Event("input", { bubbles: true }));
  }

  async function requestSuggestions() {
    const query = extractQuery();
    if (!query) {
      clearSuggestions();
      return;
    }

    if (inFlight) {
      inFlight.abort();
    }
    inFlight = new AbortController();

    const params = new URLSearchParams({
      q: query.q,
      context: query.context.slice(-400),
      topic: settings.topic,
      formality: settings.formality,
      scope: settings.scope,
      presentation: settings.presentation,
      debug: String(debugMode),
    });

    try {
      const res = await fetch(`${API_BASE}/suggest?${params}`, {
        signal: inFlight.signal,
      });
      if (!res.ok) {
        clearSuggestions();
        return;
      }
      const data = await res.json();
      activePrefix = query.q;
      activeCaret = editor.selectionStart;
      suggestions = data.suggestions || [];
      activeIndex = 0;
      render();
    } catch (err) {
      if (err.name !== "AbortError") {
        clearSuggestions();
      }
    }
  }

  function scheduleSuggest() {
    if (suppressNextSuggest) {
      suppressNextSuggest = false;
      return;
    }
    clearTimeout(timerId);
    timerId = setTimeout(requestSuggestions, DEBOUNCE_MS);
  }

  async function loadSettings() {
    try {
      const res = await fetch(`${API_BASE}/settings`);
      if (res.ok) {
        settings = await res.json();
      }
      if (hasExtensionStorage) {
        const stored = await chrome.storage.local.get({ debug: false });
        debugMode = Boolean(stored.debug);
      } else {
        debugMode = Boolean(document.getElementById("debug-toggle")?.checked);
      }
      window.dispatchEvent(new Event("aa-settings-updated"));
    } catch {
      // Keep defaults when server is offline.
    }
  }

  if (hasExtensionStorage) {
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== "local") {
        return;
      }
      if (changes.settings?.newValue) {
        settings = changes.settings.newValue;
      }
      if (changes.debug) {
        debugMode = Boolean(changes.debug.newValue);
      }
      window.dispatchEvent(new Event("aa-settings-updated"));
      if (changes.settings) {
        scheduleSuggest();
      } else {
        render();
      }
    });
  }

  window.addEventListener("aa-settings-updated", (event) => {
    const detail = event.detail;
    if (!detail) {
      return;
    }
    if (detail.settings) {
      settings = detail.settings;
    }
    if (typeof detail.debug === "boolean") {
      debugMode = detail.debug;
    }
    if (document.activeElement === editor) {
      scheduleSuggest();
    } else {
      render();
    }
  });

  editor.addEventListener("input", scheduleSuggest);
  editor.addEventListener("scroll", render);
  editor.addEventListener("click", clearSuggestions);
  editor.addEventListener("blur", () => setTimeout(clearSuggestions, 120));
  editor.addEventListener("keydown", (event) => {
    if (!suggestions.length) {
      return;
    }
    if (["ArrowLeft", "ArrowRight", "Home", "End", "PageUp", "PageDown"].includes(event.key)) {
      clearSuggestions();
      return;
    }
    if (event.key === "ArrowDown") {
      event.preventDefault();
      activeIndex = (activeIndex + 1) % suggestions.length;
      render();
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      activeIndex = (activeIndex - 1 + suggestions.length) % suggestions.length;
      render();
    } else if (event.key === "Tab") {
      event.preventDefault();
      acceptSuggestion();
    } else if (event.key === "Escape") {
      event.preventDefault();
      clearSuggestions();
    }
  });

  loadSettings();
})();
