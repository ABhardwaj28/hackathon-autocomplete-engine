(() => {
  const editor = document.getElementById("editor");
  const wordCount = document.getElementById("word-count");
  const healthDot = document.getElementById("health-dot");
  const extPill = document.getElementById("ext-pill");
  const profilePill = document.getElementById("profile-pill");
  const debugToggle = document.getElementById("debug-toggle");
  const CONTROL_IDS = ["topic", "formality", "scope", "presentation"];

  function updateWordCount() {
    const tokens = editor.value.trim().split(/\s+/).filter(Boolean);
    wordCount.textContent = `${tokens.length} ${tokens.length === 1 ? "word" : "words"}`;
  }

  function applySettingsToControls(settings) {
    for (const id of CONTROL_IDS) {
      const el = document.getElementById(`ctrl-${id}`);
      if (el && settings[id]) {
        el.value = settings[id];
      }
    }
    profilePill.textContent = `${settings.topic} · ${settings.formality} · ${settings.scope} · ${settings.presentation}`;
  }

  async function refreshStatus() {
    try {
      const [healthRes, settingsRes] = await Promise.all([
        fetch("/health"),
        fetch("/settings"),
      ]);
      if (healthRes.ok) {
        healthDot.classList.add("ok");
      }
      if (settingsRes.ok) {
        const settings = await settingsRes.json();
        applySettingsToControls(settings);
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
    try {
      const res = await fetch("/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (res.ok) {
        const saved = await res.json();
        applySettingsToControls(saved);
        window.dispatchEvent(new CustomEvent("aa-settings-updated", {
          detail: { settings: saved, debug: debugToggle.checked },
        }));
      }
    } catch {
      // Keep UI responsive when offline.
    }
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
