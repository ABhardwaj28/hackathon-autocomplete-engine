((root) => {
  const CONTEXT_TOKENS = 12;
  const TOKEN_RE = /[a-z]+(?:'[a-z]+)?/g;
  const cache = new Map();
  const ASSET_BASE = (() => {
    try {
      if (typeof chrome !== "undefined" && chrome.runtime?.getURL) {
        return chrome.runtime.getURL("");
      }
    } catch {
      // Fall through to the page URL.
    }
    const src = typeof document !== "undefined" ? document.currentScript?.src : null;
    if (src) {
      return new URL(".", src).href;
    }
    if (typeof location !== "undefined") {
      return new URL(".", location.href).href;
    }
    return "./";
  })();

  function tokenize(text) {
    return (String(text || "").toLowerCase().match(TOKEN_RE)) || [];
  }

  function buildPrompt(request) {
    const context = tokenize(request.context).slice(-CONTEXT_TOKENS).join(" ");
    return (
      "Continue the text with the single most likely next word or short phrase. " +
      `Reply only with a JSON array of at most ${request.k} strings, no explanation.\n` +
      `Topic: ${request.topic}. Formality: ${request.formality}.\n` +
      `Text: ${context}\nTyped prefix: ${request.prefix}`
    );
  }

  function validate(raw, request) {
    let parsed;
    try {
      parsed = JSON.parse(String(raw));
    } catch {
      return [];
    }
    if (!Array.isArray(parsed)) {
      return [];
    }
    const seen = new Set();
    const result = [];
    for (const item of parsed) {
      if (typeof item !== "string") {
        continue;
      }
      const text = item.trim().toLowerCase();
      if (!text || seen.has(text) || (request.prefix && !text.startsWith(request.prefix))) {
        continue;
      }
      seen.add(text);
      result.push({ text, source: "smart:local" });
      if (result.length >= request.k) {
        break;
      }
    }
    return result;
  }

  function merge(smart, fallback, k) {
    const merged = [];
    const seen = new Set();
    for (const item of [...smart, ...fallback]) {
      const key = String(item.text || "").toLowerCase();
      if (!key || seen.has(key)) {
        continue;
      }
      seen.add(key);
      merged.push(item);
      if (merged.length >= k) {
        break;
      }
    }
    return merged;
  }

  function cacheKey(request) {
    return [request.prefix, request.context.slice(-200), request.topic,
      request.formality, request.scope, request.k].join("\u0000");
  }

  async function createSession(onStatus) {
    const api = root.LanguageModel;
    if (api && typeof api.create === "function") {
      try {
        return await api.create();
      } catch {
        // Fall through to the downloaded model.
      }
    }
    try {
      const loader = await import(new URL("smart-model-loader.js", ASSET_BASE).href);
      if (!(await loader.isModelCached())) {
        await loader.ensureModel(onStatus || (() => {}));
      }
      const generator = await loader.loadGenerator(ASSET_BASE);
      if (!generator) {
        return null;
      }
      return {
        prompt: async (text) => {
          const output = await generator(text, { max_new_tokens: 24, do_sample: false });
          const generated = output?.[0]?.generated_text || "";
          return generated.startsWith(text) ? generated.slice(text.length) : generated;
        },
      };
    } catch {
      return null;
    }
  }

  async function removeModel() {
    try {
      const loader = await import(new URL("smart-model-loader.js", ASSET_BASE).href);
      return await loader.removeModel();
    } catch {
      return false;
    }
  }

  async function complete(session, request, apiBase, headers, signal) {
    if (!request.prefix && !request.context.trim()) {
      return null;
    }
    const key = cacheKey(request);
    if (cache.has(key)) {
      return { suggestions: cache.get(key), source: "cache" };
    }
    let raw;
    const useServer = request.runtime === "server" && Boolean(apiBase);
    if (!useServer && session && typeof session.prompt === "function") {
      raw = await session.prompt(buildPrompt(request));
    } else if (apiBase) {
      const params = new URLSearchParams({
        q: request.prefix,
        context: request.context.slice(-400),
        topic: request.topic,
        formality: request.formality,
        scope: request.scope,
        k: String(request.k),
      });
      const response = await fetch(`${apiBase}/smart-suggest?${params}`, { signal, headers });
      if (!response.ok) {
        return null;
      }
      const data = await response.json();
      if (data.degraded || !data.suggestions?.length) {
        return null;
      }
      const suggestions = data.suggestions.map((item) => ({
        text: item.text,
        source: item.source || "smart:server",
      }));
      cache.set(key, suggestions);
      return { suggestions, source: "server" };
    }
    const suggestions = validate(raw, request);
    if (!suggestions.length) {
      return null;
    }
    cache.set(key, suggestions);
    return { suggestions, source: "local" };
  }

  const api = {
    available: () => Boolean(root.LanguageModel),
    buildPrompt,
    validate,
    merge,
    createSession,
    complete,
    removeModel,
  };
  root.SmartClient = api;
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : this);
