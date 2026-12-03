(() => {
  const editor = document.getElementById("editor");
  const wordCount = document.getElementById("word-count");
  const healthDot = document.getElementById("health-dot");
  const enginePill = document.getElementById("engine-pill");
  const extPill = document.getElementById("ext-pill");
  const profilePill = document.getElementById("profile-pill");
  const debugToggle = document.getElementById("debug-toggle");
  const apiOrigin = document.getElementById("api-origin");
  const curlExample = document.getElementById("curl-example");
  const tryApiBtn = document.getElementById("try-api-btn");
  const apiSample = document.getElementById("api-sample");
  const downloadExtBtn = document.getElementById("download-ext-btn");
  const apiDocsBtn = document.getElementById("api-docs-btn");
  const CONTROL_IDS = ["topic", "formality", "scope", "presentation"];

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

  if (apiOrigin) {
    apiOrigin.textContent = apiBase;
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
      apiSample.textContent = apiBase !== window.location.origin ? "Querying API (waking if idle)…" : "Querying…";
      try {
        const res = await fetch(`${apiBase}/suggest?q=app&k=3`);
        if (!res.ok) {
          apiSample.textContent = `HTTP ${res.status}`;
          return;
        }
        const data = await res.json();
        apiSample.textContent = (data.suggestions || []).map((s) => s.text).join(", ");
      } catch {
        apiSample.textContent = "Request failed";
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
  let wakeTimer = null;
  let wakeAttempts = 0;

  function updateWordCount() {
    const tokens = editor.value.trim().split(/\s+/).filter(Boolean);
    wordCount.textContent = `${tokens.length} ${tokens.length === 1 ? "word" : "words"}`;
  }

  function applySettingsToControls(settings) {
    localSettings = { ...localSettings, ...settings };
    for (const id of CONTROL_IDS) {
      const el = document.getElementById(`ctrl-${id}`);
      if (el && localSettings[id]) {
        el.value = localSettings[id];
      }
    }
    profilePill.textContent = `${localSettings.topic} · ${localSettings.formality} · ${localSettings.scope} · ${localSettings.presentation}`;
  }

  function scheduleWakeRetry() {
    if (wakeTimer || wakeAttempts >= 12) {
      return;
    }
    wakeAttempts += 1;
    wakeTimer = setTimeout(() => {
      wakeTimer = null;
      refreshStatus();
    }, 4000);
  }

  async function refreshStatus(event) {
    if (event?.detail?.settings) {
      applySettingsToControls(event.detail.settings);
      return;
    }
    try {
      const healthRes = await fetch(`${apiBase}/health`);
      if (!healthRes.ok) {
        throw new Error(`health ${healthRes.status}`);
      }
      const health = await healthRes.json();
      isPublicReadOnly = health.mode === "public" && !health.auth_required;
      wakeAttempts = 0;
      healthDot.classList.add("ok");
      if (enginePill) {
        enginePill.textContent = "Engine: ready";
        enginePill.classList.add("ready");
      }
      const settingsRes = await fetch(`${apiBase}/settings`);
      if (settingsRes.ok && !userChangedControls) {
        applySettingsToControls(await settingsRes.json());
      }
    } catch {
      healthDot.classList.remove("ok");
      if (enginePill) {
        const waking = apiBase !== window.location.origin;
        enginePill.textContent = waking ? "Engine: waking up…" : "Engine: connecting…";
        enginePill.classList.remove("ready");
      }
      scheduleWakeRetry();
    }

    const extActive = document.documentElement.dataset.autocompleteExt === "1";
    extPill.textContent = extActive ? "Extension: active" : "Built-in UI: active";
    extPill.classList.toggle("ready", extActive || document.documentElement.dataset.autocompleteBound === "1");
  }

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
        // Keep local control selection in public read-only or offline mode.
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

    const personalScript = document.createElement("script");
    personalScript.src = "./personalizer.js";
    personalScript.onload = () => {
      const script = document.createElement("script");
      script.src = "./assistant-ui.js";
      script.onload = refreshStatus;
      document.body.appendChild(script);
    };
    document.body.appendChild(personalScript);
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
  setTimeout(mountBuiltInAssistantIfNeeded, 150);
})();
