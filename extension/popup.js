const DEFAULT_API = globalThis.AA_DEFAULT_API || "http://127.0.0.1:8765";
const FIELDS = ["topic", "formality", "scope", "presentation"];

const themeSelect = document.getElementById("theme-select");
if (themeSelect) {
  let storedTheme = "system";
  try {
    storedTheme = localStorage.getItem("aa-theme") || "system";
  } catch {
    // Keep the system default when storage is unavailable.
  }
  themeSelect.value = storedTheme;
  themeSelect.addEventListener("change", () => {
    try {
      localStorage.setItem("aa-theme", themeSelect.value);
    } catch {
      // Keep the preference for this popup session only.
    }
    if (themeSelect.value === "system") {
      delete document.documentElement.dataset.theme;
    } else {
      document.documentElement.dataset.theme = themeSelect.value;
    }
  });
}

const connBadge = document.getElementById("conn");
const savedMsg = document.getElementById("saved-msg");
const debugBox = document.getElementById("debug");
const personalBox = document.getElementById("personal-enabled");
const personalStats = document.getElementById("personal-stats");
const clearPersonalBtn = document.getElementById("clear-personal");
const siteLabel = document.getElementById("site-label");
const toggleSiteBtn = document.getElementById("toggle-site");
const apiUrlInput = document.getElementById("api-url");
const apiKeyInput = document.getElementById("api-key");
const saveEndpointBtn = document.getElementById("save-endpoint");
const openEditorLink = document.getElementById("open-editor");
const acceptKeySelect = document.getElementById("accept-key");
const siteAcceptBox = document.getElementById("accept-site-only");
const smartBox = document.getElementById("smart-enabled");
const smartStatus = document.getElementById("smart-status");
const smartRemoveBtn = document.getElementById("smart-remove");
const smartRuntimeSelect = document.getElementById("smart-runtime");
const smartRuntimeServer = document.getElementById("smart-runtime-server");

let currentApiBase = DEFAULT_API;
let currentApiKey = "";
let activeTab = null;
let activeOriginPattern = null;
let acceptKey = "tab";
let acceptKeyBySite = {};

function isLocalOrigin(origin) {
  return (
    origin.startsWith("http://127.0.0.1:") ||
    origin.startsWith("http://localhost:") ||
    origin === "http://127.0.0.1" ||
    origin === "http://localhost"
  );
}

function normalizeBaseUrl(raw) {
  const cleaned = String(raw || DEFAULT_API).trim().replace(/\/+$/, "");
  const parsed = new URL(cleaned);
  if (parsed.protocol === "https:") {
    return parsed.origin;
  }
  if (parsed.protocol === "http:" && isLocalOrigin(parsed.origin)) {
    return parsed.origin;
  }
  throw new Error("Remote API URL must use https://");
}

function apiHeaders(extra = {}) {
  const headers = { ...extra };
  if (currentApiKey) {
    headers["X-API-Key"] = currentApiKey;
  }
  return headers;
}

function flashSaved(msg) {
  savedMsg.textContent = msg;
  setTimeout(() => {
    if (savedMsg.textContent === msg) {
      savedMsg.textContent = "";
    }
  }, 1500);
}

function renderPersonalStats(model) {
  const count = Object.keys(model?.words || {}).length;
  personalStats.textContent = `${count} ${count === 1 ? "word" : "words"} learned`;
}

async function refreshSmartStatus() {
  try {
    const res = await fetch(`${currentApiBase}/smart-status`, { headers: apiHeaders() });
    const data = res.ok ? await res.json() : null;
    if (!data) {
      throw new Error("unavailable");
    }
    smartRuntimeServer.disabled = !data.available;
    if (!data.available && smartRuntimeSelect.value === "server") {
      smartRuntimeSelect.value = "browser";
    }
    smartStatus.textContent = data.available
      ? "Server model ready"
      : data.configured
        ? "Model path set, runtime not installed"
        : smartBox.checked
          ? "Waiting for browser model"
          : "Off";
  } catch {
    smartStatus.textContent = smartBox.checked ? "Not available offline" : "Off";
  }
}

async function refreshConnection() {
  openEditorLink.href = `${currentApiBase}/`;
  try {
    const [healthRes, settingsRes] = await Promise.all([
      fetch(`${currentApiBase}/health`, { headers: apiHeaders() }),
      fetch(`${currentApiBase}/settings`, { headers: apiHeaders() }),
    ]);
    if (!healthRes.ok || !settingsRes.ok) {
      throw new Error("Unavailable");
    }
    const settings = await settingsRes.json();
    for (const id of FIELDS) {
      document.getElementById(id).value = settings[id];
    }
    connBadge.textContent = currentApiBase === DEFAULT_API ? "Localhost OK" : "API OK";
    connBadge.classList.add("ok");
  } catch {
    connBadge.textContent = "Offline";
    connBadge.classList.remove("ok");
  }
}

async function refreshSiteButton() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  activeTab = tab || null;
  if (!tab?.url) {
    siteLabel.textContent = "No active tab";
    toggleSiteBtn.disabled = true;
    return;
  }
  try {
    const url = new URL(tab.url);
    if (url.protocol !== "http:" && url.protocol !== "https:") {
      siteLabel.textContent = "Unsupported page";
      toggleSiteBtn.disabled = true;
      return;
    }
    activeOriginPattern = `${url.origin}/*`;
    siteLabel.textContent = url.hostname;
    if (url.origin === DEFAULT_API || url.origin === "http://127.0.0.1:8765" || url.origin === "http://localhost:8765") {
      toggleSiteBtn.textContent = "Built-in active";
      toggleSiteBtn.classList.add("active");
      toggleSiteBtn.disabled = true;
      return;
    }
    const { enabledSites = {} } = await chrome.storage.local.get({ enabledSites: {} });
    const hasPerm = await chrome.permissions.contains({ origins: [activeOriginPattern] });
    const active = Boolean(enabledSites[activeOriginPattern] && hasPerm);
    toggleSiteBtn.textContent = active ? "Enabled" : "Enable on site";
    toggleSiteBtn.classList.toggle("active", active);
    toggleSiteBtn.disabled = false;
  } catch {
    siteLabel.textContent = "Unsupported page";
    toggleSiteBtn.disabled = true;
  }
}

async function init() {
  const stored = await chrome.storage.local.get({
    debug: false,
    apiBase: DEFAULT_API,
    apiKey: "",
    acceptKey: "tab",
    acceptKeyBySite: {},
    smartMode: false,
    smartRuntime: "browser",
    personalModel: Personalizer.createModel(false),
  });
  debugBox.checked = Boolean(stored.debug);
  currentApiBase = stored.apiBase || DEFAULT_API;
  currentApiKey = stored.apiKey || "";
  apiUrlInput.value = currentApiBase;
  apiKeyInput.value = currentApiKey;
  personalBox.checked = Boolean(stored.personalModel?.enabled);
  renderPersonalStats(stored.personalModel);

  smartBox.checked = Boolean(stored.smartMode);
  smartRuntimeSelect.value = stored.smartRuntime || "browser";
  await Promise.all([refreshConnection(), refreshSiteButton(), refreshSmartStatus()]);
  acceptKey = stored.acceptKey || "tab";
  acceptKeyBySite = stored.acceptKeyBySite || {};
  acceptKeySelect.value = (activeOriginPattern && acceptKeyBySite[activeOriginPattern]) || acceptKey;
}

async function saveSettings() {
  const payload = {};
  for (const id of FIELDS) {
    payload[id] = document.getElementById(id).value;
  }
  const debug = debugBox.checked;
  const { personalModel = Personalizer.createModel(false) } = await chrome.storage.local.get({
    personalModel: Personalizer.createModel(false),
  });
  personalModel.enabled = personalBox.checked;

  const chosenKey = acceptKeySelect.value;
  if (siteAcceptBox.checked && activeOriginPattern) {
    acceptKeyBySite[activeOriginPattern] = chosenKey;
  } else {
    if (activeOriginPattern) {
      delete acceptKeyBySite[activeOriginPattern];
    }
    acceptKey = chosenKey;
  }

  try {
    const res = await fetch(`${currentApiBase}/settings`, {
      method: "POST",
      headers: apiHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    });
    const saved = res.ok ? await res.json() : payload;
    await chrome.storage.local.set({
      settings: saved,
      debug,
      acceptKey,
      acceptKeyBySite,
      smartMode: smartBox.checked,
      smartRuntime: smartRuntimeSelect.value,
      personalModel,
      updatedAt: Date.now(),
    });
    refreshSmartStatus();
    flashSaved("Saved");
  } catch {
    await chrome.storage.local.set({
      settings: payload,
      debug,
      acceptKey,
      acceptKeyBySite,
      smartMode: smartBox.checked,
      smartRuntime: smartRuntimeSelect.value,
      personalModel,
      updatedAt: Date.now(),
    });
    refreshSmartStatus();
    flashSaved("Saved locally");
  }
}

clearPersonalBtn.addEventListener("click", async () => {
  const cleared = Personalizer.createModel(personalBox.checked);
  await chrome.storage.local.set({ personalModel: cleared, updatedAt: Date.now() });
  renderPersonalStats(cleared);
  flashSaved("Cleared");
});

toggleSiteBtn.addEventListener("click", async () => {
  if (!activeOriginPattern || !activeTab?.id) {
    return;
  }
  const { enabledSites = {} } = await chrome.storage.local.get({ enabledSites: {} });
  const currentlyActive = toggleSiteBtn.classList.contains("active");

  if (currentlyActive) {
    delete enabledSites[activeOriginPattern];
    await chrome.storage.local.set({ enabledSites });
    await chrome.permissions.remove({ origins: [activeOriginPattern] });
    try {
      await chrome.tabs.sendMessage(activeTab.id, { type: "aa-disable" });
    } catch {
      // Content script may not be active.
    }
    await refreshSiteButton();
    flashSaved("Disabled");
    return;
  }

  const granted = await chrome.permissions.request({ origins: [activeOriginPattern] });
  if (!granted) {
    flashSaved("Permission denied");
    return;
  }
  enabledSites[activeOriginPattern] = true;
  await chrome.storage.local.set({ enabledSites });
  await chrome.runtime.sendMessage({ type: "aa-inject-tab", tabId: activeTab.id });
  await refreshSiteButton();
  flashSaved("Enabled");
});

saveEndpointBtn.addEventListener("click", async () => {
  try {
    const normalized = normalizeBaseUrl(apiUrlInput.value);
    const originPattern = `${normalized}/*`;
    if (normalized !== DEFAULT_API && normalized !== "http://localhost:8765") {
      const granted = await chrome.permissions.request({ origins: [originPattern] });
      if (!granted) {
        flashSaved("Host permission denied");
        return;
      }
    }
    currentApiBase = normalized;
    currentApiKey = apiKeyInput.value.trim();
    apiUrlInput.value = normalized;
    await chrome.storage.local.set({
      apiBase: currentApiBase,
      apiKey: currentApiKey,
      updatedAt: Date.now(),
    });
    await refreshConnection();
    flashSaved("Endpoint applied");
  } catch (err) {
    flashSaved(err?.message === "Remote API URL must use https://" ? "Use https:// for remote" : "Invalid URL");
  }
});

for (const id of FIELDS) {
  document.getElementById(id).addEventListener("change", saveSettings);
}
debugBox.addEventListener("change", saveSettings);
personalBox.addEventListener("change", saveSettings);
acceptKeySelect.addEventListener("change", saveSettings);
siteAcceptBox.addEventListener("change", saveSettings);
smartBox.addEventListener("change", saveSettings);
smartRuntimeSelect.addEventListener("change", saveSettings);
smartRemoveBtn.addEventListener("click", async () => {
  smartBox.checked = false;
  if (globalThis.SmartClient?.removeModel) {
    await SmartClient.removeModel();
  }
  await chrome.storage.local.set({ smartMode: false, updatedAt: Date.now() });
  refreshSmartStatus();
  flashSaved("Smart model removed");
});

init();
