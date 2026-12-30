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
import re
import time
import uuid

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


def extract_cookie_header(raw: str) -> str:
    """Extrai o valor do header Cookie de um blob de texto.

    Aceita:
    - Comando cURL com -H 'cookie: ...' ou --header 'cookie: ...' (aspas simples ou duplas)
    - Comando cURL com -b '...' ou --cookie '...'
    - Bloco de headers com linha 'Cookie: ...'
    - Header Cookie cru já pronto (contém JSESSIONID=)

    Retorna string vazia se não encontrar JSESSIONID.
    """
    val = ""

    # 1. -H / --header 'cookie: ...'
    m = re.search(r'(?:-H|--header)\s+([\'"])\s*[Cc]ookie:\s*(?P<val>.*?)\1', raw, re.DOTALL)
    if m:
        val = m.group("val")

    # 2. -b / --cookie '...' (somente se o valor contém '=')
    if not val:
        m = re.search(r'(?:-b|--cookie)\s+([\'"])(?P<val>.*?)\1', raw, re.DOTALL)
        if m and "=" in m.group("val"):
            val = m.group("val")

    # 3. Linha 'Cookie: ...' num bloco de headers
    if not val:
        m = re.search(r"^\s*[Cc]ookie:\s*(?P<val>.*)$", raw, re.MULTILINE)
        if m:
            val = m.group("val")

    # 4. Fallback: header cru com o nome exato JSESSIONID
    if not val and session_store.jsessionid_value(raw):
        val = raw

    if not val:
        return ""

    # Normalização: strip, remove quebras de linha, colapsa espaços múltiplos
    val = val.strip()
    val = val.replace("\r", " ").replace("\n", " ")
    val = re.sub(r"\s+", " ", val)
    # Remove prefixo 'cookie:' residual e aspas nas pontas
    val = re.sub(r"^[Cc]ookie:\s*", "", val)
    val = val.strip("'\"")
    val = val.strip()

    if not session_store.jsessionid_value(val):
        return ""
    return val


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.route("/health")
def health():
    return jsonify({"ok": True})


@app.route("/availability", methods=["GET"])
def availability():
    err = _check_auth()
    if err:
        return err
    return jsonify(session_store.disponibilidade_publica(int(time.time() * 1000)))


@app.route("/session/<module>", methods=["GET"])
def session_get(module: str):
    err = _check_auth()
    if err:
        return err
    if not session_store.is_valid_module(module):
        return jsonify({"error": f"modulo invalido: {module!r}"}), 400
    cookie, vinculo = session_store.read_module_state(module)
    if not cookie:
        return jsonify({"error": "nao semeado"}), 404
    return jsonify({"module": module, "cookie": cookie, "length": len(cookie), "publicacao": vinculo})


@app.route("/session/<module>", methods=["POST"])
def session_post(module: str):
    err = _check_auth()
    if err:
        return err
    if not session_store.is_valid_module(module):
        return jsonify({"error": f"modulo invalido: {module!r}"}), 400
    if session_store.modulo_manual(module):
        return _publicar_manual(module)

    data = request.get_json(silent=True) or {}
    cookie = (data.get("cookie") or request.form.get("cookie") or "").strip()
    cookie = extract_cookie_header(cookie)

    if not session_store.jsessionid_value(cookie):
        return jsonify({"error": 'cookie deve conter JSESSIONID (cole o header Cookie ou o "Copiar como cURL")'}), 400

    pedido = data.get("publicacao_id")
    if pedido is not None and not session_store.publicacao_id_valido(pedido):
        return jsonify({"error": "publicacao_id deve ter 32 caracteres hexadecimais minusculos"}), 400
    publicacao_id = pedido or uuid.uuid4().hex
    try:
        session_store.save_module_cookies(module, cookie, publicacao_id=publicacao_id)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    # Cookie novo: nao esperar o backoff da pausa. Libera a sonda e ja prova o
    # modulo, para o estado (expirada/pausa por 403) sair na hora se ele vive.
    agora = int(time.time() * 1000)
    session_store.liberar_sonda(agora)
    sonda = None
    if not session_store.bloqueia_acao_automatica():
        from src import session_keepalive  # import tardio p/ evitar acoplamento no import

        try:
            r = session_keepalive.keepalive_once(module, agora_ms=agora, jitter_minutos=0)
            sonda = {k: r.get(k) for k in ("alive", "status", "classe", "adiado")}
        except Exception as exc:  # a publicacao ja ocorreu; a sonda e melhor esforco
            sonda = {"alive": None, "status": 0, "classe": "falha", "error": str(exc)}

    _conteudo, atual = session_store.read_module_state(module)
    return jsonify(
        {
            "ok": True,
            "module": module,
            "length": len(cookie),
            "sonda": sonda,
            "publicacao": _publicacao(publicacao_id, cookie, sonda, atual),
        }
    )


def _publicacao(publicacao_id: str, cookie: str, sonda: dict | None, atual: dict) -> dict:
    """Recibo da publicação: o que foi gravado, o que a sonda fez e de onde vem a versão atual."""
    if not atual.get("consistente"):
        vinculo = "indeterminado"
    elif atual.get("publicacao_id") != publicacao_id:
        vinculo = "substituida"
    elif atual.get("origem") == "sonda":
        vinculo = "sonda_da_publicacao"
    else:
        vinculo = "publicacao"
    return {
        "id": publicacao_id,
        "gravada": True,
        "hash_recebido": session_store.hash_cookie(cookie),
        "sonda_validou": bool(
            sonda and sonda.get("alive") is True and sonda.get("classe") == "disponivel" and not sonda.get("adiado")
        ),
        "versao_atual": {"hash": atual.get("hash"), "origem": atual.get("origem")},
        "vinculo": vinculo,
    }


@app.route("/session/<module>/test", methods=["POST"])
def session_test(module: str):
    err = _check_auth()
    if err:
        return err
    if not session_store.is_valid_module(module):
        return jsonify({"error": f"modulo invalido: {module!r}"}), 400
    if session_store.bloqueia_acao_automatica():
        corpo = session_store.disponibilidade_publica()
        corpo["sonda"] = False
        corpo["ok"] = False
        corpo["alive"] = False
        if corpo.get("estado") == "pausa" and corpo.get("motivo") == "indisponivel_siaa":
            corpo["error"] = "pausa do SIAA; teste nao executado"
        elif corpo.get("estado") == "pausa":
            corpo["error"] = "teste nao executado durante pausa controlada"
        else:
            corpo["error"] = "disponibilidade desconhecida; teste nao executado"
        return jsonify(corpo)

    if session_store.modulo_manual(module):
        return _testar_manual(module)

    data = request.get_json(silent=True) or {}
    cookie = (data.get("cookie") or request.form.get("cookie") or "").strip()
    cookie = extract_cookie_header(cookie)

    if not session_store.jsessionid_value(cookie):
        return jsonify({"error": 'cookie deve conter JSESSIONID (cole o header Cookie ou o "Copiar como cURL")'}), 400

    from src.session_keepalive import probe_cookie  # import tardio p/ evitar acoplamento no import
    try:
        result = probe_cookie(module, cookie)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500
    return jsonify(result)


# ---------------------------------------------------------------------------
# Módulos manuais (inscricoes): cURL colado no painel
# ---------------------------------------------------------------------------
#
# O cURL é interpretado como dado (src/sessao_inscricoes.py), nunca executado.
# Só o header Cookie é usado; URL, método, corpo (a busca original tem CPF) e
# demais headers são descartados e nunca gravados, registrados ou devolvidos.
# Nenhuma resposta traz cookie ou ViewState.

def _curl_do_pedido() -> tuple[str | None, tuple | None]:
    from src import sessao_inscricoes

    data = request.get_json(silent=True) or {}
    bruto = data.get("curl")
    if bruto is None:
        bruto = data.get("cookie")
    try:
        return sessao_inscricoes.interpretar_curl(bruto).cookie_header, None
    except sessao_inscricoes.CurlRecusado as exc:
        return None, (jsonify({"ok": False, "error": str(exc), "codigo": exc.codigo}), 400)


def _publicar_manual(module: str):
    data = request.get_json(silent=True) or {}
    pedido = data.get("publicacao_id")
    if pedido is not None and not session_store.publicacao_id_valido(pedido):
        return jsonify({"error": "publicacao_id deve ter 32 caracteres hexadecimais minusculos"}), 400
    cookie, erro = _curl_do_pedido()
    if erro:
        return erro
    publicacao_id = pedido or uuid.uuid4().hex
    try:
        session_store.save_module_cookies(module, cookie, publicacao_id=publicacao_id)
    except ValueError:
        return jsonify({"ok": False, "error": "sessao recusada"}), 400

    # Não mexe na disponibilidade global (sem liberar_sonda): o módulo manual é isolado.
    agora = int(time.time() * 1000)
    sonda = None
    if not session_store.bloqueia_acao_automatica():
        from src import session_keepalive  # import tardio p/ evitar acoplamento no import

        try:
            r = session_keepalive.keepalive_once(module, agora_ms=agora, jitter_minutos=0, modo="jsf")
            sonda = {k: r.get(k) for k in ("alive", "status", "classe", "adiado", "etapa", "motivo")}
        except Exception as exc:  # a publicacao ja ocorreu; a sonda e melhor esforco
            sonda = {"alive": None, "status": 0, "classe": "falha", "error": type(exc).__name__}

    _conteudo, atual = session_store.read_module_state(module)
    return jsonify(
        {
            "ok": True,
            "module": module,
            "length": len(cookie),
            "sonda": sonda,
            "publicacao": _publicacao(publicacao_id, cookie, sonda, atual),
        }
    )


def _testar_manual(module: str):
    """GET + ping ``execute=@none`` com o cookie colado. Não grava nada."""
    from src import sessao_inscricoes

    cookie, erro = _curl_do_pedido()
    if erro:
        return erro
    try:
        return jsonify(sessao_inscricoes.testar_sessao(cookie))
    except Exception as exc:
        return jsonify({"ok": False, "error": f"falha no teste ({type(exc).__name__})"}), 500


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
# Conexão SIAA: status, histórico, agenda e pausa manual
# (contrato em docs/CONTRATO-CONEXAO-SIAA.md). Nada aqui chama o SIAA.
# ---------------------------------------------------------------------------

@app.route("/conexao/status", methods=["GET"])
def conexao_status():
    err = _check_auth()
    if err:
        return err
    from src import conexao

    return jsonify(conexao.status_publico())


@app.route("/alertas", methods=["GET"])
def alertas_publico():
    """Incidentes abertos e recuperados (somente leitura de ``alertas_estado.json``), para os Avisos
    do painel. Sem cookie, token ou dado de aluno."""
    err = _check_auth()
    if err:
        return err
    from src import alertas

    dados, status = alertas.publico()
    return jsonify(dados), status


@app.route("/conexao/historico", methods=["GET"])
def conexao_historico():
    err = _check_auth()
    if err:
        return err
    from src import conexao

    modulo = (request.args.get("modulo") or "").strip() or None
    if modulo is not None and not session_store.is_valid_module(modulo):
        return jsonify({"error": "modulo: deve ser academico, financeiro ou inscricoes"}), 400
    bruto = (request.args.get("limite") or "").strip()
    if bruto:
        if not re.fullmatch(r"\d{1,4}", bruto) or not 1 <= int(bruto) <= conexao.HISTORICO_LIMITE_MAX:
            return jsonify({"error": f"limite: inteiro 1..{conexao.HISTORICO_LIMITE_MAX}"}), 400
        limite = int(bruto)
    else:
        limite = conexao.HISTORICO_LIMITE_PADRAO
    antes = None
    bruto_antes = (request.args.get("antes") or "").strip()
    if bruto_antes:
        antes = conexao.parse_iso(bruto_antes)
        if antes is None:
            return jsonify({"error": "antes: data ISO 8601 com fuso"}), 400
    return jsonify(conexao.historico(modulo=modulo, limite=limite, antes=antes))


@app.route("/conexao/diagnostico", methods=["GET"])
def conexao_diagnostico():
    """Exportação de diagnóstico (contrato em docs/CONTRATO-INTERVALO-DIAGNOSTICO.md).

    Só lê arquivos locais existentes, com lista branca; nunca consulta o SIAA.
    """
    err = _check_auth()
    if err:
        return err
    from src import conexao, diagnostico

    agora = conexao.agora_utc()
    try:
        desde, ate = diagnostico.periodo(
            (request.args.get("desde") or "").strip() or None,
            (request.args.get("ate") or "").strip() or None,
            agora,
        )
    except diagnostico.PeriodoInvalido as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(diagnostico.exportar(desde, ate, agora))


def _corpo_json():
    if not request.is_json:
        return None
    return request.get_json(silent=True)


@app.route("/conexao/agenda", methods=["GET", "PUT"])
def conexao_agenda():
    err = _check_auth()
    if err:
        return err
    from src import conexao

    if request.method == "GET":
        agenda, ilegivel = conexao.ler_agenda()
        return jsonify({"agenda": conexao.agenda_publica(agenda, ilegivel, calculos=False)})
    corpo = _corpo_json()
    if not isinstance(corpo, dict):
        return jsonify({"error": "corpo: deve ser um objeto JSON"}), 400
    try:
        nova = conexao.salvar_agenda(corpo)
    except conexao.EntradaInvalida as exc:
        return jsonify({"error": str(exc)}), 400
    except conexao.ConflitoVersao as exc:
        return jsonify({"error": "versao", "atual": exc.atual}), 409
    return jsonify({"agenda": conexao.agenda_publica(nova, False)})


@app.route("/conexao/pausa-manual", methods=["POST"])
def conexao_pausa_manual():
    err = _check_auth()
    if err:
        return err
    from src import conexao

    corpo = _corpo_json()
    if not isinstance(corpo, dict):
        return jsonify({"error": "corpo: deve ser um objeto JSON"}), 400
    try:
        nova = conexao.salvar_pausa(corpo)
    except conexao.EntradaInvalida as exc:
        return jsonify({"error": str(exc)}), 400
    except conexao.ConflitoVersao as exc:
        return jsonify({"error": "versao", "atual": exc.atual}), 409
    return jsonify({"pausa_manual": conexao.pausa_publica(nova, False)})


# ---------------------------------------------------------------------------
# Renovação automática (contrato em docs/CONTRATO-RENOVACAO-SIAA.md).
# Nada aqui chama o SIAA nem aciona o executor: o executor só puxa trabalho.
# ---------------------------------------------------------------------------

_PARAMS_EXECUCOES = {"limite", "antes", "token"}


def _renovacao(chamada):
    """Executa a chamada do módulo ``renovacao`` e traduz ``Recusa`` em resposta."""
    err = _check_auth()
    if err:
        return err
    from src import renovacao

    try:
        resultado = chamada(renovacao)
    except renovacao.Recusa as exc:
        return jsonify(exc.corpo), exc.http
    if isinstance(resultado, tuple):
        http, corpo = resultado
        return jsonify(corpo), http
    return jsonify(resultado)


@app.route("/renovacao/status", methods=["GET"])
def renovacao_status():
    return _renovacao(lambda r: r.status())


@app.route("/renovacao/execucoes", methods=["GET"])
def renovacao_execucoes():
    def chamada(r):
        extras = sorted(set(request.args) - _PARAMS_EXECUCOES)
        if extras:
            raise r.Recusa(400, "parametro: nao permitido")
        bruto = (request.args.get("limite") or "").strip()
        limite = r.EXECUCOES_LIMITE_PADRAO
        if bruto:
            if not re.fullmatch(r"\d{1,3}", bruto) or not 1 <= int(bruto) <= r.EXECUCOES_LIMITE_MAX:
                raise r.Recusa(400, f"limite: inteiro 1..{r.EXECUCOES_LIMITE_MAX}")
            limite = int(bruto)
        antes = None
        bruto_antes = (request.args.get("antes") or "").strip()
        if bruto_antes:
            antes = r.parse_iso(bruto_antes)
            if antes is None:
                raise r.Recusa(400, "antes: data ISO 8601 com fuso")
        return r.execucoes(limite=limite, antes=antes)

    return _renovacao(chamada)


@app.route("/renovacao/config", methods=["PUT"])
def renovacao_config():
    return _renovacao(lambda r: r.salvar_config(_corpo_json()))


@app.route("/renovacao/suspensao", methods=["POST"])
def renovacao_suspensao():
    return _renovacao(lambda r: r.salvar_suspensao(_corpo_json()))


@app.route("/renovacao/solicitar", methods=["POST"])
def renovacao_solicitar():
    return _renovacao(lambda r: r.solicitar(_corpo_json()))


@app.route("/renovacao/liberar", methods=["POST"])
def renovacao_liberar():
    return _renovacao(lambda r: r.liberar(_corpo_json()))


@app.route("/renovacao/executor/sondar", methods=["POST"])
def renovacao_executor_sondar():
    return _renovacao(lambda r: r.sondar(_corpo_json()))


@app.route("/renovacao/executor/<execucao_id>/progresso", methods=["POST"])
def renovacao_executor_progresso(execucao_id: str):
    return _renovacao(lambda r: r.progresso(execucao_id, _corpo_json()))


@app.route("/renovacao/executor/<execucao_id>/concluir", methods=["POST"])
def renovacao_executor_concluir(execucao_id: str):
    return _renovacao(lambda r: r.concluir(execucao_id, _corpo_json()))


@app.route("/renovacao/executor/<execucao_id>/interrompida", methods=["POST"])
def renovacao_executor_interrompida(execucao_id: str):
    return _renovacao(lambda r: r.interrompida(execucao_id, _corpo_json()))


# ---------------------------------------------------------------------------
# Contas (docs/CONTAS-SIAA.md)
# ---------------------------------------------------------------------------

@app.route("/sessao/estado", methods=["GET"])
def sessao_estado():
    """Estado desta conta para quem consome. Só leitura; sem cookie, conta ou dado de aluno."""
    err = _check_auth()
    if err:
        return err
    from src import contas

    return jsonify(contas.estado_local())


def _contas(chamada, sucesso: int = 200):
    """Rotas do gestor. Com ``SIAA_GESTOR_CONTAS`` diferente de 1 (padrão) elas não existem."""
    from src import contas

    if not contas.gestor_ativo():
        return jsonify({"error": "nao encontrado"}), 404
    err = _check_auth()
    if err:
        return err
    try:
        return jsonify(chamada(contas.gestor())), sucesso
    except contas.Recusa as exc:
        return jsonify({"error": exc.motivo}), exc.http


def _campos(*permitidos) -> dict:
    from src import contas

    d = request.get_json(silent=True)
    if not isinstance(d, dict) or set(d) - set(permitidos):
        raise contas.Recusa("corpo_invalido", 400)
    return d


@app.route("/contas", methods=["GET"])
def contas_resumo():
    return _contas(lambda g: g.resumo())


@app.route("/contas/reservas", methods=["POST"])
def contas_reservar():
    def chamada(g):
        d = _campos("modulos", "segundos", "conta")
        return g.reservar(d.get("modulos"), d.get("segundos", 90), d.get("conta"))

    return _contas(chamada, 201)


@app.route("/contas/reservas/<reserva>/cookie/<modulo>", methods=["GET"])
def contas_cookie(reserva: str, modulo: str):
    return _contas(lambda g: g.cookie(reserva, modulo))


@app.route("/contas/reservas/<reserva>/pedido", methods=["POST"])
def contas_pedido(reserva: str):
    return _contas(lambda g: g.pedido(reserva, _campos("limite_s").get("limite_s")))


@app.route("/contas/reservas/<reserva>/resposta", methods=["POST"])
def contas_resposta(reserva: str):
    def chamada(g):
        d = _campos("pedido", "resultado")
        return g.resposta(reserva, d.get("pedido"), d.get("resultado"))

    return _contas(chamada)


@app.route("/contas/reservas/<reserva>/entregar", methods=["POST"])
def contas_entregar(reserva: str):
    return _contas(lambda g: g.entregar(reserva))


@app.route("/contas/reservas/<reserva>", methods=["DELETE"])
def contas_liberar(reserva: str):
    return _contas(lambda g: g.liberar(reserva))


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
body{{font-family:sans-serif;max-width:640px;margin:40px auto;padding:0 16px}}
label{{display:block;margin-top:14px;font-weight:bold}}
input,textarea{{width:100%;box-sizing:border-box;padding:6px;margin-top:4px}}
textarea{{height:110px;font-family:monospace;font-size:12px}}
button{{margin-top:16px;padding:8px 26px;font-size:15px;cursor:pointer}}
.warn{{color:#c0392b;font-weight:bold;margin:10px 0}}
.msg{{color:#27ae60;font-weight:bold;margin:6px 0}}
.err{{color:#c0392b;font-weight:bold;margin:6px 0}}
.neu{{color:#666;margin:6px 0}}
.status{{margin-top:20px;padding:12px;background:#f5f5f5;white-space:pre-wrap;
         font-family:monospace;font-size:11px;border-radius:4px}}
ol{{margin:10px 0 16px 20px;padding:0;line-height:1.7}}
</style>
</head>
<body>
<h2>Semeadura de Sessão SIAA</h2>
{aviso_token}
<ol>
  <li>No SIAA, acesse a tela <strong>Acadêmico</strong> e a tela <strong>Tesouraria/Financeiro</strong>.</li>
  <li>Em cada tela: pressione <kbd>F12</kbd> → aba <strong>Network</strong>.</li>
  <li>Clique com o botão direito em qualquer requisição para <code>siaa.cruzeirodosul.edu.br</code>.</li>
  <li>Escolha <strong>Copiar → Copiar como cURL (bash)</strong> e cole na caixa correspondente abaixo.</li>
</ol>
<hr style="margin:20px 0">
<div>
  <label>Colar a saída do coletor (os dois módulos de uma vez)
    <textarea id="both" placeholder="===ACADEMICO===&#10;Cookie: JSESSIONID=ABC...&#10;&#10;===FINANCEIRO===&#10;Cookie: JSESSIONID=XYZ..."></textarea>
  </label>
  <button type="button" id="testarBoth">Testar os dois</button>
  <button type="button" id="semearBoth">Semear os dois</button>
</div>
<hr style="margin:20px 0">
<form id="form">
  <label>Token de autenticação
    <input type="password" id="tok" placeholder="SIAA_SESSION_TOKEN">
  </label>
  <label>Acadêmico — cole o "Copiar como cURL (bash)"
    <textarea id="ac" placeholder="curl 'https://siaa.cruzeirodosul.edu.br/...' -H 'cookie: JSESSIONID=...'"></textarea>
  </label>
  <label>Financeiro/Tesouraria — cole o "Copiar como cURL (bash)"
    <textarea id="fi" placeholder="curl 'https://siaa.cruzeirodosul.edu.br/...' -H 'cookie: JSESSIONID=...'"></textarea>
  </label>
  <button type="submit">Semear</button>
  <button type="button" id="testar">Testar (sem gravar)</button>
</form>
<div id="resultado"></div>
{status_block}
<script>
(function() {{
  const params = new URLSearchParams(location.search);
  const tokEl = document.getElementById('tok');
  tokEl.value = params.get('token') || localStorage.getItem('siaa_seed_token') || '';
}})();

async function _run(pathSuffix, emptyText, formatOk) {{
  const tok = document.getElementById('tok').value.trim();
  localStorage.setItem('siaa_seed_token', tok);
  const modules = [
    {{mod: 'academico',  el: document.getElementById('ac'),  label: 'Acadêmico'}},
    {{mod: 'financeiro', el: document.getElementById('fi'), label: 'Financeiro'}}
  ];
  const div = document.getElementById('resultado');
  div.innerHTML = '';
  for (const {{mod, el, label}} of modules) {{
    const cookie = el.value.trim();
    const line = document.createElement('div');
    if (!cookie) {{
      line.className = 'neu';
      line.textContent = label + ': ' + emptyText;
      div.appendChild(line);
      continue;
    }}
    try {{
      const r = await fetch('/session/' + mod + pathSuffix + '?token=' + encodeURIComponent(tok), {{
        method: 'POST',
        headers: {{'Content-Type': 'application/json'}},
        body: JSON.stringify({{cookie}})
      }});
      const data = await r.json().catch(() => ({{}}));
      if (r.ok) {{
        const res = formatOk(data, label);
        line.className = res.cls;
        line.textContent = res.text;
      }} else {{
        line.className = 'err';
        line.textContent = label + ': erro: ' + (data.error || r.status);
      }}
    }} catch (err) {{
      line.className = 'err';
      line.textContent = label + ': erro de rede: ' + err.message;
    }}
    div.appendChild(line);
  }}
}}

function parseBoth() {{
  const text = document.getElementById('both').value;
  const acRe = /===\s*ACADEMICO\s*===/i;
  const fiRe = /===\s*FINANCEIRO\s*===/i;
  const acMatch = acRe.exec(text);
  const fiMatch = fiRe.exec(text);
  let academico = '';
  let financeiro = '';
  if (acMatch && fiMatch) {{
    academico = text.slice(acMatch.index + acMatch[0].length, fiMatch.index).trim();
    financeiro = text.slice(fiMatch.index + fiMatch[0].length).trim();
  }} else if (acMatch) {{
    academico = text.slice(acMatch.index + acMatch[0].length).trim();
  }} else if (fiMatch) {{
    financeiro = text.slice(fiMatch.index + fiMatch[0].length).trim();
  }}
  return {{academico, financeiro}};
}}

async function _runBoth(pathSuffix, emptyText, formatOk) {{
  const tok = document.getElementById('tok').value.trim();
  localStorage.setItem('siaa_seed_token', tok);
  const parsed = parseBoth();
  const modules = [
    {{mod: 'academico',  cookie: parsed.academico,  label: 'Acadêmico'}},
    {{mod: 'financeiro', cookie: parsed.financeiro, label: 'Financeiro'}}
  ];
  const div = document.getElementById('resultado');
  div.innerHTML = '';
  for (const {{mod, cookie, label}} of modules) {{
    const line = document.createElement('div');
    if (!cookie) {{
      line.className = 'neu';
      line.textContent = label + ': ' + emptyText;
      div.appendChild(line);
      continue;
    }}
    try {{
      const r = await fetch('/session/' + mod + pathSuffix + '?token=' + encodeURIComponent(tok), {{
        method: 'POST',
        headers: {{'Content-Type': 'application/json'}},
        body: JSON.stringify({{cookie}})
      }});
      const data = await r.json().catch(() => ({{}}));
      if (r.ok) {{
        const res = formatOk(data, label);
        line.className = res.cls;
        line.textContent = res.text;
      }} else {{
        line.className = 'err';
        line.textContent = label + ': erro: ' + (data.error || r.status);
      }}
    }} catch (err) {{
      line.className = 'err';
      line.textContent = label + ': erro de rede: ' + err.message;
    }}
    div.appendChild(line);
  }}
}}

document.getElementById('semearBoth').addEventListener('click', async function() {{
  await _runBoth('', '(vazio, não enviado)', function(data, label) {{
    return {{cls: 'msg', text: label + ': salvo (' + data.length + ' chars)'}};
  }});
}});

document.getElementById('testarBoth').addEventListener('click', async function() {{
  await _runBoth('/test', '(vazio, não testado)', function(data, label) {{
    return {{
      cls: data.alive ? 'msg' : 'err',
      text: label + ': ' + (data.alive ? 'VIVO' : 'MORTO') + ' (HTTP ' + data.status + ')'
    }};
  }});
}});

document.getElementById('form').addEventListener('submit', async function(e) {{
  e.preventDefault();
  await _run('', '(vazio, não enviado)', function(data, label) {{
    return {{cls: 'msg', text: label + ': salvo (' + data.length + ' chars)'}};
  }});
}});

document.getElementById('testar').addEventListener('click', async function() {{
  await _run('/test', '(vazio, não testado)', function(data, label) {{
    return {{
      cls: data.alive ? 'msg' : 'err',
      text: label + ': ' + (data.alive ? 'VIVO' : 'MORTO') + ' (HTTP ' + data.status + ')'
    }};
  }});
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
    session_store.require_session_auth()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "5056"))
    app.run(host=host, port=port)


if __name__ == "__main__":
    main()
