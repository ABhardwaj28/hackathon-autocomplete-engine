const API_BASE = "http://127.0.0.1:8765";
const FIELDS = ["topic", "formality", "scope", "presentation"];

const connBadge = document.getElementById("conn");
const savedMsg = document.getElementById("saved-msg");
const debugBox = document.getElementById("debug");

async function init() {
  const stored = await chrome.storage.local.get({ debug: false });
  debugBox.checked = Boolean(stored.debug);

  try {
    const [healthRes, settingsRes] = await Promise.all([
      fetch(`${API_BASE}/health`),
      fetch(`${API_BASE}/settings`),
    ]);
    if (!healthRes.ok || !settingsRes.ok) {
      throw new Error("Service unavailable");
    }
    const settings = await settingsRes.json();
    for (const id of FIELDS) {
      document.getElementById(id).value = settings[id];
    }
    connBadge.textContent = "Localhost OK";
    connBadge.classList.add("ok");
  } catch {
    connBadge.textContent = "Offline";
    connBadge.classList.remove("ok");
  }
}

async function saveSettings() {
  const payload = {};
  for (const id of FIELDS) {
    payload[id] = document.getElementById(id).value;
  }
  const debug = debugBox.checked;

  try {
    const res = await fetch(`${API_BASE}/settings`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      throw new Error("Save failed");
    }
    const saved = await res.json();
    await chrome.storage.local.set({ settings: saved, debug, updatedAt: Date.now() });
    savedMsg.textContent = "Saved";
    setTimeout(() => {
      savedMsg.textContent = "";
    }, 1200);
  } catch {
    await chrome.storage.local.set({ debug, updatedAt: Date.now() });
    savedMsg.textContent = "Server offline";
  }
}

for (const id of FIELDS) {
  document.getElementById(id).addEventListener("change", saveSettings);
}
debugBox.addEventListener("change", saveSettings);

init();
