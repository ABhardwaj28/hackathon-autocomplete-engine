// Downloads and verifies the opt-in browser model, then loads a local runtime.
// The weights are data; the runtime itself is bundled with the extension/page.

const CACHE_NAME = "writeahead-smart-v1";
const MODEL_ID = "onnx-community/SmolLM2-135M-Instruct-ONNX";
const MODEL_FILE = "onnx/model_q4f16.onnx";
const MODEL_URL = `https://huggingface.co/${MODEL_ID}/resolve/main/${MODEL_FILE}`;
const MODEL_SHA256 = "662d0a9d8d5d56e3746a5bf3b3ede96bd2d4d3594d9b2e282baebd4f34cf3589";
const MODEL_BYTES = 117266133;
const CONFIG_URL = `https://huggingface.co/${MODEL_ID}/resolve/main/config.json`;
const TOKENIZER_URL = `https://huggingface.co/${MODEL_ID}/resolve/main/tokenizer.json`;

export const modelInfo = {
  id: MODEL_ID,
  bytes: MODEL_BYTES,
  url: MODEL_URL,
};

async function bytesToHex(buffer) {
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  return Array.from(new Uint8Array(digest))
    .map((byte) => byte.toString(16).padStart(2, "0"))
    .join("");
}

async function cachedResponse(url) {
  const cache = await caches.open(CACHE_NAME);
  return cache.match(url);
}

async function storeResponse(url, buffer) {
  const cache = await caches.open(CACHE_NAME);
  await cache.put(url, new Response(buffer));
}

async function fetchVerified(url, sha256, signal) {
  const existing = await cachedResponse(url);
  if (existing) {
    return existing;
  }
  const response = await fetch(url, { signal });
  if (!response.ok) {
    throw new Error(`model download failed (${response.status})`);
  }
  const buffer = await response.arrayBuffer();
  if (sha256 && (await bytesToHex(buffer)) !== sha256) {
    throw new Error("model integrity check failed");
  }
  await storeResponse(url, buffer);
  return new Response(buffer);
}

export async function ensureModel(onStatus = () => {}, signal) {
  onStatus({ state: "downloading", bytes: MODEL_BYTES, loaded: 0 });
  await fetchVerified(CONFIG_URL, null, signal);
  await fetchVerified(TOKENIZER_URL, null, signal);
  await fetchVerified(MODEL_URL, MODEL_SHA256, signal);
  onStatus({ state: "ready", bytes: MODEL_BYTES, loaded: MODEL_BYTES });
  return true;
}

export async function removeModel() {
  if (typeof caches === "undefined") {
    return false;
  }
  return caches.delete(CACHE_NAME);
}

export async function isModelCached() {
  return Boolean(await cachedResponse(MODEL_URL));
}

export async function loadGenerator(assetBase) {
  const base = assetBase || new URL(".", document.currentScript?.src || location.href).href;
  // The runtime is loaded from a CDN on the public page. MV3 forbids remote code,
  // so in the extension this import fails and the local-server model is used.
  const module = await import(
    "https://cdn.jsdelivr.net/npm/@huggingface/transformers@4.3.2/dist/transformers.web.min.js"
  );
  module.env.allowLocalModels = true;
  module.env.useBrowserCache = true;
  module.env.remoteHost = "https://huggingface.co/";
  if (module.env.backends?.onnx?.wasm) {
    module.env.backends.onnx.wasm.wasmPaths = base;
  }
  return module.pipeline("text-generation", MODEL_ID, {
    local_files_only: true,
    dtype: "q4f16",
    device: "wasm",
  });
}
