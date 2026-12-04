importScripts("config.js");

const DEFAULT_API = globalThis.AA_DEFAULT_API || "http://127.0.0.1:8765";

function originPatternFor(urlString) {
  try {
    const url = new URL(urlString);
    if (url.protocol !== "http:" && url.protocol !== "https:") {
      return null;
    }
    return `${url.origin}/*`;
  } catch {
    return null;
  }
}

function isBuiltinPad(urlString) {
  try {
    const { origin } = new URL(urlString);
    return (
      origin === "http://127.0.0.1:8765" ||
      origin === "http://localhost:8765" ||
      origin === DEFAULT_API
    );
  } catch {
    return false;
  }
}

async function injectAssistant(tabId) {
  await chrome.scripting.insertCSS({ target: { tabId }, files: ["content.css"] });
  await chrome.scripting.executeScript({
    target: { tabId },
    files: ["config.js", "personalizer.js", "smart-client.js", "content.js"],
  });
}

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  if (message?.type === "aa-fetch") {
    fetch(message.url, { headers: message.headers || {} })
      .then(async (res) => {
        const body = res.ok ? await res.json() : null;
        sendResponse({ ok: res.ok, status: res.status, body });
      })
      .catch(() => sendResponse({ ok: false, status: 0, body: null }));
    return true;
  }
  if (message?.type === "aa-inject-tab" && message.tabId) {
    injectAssistant(message.tabId)
      .then(() => sendResponse({ ok: true }))
      .catch(() => sendResponse({ ok: false }));
    return true;
  }
  return false;
});

chrome.tabs.onUpdated.addListener(async (tabId, changeInfo, tab) => {
  if (changeInfo.status !== "complete" || !tab.url || isBuiltinPad(tab.url)) {
    return;
  }
  const pattern = originPatternFor(tab.url);
  if (!pattern) {
    return;
  }
  const { enabledSites = {} } = await chrome.storage.local.get({ enabledSites: {} });
  if (!enabledSites[pattern]) {
    return;
  }
  const granted = await chrome.permissions.contains({ origins: [pattern] });
  if (!granted) {
    return;
  }
  try {
    await injectAssistant(tabId);
  } catch {
    // Ignore restricted pages.
  }
});
