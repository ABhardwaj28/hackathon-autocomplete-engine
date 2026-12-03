((root) => {
  const TOKEN_RE = /[a-z]+(?:'[a-z]+)?/g;
  const MAX_WORDS = 500;
  const MAX_BIGRAM_KEYS = 400;
  const MAX_BIGRAM_NEXT = 10;

  function tokenize(text) {
    return (String(text || "").toLowerCase().match(TOKEN_RE)) || [];
  }

  function createModel(enabled = false) {
    return { enabled: Boolean(enabled), words: {}, bigrams: {} };
  }

  function pruneMap(map, limit) {
    const entries = Object.entries(map);
    if (entries.length <= limit) {
      return map;
    }
    entries.sort((a, b) => b[1] - a[1]);
    return Object.fromEntries(entries.slice(0, limit));
  }

  function learnTokens(model, tokens) {
    if (!model || !model.enabled || !tokens.length) {
      return model;
    }
    for (let i = 0; i < tokens.length; i += 1) {
      const word = tokens[i];
      if (word.length >= 2) {
        const cur = Object.hasOwn(model.words, word) ? model.words[word] : 0;
        model.words[word] = cur + 1;
      }
      if (i > 0) {
        const prev = tokens[i - 1];
        if (!Object.hasOwn(model.bigrams, prev)) {
          model.bigrams[prev] = {};
        }
        const bucket = model.bigrams[prev];
        const prevCount = Object.hasOwn(bucket, word) ? bucket[word] : 0;
        bucket[word] = prevCount + 1;
        if (Object.keys(bucket).length > MAX_BIGRAM_NEXT) {
          model.bigrams[prev] = pruneMap(bucket, MAX_BIGRAM_NEXT);
        }
      }
    }
    model.words = pruneMap(model.words, MAX_WORDS);
    const bigramKeys = Object.keys(model.bigrams);
    if (bigramKeys.length > MAX_BIGRAM_KEYS) {
      for (const dropKey of bigramKeys.slice(0, bigramKeys.length - MAX_BIGRAM_KEYS)) {
        delete model.bigrams[dropKey];
      }
    }
    return model;
  }

  function learnText(model, text) {
    return learnTokens(model, tokenize(text));
  }

  function suggestLocal(model, q, context, scope, limit = 5) {
    if (!model || !model.enabled) {
      return [];
    }
    const prefix = String(q || "").toLowerCase();
    if (prefix) {
      return Object.entries(model.words)
        .filter(([word]) => word.startsWith(prefix))
        .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
        .slice(0, limit)
        .map(([word]) => ({ text: word, confidence: null, source: "personal" }));
    }
    if (scope !== "include-next") {
      return [];
    }
    const tokens = tokenize(context);
    const last = tokens[tokens.length - 1];
    if (!last || !Object.hasOwn(model.bigrams, last)) {
      return [];
    }
    const entries = Object.entries(model.bigrams[last]);
    const total = entries.reduce((sum, [, c]) => sum + c, 0) || 1;
    return entries
      .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
      .slice(0, limit)
      .map(([word, count]) => ({
        text: word,
        confidence: count / total,
        source: "personal:bigram",
      }));
  }

  function mergeSuggestions(localItems, remoteItems, limit = 5) {
    const merged = [];
    const seen = new Set();
    for (const item of [...(localItems || []), ...(remoteItems || [])]) {
      const key = String(item.text || "").toLowerCase();
      if (!key || seen.has(key)) {
        continue;
      }
      seen.add(key);
      merged.push(item);
      if (merged.length >= limit) {
        break;
      }
    }
    return merged;
  }

  const api = {
    tokenize,
    createModel,
    learnTokens,
    learnText,
    suggestLocal,
    mergeSuggestions,
  };
  if (typeof module !== "undefined" && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.Personalizer = api;
  }
})(typeof globalThis !== "undefined" ? globalThis : this);
