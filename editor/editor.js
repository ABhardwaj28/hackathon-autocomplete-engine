(() => {
  const editor = document.getElementById("editor");
  const wordCount = document.getElementById("word-count");
  const healthDot = document.getElementById("health-dot");
  const extPill = document.getElementById("ext-pill");
  const profilePill = document.getElementById("profile-pill");

  function updateWordCount() {
    const tokens = editor.value.trim().split(/\s+/).filter(Boolean);
    wordCount.textContent = `${tokens.length} ${tokens.length === 1 ? "word" : "words"}`;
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
        profilePill.textContent = `${settings.topic} · ${settings.formality} · ${settings.scope} · ${settings.presentation}`;
      }
    } catch {
      healthDot.classList.remove("ok");
    }

    const active = document.documentElement.dataset.autocompleteExt === "1";
    extPill.textContent = active ? "Extension: active" : "Extension: load unpacked in Chrome";
    extPill.classList.toggle("ready", active);
  }

  editor.addEventListener("input", updateWordCount);
  window.addEventListener("focus", refreshStatus);
  window.addEventListener("aa-settings-updated", refreshStatus);

  updateWordCount();
  setTimeout(refreshStatus, 120);
})();
