"""Renovador do executor Linux: puxa trabalho da session-api e roda a prova p10.

Contrato: docs/CONTRATO-RENOVACAO-SIAA.md (seção "Executor"), repositório da session-api.

- Só sobe com SIAA_RENOVACAO=1. Desligado por padrão.
- Só faz requisições de saída à URL de produção permitida (a mesma da publicação),
  com o token de /segredos/session_token. Nenhuma outra URL é aceita.
- A cada ~30 s: testa a trava `prova.lock` sem segurá-la e chama `sondar`. Só com
  `acao=renovar` roda `python -m canvas_remote.prova_sessao 480` com publicação ligada
  apenas no ambiente do processo filho.
- Nunca repete a prova sozinho, nunca reenvia POST de publicação, senha ou TOTP.
- Execução aberta encontrada ao subir não é reexecutada: vira `interrompida`.
- Logs e requisições só carregam valores de listas fixas, ids `rn-<hex>`, códigos HTTP e
  nomes de tipo de exceção. Nunca token, cookie, URL ou mensagem de exceção.
"""

from __future__ import annotations

import json
import os
import queue
import re
import secrets
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

MODULOS = ("academico", "financeiro", "inscricoes")
# Sempre relatados no `concluir` (como antes). Inscrições só vai quando a API a pediu: a API
# anterior recusa o nome no relato.
MODULOS_SEMPRE = ("academico", "financeiro")
PRAZO_PROVA_S = 480
# A API declara `interrompida` (prazo_excedido) em atribuição + 600 s. O prazo duro local
# (480 + 30 = 510 s, contado desde o recebimento de `renovar`) mais o encerramento ordenado do
# filho (no máximo 8 + 4 + 2 = 14 s) e o `concluir` terminam antes disso (~525 s).
MARGEM_PRAZO_S = 30
# Configuração C (desligada por padrão; ver PRAZOS-C.md). Só vale quando ESTA opção está ligada
# E a API concedeu ``prazo_s=660`` na atribuição: um executor com prazo maior que o da API viraria
# ``interrompida`` com relato tardio. Qualquer outra combinação roda os prazos atuais (A).
PRAZOS_C_ENV = "SIAA_RENOVACAO_PRAZOS_C"
PRAZO_PROVA_C_S = 660
MARGEM_PRAZO_C_S = 60
LOGIN_C_S = "300"


@dataclass(frozen=True)
class Perfil:
    nome: str
    prova_s: int
    margem_s: int
    login_s: str | None  # repassado à prova em SIAA_PROVA_LOGIN_S (None = não repassa)


PERFIL_A = Perfil("A", PRAZO_PROVA_S, MARGEM_PRAZO_S, None)
PERFIL_C = Perfil("C", PRAZO_PROVA_C_S, MARGEM_PRAZO_C_S, LOGIN_C_S)


def prazos_c_ligados() -> bool:
    return os.environ.get(PRAZOS_C_ENV, "").strip() == "1"


def perfil_da_resposta(resposta: dict) -> Perfil:
    """C só com a opção ligada E ``prazo_s`` == 660 vindo da API (inteiro exato). Senão, A."""
    prazo = resposta.get("prazo_s") if isinstance(resposta, dict) else None
    if prazos_c_ligados() and type(prazo) is int and prazo == PRAZO_PROVA_C_S:
        return PERFIL_C
    return PERFIL_A


# Extensão F (desligada por padrão; linux/executor/EXTENSAO-VM.md). Só com esta opção ligada E a API
# tendo oferecido ``extensao_max_s`` nesta execução. Sem a oferta, ``extensao_s`` nunca é enviado
# (a API anterior responderia 400 e o heartbeat pararia de valer).
EXTENSAO_VM_ENV = "SIAA_RENOVACAO_EXTENSAO_VM"
EXTENSAO_VM_MAX_S = 240
_ENVS_EXTENSAO_FILHO = ("SIAA_PROVA_EXTENSAO_VM_MAX", "SIAA_PROVA_EXTENSAO_VM_ARQUIVO")


def extensao_da_resposta(resposta: dict) -> int | None:
    if os.environ.get(EXTENSAO_VM_ENV, "").strip() != "1" or not isinstance(resposta, dict):
        return None
    valor = resposta.get("extensao_max_s")
    if type(valor) is int and 0 < valor <= EXTENSAO_VM_MAX_S:
        return valor
    return None


INTERVALO_SONDAGEM_S = 30.0
HEARTBEAT_S = 20.0
TIMEOUT_HTTP = (3.0, 5.0)
# Encerramento do filho: SIGINT (KeyboardInterrupt, roda os finally da prova), SIGTERM, SIGKILL.
ESPERA_SIGINT_S = 8.0
ESPERA_SIGTERM_S = 4.0
ESPERA_SIGKILL_S = 2.0
# No SIGTERM do supervisor o orçamento é curto (RENOV_GRACE em lib_sessao.sh).
ESPERA_SIGINT_SAIDA_S = 2.0
ESPERA_SIGKILL_SAIDA_S = 1.0
LOGS_GUARDADOS = 30
# Ids já iniciados por este executor (persistidos): uma reentrega de `sondar` nunca roda duas vezes.
IDS_GUARDADOS = 200

ETAPAS = (
    "preparacao",
    "navegador",
    "login_local",
    "login_remoto",
    "credenciais_enviadas",
    "autenticado",
    "coleta_academico",
    "coleta_financeiro",
    "coleta_inscricoes",
    "publicacao",
    "finalizando",
)
ERROS = frozenset(
    {
        "prova_ja_ativa",
        "preparacao_recusada",
        "disponibilidade_bloqueia",
        "navegador_falhou",
        "canvas_indisponivel",
        "login_falhou",
        "mfa_herdado_ou_ambiguo",
        "conta_divergente",
        "autenticacao_recusada",
        "politica_inesperada",
        "coleta_falhou",
        "publicacao_incerta",
        "prazo_excedido",
        "saida_inesperada",
        "desconhecido",
        # Classes finas do contrato da API (#43). Só valem com a API nova; ver ``corpo_compativel``.
        "tela_desconhecida",
        "desafio_expirado",
        "transacao_invalida",
        "credencial_rejeitada",
        "conta_bloqueada",
        "codigo_rejeitado",
        "solicitacao_negada",
    }
)
# Classes novas -> equivalente aceito pela API anterior (mesma decisão: intervenção ou revisão).
ERRO_ANTERIOR = {
    "tela_desconhecida": "login_falhou",
    "desafio_expirado": "autenticacao_recusada",
    "transacao_invalida": "autenticacao_recusada",
    "credencial_rejeitada": "autenticacao_recusada",
    "conta_bloqueada": "autenticacao_recusada",
    "codigo_rejeitado": "autenticacao_recusada",
    "solicitacao_negada": "autenticacao_recusada",
}
CREDENCIAL_NA_ETAPA = ("nao", "sim", "desconhecido")
ESTADOS_CONCLUIR = frozenset({"concluida", "falhou", "incerta", "cancelada"})
_ID_EXECUCAO = re.compile(r"^rn-[0-9a-f]{6,64}$")
_ID_EXECUTOR = re.compile(r"^[0-9a-f]{32}$")


def _agora_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _log(mensagem: str) -> None:
    """Só texto montado aqui, de partes fixas. Nunca valores vindos de fora."""
    print(f"{_agora_iso()} renovador {mensagem}", flush=True)


def id_execucao_valido(valor) -> bool:
    return isinstance(valor, str) and _ID_EXECUCAO.match(valor) is not None


# ---------------------------------------------------------------------------------------
# Configuração


def url_api() -> str:
    """A mesma URL de produção permitida para a publicação. Conta adicional: só o destino próprio dela."""
    from canvas_remote import conta
    from canvas_remote.prova_sessao import (
        _URL_PRODUCAO_PUBLICACAO,
        urls_de_publicacao_permitidas,
    )

    if conta.adicional():
        destino = conta.destino_publicacao()
        if not destino:
            raise RuntimeError("destino da conta adicional ausente")
        return destino
    if _URL_PRODUCAO_PUBLICACAO not in urls_de_publicacao_permitidas():
        raise RuntimeError("url de producao recusada")
    return _URL_PRODUCAO_PUBLICACAO


def token_api() -> str:
    """Token do arquivo session_token no diretório de segredos (função existente)."""
    from canvas_remote.session_publish import _token_do_arquivo
    from secret_files import diretorio_segredos

    return _token_do_arquivo(diretorio_segredos())


def diretorio_renovacao() -> Path:
    from canvas_remote.trava_executor import diretorio_estado

    return diretorio_estado() / "renovacao"


def _sincronizar_diretorio(diretorio: Path) -> None:
    """Sem isto, uma queda do servidor pode desfazer o ``replace`` e a execução pareceria nunca iniciada."""
    if sys.platform == "win32":
        return
    fd = os.open(str(diretorio), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def gravar_atomico(caminho: Path, texto: str) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_name(f".{caminho.name}.{os.getpid()}.tmp")
    fd = os.open(str(tmp), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    try:
        os.write(fd, texto.encode("utf-8"))
        os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(tmp, caminho)
    _sincronizar_diretorio(caminho.parent)


def id_executor(diretorio: Path) -> str:
    """Id estável do executor, persistido no volume de estado."""
    caminho = diretorio / "executor_id"
    try:
        atual = caminho.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        atual = ""
    if _ID_EXECUTOR.match(atual):
        return atual
    novo = secrets.token_hex(16)
    gravar_atomico(caminho, novo + "\n")
    return novo


def ambiente_filho(base: dict[str, str] | None = None, perfil: "Perfil | None" = None) -> dict[str, str]:
    """Publicação ligada e URL de produção só no filho. O ambiente do pai não muda."""
    env = dict(os.environ if base is None else base)
    # O orçamento de login só chega à prova pelo perfil desta execução, nunca herdado do serviço.
    env.pop("SIAA_PROVA_LOGIN_S", None)
    for chave in _ENVS_EXTENSAO_FILHO:  # extensão só por esta execução, nunca herdada do serviço
        env.pop(chave, None)
    if perfil is not None and perfil.login_s is not None:
        env["SIAA_PROVA_LOGIN_S"] = perfil.login_s
    env["SIAA_SESSION_PUBLISH"] = "1"
    env["SIAA_SESSION_URL"] = url_api()
    # O token vem só do arquivo de segredos, lido pelo próprio filho.
    env.pop("SIAA_SESSION_TOKEN", None)
    env.pop("SIAA_RENOVACAO", None)
    for chave in ("SIAA_VEZ_HERDADA", "SIAA_VEZ_LIMITE", "SIAA_VEZ_PAI"):
        env.pop(chave, None)
    env["PYTHONUNBUFFERED"] = "1"
    return env


def trava_prova_livre() -> bool:
    """Testa `prova.lock` sem bloquear e solta na hora. Não segura a trava."""
    from canvas_remote.trava_executor import adquirir, caminho_prova, liberar

    try:
        fd = adquirir(caminho_prova(), "prova ja ativa")
    except RuntimeError:
        return False
    except OSError:
        return False
    liberar(fd)
    return True


# ---------------------------------------------------------------------------------------
# Cliente da session-api


class ApiRenovacao:
    """POSTs do executor. Devolve None em qualquer falha; registra só tipo e código HTTP."""

    def __init__(self, base: str, token: str, post: Callable | None = None, timeout=TIMEOUT_HTTP):
        self._base = base.rstrip("/")
        self._token = token
        self._post = post
        self._timeout = timeout

    def _enviar(self, rota: str, corpo: dict, nome: str):
        post = self._post
        if post is None:
            import requests

            post = requests.post
        try:
            resposta = post(
                self._base + rota,
                json=corpo,
                headers={"Authorization": f"Bearer {self._token}"},
                timeout=self._timeout,
                allow_redirects=False,
            )
        except Exception as exc:  # noqa: BLE001 - só o tipo é registrado
            _log(f"api {nome} falha={type(exc).__name__}")
            return None
        codigo = int(getattr(resposta, "status_code", 0) or 0)
        return codigo, resposta

    @staticmethod
    def _json(resposta) -> dict | None:
        try:
            corpo = resposta.json()
        except Exception:  # noqa: BLE001
            return None
        return corpo if isinstance(corpo, dict) else None

    def sondar(self, executor_id: str, trava_livre: bool) -> dict | None:
        r = self._enviar(
            "/renovacao/executor/sondar",
            {"executor_id": executor_id, "trava_livre": bool(trava_livre)},
            "sondar",
        )
        if r is None:
            return None
        codigo, resposta = r
        if codigo != 200:
            _log(f"api sondar http={codigo}")
            return None
        corpo = self._json(resposta)
        if corpo is None or corpo.get("acao") not in ("nenhuma", "renovar"):
            _log("api sondar resposta_incompativel")
            return None
        if corpo["acao"] == "renovar" and not id_execucao_valido(corpo.get("execucao_id")):
            _log("api sondar execucao_id_invalido")
            return None
        if corpo["acao"] == "renovar" and "modulos" in corpo and modulos_validos(corpo["modulos"]) is None:
            # Lista fora do contrato: não roda (nunca coleta além do pedido).
            _log("api sondar modulos_invalidos")
            return None
        return corpo

    def progresso(self, execucao_id: str, etapa: str) -> str:
        """`ok`, `encerrada` (409 execucao_encerrada ou 404 execucao_desconhecida: a API não
        tem mais esta execução ativa) ou `falha` (rede, 5xx, outro código: só registra)."""
        if etapa not in ETAPAS or not id_execucao_valido(execucao_id):
            return "falha"
        r = self._enviar(f"/renovacao/executor/{execucao_id}/progresso", {"etapa": etapa}, "progresso")
        if r is None:
            return "falha"
        codigo, resposta = r
        if 200 <= codigo < 300:
            return "ok"
        _log(f"api progresso http={codigo}")
        if codigo == 404:
            return "encerrada"
        if codigo == 409 and (self._json(resposta) or {}).get("error") == "execucao_encerrada":
            return "encerrada"
        return "falha"

    def progresso_extensao(self, execucao_id: str, etapa: str, extensao_s: int | None) -> tuple[str, int | None]:
        """Como ``progresso``, para execução com extensão oferecida. Devolve também o total que a
        API confirmou (``extensao_s`` da resposta) ou None quando não houve resposta legível."""
        if etapa not in ETAPAS or not id_execucao_valido(execucao_id):
            return "falha", None
        corpo: dict = {"etapa": etapa}
        if extensao_s is not None:
            corpo["extensao_s"] = int(extensao_s)
        r = self._enviar(f"/renovacao/executor/{execucao_id}/progresso", corpo, "progresso")
        if r is None:
            return "falha", None
        codigo, resposta = r
        if 200 <= codigo < 300:
            valor = (self._json(resposta) or {}).get("extensao_s")
            return "ok", (valor if type(valor) is int and 0 <= valor <= EXTENSAO_VM_MAX_S else None)
        _log(f"api progresso http={codigo}")
        if codigo == 404:
            return "encerrada", None
        if codigo == 409 and (self._json(resposta) or {}).get("error") == "execucao_encerrada":
            return "encerrada", None
        return "falha", None

    def _final(self, rota: str, corpo: dict, nome: str) -> str:
        """`ok`, `recusado` ou `tentar`.

        `recusado` = 4xx definitivo (409 execucao_encerrada/execucao_nao_atribuida, 404
        execucao_desconhecida, 400): repetir não muda nada. `tentar` = rede, 5xx (inclui 503
        estado_ilegivel), 401, 408, 429: o estado local fica até a API aceitar ou recusar de vez.
        """
        r = self._enviar(rota, corpo, nome)
        if r is None:
            return "tentar"
        codigo = r[0]
        if 200 <= codigo < 300:
            return "ok"
        _log(f"api {nome} http={codigo}")
        if 400 <= codigo < 500 and codigo not in (401, 408, 429):
            return "recusado"
        return "tentar"

    def concluir(self, execucao_id: str, corpo: dict) -> str:
        """Corpo do contrato novo; se a API (anterior ao #43) recusar com 400, reenvia uma vez
        no contrato anterior (sem ``evidencia``, classe nova trocada pela equivalente)."""
        rota = f"/renovacao/executor/{execucao_id}/concluir"
        r = self._enviar(rota, corpo, "concluir")
        if r is None:
            return "tentar"
        codigo = r[0]
        if 200 <= codigo < 300:
            return "ok"
        _log(f"api concluir http={codigo}")
        # Reenvio no contrato anterior SÓ com a incompatibilidade identificada (API anterior ao
        # #43 recusando o campo ``evidencia``). Outro 400 (erro de validação), timeout, rede ou
        # 5xx nunca são mascarados.
        erro = (self._json(r[1]) or {}).get("error")
        if codigo == 400 and erro == _INCOMPATIBILIDADE_CONTRATO and "evidencia" in corpo:
            _log("api concluir incompatibilidade de contrato; reenvio no contrato anterior")
            return self._final(rota, corpo_compativel(corpo), "concluir_anterior")
        if 400 <= codigo < 500 and codigo not in (401, 408, 429):
            return "recusado"
        return "tentar"

    def interrompida(self, execucao_id: str, motivo: str) -> str:
        if motivo not in ("reinicio_executor", "prazo_excedido"):
            raise ValueError("motivo fora da lista")
        return self._final(
            f"/renovacao/executor/{execucao_id}/interrompida", {"motivo": motivo}, "interrompida"
        )


# ---------------------------------------------------------------------------------------
# Leitura da saída da prova

_PREFIXO = re.compile(r"^(?:\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\s+)?(?:t=[\d.]+s\s+)?")
_CREDENCIAL = re.compile(
    r"^acao (?:senha|totp|entrar|entrar_preenchido)\b|^acao preencher senha|^acao clicar entrar no recurso"
)
# Intenção registrada antes de cada envio de credencial (instrumentação da prova).
_INTENCAO = re.compile(r"^intencao credencial\b")

# Classificação técnica das paradas do recurso (26/12/2026). Desligada por padrão.
# Com a opção ligada, uma desconexão do Windows App DEPOIS do login local comprovadamente concluído
# e ANTES de qualquer credencial do recurso ou do remoto deixa de ser ``login_falhou`` (que a API
# trata como autenticação em aberto e que bloqueia também a abertura seguinte) e vira
# ``canvas_indisponivel``, classe técnica que já existe no contrato. A evidência do contrato atual
# não muda (a credencial local está na etapa). Os campos ``autenticacao_local`` e ``falha_tecnica``
# só vão à API quando a própria atribuição os oferece (``classificacao_tecnica: true``): a API
# implantada recusa campo desconhecido com 400.
CLASSIFICACAO_TECNICA_ENV = "SIAA_RENOVACAO_CLASSIFICACAO_TECNICA"
FALHAS_TECNICAS = ("desconectado", "canvas_indisponivel", "vm_inicializando", "conectando")
_LOCAL_ENVIO = re.compile(r"^acao (?:senha|totp)\b")
_LOCAL_INTENCAO = re.compile(r"^intencao credencial (\w+) local$")


def classificacao_tecnica_ativa() -> bool:
    return os.environ.get(CLASSIFICACAO_TECNICA_ENV, "").strip() == "1"


def falha_tecnica_do_recurso(textos: list[str], paradas: list[str]) -> str | None:
    """Tipo de falha técnica do recurso, ou None. Exige TODAS as condições:

    - prova completa (``termino_execucao`` depois da parada) e instrumentada;
    - a primeira parada é uma das do recurso (desconexão, canvas, prazo de fase);
    - nenhuma linha de credencial ou intenção do recurso ou do remoto, nem leitura do Edge remoto,
      antes da parada;
    - toda intenção de credencial local seguida do próprio envio (``acao senha``/``acao totp``);
    - ``observado retorno ao windows app`` depois do último envio local e antes da parada.
    Recusa, incerteza, diálogo desconhecido e parada no login remoto ficam fora (None).
    """
    if not paradas:
        return None
    i_parada = next(i for i, t in enumerate(textos) if t.startswith("parado "))
    if not any(t.startswith(_INSTRUMENTADA) for t in textos):
        return None
    if not any(t.startswith("termino_execucao") for t in textos[i_parada:]):
        return None
    primeira = paradas[0]
    if primeira.startswith("desconectado"):
        tipo = "desconectado"
    elif primeira.startswith("canvas nao ficou pronto"):
        tipo = "canvas_indisponivel"
    elif primeira.startswith("tempo esgotado inicializando_vm"):
        tipo = "vm_inicializando"
    elif primeira.startswith(("tempo esgotado conectando", "tempo esgotado abrindo_porta")):
        tipo = "conectando"
    else:
        return None
    antes = textos[:i_parada]
    # Toda linha que vale progresso ``login_remoto`` ou posterior exclui a classe, mesmo sem leitura do Edge
    # remoto: o relato não pode ficar "antes do recurso" depois de o progresso passar dele.
    if any(t.startswith("observado remoto estado=")
           or _ORDEM_ETAPA.get(etapa_da_linha(t) or "", 0) >= _ORDEM_ETAPA["login_remoto"] for t in textos):
        return None
    ultimo_envio, pendente = None, None
    for i, t in enumerate(antes):
        m = _LOCAL_INTENCAO.match(t)
        if m:
            if pendente is not None:
                return None  # intenção sem envio antes de outra: incerta
            pendente = m.group(1)
            continue
        if _INTENCAO.match(t):
            return None  # intenção do recurso ou do remoto
        if _CREDENCIAL.match(t):
            if pendente is None or not _LOCAL_ENVIO.match(t) or not t.startswith(f"acao {pendente}"):
                return None  # envio fora de uma intenção local (recurso, entrar...)
            pendente, ultimo_envio = None, i
    if pendente is not None or ultimo_envio is None:
        return None
    retorno = next((i for i in range(ultimo_envio + 1, len(antes)) if antes[i] == "observado retorno ao windows app"), None)
    if retorno is None:
        return None
    # Novo pedido de login local depois do retorno: o aceite não está comprovado.
    if any(t.startswith(("observado local=", "observado autenticacao do windows app local")) for t in antes[retorno:]):
        return None
    return tipo

_INSTRUMENTADA = "instrumentacao credencial ativa"
# Extensão F: total absoluto comprovado pela prova; e a primeira credencial do RECURSO, depois da
# qual nenhum pedido de extensão vale (a local vem antes do recurso e não encerra a extensão).
_EXTENSAO_LINHA = re.compile(r"^observado extensao vm total=(\d{1,3})s$")
_CREDENCIAL_RECURSO = re.compile(
    r"^intencao credencial (?:senha|entrar) recurso\b|^acao preencher senha|^acao clicar entrar no recurso"
)
ETAPAS_EVIDENCIA = ("login_local", "login_remoto", "desconhecida")
# Única resposta que identifica a API anterior ao #43 (campo desconhecido no concluir).
_INCOMPATIBILIDADE_CONTRATO = "evidencia: campo nao permitido"
_COLETA = re.compile(
    r"^(academico|financeiro|inscricoes)(?: coleta [\d.]+s)? \| cookie=(\S+) \| http=(\S+) \| ([^|]+?) \| autenticado=(\S+)$"
)
_CONSULTA = re.compile(r"^(academico|financeiro|inscricoes) consulta buscar_\S+ .*\bhttp=200\b.*\blogin=nao\b")
_PUBLICACAO = re.compile(r"^publicacao (academico|financeiro|inscricoes) (\S+) http=\S+(.*)$")

_PREPARACAO = (
    "publicacao diferente de 0",
    "link ausente",
    "link invalido",
    "conta ausente",
    "cofre senha ausente",
    "cofre totp ausente",
    "configuracao de publicacao recusada",
    "ate ausente",
    "ate desconhecido",
)
_DISPONIBILIDADE = ("disponibilidade desconhecida", "pausa do siaa", "pausa controlada")
_NAVEGADOR = ("cdp indisponivel", "launcher do chrome falhou")

# Paradas do login (login_actions, local_microsoft, resource_connect), da mais específica para
# a mais geral. Todas viram `falhou`. Só frases específicas viram recusa: a palavra genérica
# ("incorreto") chega aqui como "recusa sem contexto" e fica como recusa genérica.
_PARADAS_LOGIN = (
    ("mfa_herdado_ou_ambiguo", ("tela antiga de inserir codigo", "tela antiga de mfa", "estado ambiguo")),
    ("conta_divergente",
     ("conta divergente", "outro endereco confirmado", "endereco em varios alvos", "conta esperada ausente")),
    ("conta_bloqueada", ("conta bloqueada",)),
    ("credencial_rejeitada", ("credencial rejeitada",)),
    ("codigo_rejeitado", ("erro de codigo",)),
    ("solicitacao_negada", ("solicitacao negada",)),
    ("desafio_expirado", ("desafio expirado", "transacao expirada")),
    ("transacao_invalida", ("transacao de autenticacao invalida",)),
    ("autenticacao_recusada", ("recusa sem contexto",)),
    ("politica_inesperada",
     ("aprovacao obrigatoria", "metodo local nao suportado", "tela de erro", "tela de recurso nao suportada")),
    # Sem confirmação do que aconteceu: tela não reconhecida (no início ou no meio do login).
    ("tela_desconhecida", ("estado nao suportado", "diagnostico ", "transicao nao ocorreu", "camada local ativa",
                           "windows_app estado")),
    # Tempo do login esgotado (timeout), distinto de tela desconhecida.
    ("prazo_excedido", ("tempo esgotado",)),
)
# Sinal (não parada) de transação de MFA herdada: a prova encontrou a tela depois da senha.
_SINAL_MFA_HERDADO = "senha desta sessao nao sera repetida"

_MAPA_PUBLICACAO = {
    "ok": "ok",
    "incerto": "incerto",
    "divergente": "divergente",
    "incompativel": "incompativel",
    "recusado": "nao_publicada",
    "nao_autorizado": "nao_publicada",
    "falha": "nao_publicada",
}


def _vinculo(status: str, resto: str) -> str | None:
    """Vínculo do contrato a partir da linha de publicação (linha_publicacao)."""
    if status == "ok":
        # Sem `vinculo=` a leitura de volta foi idêntica ao que este executor publicou.
        return "sonda_da_publicacao" if "vinculo=sonda_da_publicacao" in resto else "publicacao"
    if status == "divergente" and "motivo=substituida_por_outra_escrita" in resto:
        return "substituida"
    if status == "incerto" and "motivo=vinculo_indeterminado" in resto:
        return "indeterminado"
    return None


def limpar_linha(linha: str) -> str:
    return _PREFIXO.sub("", linha.strip())


def etapa_da_linha(linha: str) -> str | None:
    """Etapa do contrato que uma linha conhecida da prova indica. None se nenhuma."""
    texto = limpar_linha(linha)
    if _CREDENCIAL.match(texto) or _INTENCAO.match(texto):
        return "credenciais_enviadas"
    if texto == "abrindo chrome dedicado" or texto.startswith("chrome "):
        return "navegador"
    # `login remoto` é a marca da prova no início de login_actions.execute, que começa pela
    # autenticação local e pelo recurso do Windows App: por isso vale login_local.
    if texto == "login remoto" or texto == "autenticacao microsoft local" or texto.startswith("observado recurso"):
        return "login_local"
    if (
        texto.startswith("canvas remoto ja visivel")
        or texto.startswith("inicio captura canvas")
        or texto.startswith("acao clicar entrar com office365")
    ):
        return "login_remoto"
    if texto == "login concluido":
        return "autenticado"
    if texto.startswith("modulos solicitados "):
        # Renovação seletiva: o primeiro módulo pedido define a etapa de coleta inicial.
        primeiro = texto.split(" ", 2)[2]
        if primeiro.startswith("inscricoes"):
            return "coleta_inscricoes"
        return "coleta_financeiro" if primeiro.startswith("financeiro") else "coleta_academico"
    # "coleta e consultas" não define o módulo: a linha seguinte ("modulos solicitados …", que a
    # coleta sempre imprime) define. Antes ela virava "coleta do Acadêmico" mesmo só com Inscrições.
    if texto.startswith("confirmacao modulo=academico"):
        return "coleta_academico"
    if texto.startswith("confirmacao modulo=financeiro"):
        return "coleta_financeiro"
    if texto.startswith("confirmacao modulo=inscricoes"):
        return "coleta_inscricoes"
    if texto == "validacao":
        # Na renovação seletiva a linha "publicacao <m>" sai logo após cada módulo, antes da
        # coleta do próximo: só a fase final de validação marca a etapa de publicação.
        return "publicacao"
    return None


# Ordem de avanço do progresso. `credenciais_enviadas` tem a mesma ordem de `login_local`:
# no Linux a senha do recurso e o login Microsoft local enviam credencial antes do canvas
# remoto, e `login_remoto` ainda deve aparecer depois. Uma etapa nunca volta para trás.
_ORDEM_ETAPA = {
    "preparacao": 0,
    "navegador": 1,
    "login_local": 2,
    "credenciais_enviadas": 2,
    "login_remoto": 3,
    "autenticado": 4,
    "coleta_academico": 5,
    "coleta_financeiro": 6,
    "coleta_inscricoes": 7,
    "publicacao": 8,
    "finalizando": 9,
}


def etapa_avanca(atual: str, nova: str) -> bool:
    if nova == atual:
        return False
    if _ORDEM_ETAPA[nova] > _ORDEM_ETAPA[atual]:
        return True
    return nova == "credenciais_enviadas" and atual == "login_local"


def credenciais_na_linha(linha: str) -> bool:
    texto = limpar_linha(linha)
    return _CREDENCIAL.match(texto) is not None or _INTENCAO.match(texto) is not None


def _paradas(textos: Iterable[str]) -> list[str]:
    saida = []
    for texto in textos:
        if texto.startswith("parado "):
            motivo = texto[len("parado ") :]
            motivo = re.sub(r" acoes \d+$", "", motivo)
            saida.append(motivo)
    return saida


def _erro_de_login(textos: list[str], paradas: list[str]) -> str:
    alvo = " | ".join(paradas)
    for erro, chaves in _PARADAS_LOGIN:
        if any(chave in alvo for chave in chaves):
            return erro
    if any(_SINAL_MFA_HERDADO in t for t in textos):
        return "mfa_herdado_ou_ambiguo"
    return "login_falhou"


@dataclass
class Resultado:
    estado: str
    login: str
    modulos: dict
    erro: str | None
    credenciais_enviadas: bool
    duracao_ms: int = 0
    # Só o contrato: ``credencial_na_etapa`` (nao/sim/desconhecido). Nunca senha, código,
    # cookie ou token. A etapa afetada fica no log local (linha ``classificacao``).
    evidencia: dict | None = None
    etapa_afetada: str | None = None

    def corpo(self) -> dict:
        corpo = {
            "estado": self.estado,
            "login": self.login,
            "modulos": self.modulos,
            "erro": self.erro,
            "credenciais_enviadas": self.credenciais_enviadas,
            "duracao_ms": int(self.duracao_ms),
        }
        if self.evidencia is not None:
            corpo["evidencia"] = dict(self.evidencia)
        return corpo


def corpo_compativel(corpo: dict) -> dict:
    """O mesmo relato no contrato anterior da API (sem ``evidencia``; classes novas trocadas pela
    equivalente antiga). Usado só se a API recusar o corpo novo com 400."""
    antigo = {k: v for k, v in corpo.items() if k != "evidencia"}
    if antigo.get("erro") in ERRO_ANTERIOR:
        antigo["erro"] = ERRO_ANTERIOR[antigo["erro"]]
    return antigo


_REINICIO_LOCAL = "acao nova autenticacao apos desafio expirado"


def depois_do_reinicio(textos: list[str]) -> list[str]:
    """Linhas da transação que valeu. O desafio expirado sem credencial reabre o login uma vez: a
    parada anterior não encerrou a prova e não pode classificar as credenciais enviadas depois dela."""
    i = next((i for i in range(len(textos) - 1, -1, -1) if textos[i] == _REINICIO_LOCAL), None)
    return textos if i is None else [t for t in textos[:i] if t.startswith(_INSTRUMENTADA)] + textos[i:]


def evidencia_da_etapa(textos: list[str], rc: int | None, *, prazo_excedido: bool = False) -> tuple[dict, str]:
    """(evidência, etapa afetada) a partir das linhas da prova, sem presumir.

    Etapa afetada: ``login_remoto`` se a primeira parada veio depois da primeira leitura do Edge
    remoto; senão ``login_local`` (Microsoft local e recurso); sem parada, ``desconhecida``.

    - ``sim``: há linha de envio de credencial (``acao …``) na etapa até a parada.
    - ``desconhecido``: há intenção registrada (``intencao credencial …``) sem a linha de envio
      (interrupção entre o envio e o registro), ou a prova não tem a instrumentação, ou não
      terminou de forma completa (sem ``termino_execucao``, sem código de saída, prazo).
    - ``nao``: só com a instrumentação ativa, prova completa e nenhuma intenção nem envio na etapa.
      Ausência de linha, sozinha, nunca é "não enviada".
    """
    textos = depois_do_reinicio(textos)
    parada = next((i for i, t in enumerate(textos) if t.startswith("parado ")), None)
    remoto = next((i for i, t in enumerate(textos) if t.startswith("observado remoto estado=")), None)
    if parada is None:
        if remoto is None or "login concluido" in textos:
            return {"credencial_na_etapa": "desconhecido", "etapa": "desconhecida"}, "desconhecida"
        # Exceção durante o login remoto: a etapa é conhecida; "nao" nunca, porque a prova não terminou.
        enviou = any(_CREDENCIAL.match(t) for t in textos[remoto:])
        return {"credencial_na_etapa": "sim" if enviou else "desconhecido", "etapa": "login_remoto"}, "login_remoto"
    if remoto is not None and remoto < parada:
        inicio, etapa = remoto, "login_remoto"
    else:
        inicio, etapa = 0, "login_local"
    trecho = textos[inicio : parada + 1]
    if any(_CREDENCIAL.match(t) for t in trecho):
        valor = "sim"
    elif any(_INTENCAO.match(t) for t in trecho):
        valor = "desconhecido"
    else:
        instrumentada = any(t.startswith(_INSTRUMENTADA) for t in textos)
        completo = (
            rc is not None
            and not prazo_excedido
            and any(t.startswith("termino_execucao") for t in textos[parada:])
        )
        valor = "nao" if instrumentada and completo else "desconhecido"
        if any(_CREDENCIAL.match(t) or _INTENCAO.match(t) for t in textos[parada:]):
            valor = "sim"  # a primeira parada não encerrou a prova: credencial saiu depois dela
    return {"credencial_na_etapa": valor, "etapa": etapa}, etapa


# Impressão da tela da parada (dHash 64 bits do canvas classificado, sem conteúdo), para a API
# reconhecer duas falhas seguidas sobre a mesma tela sem progresso (14/12/2026: três automáticas
# sobre a mesma captura). Só é enviada com SIAA_EVIDENCIA_TELA=1: a API anterior recusa campos
# desconhecidos na evidência (400), então o executor só liga isto depois da API aceitar ``tela``.
_TELA_DHASH = re.compile(r"\btela_dhash=([0-9a-f]{16})\b")
EVIDENCIA_TELA_ENV = "SIAA_EVIDENCIA_TELA"


def tela_da_parada(textos: list[str]) -> str | None:
    """dHash da última linha ``diagnostico captura … tela_dhash=…`` antes da parada, ou None."""
    achado = None
    for t in textos:
        if t.startswith("parado "):
            break
        if t.startswith("diagnostico captura "):
            m = _TELA_DHASH.search(t)
            achado = m.group(1) if m else achado
    return achado


def etapa_interrompida(textos: list[str]) -> str | None:
    """Etapa da linha ``etapa_interrompida <etapa> …`` da coleta (a primeira), ou None."""
    for texto in textos:
        if texto.startswith("etapa_interrompida "):
            partes = texto.split()
            if len(partes) >= 2 and re.fullmatch(r"[a-z_]+", partes[1]):
                return partes[1]
    return None


def modulos_validos(valor) -> tuple[str, ...] | None:
    """Lista de módulos da atribuição (renovação seletiva), na ordem do fluxo; None se inválida."""
    if not isinstance(valor, list) or not valor or len(set(valor)) != len(valor):
        return None
    if any(m not in MODULOS for m in valor):
        return None
    return tuple(m for m in MODULOS if m in valor)


def resultado_da_prova(linhas: Iterable[str], rc: int | None, *, prazo_excedido: bool = False,
                       modulos: Iterable[str] | None = None, oferta_tecnica: bool = False) -> Resultado:
    """Traduz a saída da prova para o corpo de `concluir`. Puro: sem rede nem arquivo.

    ``modulos``: os solicitados (None = os dois). Só eles contam para `concluida`; os
    outros vão como `nao_executada` (a API os trata como não solicitados).
    """
    solicitados = tuple(m for m in MODULOS if (m in MODULOS_SEMPRE if modulos is None else m in set(modulos)))
    textos = [limpar_linha(l) for l in linhas if l and l.strip()]
    paradas = _paradas(textos)
    # Intenção conta como possível envio (conservador).
    credenciais = any(_CREDENCIAL.match(t) or _INTENCAO.match(t) for t in textos)
    login_iniciado = "login remoto" in textos
    login_ok = "login concluido" in textos
    fase_publicacao = "validacao" in textos
    sessao_expirada = "diagnostico sessao expirada" in textos

    coleta: dict[str, tuple[str, int | None]] = {}
    consulta: set[str] = set()
    publicacao: dict[str, tuple[str, str | None]] = {}
    for t in textos:
        m = _COLETA.match(t)
        if m:
            modulo, _cookie, http, _classe, autenticado = m.groups()
            codigo = int(http) if http.isdigit() else None
            estado_coleta = "ok" if autenticado == "sim" else "falhou"
            # A linha de validação repete a de coleta; uma falha nunca é apagada por repetição.
            if coleta.get(modulo, ("",))[0] != "falhou":
                coleta[modulo] = (estado_coleta, codigo)
            continue
        m = _CONSULTA.match(t)
        if m:
            consulta.add(m.group(1))
            continue
        m = _PUBLICACAO.match(t)
        if m:
            modulo, status, resto = m.groups()
            publicacao[modulo] = (_MAPA_PUBLICACAO.get(status, "incerto"), _vinculo(status, resto))

    esperados = set() if sessao_expirada else {m for m in consulta if coleta.get(m, ("",))[0] == "ok"}
    modulos: dict[str, dict] = {}
    for modulo in MODULOS:
        if modulo not in solicitados and modulo not in MODULOS_SEMPRE:
            continue  # Inscrições não pedida: fora do relato (a API anterior recusa o nome)
        if modulo not in solicitados:
            modulos[modulo] = {"coleta": "nao_executada", "http": None, "publicacao": "nao_executada",
                               "vinculo": None, "sessao_validada": None}
            continue
        estado_coleta, http = coleta.get(modulo, ("nao_executada", None))
        if modulo in publicacao:
            pub, vinculo = publicacao[modulo]
        elif modulo in esperados and fase_publicacao:
            # O POST pode ter saído sem a linha de resultado: não é possível afirmar nada.
            pub, vinculo = "incerto", None
        elif estado_coleta == "ok":
            pub, vinculo = "nao_publicada", None
        else:
            pub, vinculo = "nao_executada", None
        if estado_coleta == "nao_executada":
            validada = None
        else:
            validada = estado_coleta == "ok" and modulo in consulta
        modulos[modulo] = {
            "coleta": estado_coleta,
            "http": http,
            "publicacao": pub,
            "vinculo": vinculo,
            "sessao_validada": validada,
        }

    if login_ok:
        login = "ok"
    elif login_iniciado:
        login = "falhou"
    else:
        login = "nao_executado"

    evidencia, etapa = evidencia_da_etapa(textos, rc, prazo_excedido=prazo_excedido)
    tela = tela_da_parada(textos) if os.environ.get(EVIDENCIA_TELA_ENV) == "1" else None
    if tela is not None:
        evidencia = {**evidencia, "tela": tela}

    def r(estado: str, erro: str | None) -> Resultado:
        # Depois de credencial enviada não existe `cancelada`.
        if estado == "cancelada" and credenciais:
            estado = "incerta"
        ev, afetada = evidencia, etapa
        if erro == "coleta_falhou" and login_ok:
            # 30/11/2026 (rn-133e0333): login concluído e parada na coleta eram relatados como
            # `login_remoto`. O contrato só conhece etapas de login, então a API recebe
            # `desconhecida`; a etapa real fica no registro local. `coleta_falhou` só repete pela
            # classe `coleta_302`, que não usa a etapa: a política de repetição não muda.
            ev = {**evidencia, "etapa": "desconhecida"}
            afetada = f"coleta:{etapa_interrompida(textos) or 'desconhecida'}"
        return Resultado(estado, login, modulos, erro, credenciais, evidencia=ev, etapa_afetada=afetada)

    if "prova ja ativa" in paradas:
        return r("cancelada", "prova_ja_ativa")
    pub_incerta = any(m["publicacao"] not in ("ok", "nao_publicada", "nao_executada") for m in modulos.values())
    pub_falhou = any(publicacao.get(m, ("ok",))[0] != "ok" for m in publicacao if m in solicitados)
    if any(m not in solicitados for m in publicacao):
        # Publicou módulo não pedido: não afirmar nada.
        return r("incerta", "publicacao_incerta")
    if prazo_excedido:
        if credenciais or login_ok or publicacao:
            return r("incerta", "prazo_excedido")
        return r("falhou", "prazo_excedido")
    if pub_incerta or pub_falhou:
        return r("incerta", "publicacao_incerta")
    tudo_ok = (
        rc == 0
        and login_ok
        and all(modulos[m]["coleta"] == "ok" for m in solicitados)
        and all(modulos[m]["publicacao"] == "ok" for m in solicitados)
        and all(modulos[m]["sessao_validada"] is True for m in solicitados)
    )
    if tudo_ok:
        return r("concluida", None)
    if rc == 0:
        # rc 0 sem as duas publicações confirmadas não deveria ocorrer: não afirmar nada.
        return r("incerta", "saida_inesperada")
    if any(p in _PREPARACAO for p in paradas):
        return r("falhou", "preparacao_recusada")
    if any(p in _DISPONIBILIDADE for p in paradas):
        return r("cancelada", "disponibilidade_bloqueia")
    if any(p in _NAVEGADOR for p in paradas):
        return r("falhou", "navegador_falhou")
    if any(p.startswith("canvas nao ficou pronto") for p in paradas):
        # Prazo esgotado esperando o canvas do recurso: não é credencial recusada.
        resultado = r("falhou", "canvas_indisponivel")
        if (oferta_tecnica and classificacao_tecnica_ativa()
                and falha_tecnica_do_recurso(textos, paradas) == "canvas_indisponivel"):
            resultado.evidencia = {**resultado.evidencia, "autenticacao_local": "concluida",
                                   "falha_tecnica": "canvas_indisponivel"}
        return resultado
    if not paradas and any(t.startswith("Traceback (most recent call last)") for t in textos):
        # Exceção não tratada na prova: erro do executor, não do login.
        return r("falhou", "saida_inesperada")
    if login_iniciado and not login_ok:
        validas = depois_do_reinicio(textos)
        erro = _erro_de_login(validas, _paradas(validas))
        tecnica = falha_tecnica_do_recurso(textos, paradas) if classificacao_tecnica_ativa() else None
        if tecnica is not None and erro in ("login_falhou", "canvas_indisponivel", "prazo_excedido"):
            if tecnica == "desconectado":
                erro = "canvas_indisponivel"
            resultado = r("falhou", erro)
            if oferta_tecnica:
                resultado.evidencia = {**resultado.evidencia, "autenticacao_local": "concluida",
                                       "falha_tecnica": tecnica}
            return resultado
        return r("falhou", erro)
    if login_ok:
        return r("falhou", "coleta_falhou")
    if rc is None or rc not in (0, 1):
        return r("falhou", "saida_inesperada")
    return r("falhou", "desconhecido")


# ---------------------------------------------------------------------------------------
# Execução


@dataclass
class Dependencias:
    api: ApiRenovacao
    diretorio: Path
    executor_id: str
    trava_livre: Callable[[], bool] = trava_prova_livre
    vez: object | None = None  # canvas_remote.conta.Vez; None = um executor só, como sempre
    iniciar: Callable | None = None  # (argv, env) -> processo tipo Popen
    env_base: dict | None = None
    agora: Callable[[], float] = time.monotonic
    prazo_total_s: float = PRAZO_PROVA_S + MARGEM_PRAZO_S
    heartbeat_s: float = HEARTBEAT_S
    espera_sigint_s: float = ESPERA_SIGINT_S
    espera_sigterm_s: float = ESPERA_SIGTERM_S
    espera_sigkill_s: float = ESPERA_SIGKILL_S


def comando_prova(modulos: Iterable[str] | None = None, prazo_s: int | None = None) -> list[str]:
    argv = [sys.executable, "-m", "canvas_remote.prova_sessao", str(PRAZO_PROVA_S if prazo_s is None else prazo_s)]
    if modulos is not None:
        argv += ["--modulos", ",".join(modulos)]
    return argv


def _iniciar_padrao(argv: list[str], env: dict[str, str], herdar: int | None = None):
    kwargs = dict(
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        close_fds=True,
    )
    if os.name == "posix":
        # Sessão própria: um SIGINT do terminal do supervisor não chega à prova; o renovador
        # sinaliza só este PID (o Chromium do supervisor nunca é sinalizado daqui).
        kwargs["start_new_session"] = True
        if herdar is not None:
            kwargs["pass_fds"] = (herdar,)  # a vez fica presa enquanto a prova viver, mesmo se o renovador morrer
    return subprocess.Popen(argv, **kwargs)


class Renovador:
    def __init__(self, dep: Dependencias):
        self.dep = dep
        self.parar = threading.Event()
        self._filho = None
        if dep.vez is not None:
            dep.vez.parar = self.parar

    # -- estado local ------------------------------------------------------------------
    @property
    def caminho_atual(self) -> Path:
        return self.dep.diretorio / "atual.json"

    def ler_atual(self) -> dict | None:
        try:
            dados = json.loads(self.caminho_atual.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, UnicodeError):
            # Ilegível mas presente: tratado como execução aberta sem id utilizável.
            return {"execucao_id": None, "fase": "ilegivel"}
        return dados if isinstance(dados, dict) else {"execucao_id": None, "fase": "ilegivel"}

    def gravar_atual(self, dados: dict) -> None:
        gravar_atomico(self.caminho_atual, json.dumps(dados, ensure_ascii=True, sort_keys=True))

    @property
    def caminho_executadas(self) -> Path:
        return self.dep.diretorio / "executadas"

    def ja_executada(self, execucao_id: str) -> bool:
        atual = self.ler_atual()
        if atual is not None and atual.get("execucao_id") == execucao_id:
            return True
        try:
            ids = self.caminho_executadas.read_text(encoding="utf-8").split()
        except (OSError, UnicodeError):
            return False
        return execucao_id in ids

    def registrar_executada(self, execucao_id: str) -> None:
        try:
            ids = self.caminho_executadas.read_text(encoding="utf-8").split()
        except (OSError, UnicodeError):
            ids = []
        ids = [i for i in ids if id_execucao_valido(i) and i != execucao_id] + [execucao_id]
        gravar_atomico(self.caminho_executadas, "\n".join(ids[-IDS_GUARDADOS:]) + "\n")

    def limpar_atual(self) -> None:
        try:
            self.caminho_atual.unlink()
        except FileNotFoundError:
            pass

    # -- pendência (reinício ou conclusão não entregue) --------------------------------
    def _reenviar_etapas(self, execucao_id: str) -> None:
        """Etapas que o log guardou, antes do aviso de interrupção. Se a API estava fora durante o login, sem
        isto a queda fica registrada "sem credencial" e a abertura seguinte autentica sem revisão. A API só
        acumula etapas: repetir não muda nada, e nenhuma prova é iniciada aqui."""
        try:
            linhas = (self.dep.diretorio / f"{execucao_id}.log").read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return
        vistas = {e for e in map(etapa_da_linha, linhas) if e is not None}
        for etapa in sorted(vistas, key=_ORDEM_ETAPA.__getitem__):
            if self.dep.api.progresso(execucao_id, etapa) != "ok":
                return  # encerrada, ou API fora: o aviso de interrupção segue o caminho de sempre

    def resolver_pendente(self) -> bool:
        """True quando não há (mais) pendência local e o laço pode pedir trabalho."""
        atual = self.ler_atual()
        if atual is None:
            return True
        execucao_id = atual.get("execucao_id")
        if not id_execucao_valido(execucao_id):
            _log("pendente ilegivel; arquivo local removido sem informar a api")
            self.limpar_atual()
            return True
        if atual.get("fase") == "concluindo" and isinstance(atual.get("resultado"), dict):
            situacao = self.dep.api.concluir(execucao_id, atual["resultado"])
            nome = "concluir"
        else:
            # Uma prova anterior ainda viva (mesmo contêiner) segura prova.lock: espera.
            if not self.dep.trava_livre():
                _log(f"pendente {execucao_id} aguardando prova anterior terminar")
                return False
            self._reenviar_etapas(execucao_id)
            situacao = self.dep.api.interrompida(execucao_id, "reinicio_executor")
            nome = "interrompida"
        if situacao == "tentar":
            _log(f"pendente {execucao_id} {nome} nao entregue; nova tentativa depois")
            return False
        _log(f"pendente {execucao_id} {nome} {'entregue' if situacao == 'ok' else 'recusado_pela_api'}")
        self.limpar_atual()
        return True

    # -- um ciclo ----------------------------------------------------------------------
    def ciclo(self) -> str:
        if self.dep.vez is None:
            return self._ciclo(True)
        minha_vez, fim = self.dep.vez.pedir(), None
        if self.parar.is_set():
            self.dep.vez.terminar()
            return "encerrando"
        try:
            fim = self._ciclo(minha_vez)
        finally:
            self.dep.vez.terminar(incerto=fim == "api_indisponivel")
        return fim

    def _ciclo(self, minha_vez: bool) -> str:
        if not self.resolver_pendente():
            return "pendente"
        # Sem a vez, o executor continua dando sinal à API, mas como ocupado: ela não atribui nada.
        livre = bool(self.dep.trava_livre()) and minha_vez
        resposta = self.dep.api.sondar(self.dep.executor_id, livre)
        if resposta is None:
            return "api_indisponivel"
        if resposta.get("acao") != "renovar":
            return "nenhuma"
        if not livre:
            # O contrato diz que a API nunca atribui com trava ocupada. Não roda.
            _log("api atribuiu com trava ocupada; ignorado")
            return "ignorado"
        execucao_id = resposta["execucao_id"]
        if self.ja_executada(execucao_id):
            # Reentrega da mesma atribuição: esta execução já foi iniciada aqui. Não roda de novo.
            _log(f"execucao {execucao_id} reentregue; ja iniciada, ignorada")
            return "reentrega"
        # Sem `modulos` (API antiga): os dois, como antes.
        modulos = modulos_validos(resposta["modulos"]) if "modulos" in resposta else None
        perfil = perfil_da_resposta(resposta)
        extensao = extensao_da_resposta(resposta)
        if extensao is not None and perfil is not PERFIL_C:
            # F depende da C NEGOCIADA (opção local ligada e prazo_s=660 da API). Oferta da API sobre
            # perfil A (API sem a dependência, C local desligada ou prazo diferente): ignorada.
            _log(f"execucao {execucao_id} extensao ignorada perfil={perfil.nome}")
            extensao = None
        # Oferta da classificação técnica: só o booleano True da API vale (API anterior: ausente).
        oferta = resposta.get("classificacao_tecnica") is True and classificacao_tecnica_ativa()
        extra = {"oferta_tecnica": True} if oferta else {}
        if extensao is not None:
            return self.executar(execucao_id, modulos, perfil, extensao_max=extensao, **extra)
        if perfil is PERFIL_A:
            return self.executar(execucao_id, modulos, **extra)
        return self.executar(execucao_id, modulos, perfil, **extra)

    def executar(self, execucao_id: str, modulos: tuple[str, ...] | None = None, perfil: Perfil = PERFIL_A,
                 *, extensao_max: int | None = None, oferta_tecnica: bool = False) -> str:
        dep = self.dep
        inicio = dep.agora()
        if perfil is not PERFIL_C:
            extensao_max = None  # F só sobre a C negociada (a mesma regra de ``ciclo``)
        # A: exatamente o prazo injetado (510 s em produção). C: o mesmo + a diferença do perfil.
        prazo_total = dep.prazo_total_s + (perfil.prova_s + perfil.margem_s) - (PERFIL_A.prova_s + PERFIL_A.margem_s)
        if dep.vez is not None:
            prazo_total = dep.vez.prazo(prazo_total)
        dep.diretorio.mkdir(parents=True, exist_ok=True)
        estado_local = {
            "execucao_id": execucao_id,
            "pid": None,
            "inicio": _agora_iso(),
            "fase": "iniciando",
            "modulos": list(modulos) if modulos is not None else None,
        }
        self.gravar_atual(estado_local)
        self.registrar_executada(execucao_id)
        _log(f"execucao {execucao_id} iniciada")
        if perfil is not PERFIL_A:
            _log(f"execucao {execucao_id} prazos={perfil.nome} prova={perfil.prova_s} "
                 f"renovador={perfil.prova_s + perfil.margem_s} login={perfil.login_s}")
        # Extensão F: ``pedido`` = maior total comprovado pela prova antes da credencial do recurso;
        # ``confirmado`` = maior total que a API devolveu. Só ``confirmado`` estende o prazo duro e só
        # ele chega à prova (arquivo desta execução). Sem extensão, os envios são os de antes.
        ext = {"pedido": 0, "confirmado": 0, "fechada": False} if extensao_max is not None else None
        arquivo_ext = dep.diretorio / f"{execucao_id}.extensao" if ext is not None else None
        if arquivo_ext is not None:
            from canvas_remote.extensao_vm import gravar_confirmado

            try:
                gravar_confirmado(arquivo_ext, 0)
            except OSError as exc:
                _log(f"execucao {execucao_id} falha_gravacao extensao falha={type(exc).__name__}")
            _log(f"execucao {execucao_id} extensao_vm max={extensao_max}")

        def enviar(etapa: str) -> str:
            if ext is None:
                return dep.api.progresso(execucao_id, etapa)
            situacao, valor = dep.api.progresso_extensao(execucao_id, etapa, ext["pedido"])
            if valor is not None and valor > ext["confirmado"]:
                novo = min(valor, extensao_max, max(ext["pedido"], 0))
                try:
                    gravar_confirmado(arquivo_ext, novo)
                except OSError as exc:
                    # Sem o arquivo a prova não estende; o prazo duro também não.
                    _log(f"execucao {execucao_id} falha_gravacao extensao falha={type(exc).__name__}")
                    return situacao
                ext["confirmado"] = novo
                _log(f"execucao {execucao_id} extensao_vm confirmada={ext['confirmado']}s")
            return situacao

        etapa_atual = ETAPAS[0]
        encerrada_na_api = enviar(etapa_atual) == "encerrada"
        ultimo_envio = dep.agora()
        caminho_log = dep.diretorio / f"{execucao_id}.log"
        if encerrada_na_api:
            # A API já confirmou o encerramento (404 ou 409 execucao_encerrada) antes do subprocesso:
            # nenhuma prova é criada. Relato tardio `cancelada`, sem credencial; a id já está em
            # `executadas` (reentrega ignorada) e o `concluir` segue o caminho de sempre (guardado e
            # reenviado se não entregue). Timeout, 5xx e rede (`falha`) não entram aqui.
            _log(f"execucao {execucao_id} encerrada na api antes de iniciar; prova nao iniciada")
            try:
                with open(caminho_log, "a", encoding="utf-8") as log:
                    log.write("renovador prova_nao_iniciada encerrada_na_api=sim\n")
            except OSError:
                pass
            if arquivo_ext is not None:
                try:
                    arquivo_ext.unlink()
                except OSError:
                    pass
            resultado = Resultado("cancelada", "nao_executado",
                                  resultado_da_prova([], None, modulos=modulos).modulos, None, False, 0)
            return self._concluir(execucao_id, estado_local, resultado)
        linhas: list[str] = []
        credenciais = False
        credencial_na_api = False  # a API confirmou a etapa ``credenciais_enviadas``
        excedeu = False
        abandonada = False
        avisou_encerrada = False
        rc: int | None = None

        iniciar = dep.iniciar or _iniciar_padrao
        if dep.vez is not None and dep.iniciar is None:
            def iniciar(argv, env, fd=dep.vez.fd):
                dep.vez.comecar()
                env = {**env, "SIAA_VEZ_HERDADA": "1"}
                if dep.vez.limite() is not None:   # só na conta adicional
                    env.update(SIAA_VEZ_LIMITE=repr(dep.vez.limite()), SIAA_VEZ_PAI=str(os.getpid()))
                return _iniciar_padrao(argv, env, fd)
        try:
            if ext is not None:
                env_filho = ambiente_filho(dep.env_base, perfil)
                env_filho["SIAA_PROVA_EXTENSAO_VM_MAX"] = str(extensao_max)
                env_filho["SIAA_PROVA_EXTENSAO_VM_ARQUIVO"] = str(arquivo_ext)
                proc = iniciar(comando_prova(modulos, perfil.prova_s), env_filho)
            elif perfil is PERFIL_A:
                proc = iniciar(comando_prova(modulos), ambiente_filho(dep.env_base))
            else:
                proc = iniciar(comando_prova(modulos, perfil.prova_s), ambiente_filho(dep.env_base, perfil))
        except Exception as exc:  # noqa: BLE001
            _log(f"execucao {execucao_id} filho nao iniciou falha={type(exc).__name__}")
            proc = None
        if proc is None:
            resultado = Resultado("falhou", "nao_executado", resultado_da_prova([], None, modulos=modulos).modulos,
                                  "saida_inesperada", False, 0)
            return self._concluir(execucao_id, estado_local, resultado)

        self._filho = proc
        estado_local.update(pid=getattr(proc, "pid", None), fase="em_execucao")
        self.gravar_atual(estado_local)

        fila: queue.Queue = queue.Queue()

        def ler() -> None:
            try:
                for linha in proc.stdout:
                    fila.put(linha)
            except Exception:  # noqa: BLE001
                pass
            finally:
                fila.put(None)

        leitor = threading.Thread(target=ler, name="renovador-saida", daemon=True)
        leitor.start()
        fim_saida = False
        with open(caminho_log, "a", encoding="utf-8", errors="replace") as log:
            try:
                os.chmod(caminho_log, 0o600)
            except OSError:
                pass
            while True:
                try:
                    linha = fila.get(timeout=0.5)
                except queue.Empty:
                    linha = ""
                if linha is None:
                    fim_saida = True
                elif linha:
                    log.write(linha if linha.endswith("\n") else linha + "\n")
                    log.flush()
                    linhas.append(linha.rstrip("\n"))
                    if credenciais_na_linha(linha):
                        credenciais = True
                    novo_pedido = False
                    if ext is not None and not ext["fechada"]:
                        texto = limpar_linha(linha)
                        if _CREDENCIAL_RECURSO.match(texto):
                            ext["fechada"] = True
                        else:
                            casou = _EXTENSAO_LINHA.match(texto)
                            if casou and int(casou.group(1)) > ext["pedido"]:
                                ext["pedido"] = min(int(casou.group(1)), extensao_max)
                                novo_pedido = True
                    etapa = etapa_da_linha(linha)
                    if etapa is not None and etapa_avanca(etapa_atual, etapa):
                        etapa_atual = etapa
                        situacao = enviar(etapa)
                        if situacao == "encerrada":
                            encerrada_na_api = True
                        elif etapa == "credenciais_enviadas" and situacao in ("ok", True):
                            credencial_na_api = True
                        ultimo_envio = dep.agora()
                    elif novo_pedido:
                        if enviar(etapa_atual) == "encerrada":
                            encerrada_na_api = True
                        ultimo_envio = dep.agora()
                    if credenciais and not credencial_na_api and not encerrada_na_api:
                        # Credencial só no remoto (a etapa já passou) ou envio perdido: sem isto um
                        # reinício vira ``interrompida`` "sem credencial" e a API tenta de novo.
                        situacao = enviar("credenciais_enviadas")
                        credencial_na_api = situacao in ("ok", True)
                        encerrada_na_api = situacao == "encerrada"
                        ultimo_envio = dep.agora()
                if dep.agora() - ultimo_envio >= dep.heartbeat_s:
                    # Com extensão, o heartbeat reenvia o pedido ainda não confirmado (absoluto).
                    if enviar(etapa_atual) == "encerrada":
                        encerrada_na_api = True
                    ultimo_envio = dep.agora()
                if encerrada_na_api and not avisou_encerrada:
                    avisou_encerrada = True
                    if credenciais or ETAPAS.index(etapa_atual) >= ETAPAS.index("credenciais_enviadas"):
                        # Credencial já saiu: interromper no meio do MFA é pior. A prova conclui
                        # e o `concluir` vira relato tardio na API.
                        _log(f"execucao {execucao_id} encerrada na api depois das credenciais; prova segue")
                    else:
                        # Execução fantasma: a API já encerrou e nenhuma credencial saiu.
                        _log(f"execucao {execucao_id} encerrada na api antes das credenciais; prova interrompida")
                        abandonada = True
                        encerrar_filho(proc, dep.espera_sigint_s, dep.espera_sigterm_s, dep.espera_sigkill_s)
                        leitor.join(timeout=1.0)
                        while True:
                            try:
                                resto = fila.get_nowait()
                            except queue.Empty:
                                break
                            if resto:
                                log.write(resto if resto.endswith("\n") else resto + "\n")
                                linhas.append(resto.rstrip("\n"))
                                credenciais = credenciais or credenciais_na_linha(resto)
                        break
                if fim_saida and proc.poll() is not None:
                    break
                if self.parar.is_set():
                    # Encerramento do supervisor: para o filho e deixa atual.json aberto; no
                    # próximo boot vira `interrompida` (reinicio_executor).
                    _log(f"execucao {execucao_id} encerramento do executor; prova interrompida")
                    encerrar_filho(proc, ESPERA_SIGINT_SAIDA_S, 0.0, ESPERA_SIGKILL_SAIDA_S)
                    self._filho = None
                    if arquivo_ext is not None:
                        try:
                            arquivo_ext.unlink()
                        except OSError:
                            pass
                    return "encerrado"
                if dep.agora() - inicio >= prazo_total + (ext["confirmado"] if ext is not None else 0):
                    excedeu = True
                    _log(f"execucao {execucao_id} prazo excedido; encerrando a prova")
                    encerrar_filho(proc, dep.espera_sigint_s, dep.espera_sigterm_s, dep.espera_sigkill_s)
                    # Junta o que ainda estiver na fila (sem esperar mais).
                    leitor.join(timeout=1.0)
                    while True:
                        try:
                            resto = fila.get_nowait()
                        except queue.Empty:
                            break
                        if resto:
                            log.write(resto if resto.endswith("\n") else resto + "\n")
                            linhas.append(resto.rstrip("\n"))
                    break
            rc = proc.poll()
            log.write(
                f"renovador rc={rc} prazo_excedido={'sim' if excedeu else 'nao'} "
                f"encerrada_na_api={'sim' if encerrada_na_api else 'nao'}\n"
            )
        self._filho = None
        if etapa_atual != "finalizando" and not encerrada_na_api:
            enviar("finalizando")
        if arquivo_ext is not None:
            try:
                arquivo_ext.unlink()
            except OSError:
                pass
        resultado = resultado_da_prova(linhas, rc, prazo_excedido=excedeu, modulos=modulos,
                                       oferta_tecnica=oferta_tecnica)
        resultado.credenciais_enviadas = resultado.credenciais_enviadas or credenciais
        if abandonada and not resultado.credenciais_enviadas:
            # Relato tardio de uma execução que a API já encerrou: sem credencial, nada publicado.
            resultado.estado, resultado.erro = "cancelada", None
        if resultado.estado == "cancelada" and resultado.credenciais_enviadas:
            resultado.estado = "incerta"
        resultado.duracao_ms = int((dep.agora() - inicio) * 1000)
        _log(
            f"execucao {execucao_id} rc={rc} estado={resultado.estado} erro={resultado.erro or '-'} "
            f"credenciais={'sim' if resultado.credenciais_enviadas else 'nao'} "
            f"etapa_afetada={resultado.etapa_afetada or '-'} "
            f"credencial_na_etapa={(resultado.evidencia or {}).get('credencial_na_etapa', '-')}"
        )
        podar_logs(dep.diretorio)
        return self._concluir(execucao_id, estado_local, resultado)

    def _concluir(self, execucao_id: str, estado_local: dict, resultado: Resultado) -> str:
        corpo = resultado.corpo()
        # Primeiro registra localmente: se a API não responder, a conclusão é reenviada depois
        # (nunca a prova).
        estado_local.update(fase="concluindo", resultado=corpo)
        self.gravar_atual(estado_local)
        situacao = self.dep.api.concluir(execucao_id, corpo)
        if situacao == "tentar":
            _log(f"execucao {execucao_id} concluir nao entregue; nova tentativa depois")
            return resultado.estado
        self.limpar_atual()
        return resultado.estado

    # -- laço --------------------------------------------------------------------------
    def rodar(self, intervalo: float = INTERVALO_SONDAGEM_S) -> int:
        _log(f"ativo executor={self.dep.executor_id[:8]}")
        while not self.parar.is_set():
            try:
                self.ciclo()
            except Exception as exc:  # noqa: BLE001 - laço não morre por um ciclo
                _log(f"ciclo falha={type(exc).__name__}")
            self.parar.wait(intervalo)
        if self.dep.vez is not None:
            self.dep.vez.fechar()
        _log("encerrado")
        return 0


def encerrar_filho(proc, espera_sigint: float, espera_sigterm: float, espera_sigkill: float) -> None:
    """SIGINT (finally da prova roda), depois SIGTERM e por fim SIGKILL. Só este PID."""

    def esperar(segundos: float) -> bool:
        try:
            proc.wait(timeout=max(0.0, segundos))
            return True
        except subprocess.TimeoutExpired:
            return False
        except Exception:  # noqa: BLE001
            return proc.poll() is not None

    if proc.poll() is not None:
        return
    sinal_int = getattr(signal, "SIGINT", None)
    if os.name == "posix" and sinal_int is not None:
        try:
            proc.send_signal(sinal_int)
        except OSError:
            pass
        if esperar(espera_sigint):
            return
    if espera_sigterm > 0:
        try:
            proc.terminate()
        except OSError:
            pass
        if esperar(espera_sigterm):
            return
    try:
        proc.kill()
    except OSError:
        pass
    esperar(espera_sigkill)


def podar_logs(diretorio: Path, guardar: int = LOGS_GUARDADOS) -> None:
    try:
        logs = sorted(diretorio.glob("rn-*.log"), key=lambda p: p.stat().st_mtime)
    except OSError:
        return
    for antigo in logs[:-guardar] if len(logs) > guardar else []:
        try:
            antigo.unlink()
        except OSError:
            pass


def main(argv: list[str] | None = None) -> int:
    if os.environ.get("SIAA_RENOVACAO", "").strip() != "1":
        _log("desligado (SIAA_RENOVACAO diferente de 1)")
        return 0
    from canvas_remote import conta, guardiao

    guardiao.morrer_com_o_pai("SIAA_GUARDIAO_PID")   # só existe na conta adicional
    motivo = conta.recusa()
    if motivo:
        _log(f"recusa {motivo}")
        return 2
    try:
        base = url_api()
    except RuntimeError:
        _log("recusa url de producao fora da lista")
        return 2
    token = token_api()
    if not token:
        _log("recusa token ausente em session_token")
        return 2
    diretorio = diretorio_renovacao()
    diretorio.mkdir(parents=True, exist_ok=True)
    renovador = Renovador(
        Dependencias(api=ApiRenovacao(base, token), diretorio=diretorio, executor_id=id_executor(diretorio),
                     vez=conta.vez_do_ambiente(_log))
    )

    def ao_sinal(_numero, _quadro) -> None:
        renovador.parar.set()

    # Handlers próprios (não SIG_IGN): o filho recebe SIGINT/SIGTERM com o padrão depois do
    # exec, então a prova vira KeyboardInterrupt no SIGINT mesmo que o shell de fundo do
    # supervisor tenha ignorado o SIGINT para este processo.
    signal.signal(signal.SIGTERM, ao_sinal)
    signal.signal(signal.SIGINT, ao_sinal)
    return renovador.rodar()


if __name__ == "__main__":
    raise SystemExit(main())
