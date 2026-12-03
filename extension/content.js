(() => {
  if (document.documentElement.dataset.autocompleteBound === "1") {
    return;
  }
  document.documentElement.dataset.autocompleteBound = "1";

  const hasExtensionStorage = typeof chrome !== "undefined" && Boolean(chrome.storage?.local);
  if (hasExtensionStorage) {
    document.documentElement.dataset.autocompleteExt = "1";
  }

  const PERSONALIZER = globalThis.Personalizer || {
    createModel: (enabled = false) => ({ enabled, words: {}, bigrams: {} }),
    learnText: (model) => model,
    suggestLocal: () => [],
    mergeSuggestions: (_local, remote, limit = 5) => (remote || []).slice(0, limit),
  };

  const DEFAULT_API_BASE =
    window.location.origin.startsWith("http://127.0.0.1:8765") ||
    window.location.origin.startsWith("http://localhost:8765")
      ? window.location.origin
      : "http://127.0.0.1:8765";

  const DEBOUNCE_MS = 35;
  const EXCLUDED_TYPES = new Set([
    "password", "email", "hidden", "number", "tel", "url", "date", "time",
    "checkbox", "radio", "file", "submit", "button", "reset", "color", "range",
  ]);
  const SENSITIVE_AUTOCOMPLETE = new Set(["current-password", "new-password", "one-time-code"]);
  const MIRROR_STYLES = [
    "boxSizing", "fontFamily", "fontSize", "fontWeight", "fontStyle",
    "letterSpacing", "lineHeight", "paddingTop", "paddingRight",
    "paddingBottom", "paddingLeft", "borderTopWidth", "borderRightWidth",
    "borderBottomWidth", "borderLeftWidth", "borderTopStyle", "borderRightStyle",
    "borderBottomStyle", "borderLeftStyle", "textAlign", "wordSpacing",
  ];

  const overlayRoot = document.body || document.documentElement;
  const mirror = document.createElement("div");
  mirror.className = "aa-mirror";
  mirror.setAttribute("aria-hidden", "true");
  overlayRoot.appendChild(mirror);

  const popup = document.createElement("ul");
  popup.className = "aa-popup";
  popup.setAttribute("role", "listbox");
  popup.hidden = true;
  overlayRoot.appendChild(popup);

  const ghostHint = document.createElement("div");
  ghostHint.className = "aa-ghost-hint";
  ghostHint.hidden = true;
  overlayRoot.appendChild(ghostHint);

  let apiBase = DEFAULT_API_BASE;
  let apiKey = "";
  let settings = {
    topic: "general",
    formality: "formal",
    scope: "include-next",
    presentation: "popup",
  };
  let debugMode = false;
  let personalModel = PERSONALIZER.createModel(false);
  let activeTarget = null;
  let suggestions = [];
  let activeIndex = 0;
  let activePrefix = "";
  let activeSnapshot = "";
  let timerId = null;
  let learnTimerId = null;
  let inFlight = null;
  let suppressNextSuggest = false;

  function isEligibleTarget(el) {
    if (!el || el.nodeType !== 1) {
      return false;
    }
    if (el.readOnly || el.disabled || el.dataset?.aaIgnore === "1") {
      return false;
    }
    const ac = (el.getAttribute("autocomplete") || "").toLowerCase();
    if (SENSITIVE_AUTOCOMPLETE.has(ac) || ac.startsWith("cc-")) {
      return false;
    }
    const tag = el.tagName;
    if (tag === "TEXTAREA") {
      return true;
    }
    if (tag === "INPUT") {
      return !EXCLUDED_TYPES.has((el.type || "text").toLowerCase());
    }
    return Boolean(el.isContentEditable);
  }

  function isInputEl(el) {
    return el && (el.tagName === "TEXTAREA" || el.tagName === "INPUT");
  }

  function readTargetState(el) {
    if (isInputEl(el)) {
      if (el.selectionStart !== el.selectionEnd) {
        return null;
      }
      const caret = el.selectionStart;
      const value = el.value;
      return {
        before: value.slice(0, caret),
        after: value.slice(caret),
        snapshot: `${caret}:${value.length}`,
      };
    }
    const sel = window.getSelection();
    if (!sel || !sel.rangeCount || !sel.isCollapsed) {
      return null;
    }
    const range = sel.getRangeAt(0);
    if (!el.contains(range.startContainer)) {
      return null;
    }
    const beforeRange = document.createRange();
    beforeRange.selectNodeContents(el);
    beforeRange.setEnd(range.startContainer, range.startOffset);
    const afterRange = document.createRange();
    afterRange.selectNodeContents(el);
    afterRange.setStart(range.startContainer, range.startOffset);
    const before = beforeRange.toString();
    const after = afterRange.toString();
    return {
      before,
      after,
      snapshot: `${before.length}:${before.length + after.length}`,
      range,
    };
  }

  function extractQuery(el) {
    const state = readTargetState(el);
    if (!state) {
      return null;
    }
    const nextChar = state.after[0];
    if (nextChar && !/\s/.test(nextChar)) {
      return null;
    }
    const wordMatch = state.before.match(/([A-Za-z']+)$/);
    if (wordMatch) {
      return {
        q: wordMatch[1],
        context: state.before.slice(0, state.before.length - wordMatch[1].length),
        state,
      };
    }
    if (
      settings.scope === "include-next" &&
      state.before.trim().length > 0 &&
      /\s$/.test(state.before)
    ) {
      return { q: "", context: state.before, state };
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
    activeSnapshot = "";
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

  function syncMirrorBox(el) {
    const cs = getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    for (const prop of MIRROR_STYLES) {
      mirror.style[prop] = cs[prop];
    }
    mirror.style.top = `${rect.top}px`;
    mirror.style.left = `${rect.left}px`;
    mirror.style.width = `${rect.width}px`;
    mirror.style.height = `${rect.height}px`;
  }

  function caretViewportPosition(el, state, ghostText) {
    if (isInputEl(el)) {
      syncMirrorBox(el);
      mirror.replaceChildren();
      mirror.appendChild(document.createTextNode(state.before));
      const anchor = document.createElement("span");
      anchor.className = "aa-anchor";
      anchor.textContent = ghostText || "\u200b";
      if (ghostText) {
        anchor.classList.add("aa-ghost");
      }
      mirror.appendChild(anchor);
      mirror.scrollTop = el.scrollTop;
      mirror.scrollLeft = el.scrollLeft;
      const rect = el.getBoundingClientRect();
      const lineHeight = parseFloat(getComputedStyle(el).lineHeight) || 22;
      const top = rect.top + anchor.offsetTop - el.scrollTop;
      const left = rect.left + anchor.offsetLeft - el.scrollLeft;
      return {
        top: Math.min(top + lineHeight, rect.bottom - 12),
        left: Math.max(8, Math.min(left, window.innerWidth - 230)),
        rect,
      };
    }

    mirror.replaceChildren();
    const rect = el.getBoundingClientRect();
    const rRect = state.range.getBoundingClientRect();
    const valid = rRect && (rRect.width > 0 || rRect.height > 0);
    return {
      top: valid ? rRect.bottom + 4 : rect.top + 24,
      left: Math.max(8, Math.min(valid ? rRect.left : rect.left + 12, window.innerWidth - 230)),
      rect,
    };
  }

  function render() {
    if (!activeTarget || !suggestions.length) {
      hideOverlay();
      return;
    }
    const state = readTargetState(activeTarget);
    if (!state || state.snapshot !== activeSnapshot) {
      hideOverlay();
      return;
    }

    const current = suggestions[activeIndex];
    const hasTrailingText = /\S/.test(state.after);
    const isInput = isInputEl(activeTarget);
    const remainder = ghostRemainder(current);

    if (settings.presentation === "ghost") {
      const showInlineGhost = isInput && remainder && !hasTrailingText;
      const pos = caretViewportPosition(activeTarget, state, showInlineGhost ? remainder : "");
      popup.hidden = true;

      const meta = formatMeta(current);
      const nav = suggestions.length > 1 ? `${activeIndex + 1}/${suggestions.length} · ` : "";
      const preview = !showInlineGhost && remainder ? `${current.text} · ` : "";
      ghostHint.textContent = `${nav}${preview}Tab accept${meta ? ` · ${meta}` : ""}`;
      ghostHint.style.top = `${Math.max(8, pos.rect.bottom - 34)}px`;
      ghostHint.style.left = `${Math.max(8, Math.min(pos.rect.right - 180, window.innerWidth - 220))}px`;
      ghostHint.hidden = !remainder;
      return;
    }

    const pos = caretViewportPosition(activeTarget, state, "");
    ghostHint.hidden = true;
    popup.style.top = `${Math.max(8, Math.min(pos.top, window.innerHeight - 160))}px`;
    popup.style.left = `${pos.left}px`;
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

  function scheduleLearn(text) {
    if (!personalModel.enabled || !text) {
      return;
    }
    PERSONALIZER.learnText(personalModel, text);
    if (!hasExtensionStorage) {
      return;
    }
    clearTimeout(learnTimerId);
    learnTimerId = setTimeout(() => {
      chrome.storage.local.set({ personalModel });
    }, 300);
  }

  function acceptSuggestion() {
    const item = suggestions[activeIndex];
    const target = activeTarget;
    if (!item || !target) {
      clearSuggestions();
      return;
    }
    const state = readTargetState(target);
    if (!state || state.snapshot !== activeSnapshot) {
      clearSuggestions();
      return;
    }

    if (isInputEl(target)) {
      const caret = target.selectionStart;
      target.setRangeText(item.text, caret - activePrefix.length, caret, "end");
    } else {
      const sel = window.getSelection();
      const range = sel.getRangeAt(0);
      if (activePrefix.length > 0 && range.startContainer.nodeType === 3) {
        const startOffset = Math.max(0, range.startOffset - activePrefix.length);
        range.setStart(range.startContainer, startOffset);
      }
      range.deleteContents();
      const node = document.createTextNode(item.text);
      range.insertNode(node);
      range.setStartAfter(node);
      range.collapse(true);
      sel.removeAllRanges();
      sel.addRange(range);
    }

    scheduleLearn(`${state.before.slice(-80)} ${item.text}`);
    clearSuggestions();
    suppressNextSuggest = true;
    target.dispatchEvent(new Event("input", { bubbles: true }));
  }

  async function requestSuggestions() {
    const target = activeTarget;
    if (!target) {
      clearSuggestions();
      return;
    }
    const query = extractQuery(target);
    if (!query) {
      clearSuggestions();
      return;
    }

    if (/\s$/.test(query.state.before)) {
      scheduleLearn(query.state.before.slice(-120));
    }

    const localItems = PERSONALIZER.suggestLocal(
      personalModel,
      query.q,
      query.context,
      settings.scope,
    );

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

    const headers = {};
    if (apiKey) {
      headers["X-API-Key"] = apiKey;
    }

    let remoteItems = [];
    try {
      const res = await fetch(`${apiBase}/suggest?${params}`, {
        signal: inFlight.signal,
        headers,
      });
      if (res.ok) {
        const data = await res.json();
        remoteItems = data.suggestions || [];
      }
    } catch (err) {
      if (err.name === "AbortError") {
        return;
      }
    }

    const merged = PERSONALIZER.mergeSuggestions(localItems, remoteItems, 5);
    if (!merged.length) {
      clearSuggestions();
      return;
    }
    activePrefix = query.q;
    activeSnapshot = query.state.snapshot;
    suggestions = merged;
    activeIndex = 0;
    render();
  }

  function scheduleSuggest() {
    if (suppressNextSuggest) {
      suppressNextSuggest = false;
      return;
    }
    clearTimeout(timerId);
    timerId = setTimeout(requestSuggestions, DEBOUNCE_MS);
  }

  function attachTarget(el) {
    if (!isEligibleTarget(el)) {
      return;
    }
    activeTarget = el;
    if (el.dataset.aaListening === "1") {
      return;
    }
    el.dataset.aaListening = "1";
    el.addEventListener("input", () => {
      activeTarget = el;
      scheduleSuggest();
    });
    el.addEventListener("scroll", render);
    el.addEventListener("click", clearSuggestions);
    el.addEventListener("blur", () => setTimeout(clearSuggestions, 120));
    el.addEventListener("keydown", (event) => {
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
  }

  async function loadSettings() {
    try {
      if (hasExtensionStorage) {
        const stored = await chrome.storage.local.get({
          debug: false,
          apiBase: DEFAULT_API_BASE,
          apiKey: "",
          personalModel: PERSONALIZER.createModel(false),
        });
        apiBase = stored.apiBase || DEFAULT_API_BASE;
        apiKey = stored.apiKey || "";
        debugMode = Boolean(stored.debug);
        personalModel = stored.personalModel || PERSONALIZER.createModel(false);
      } else {
        debugMode = Boolean(document.getElementById("debug-toggle")?.checked);
      }
      const headers = apiKey ? { "X-API-Key": apiKey } : {};
      const res = await fetch(`${apiBase}/settings`, { headers });
      if (res.ok) {
        settings = await res.json();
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
      if (changes.apiBase?.newValue) {
        apiBase = changes.apiBase.newValue;
      }
      if (changes.apiKey) {
        apiKey = changes.apiKey.newValue || "";
      }
      if (changes.personalModel?.newValue) {
        personalModel = changes.personalModel.newValue;
      }
      window.dispatchEvent(new Event("aa-settings-updated"));
      if (changes.settings || changes.apiBase) {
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
    if (activeTarget && document.activeElement === activeTarget) {
      scheduleSuggest();
    } else {
      render();
    }
  });

  document.addEventListener("focusin", (event) => attachTarget(event.target));
  window.addEventListener("resize", render);
  window.addEventListener("scroll", render, true);

  const initialEditor = document.getElementById("editor") || document.activeElement;
  attachTarget(initialEditor);
  window.dispatchEvent(new Event("aa-settings-updated"));
  loadSettings();
})();
