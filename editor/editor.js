(() => {
  const editor = document.getElementById("editor");
  const wordCount = document.getElementById("word-count");
  const healthDot = document.getElementById("health-dot");
  const extPill = document.getElementById("ext-pill");
  const profilePill = document.getElementById("profile-pill");
  const debugToggle = document.getElementById("debug-toggle");
  const apiOrigin = document.getElementById("api-origin");
  const curlExample = document.getElementById("curl-example");
  const tryApiBtn = document.getElementById("try-api-btn");
  const apiSample = document.getElementById("api-sample");
  const CONTROL_IDS = ["topic", "formality", "scope", "presentation"];

  if (apiOrigin) {
    apiOrigin.textContent = window.location.origin;
  }
  if (curlExample) {
    curlExample.textContent = `curl "${window.location.origin}/suggest?q=app&k=3"`;
  }
  if (tryApiBtn) {
    tryApiBtn.addEventListener("click", async () => {
      try {
        const res = await fetch("/suggest?q=app&k=3");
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

  async function refreshStatus(event) {
    if (event?.detail?.settings) {
      applySettingsToControls(event.detail.settings);
      return;
    }
    try {
      const [healthRes, settingsRes] = await Promise.all([
        fetch("/health"),
        fetch("/settings"),
      ]);
      if (healthRes.ok) {
        healthDot.classList.add("ok");
      }
      if (settingsRes.ok) {
        applySettingsToControls(await settingsRes.json());
      }
    } catch {
      healthDot.classList.remove("ok");
    }

    const extActive = document.documentElement.dataset.autocompleteExt === "1";
    extPill.textContent = extActive ? "Extension: active" : "Built-in UI: active";
    extPill.classList.toggle("ready", extActive || document.documentElement.dataset.autocompleteBound === "1");
  }

  async function saveFromPageControls() {
    const payload = {};
    for (const id of CONTROL_IDS) {
      payload[id] = document.getElementById(`ctrl-${id}`).value;
    }
    let nextSettings = payload;
    try {
      const res = await fetch("/settings", {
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
    link.href = "/assistant-ui.css";
    document.head.appendChild(link);

    const personalScript = document.createElement("script");
    personalScript.src = "/personalizer.js";
    personalScript.onload = () => {
      const script = document.createElement("script");
      script.src = "/assistant-ui.js";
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
