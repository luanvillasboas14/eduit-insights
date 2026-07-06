// Coletor de sessao SIAA - service worker da extensao.
// Le os cookies do SIAA (incluindo HttpOnly) e envia ao endpoint
// POST /siaa-session/update do servidor Eduit Insights.

const DEFAULTS = {
  serverUrl: "http://127.0.0.1:5055",
  token: "",
  intervalMinutes: 5,
};

// URLs por modulo (alinhadas com src/siaa_http_client.py).
const MODULE_URLS = {
  academico:
    "https://siaa.cruzeirodosul.edu.br/siaa_academico/secure/academico/consulta/wacdcon18/consultaAcademico.jsf",
  financeiro:
    "https://siaa.cruzeirodosul.edu.br/siaa_financeiro/secure/fin/wteseve02/consultaTesouraria.jsf",
};

async function getConfig() {
  const stored = await chrome.storage.local.get(DEFAULTS);
  return { ...DEFAULTS, ...stored };
}

function buildCookieHeader(cookies) {
  return cookies
    .filter((c) => c.name && c.value)
    .map((c) => `${c.name}=${c.value}`)
    .join("; ");
}

async function syncModule(module, cfg) {
  const url = MODULE_URLS[module];
  // getAll com {url} resolve domain/path automaticamente e inclui HttpOnly.
  const cookies = await chrome.cookies.getAll({ url });
  const header = buildCookieHeader(cookies);
  if (!header) {
    return { module, ok: false, error: "nenhum cookie encontrado (faca login no SIAA)" };
  }

  const headers = { "Content-Type": "application/json" };
  if (cfg.token) headers["X-Session-Token"] = cfg.token;

  const resp = await fetch(`${cfg.serverUrl}/siaa-session/update`, {
    method: "POST",
    headers,
    body: JSON.stringify({ module, cookies: header, url }),
  });
  const data = await resp.json().catch(() => ({}));
  return { module, ok: resp.ok && data.ok, status: resp.status, data };
}

async function syncAll() {
  const cfg = await getConfig();
  const results = {};
  for (const module of Object.keys(MODULE_URLS)) {
    try {
      results[module] = await syncModule(module, cfg);
    } catch (e) {
      results[module] = { module, ok: false, error: String(e) };
    }
  }
  const ts = new Date().toISOString();
  await chrome.storage.local.set({ lastSync: { ts, results } });
  console.log("[Eduit] Sincronizacao:", ts, results);
  return results;
}

// Renovacao periodica.
chrome.runtime.onInstalled.addListener(async () => {
  const cfg = await getConfig();
  chrome.alarms.create("siaa-sync", { periodInMinutes: cfg.intervalMinutes });
  syncAll();
});

chrome.runtime.onStartup.addListener(() => syncAll());

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "siaa-sync") syncAll();
});

// Reage a mudancas de cookie do dominio do SIAA (sessao renovada pelo navegador).
let debounceTimer = null;
chrome.cookies.onChanged.addListener((info) => {
  const domain = info.cookie && info.cookie.domain ? info.cookie.domain : "";
  if (!domain.includes("cruzeirodosul.edu.br")) return;
  if (debounceTimer) clearTimeout(debounceTimer);
  debounceTimer = setTimeout(syncAll, 4000);
});

// Permite acionar manualmente pelo popup.
chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg && msg.action === "syncNow") {
    syncAll().then((r) => sendResponse({ ok: true, results: r }));
    return true; // resposta assincrona
  }
});
