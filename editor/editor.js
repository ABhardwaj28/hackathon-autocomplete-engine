(() => {
  const editor = document.getElementById("editor");
  const wordCount = document.getElementById("word-count");
  const healthDot = document.getElementById("health-dot");
  const enginePill = document.getElementById("engine-pill");
  const extPill = document.getElementById("ext-pill");
  const retryBtn = document.getElementById("retry-btn");
  const debugToggle = document.getElementById("debug-toggle");
  const smartToggle = document.getElementById("smart-toggle");
  const smartStatus = document.getElementById("smart-status");
  const curlExample = document.getElementById("curl-example");
  const tryApiBtn = document.getElementById("try-api-btn");
  const apiSample = document.getElementById("api-sample");
  const downloadExtBtn = document.getElementById("download-ext-btn");
  const apiDocsBtn = document.getElementById("api-docs-btn");
  const CONTROL_IDS = ["topic", "formality", "scope", "presentation"];

  const themeSelect = document.getElementById("theme-select");
  if (themeSelect) {
    let storedTheme = "system";
    try {
      storedTheme = localStorage.getItem("aa-theme") || "system";
    } catch {
      // Storage can be unavailable in strict contexts; keep system default.
    }
    themeSelect.value = storedTheme;
    themeSelect.addEventListener("change", () => {
      try {
        localStorage.setItem("aa-theme", themeSelect.value);
      } catch {
        // Keep the preference for this page session only.
      }
      if (themeSelect.value === "system") {
        delete document.documentElement.dataset.theme;
      } else {
        document.documentElement.dataset.theme = themeSelect.value;
      }
    });
  }

  const RETRY_MS = 4000;
  const CHECK_TIMEOUT_MS = 15000;
  const WAKE_WINDOW_MS = 180000;
  const LONG_RETRY_MS = 15000;

  function resolveApiBase() {
    const params = new URLSearchParams(window.location.search);
    const fromQuery = (params.get("api") || "").trim().replace(/\/+$/, "");
    if (/^https?:\/\//i.test(fromQuery)) {
      return fromQuery;
    }
    const metaApi = (document.querySelector('meta[name="aa-remote-api"]')?.content || "")
      .trim()
      .replace(/\/+$/, "");
    const host = window.location.hostname || "";
    const isStaticHost =
      window.location.protocol === "file:" ||
      host.endsWith(".github.io") ||
      host.endsWith(".pages.dev") ||
      host.endsWith(".vercel.app") ||
      host.endsWith(".netlify.app");
    return isStaticHost && metaApi ? metaApi : window.location.origin;
  }

  const apiBase = resolveApiBase();
  globalThis.AA_API_BASE = apiBase;

  if (smartToggle) {
    let storedSmart = false;
    try {
      storedSmart = localStorage.getItem("aa-smart") === "1";
    } catch {
      // Storage can be unavailable in strict contexts; keep the default off.
    }
    smartToggle.checked = storedSmart;
    smartToggle.addEventListener("change", () => {
      try {
        localStorage.setItem("aa-smart", smartToggle.checked ? "1" : "0");
      } catch {
        // Keep the preference for this page session only.
      }
      smartStatus.textContent = smartToggle.checked ? "Waiting for model" : "Off";
      window.dispatchEvent(new CustomEvent("aa-settings-updated", {
        detail: { smartMode: smartToggle.checked },
      }));
    });
  }

  async function refreshSmartStatus() {
    try {
      const res = await fetch(`${apiBase}/smart-status`);
      const data = res.ok ? await res.json() : null;
      if (!data) {
        throw new Error("unavailable");
      }
      smartStatus.textContent = data.available
        ? "Server model ready"
        : smartToggle?.checked
          ? "Waiting for browser model"
          : "Off";
    } catch {
      smartStatus.textContent = smartToggle?.checked ? "Not available offline" : "Off";
    }
  }

  if (curlExample) {
    curlExample.textContent = `curl "${apiBase}/suggest?q=app&k=3"`;
  }
  if (downloadExtBtn) {
    downloadExtBtn.href = `${apiBase}/download/extension.zip`;
  }
  if (apiDocsBtn) {
    apiDocsBtn.href = `${apiBase}/docs`;
  }
  if (tryApiBtn) {
    tryApiBtn.addEventListener("click", async () => {
      apiSample.textContent = apiBase !== window.location.origin
        ? "Waking the engine, please wait…"
        : "Sending…";
      try {
        const res = await fetch(`${apiBase}/suggest?q=app&k=3`);
        if (!res.ok) {
          apiSample.textContent = `Request failed (HTTP ${res.status})`;
          return;
        }
        const data = await res.json();
        const words = (data.suggestions || []).map((s) => s.text);
        apiSample.textContent = words.length ? words.join(", ") : "No suggestions returned";
      } catch {
        apiSample.textContent = "Request failed. Check your connection and try again.";
      }
    });
  }

  let localSettings = {
    topic: "general",
    formality: "formal",
    scope: "include-next",
    presentation: "popup",
  };
  let isPublicReadOnly = false;
  let userChangedControls = false;
  let wakeDeadline = 0;
  let wakeTimer = null;
  let checkInFlight = null;

  function updateWordCount() {
    const tokens = editor.value.trim().split(/\s+/).filter(Boolean);
    wordCount.textContent = `${tokens.length} ${tokens.length === 1 ? "word" : "words"}`;
  }

  function setEngineStatus(text, state) {
    enginePill.textContent = text;
    enginePill.classList.toggle("ready", state === "ready");
    healthDot.classList.toggle("ok", state === "ready");
  }

  function applySettingsToControls(settings) {
    localSettings = { ...localSettings, ...settings };
    for (const id of CONTROL_IDS) {
      const el = document.getElementById(`ctrl-${id}`);
      if (el && localSettings[id]) {
        el.value = localSettings[id];
      }
    }
  }

  async function runStatusCheck() {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), CHECK_TIMEOUT_MS);
    try {
      const healthRes = await fetch(`${apiBase}/health`, { signal: controller.signal });
      if (!healthRes.ok) {
        throw new Error(`health ${healthRes.status}`);
      }
      const health = await healthRes.json();
      isPublicReadOnly = health.mode === "public" && !health.auth_required;
      wakeDeadline = 0;
      if (wakeTimer) {
        clearTimeout(wakeTimer);
        wakeTimer = null;
      }
      retryBtn.hidden = true;
      setEngineStatus("Ready", "ready");
    } catch {
      const waking = apiBase !== window.location.origin;
      setEngineStatus(waking ? "Waking the engine…" : "Connecting…", waking ? "waking" : "down");
      scheduleWakeRetry();
      clearTimeout(timeout);
      checkInFlight = null;
      return;
    }

    // Settings are optional: a failure here must not undo a successful health check.
    try {
      const settingsRes = await fetch(`${apiBase}/settings`, { signal: controller.signal });
      if (settingsRes.ok && !userChangedControls) {
        applySettingsToControls(await settingsRes.json());
      }
    } catch {
      // Keep the current controls; the engine is still ready.
    } finally {
      clearTimeout(timeout);
      checkInFlight = null;
    }
  }

  function scheduleWakeRetry() {
    if (wakeTimer) {
      return;
    }
    const now = Date.now();
    if (!wakeDeadline) {
      wakeDeadline = now + WAKE_WINDOW_MS;
    }
    if (now >= wakeDeadline) {
      // Keep checking: the service can come back after the wake window ends.
      setEngineStatus("Engine unavailable — retrying…", "down");
      retryBtn.hidden = false;
      wakeTimer = setTimeout(() => {
        wakeTimer = null;
        refreshStatus();
      }, LONG_RETRY_MS);
      return;
    }
    const delay = Math.min(RETRY_MS, wakeDeadline - now);
    wakeTimer = setTimeout(() => {
      wakeTimer = null;
      refreshStatus();
    }, delay);
  }

  function refreshStatus(event) {
    if (event?.detail?.settings) {
      applySettingsToControls(event.detail.settings);
      return;
    }
    const extActive = document.documentElement.dataset.autocompleteExt === "1";
    extPill.textContent = extActive ? "Extension active" : "Built-in UI";
    if (!checkInFlight) {
      checkInFlight = runStatusCheck();
    }
  }

  retryBtn.addEventListener("click", () => {
    wakeDeadline = 0;
    retryBtn.hidden = true;
    setEngineStatus("Connecting…", "waking");
    refreshStatus();
  });

  async function saveFromPageControls() {
    userChangedControls = true;
    const payload = {};
    for (const id of CONTROL_IDS) {
      payload[id] = document.getElementById(`ctrl-${id}`).value;
    }
    let nextSettings = payload;
    if (!isPublicReadOnly) {
      try {
        const res = await fetch(`${apiBase}/settings`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        if (res.ok) {
          nextSettings = await res.json();
        }
      } catch {
        // Keep the local control selection in public read-only or offline mode.
      }
    }
    applySettingsToControls(nextSettings);
    window.dispatchEvent(new CustomEvent("aa-settings-updated", {
      detail: { settings: nextSettings, debug: debugToggle.checked },
    }));
  }

  function mountBuiltInAssistantIfNeeded() {
    if (document.documentElement.dataset.autocompleteBound === "1") {
      refreshStatus();
      return;
    }
    const link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = "./assistant-ui.css";
    document.head.appendChild(link);

    const smartScript = document.createElement("script");
    smartScript.src = "./smart-client.js";
    smartScript.onload = () => {
      const personalScript = document.createElement("script");
      personalScript.src = "./personalizer.js";
      personalScript.onload = () => {
        const script = document.createElement("script");
        script.src = "./assistant-ui.js";
        script.onload = refreshStatus;
        document.body.appendChild(script);
      };
      document.body.appendChild(personalScript);
    };
    document.body.appendChild(smartScript);
  }

  for (const id of CONTROL_IDS) {
    document.getElementById(`ctrl-${id}`).addEventListener("change", saveFromPageControls);
  }
  debugToggle.addEventListener("change", () => {
    window.dispatchEvent(new CustomEvent("aa-settings-updated", {
      detail: { debug: debugToggle.checked },
    }));
  });

  editor.addEventListener("input", updateWordCount);
  window.addEventListener("focus", refreshStatus);
  window.addEventListener("aa-settings-updated", refreshStatus);

  updateWordCount();
  refreshStatus();
  refreshSmartStatus();
  setTimeout(mountBuiltInAssistantIfNeeded, 150);
})();
