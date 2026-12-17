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
- O estado (última classe e falha aberta) persiste em ``.classificacao_quedas.json`` na pasta dos
  cookies, com sal próprio; ilegível ou ausente → começa vazio e nada é atribuído.
- Continuidade: observação com horário anterior à última é ignorada; JSESSIONID diferente sozinho
  não prova intervenção (o servidor pode reemitir) → ``indeterminado``.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path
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

# Fase 0 (17/12/2026, JSESSIONID dos 302): atributos dos Set-Cookie numa resposta 3xx, só em classes.
# Nunca o valor, o domínio literal, a URL ou a data. Responde se o cookie emitido no 302 é do caminho
# do módulo, de sessão ou persistente, e se o redirect é uma página final (no-store) ou um passo.
SC_FAMILIAS = ("jsessionid", "afinidade", "f5_ts", "f5_outro", "oidc", "outro")
SC_JS_PATHS = ("mesmo_modulo", "outro_modulo", "raiz", "siaa_outro", "sem_path", "ausente", "indeterminado")
SC_JS_VALIDADES = ("sessao", "persistente", "removido", "ausente", "indeterminado")
SC_JS_FLAGS = ("secure_httponly", "secure", "httponly", "nenhuma", "ausente", "indeterminado")
LOCATION_FORMAS = ("relativa", "absoluta")
_SC_SEPARADOR = re.compile(r",(?=\s*[A-Za-z0-9_.\-]+=)")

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


def _set_cookie_brutos(headers) -> list[str] | None:
    """Linhas Set-Cookie inteiras; None se não der para ler com segurança."""
    get_all = getattr(headers, "get_all", None) or getattr(headers, "getlist", None)
    if callable(get_all):
        brutos = list(get_all("Set-Cookie") or [])
    elif hasattr(headers, "get"):
        unico = headers.get("Set-Cookie") or headers.get("set-cookie")
        # Vários Set-Cookie juntados por vírgula: separa só antes de "nome=" (Expires tem "Thu, 01").
        brutos = _SC_SEPARADOR.split(unico) if unico else []
    else:
        return None
    if not all(isinstance(b, str) for b in brutos):
        return None
    return brutos


def _familia_cookie(nome: str) -> str:
    n = nome.strip().lower()
    if n == "jsessionid":
        return "jsessionid"
    if n == "ingresscookie":
        return "afinidade"
    if re.match(r"^ts[0-9a-f]{6,}", n):
        return "f5_ts"
    if n.startswith(("f5", "mrhsession", "lastmrh", "bigipserver")):
        return "f5_outro"
    if n.startswith(("msal", "openidconnect", ".aspnet")):
        return "oidc"
    return "outro"


def _atributos(linha: str) -> tuple[str, dict[str, str]]:
    partes = linha.split(";")
    nome = partes[0].partition("=")[0].strip()
    attrs = {}
    for parte in partes[1:]:
        chave, _, valor = parte.partition("=")
        attrs[chave.strip().lower()] = valor.strip()
    return nome, attrs


def _validade(attrs: dict[str, str]) -> str:
    if "max-age" in attrs:
        try:
            return "removido" if int(attrs["max-age"]) <= 0 else "persistente"
        except ValueError:
            return "indeterminado"
    if "expires" in attrs:
        return "removido" if "1970" in attrs["expires"] else "persistente"
    return "sessao"


def sinais_set_cookie(status, headers, module: str | None = None) -> dict:
    """Fase 0: classes dos Set-Cookie e do redirect de uma resposta 3xx. Vazio fora de 3xx."""
    if not (isinstance(status, int) and 300 <= status < 400):
        return {}
    headers = headers if headers is not None else {}
    sinais: dict = {}
    alvo = (_alvo(status, headers, "") or "").strip()
    if alvo:
        sinais["location_forma"] = "absoluta" if urlsplit(alvo).scheme else "relativa"
    cache = (headers.get("Cache-Control") or headers.get("cache-control") or "") if hasattr(headers, "get") else ""
    sinais["no_store"] = "no-store" in str(cache).lower()
    brutos = _set_cookie_brutos(headers)
    if brutos is None:
        sinais.update(sc_familias=None, sc_js_path="indeterminado", sc_js_validade="indeterminado",
                      sc_js_flags="indeterminado")
        return sinais
    lidos = [_atributos(b) for b in brutos if "=" in b.split(";", 1)[0]]
    sinais["sc_familias"] = sorted({_familia_cookie(n) for n, _ in lidos})
    js = [a for n, a in lidos if n.strip().lower() == "jsessionid"]
    if not js:
        sinais.update(sc_js_path="ausente", sc_js_validade="ausente", sc_js_flags="ausente")
    elif len(js) > 1:
        sinais.update(sc_js_path="indeterminado", sc_js_validade="indeterminado", sc_js_flags="indeterminado")
    else:
        attrs = js[0]
        if "path" not in attrs:
            sinais["sc_js_path"] = "sem_path"
        else:
            caminho = attrs["path"] or "/"
            # Path de cookie costuma vir sem barra final ("/siaa_academico"); os prefixos têm barra.
            sinais["sc_js_path"] = _classe_caminho(urlsplit(caminho if caminho.endswith("/") else caminho + "/"),
                                                   module)
        sinais["sc_js_validade"] = _validade(attrs)
        secure, httponly = "secure" in attrs, "httponly" in attrs
        sinais["sc_js_flags"] = ("secure_httponly" if secure and httponly else "secure" if secure
                                 else "httponly" if httponly else "nenhuma")
    return sinais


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
    """Quantas execuções do executor começaram entre ``inicio`` e ``fim`` (ou estavam em curso no
    início). Lê só ``renovacao_execucoes.jsonl``. ``None`` (vira indeterminado) se não der para ler
    ou se o arquivo não cobre o intervalo (registro mais antigo depois de ``inicio``: o arquivo é
    cortado nas últimas linhas)."""
    from src import renovacao

    try:
        ultimas: dict[str, dict] = {}
        mais_antigo = None
        with open(renovacao.execucoes_path(), encoding="utf-8") as f:
            for linha in f:
                if linha.strip():
                    x = json.loads(linha)
                    if isinstance(x, dict) and x.get("id"):
                        ultimas[x["id"]] = x
                        t = _quando(x.get("criada_em") or x.get("inicio") or x.get("registrado_em"))
                        if t is not None and (mais_antigo is None or t < mais_antigo):
                            mais_antigo = t
        if mais_antigo is not None and mais_antigo > inicio:
            return None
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


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def estado_path() -> Path:
    from src import session_store

    return Path(session_store.COOKIES_DIR) / ".classificacao_quedas.json"


_ESTADO_VERSAO = 1
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


_AVISADOS: set[str] = set()


def _avisar(etapa: str, exc: BaseException) -> None:
    """Registro sanitizado (etapa + tipo da exceção, nunca a mensagem nem o caminho), uma vez por etapa."""
    if etapa in _AVISADOS:
        return
    _AVISADOS.add(etapa)
    try:
        import logging

        logging.getLogger("classificacao_quedas").warning(
            "estado de diagnostico indisponivel etapa=%s erro=%s (seguindo em memoria)", etapa, type(exc).__name__)
    except Exception:  # noqa: BLE001
        pass


class Rastreador:
    """X2: por módulo, a última classe observada e a falha aberta.

    O estado sobrevive a reinício num arquivo próprio (``estado_path``), na mesma pasta protegida dos
    cookies, gravado só quando muda (abertura/fecho de queda ou troca de classe) e sem nunca
    interferir no keepalive: erro de leitura começa vazio, erro de gravação é ignorado. O arquivo não
    tem valor de cookie nem hash direto: JSESSIONID e versão entram com um sal aleatório do próprio
    arquivo, só comparáveis entre si.
    """

    def __init__(self, execucoes=execucoes_entre, caminho=None) -> None:
        self._execucoes = execucoes
        self._caminho = caminho  # None: estado_path() a cada uso; False: só memória
        self._ultimo: dict[str, dict] = {}
        self._queda: dict[str, dict] = {}
        self._sal = secrets.token_hex(16)
        self._carregar()

    # --- persistência (passiva) ------------------------------------------------------------
    def _path(self):
        if self._caminho is False:
            return None
        return Path(self._caminho) if self._caminho else estado_path()

    def _carregar(self) -> None:
        try:
            p = self._path()
            if p is None or not p.exists():
                return
            d = json.loads(p.read_text(encoding="utf-8"))
            if not isinstance(d, dict) or d.get("versao") != _ESTADO_VERSAO or not re.match(r"^[0-9a-f]{32}$", str(d.get("sal"))):
                return
            sal = d["sal"]
            ultimo, queda = {}, {}
            for m, v in (d.get("modulos") or {}).items():
                if not isinstance(v, dict):
                    continue
                u = v.get("ultimo") or {}
                if u.get("classe") in CLASSES_FALHA + ("disponivel",) and _quando(u.get("em")):
                    ultimo[m] = {"classe": u["classe"], "em": _quando(u["em"])}
                q = v.get("queda")
                if isinstance(q, dict) and _quando(q.get("em")):
                    queda[m] = {"em": _quando(q["em"]), "identidade": self._identidade_valida(q.get("identidade")),
                                "restaurada": True}
            self._sal, self._ultimo, self._queda = sal, ultimo, queda
        except Exception as exc:  # noqa: BLE001 - estado ilegível: começa vazio (sem atribuição)
            self._ultimo, self._queda = {}, {}
            _avisar("leitura", exc)

    @staticmethod
    def _identidade_valida(idt) -> dict | None:
        if not isinstance(idt, dict):
            return None
        out = {}
        for chave in ("jsid", "versao"):
            out[chave] = idt.get(chave) if isinstance(idt.get(chave), str) and _HEX64.match(idt.get(chave)) else None
        pub = idt.get("publicacao_id")
        out["publicacao_id"] = pub if isinstance(pub, str) and re.match(r"^[0-9a-f]{32}$", pub) else None
        out["origem"] = idt.get("origem") if idt.get("origem") in ("publicacao", "sonda", "manual") else None
        return out

    def _gravar(self) -> None:
        try:
            p = self._path()
            if p is None:
                return
            mods = {}
            for m in set(self._ultimo) | set(self._queda):
                v = {}
                if m in self._ultimo:
                    v["ultimo"] = {"classe": self._ultimo[m]["classe"], "em": _iso(self._ultimo[m]["em"])}
                if m in self._queda:
                    q = self._queda[m]
                    v["queda"] = {"em": _iso(q["em"]), "identidade": q.get("identidade")}
                mods[m] = v
            tmp = p.with_name(p.name + ".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"versao": _ESTADO_VERSAO, "sal": self._sal, "modulos": mods}, f)
            os.replace(tmp, p)
        except Exception as exc:  # noqa: BLE001 - gravação é só diagnóstico
            _avisar("persistencia", exc)

    def _selar(self, identidade: dict | None) -> dict | None:
        """Identidade comparável e gravável: hashes com o sal do arquivo, nunca o hash direto."""
        if not identidade:
            return None
        def h(v):
            return hashlib.sha256((self._sal + v).encode()).hexdigest() if isinstance(v, str) and v else None
        return {"jsid": h(identidade.get("jsid")), "versao": h(identidade.get("versao")),
                "publicacao_id": identidade.get("publicacao_id"), "origem": identidade.get("origem")}

    # --- observação --------------------------------------------------------------------------
    def observar(self, module: str, classe: str, em: datetime, identidade: dict | None, campos: dict) -> dict:
        """Campos extras do evento deste resultado (vazio na maioria dos ciclos)."""
        if classe != "disponivel" and classe not in CLASSES_FALHA:
            return {}
        extra: dict = {}
        anterior = self._ultimo.get(module)
        mudou = anterior is None or anterior["classe"] != classe
        if anterior is not None and em < anterior["em"]:
            # Relógio para trás ou evento fora de ordem: não abre, não fecha e não atribui nada.
            return {}
        if classe == "disponivel":
            queda = self._queda.pop(module, None)
            if queda is not None:
                mudou = True
                if em < queda["em"]:
                    extra["retorno"] = "indeterminado"
                else:
                    extra["retorno"] = self._retorno(queda, em, self._selar(identidade))
                    extra["queda_s"] = int((em - queda["em"]).total_seconds())
        elif anterior is not None and anterior["classe"] == "disponivel" and module not in self._queda:
            self._queda[module] = {"em": em, "identidade": self._selar(identidade)}
            extra["queda_sinal"] = _sinal_da_queda(classe, campos)
            mudou = True
        self._ultimo[module] = {"classe": classe, "em": em}
        if mudou:
            self._gravar()
        return extra

    def _retorno(self, queda: dict, em: datetime, agora: dict | None) -> str:
        """Compara a versão sondada na queda com a do retorno. Só atribui com evidência:
        - ``publicacao``: outra publicação (``publicacao_id`` válido e diferente);
        - ``intervencao_externa``: escrita manual DEPOIS da queda (origem passou a ``manual``, ou já
          era manual e a versão mudou). Escrita manual anterior à queda não conta;
        - ``mesma_sessao`` / ``mesma_sessao_com_execucao``: mesmo vínculo, sem escrita manual nova e
          mesmo JSESSIONID;
        - todo o resto (inclusive JSESSIONID diferente sem outra evidência, que o próprio servidor pode
          reemitir) → ``indeterminado``."""
        antes = queda.get("identidade")
        if not antes or not agora:
            return "indeterminado"
        pub_antes, pub_agora = antes.get("publicacao_id"), agora.get("publicacao_id")
        if pub_agora and pub_agora != pub_antes and agora.get("origem") in ("publicacao", "sonda"):
            return "publicacao"
        if agora.get("origem") == "manual":
            if antes.get("origem") != "manual":
                return "intervencao_externa"
            if antes.get("versao") and agora.get("versao") and antes["versao"] != agora["versao"]:
                return "intervencao_externa"
            if not antes.get("versao") or not agora.get("versao"):
                return "indeterminado"
        if pub_antes != pub_agora or antes.get("origem") is None or agora.get("origem") is None:
            return "indeterminado"
        jsid_antes, jsid_agora = antes.get("jsid"), agora.get("jsid")
        if not jsid_antes or not jsid_agora or jsid_antes != jsid_agora:
            return "indeterminado"
        n = self._execucoes(queda["em"], em)
        if n is None:
            return "indeterminado"
        return "mesma_sessao_com_execucao" if n else "mesma_sessao"


def identidade_da_versao(module: str, conteudo: str) -> dict | None:
    """Identidade da versão sondada (em memória): hash do JSESSIONID, hash da versão e vínculo da
    publicação. O Rastreador só guarda essa identidade com sal; nunca vai para evento ou log."""
    from src import session_store

    try:
        atual, meta = session_store.read_module_state(module)
        if not conteudo or atual.strip() != conteudo.strip():
            return None  # publicação no meio: a identidade não é a da versão sondada
        return {"jsid": session_store.hash_jsessionid(conteudo) or None,
                "versao": session_store.hash_cookie(conteudo),
                "publicacao_id": meta.get("publicacao_id"), "origem": meta.get("origem")}
    except Exception:  # noqa: BLE001
        return None
