"""Serviço HTTP mínimo para exposição e recebimento de cookies de sessão SIAA.

Endpoints:
    GET  /health             — verificação de saúde (sem token)
    GET  /session/<module>   — lê o cookie gravado do módulo (token obrigatório)
    POST /session/<module>   — grava novo cookie para o módulo (token obrigatório)
    GET  /                   — página de semeadura manual via browser (token obrigatório)

Autenticação: header Authorization: Bearer <token>
              ou query string ?token=<token>
              ou (somente na página) campo de formulário passado via fetch.
"""
from __future__ import annotations

import os

from flask import Flask, jsonify, request

from src.env_loader import load_project_env
from src import session_store

load_project_env()

app = Flask(__name__)


# ---------------------------------------------------------------------------
# Autenticação
# ---------------------------------------------------------------------------

def _extract_token() -> str | None:
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:].strip()
    tok = (request.args.get("token") or "").strip()
    if tok:
        return tok
    return None


def _check_auth():
    """Retorna None se autenticado, ou tuple de resposta de erro."""
    if not session_store.check_token(_extract_token()):
        return jsonify({"error": "nao autorizado"}), 401
    return None


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.route("/health")
def health():
    return jsonify({"ok": True})


@app.route("/session/<module>", methods=["GET"])
def session_get(module: str):
    err = _check_auth()
    if err:
        return err
    if not session_store.is_valid_module(module):
        return jsonify({"error": f"modulo invalido: {module!r}"}), 400
    fp = session_store.COOKIE_FILES[module]
    if not fp.exists():
        return jsonify({"error": "nao semeado"}), 404
    cookie = fp.read_text(encoding="utf-8").strip()
    if not cookie:
        return jsonify({"error": "nao semeado"}), 404
    return jsonify({"module": module, "cookie": cookie, "length": len(cookie)})


@app.route("/session/<module>", methods=["POST"])
def session_post(module: str):
    err = _check_auth()
    if err:
        return err
    if not session_store.is_valid_module(module):
        return jsonify({"error": f"modulo invalido: {module!r}"}), 400

    data = request.get_json(silent=True) or {}
    cookie = (data.get("cookie") or request.form.get("cookie") or "").strip()

    if "JSESSIONID" not in cookie:
        return jsonify({"error": "cookie deve conter JSESSIONID"}), 400

    try:
        session_store.save_module_cookies(module, cookie)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({"ok": True, "module": module, "length": len(cookie)})


# ---------------------------------------------------------------------------
# Histórico de checagens do keep-alive
# ---------------------------------------------------------------------------

_HISTORY_FILE = session_store.COOKIES_DIR / "keepalive_history.tsv"
_HISTORY_COLS = ("ts_utc", "module", "status", "estado", "rotated_count", "rotated", "hash")
_HISTORY_KEYS = ("ts", "module", "status", "estado", "rotated_count", "rotated", "hash")
_HISTORY_LIMIT_DEFAULT = 200
_HISTORY_LIMIT_MAX = 5000


@app.route("/history", methods=["GET"])
def history():
    err = _check_auth()
    if err:
        return err

    if not _HISTORY_FILE.exists():
        return jsonify({"rows": [], "count": 0})

    try:
        texto = _HISTORY_FILE.read_text(encoding="utf-8")
        todas = texto.splitlines()
        dados = todas[1:] if len(todas) > 1 else []

        rows: list[dict] = []
        for linha in dados:
            partes = linha.split("\t")
            if len(partes) < len(_HISTORY_KEYS):
                continue
            rows.append(dict(zip(_HISTORY_KEYS, partes)))

        # Filtro por módulo
        module_filter = (request.args.get("module") or "").strip()
        if module_filter:
            rows = [r for r in rows if r.get("module") == module_filter]

        # Limite (últimas N linhas)
        try:
            limit = int(request.args.get("limit", _HISTORY_LIMIT_DEFAULT))
            if limit < 1:
                limit = _HISTORY_LIMIT_DEFAULT
            if limit > _HISTORY_LIMIT_MAX:
                limit = _HISTORY_LIMIT_MAX
        except (ValueError, TypeError):
            limit = _HISTORY_LIMIT_DEFAULT

        rows = rows[-limit:]
        return jsonify({"count": len(rows), "rows": rows})

    except OSError as exc:
        return jsonify({"error": str(exc)}), 500


# ---------------------------------------------------------------------------
# Página de semeadura manual
# ---------------------------------------------------------------------------

_PAGE_HTML = """\
<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<title>Semeadura de Sessão SIAA</title>
<style>
body{{font-family:sans-serif;max-width:580px;margin:40px auto;padding:0 16px}}
label{{display:block;margin-top:12px;font-weight:bold}}
input,select,textarea{{width:100%;box-sizing:border-box;padding:6px;margin-top:4px}}
textarea{{height:90px;font-family:monospace;font-size:12px}}
button{{margin-top:14px;padding:8px 22px;font-size:15px;cursor:pointer}}
.warn{{color:#c0392b;font-weight:bold;margin:10px 0}}
.msg{{color:#27ae60;font-weight:bold;margin:8px 0}}
.err{{color:#c0392b;font-weight:bold;margin:8px 0}}
.status{{margin-top:20px;padding:12px;background:#f5f5f5;white-space:pre-wrap;
         font-family:monospace;font-size:11px;border-radius:4px}}
</style>
</head>
<body>
<h2>Semeadura de Sessão SIAA</h2>
{aviso_token}
<form id="form">
  <label>Token de autenticação
    <input type="password" id="tok" placeholder="SIAA_SESSION_TOKEN">
  </label>
  <label>Módulo
    <select id="mod">
      <option value="academico">academico</option>
      <option value="financeiro">financeiro</option>
    </select>
  </label>
  <label>Cookie header (cole o valor do cabeçalho Cookie)
    <textarea id="cookie" placeholder="JSESSIONID=...; TS01abc=..."></textarea>
  </label>
  <button type="submit">Salvar sessão</button>
</form>
<div id="resultado"></div>
{status_block}
<script>
document.getElementById('form').addEventListener('submit', async function(e) {{
  e.preventDefault();
  const tok = document.getElementById('tok').value;
  const mod = document.getElementById('mod').value;
  const cookie = document.getElementById('cookie').value;
  const url = '/session/' + mod + (tok ? '?token=' + encodeURIComponent(tok) : '');
  const r = await fetch(url, {{
    method: 'POST',
    headers: {{'Content-Type': 'application/json'}},
    body: JSON.stringify({{cookie}})
  }});
  const data = await r.json().catch(() => ({{}}));
  const div = document.getElementById('resultado');
  div.className = r.ok ? 'msg' : 'err';
  div.textContent = r.ok
    ? ('Sessão salva com sucesso! (' + data.length + ' chars)')
    : ('Erro: ' + (data.error || r.status));
}});
</script>
</body>
</html>
"""


@app.route("/", methods=["GET"])
def index():
    err = _check_auth()
    if err:
        return err

    aviso_token = ""
    if not session_store.token_required():
        aviso_token = (
            '<p class="warn">ATENÇÃO: SIAA_SESSION_TOKEN não configurado'
            " — endpoint aberto</p>"
        )

    status_block = ""
    status_path = session_store.COOKIES_DIR / "keepalive_status.txt"
    if status_path.exists():
        try:
            content = status_path.read_text(encoding="utf-8")
            status_block = f'<div class="status">{content}</div>'
        except OSError:
            pass

    html = _PAGE_HTML.format(
        aviso_token=aviso_token,
        status_block=status_block,
    )
    return html, 200, {"Content-Type": "text/html; charset=utf-8"}


# ---------------------------------------------------------------------------
# Ponto de entrada
# ---------------------------------------------------------------------------

def main() -> None:
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "5056"))
    app.run(host=host, port=port)


if __name__ == "__main__":
    main()
