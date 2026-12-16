"""Classificação passiva das quedas e dos retornos do keepalive (X1 e X2, 16/12/2026).

Contexto: desde 01/12 o Acadêmico alterna 302 e 200 com o MESMO cookie (01/12 14:06→14:13,
14:35→14:41, 18:17→18:44; 09/12 18:13→18:18), sem publicação e sem execução no intervalo. Para o
keepalive esses 302 eram "sessão expirada", mas a sessão continuava existindo no servidor. Este
módulo separa os sinais sem atribuir causa quando o servidor não dá evidência suficiente.

Regras invioláveis:
- só lê o que já foi recebido (resposta do ping/GET) e arquivos locais; **nenhuma requisição**;
- nunca guarda URL, query, corpo, valor de cookie ou identificador; o hash do JSESSIONID só é
  comparado em memória e nunca vai para evento, log ou arquivo;
- não muda classe, motivo, pausa, espaçamento, gravação de cookie nem a evidência da renovação:
  só acrescenta campos ao evento;
- sem sinal suficiente → ``indeterminado``.

X1 — sinais de cada resposta (``sinais_resposta``):
- ``marca``: onde apareceu a evidência de autenticação — ``caminho`` (host ou caminho do destino),
  ``query`` (query ou fragmento do destino), ``corpo`` (corpo da resposta) ou ``nenhuma``;
- ``familia``: qual evidência — ``entra``, ``apm``, ``acesso_negado``, ``login_siaa``,
  ``texto_sessao`` ou ``nenhuma``;
- ``caminho``: classe do caminho do destino — ``mesmo_modulo``, ``outro_modulo``, ``raiz``,
  ``siaa_outro`` ou ``externo`` (``None`` sem destino);
- ``vs_formato`` (só no ping 200): ViewState no formato de estado no servidor (``servidor``),
  outro (``cliente``) ou ``ausente``.

X2 — transições por módulo (``Rastreador``):
- na primeira falha depois de um ``disponivel``: ``queda_sinal`` = ``aplicacao_indisponivel``
  (5xx, rede, timeout), ``autenticacao_externa`` (Entra ou APM), ``acesso_negado``,
  ``login_siaa`` (marca de login no próprio SIAA) ou ``indeterminado``;
- no primeiro ``disponivel`` depois dessa falha: ``retorno`` =
  ``mesma_sessao`` (mesmo JSESSIONID, mesma publicação, nenhuma execução no intervalo: a sessão
  estava **temporariamente indisponível**, não expirada), ``mesma_sessao_com_execucao`` (idem, mas
  houve execução do executor no intervalo), ``publicacao`` (outra publicação),
  ``intervencao_externa`` (semeadura manual ou cookie trocado sem publicação) ou ``indeterminado``;
  mais ``queda_s`` (segundos entre a falha e o retorno).
- Depois de um reinício do keepalive não há falha aberta conhecida: nada é atribuído.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

MARCAS = ("caminho", "query", "corpo", "nenhuma")
FAMILIAS = ("entra", "apm", "acesso_negado", "login_siaa", "texto_sessao", "nenhuma")
CAMINHOS = ("mesmo_modulo", "outro_modulo", "raiz", "siaa_outro", "externo")
VS_FORMATOS = ("servidor", "cliente", "ausente")
QUEDA_SINAIS = ("aplicacao_indisponivel", "autenticacao_externa", "acesso_negado", "login_siaa", "indeterminado")
RETORNOS = ("mesma_sessao", "mesma_sessao_com_execucao", "publicacao", "intervencao_externa", "indeterminado")

# Classes que abrem uma falha depois de "disponivel". ``visao_expirada`` não entra: a visão é refeita
# no mesmo ciclo. Adiados (pausa, agenda) não são observações e não passam por aqui.
CLASSES_FALHA = ("sessao_expirada", "indisponivel_siaa", "http_403", "inconclusivo", "falha")

_CORPO_MAX = 20000
_VS_SERVIDOR_RE = re.compile(r"^-?\d+:-?\d+$")


def _familia(texto: str) -> str | None:
    """Família da evidência num trecho já em minúsculas. Ordem: do mais externo ao mais interno."""
    from src import session_jsf as jsf

    if not texto:
        return None
    if "login.microsoftonline" in texto or "login.microsoft.com" in texto:
        return "entra"
    if any(m in texto for m in ("my.policy", "/my.logon", "/vdesk", "my.logout")):
        return "apm"
    if any(m in texto for m in jsf._ACESSO_NEGADO):
        return "acesso_negado"
    if any(m in texto for m in ("j_username", "j_password", "j_security_check")):
        return "login_siaa"
    if any(frase in texto for frase in jsf._LOGIN_TEXTO):
        return "texto_sessao"
    return None


def _alvo(status, headers, body: str) -> str:
    from src import session_jsf as jsf

    if isinstance(status, int) and 300 <= status < 400 and hasattr(headers, "get"):
        return headers.get("Location") or headers.get("location") or ""
    if isinstance(body, str) and "<partial-response" in body[:2000].lower():
        achado = jsf._REDIRECT_RE.search(body)
        return achado.group(1) if achado else ""
    return ""


def _classe_caminho(partes, module: str | None) -> str:
    from src import session_jsf as jsf

    host = (partes.hostname or "").lower()
    if host and "cruzeirodosul" not in host:
        return "externo"
    caminho = (partes.path or "").lower()
    if caminho in ("", "/"):
        return "raiz"
    proprio = jsf.PREFIXOS.get(module or "")
    if proprio and caminho.startswith(proprio):
        return "mesmo_modulo"
    if any(caminho.startswith(p) for m, p in jsf.PREFIXOS.items() if m != module):
        return "outro_modulo"
    return "siaa_outro"


def _vs_formato(body: str) -> str:
    from src import session_jsf as jsf

    for uid, conteudo in jsf._UPDATE_RE.findall(body or ""):
        if "javax.faces.viewstate" in uid.lower():
            valor = jsf._sem_cdata(conteudo).strip()
            if not valor:
                return "ausente"
            return "servidor" if _VS_SERVIDOR_RE.match(valor) else "cliente"
    return "ausente"


def sinais_resposta(status, headers, body: str = "", module: str | None = None, etapa: str = "get") -> dict:
    """X1: classes fixas da resposta. Nada da URL, da query ou do corpo sai daqui."""
    headers = headers if headers is not None else {}
    body = body if isinstance(body, str) else ""
    alvo = _alvo(status, headers, body).strip()
    marca, familia, caminho = "nenhuma", "nenhuma", None
    if alvo:
        partes = urlsplit(alvo)
        caminho = _classe_caminho(partes, module)
        no_caminho = _familia(f"{(partes.hostname or '').lower()} {(partes.path or '').lower()}")
        ultimo = (partes.path or "").lower().rsplit("/", 1)[-1]
        if no_caminho is None and "login" in ultimo:
            no_caminho = "login_siaa"
        na_query = _familia(f"{partes.query} {partes.fragment}".lower())
        if no_caminho:
            marca, familia = "caminho", no_caminho
        elif na_query:
            marca, familia = "query", na_query
    if marca == "nenhuma":
        no_corpo = _familia(body[:_CORPO_MAX].lower())
        if no_corpo:
            marca, familia = "corpo", no_corpo
    sinais = {"marca": marca, "familia": familia, "caminho": caminho}
    if etapa == "ping" and status == 200 and "<partial-response" in body[:2000].lower() and not alvo:
        sinais["vs_formato"] = _vs_formato(body)
    return sinais


def _sinal_da_queda(classe: str, campos: dict) -> str:
    """Sinal na abertura da falha, só pelo que as respostas mostraram."""
    if classe == "indisponivel_siaa":
        return "aplicacao_indisponivel"
    destinos = {campos.get("ping_destino"), campos.get("get_destino")}
    familias = {campos.get("ping_familia"), campos.get("get_familia")}
    if destinos & {"entra", "apm"} or familias & {"entra", "apm"}:
        return "autenticacao_externa"
    if "acesso_negado" in familias:
        return "acesso_negado"
    if classe == "sessao_expirada" and ("siaa_login" in destinos or familias & {"login_siaa", "texto_sessao"}):
        return "login_siaa"
    return "indeterminado"


def execucoes_entre(inicio: datetime, fim: datetime) -> int | None:
    """Quantas execuções do executor COMEÇARAM entre ``inicio`` e ``fim`` (ou estavam em curso no
    início). Lê só ``renovacao_execucoes.jsonl``; ``None`` se não der para ler (vira indeterminado)."""
    from src import renovacao

    try:
        ultimas: dict[str, dict] = {}
        with open(renovacao.execucoes_path(), encoding="utf-8") as f:
            for linha in f:
                if linha.strip():
                    x = json.loads(linha)
                    if isinstance(x, dict) and x.get("id"):
                        ultimas[x["id"]] = x
        total = 0
        for x in ultimas.values():
            ini = _quando(x.get("inicio") or x.get("criada_em"))
            if ini is None:
                continue
            fim_x = _quando(x.get("fim")) or fim
            if inicio <= ini <= fim or ini <= inicio <= fim_x:
                total += 1
        return total
    except Exception:  # noqa: BLE001 - leitura passiva; falha vira indeterminado
        return None


def _quando(valor) -> datetime | None:
    if not isinstance(valor, str) or not valor:
        return None
    try:
        t = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


class Rastreador:
    """X2: memória por módulo da última falha aberta. Só em memória; reinício zera (sem atribuição)."""

    def __init__(self, execucoes=execucoes_entre) -> None:
        self._execucoes = execucoes
        self._ultimo: dict[str, str] = {}
        self._queda: dict[str, dict] = {}

    def observar(self, module: str, classe: str, em: datetime, identidade: dict | None, campos: dict) -> dict:
        """Campos extras do evento deste resultado (vazio na maioria dos ciclos)."""
        extra: dict = {}
        anterior = self._ultimo.get(module)
        if classe == "disponivel":
            queda = self._queda.pop(module, None)
            if queda is not None:
                extra["retorno"] = self._retorno(queda, em, identidade)
                extra["queda_s"] = max(0, int((em - queda["em"]).total_seconds()))
        elif classe in CLASSES_FALHA and anterior == "disponivel" and module not in self._queda:
            self._queda[module] = {"em": em, "identidade": dict(identidade) if identidade else None}
            extra["queda_sinal"] = _sinal_da_queda(classe, campos)
        if classe == "disponivel" or classe in CLASSES_FALHA:
            self._ultimo[module] = classe
        return extra

    def _retorno(self, queda: dict, em: datetime, agora: dict | None) -> str:
        antes = queda.get("identidade")
        if not antes or not agora:
            return "indeterminado"
        if agora.get("origem") == "manual":
            return "intervencao_externa"
        pub_antes, pub_agora = antes.get("publicacao_id"), agora.get("publicacao_id")
        if pub_antes and pub_agora and pub_antes != pub_agora:
            return "publicacao"
        jsid_antes, jsid_agora = antes.get("jsid"), agora.get("jsid")
        if not jsid_antes or not jsid_agora or not pub_antes or not pub_agora:
            return "indeterminado"
        if jsid_antes != jsid_agora:
            return "intervencao_externa"  # cookie trocado sem publicação nova
        n = self._execucoes(queda["em"], em)
        if n is None:
            return "indeterminado"
        return "mesma_sessao_com_execucao" if n else "mesma_sessao"


def identidade_da_versao(module: str, conteudo: str) -> dict | None:
    """Identidade da versão sondada, só para comparação em memória: hash do JSESSIONID e vínculo da
    publicação. Nunca é gravada nem registrada."""
    from src import session_store

    try:
        atual, meta = session_store.read_module_state(module)
        if not conteudo or atual.strip() != conteudo.strip():
            return None  # publicação no meio: a identidade não é a da versão sondada
        return {"jsid": session_store.hash_jsessionid(conteudo) or None,
                "publicacao_id": meta.get("publicacao_id"), "origem": meta.get("origem")}
    except Exception:  # noqa: BLE001
        return None
