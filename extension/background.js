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

function isLocalPad(urlString) {
  return (
    urlString.startsWith("http://127.0.0.1:8765/") ||
    urlString.startsWith("http://localhost:8765/")
  );
}

async function injectAssistant(tabId) {
  await chrome.scripting.insertCSS({ target: { tabId }, files: ["content.css"] });
  await chrome.scripting.executeScript({
    target: { tabId },
    files: ["personalizer.js", "content.js"],
  });
}

chrome.tabs.onUpdated.addListener(async (tabId, changeInfo, tab) => {
  if (changeInfo.status !== "complete" || !tab.url || isLocalPad(tab.url)) {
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
    // Ignore restricted pages (e.g. Chrome Web Store).
  }
});
