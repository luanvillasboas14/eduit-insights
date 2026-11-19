// Harness sem rede da renovação seletiva por módulo: DOM e fetch simulados.
// Uso: node tests/js/conexao_siaa_renovacao_seletiva_harness.js   (sai com código != 0 se falhar)
const fs = require('fs');
const path = require('path');
const vm = require('vm');
const assert = require('assert');

class El {
    constructor(id) { this.id = id; this._html = ''; this.textContent = ''; this.value = '25'; this.checked = false;
        this.disabled = false; this.style = {}; this.children = []; this.className = '';
        this.classList = { add() {}, remove() {}, contains: () => false }; }
    set innerHTML(v) { this._html = String(v); }
    get innerHTML() { return this._html; }
    querySelectorAll() { return []; }
}
const els = {};
const document = {
    hidden: false,
    getElementById(id) { return els[id] || (els[id] = new El(id)); },
    createElement() {
        const d = { _t: '' };
        Object.defineProperty(d, 'textContent', { set(v) { d._t = v; }, get() { return d._t; } });
        Object.defineProperty(d, 'innerHTML', { get() { return String(d._t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); } });
        return d;
    },
    querySelectorAll() { return []; },
};

const calls = []; const sv = { status: null, exec: [], confirmar: false, confirms: [] };
const J = (st, obj) => Promise.resolve({ status: st, json: () => Promise.resolve(obj) });
function fetchFake(url, opts) {
    opts = opts || {}; calls.push({ method: opts.method || 'GET', url });
    const p = new URL(url, 'http://x').pathname.replace('/api/conexao-siaa', '');
    if (p === '/status') return J(200, { ok: true, modulos: {}, agenda: {}, pausa_manual: {}, worker: {} });
    if (p === '/historico') return J(200, { ok: true, itens: [], proximo_antes: null });
    if (p === '/renovacao/status') return J(200, sv.status);
    if (p === '/renovacao/execucoes') return J(200, sv.exec);
    return J(404, { ok: false });
}
const ctx = vm.createContext({ document, console, URLSearchParams, URL, Date, Math, JSON, Promise, Uint8Array, parseInt, isNaN,
    setInterval, clearInterval, fetch: fetchFake });
ctx.window = { confirm: (m) => { sv.confirms.push(m); return false; }, crypto: require('crypto').webcrypto };
ctx.crypto = ctx.window.crypto;
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), ctx);
const run = (code) => vm.runInContext(code, ctx);
const texto = (h) => h.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim();
(async () => {
  for (const f of fs.readdirSync(process.argv[3]).sort()) {
    const d = JSON.parse(fs.readFileSync(path.join(process.argv[3], f), 'utf8'));
    sv.status = d.status; sv.exec = d.execucoes; sv.confirms = []; calls.length = 0;
    await run('csRenovCarregarStatus()'); await run('csRenovCarregarExecucoes(false)');
    await new Promise(r => setTimeout(r, 5));
    const corpo = els['cs-renov-corpo'] ? els['cs-renov-corpo'].innerHTML : '';
    const linhas = corpo.split('<tr>').filter(t => /^<td>(Acadêmico|Financeiro)<\/td>/.test(t)).map(texto);
    const res = (texto(corpo).match(/(Sucesso completo|Parcial.{0,80}|Falha)/) || [''])[0]; const ep = (texto(corpo).match(/Bloque.{0,160}/) || [''])[0];
    await run('conexaoSiaaRenovSolicitar()');
    await run('typeof conexaoSiaaRenovLiberar === "function" ? conexaoSiaaRenovLiberar() : null');
    await new Promise(r => setTimeout(r, 5));
    const escritas = calls.filter(c => c.method !== 'GET').length;
    console.log('## ' + f.replace('.json', '') + '\n   resultado: ' + res + '\n   ' + linhas.join('\n   ') +
      '\n   confirmacoes: ' + JSON.stringify(sv.confirms.map(m => m.split('\n')[0])) + '\n   escritas_sem_confirmar: ' + escritas);
  }
})();
