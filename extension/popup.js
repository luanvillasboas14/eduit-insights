const DEFAULTS = {
  serverUrl: "http://127.0.0.1:5055",
  token: "",
  intervalMinutes: 5,
};

const $ = (id) => document.getElementById(id);

async function load() {
  const cfg = await chrome.storage.local.get(DEFAULTS);
  $("serverUrl").value = cfg.serverUrl ?? DEFAULTS.serverUrl;
  $("token").value = cfg.token ?? "";
  $("intervalMinutes").value = cfg.intervalMinutes ?? DEFAULTS.intervalMinutes;

  const { lastSync } = await chrome.storage.local.get("lastSync");
  if (lastSync) renderStatus(lastSync.results, lastSync.ts);
}

function renderStatus(results, ts) {
  const lines = Object.values(results).map((r) =>
    r.ok
      ? `OK ${r.module}: ${r.data?.cookie_len ?? "?"} chars`
      : `FALHA ${r.module}: ${r.error || r.data?.error || ("status " + r.status)}`
  );
  const allOk = Object.values(results).every((r) => r.ok);
  const el = $("status");
  el.className = allOk ? "ok" : "err";
  el.textContent = (ts ? `Ultima sync: ${ts}\n` : "") + lines.join("\n");
}

$("save").addEventListener("click", async () => {
  const cfg = {
    serverUrl: $("serverUrl").value.trim().replace(/\/+$/, ""),
    token: $("token").value.trim(),
    intervalMinutes: Math.max(1, parseInt($("intervalMinutes").value, 10) || 5),
  };
  await chrome.storage.local.set(cfg);
  chrome.alarms.create("siaa-sync", { periodInMinutes: cfg.intervalMinutes });
  $("status").className = "ok";
  $("status").textContent = "Configuracao salva.";
});

$("sync").addEventListener("click", () => {
  $("status").className = "";
  $("status").textContent = "Sincronizando...";
  chrome.runtime.sendMessage({ action: "syncNow" }, (resp) => {
    if (resp && resp.ok) renderStatus(resp.results, new Date().toISOString());
    else $("status").textContent = "Erro ao sincronizar.";
  });
});

load();
