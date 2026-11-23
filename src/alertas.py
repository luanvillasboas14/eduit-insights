"""Alertas operacionais da conexão SIAA (somente leitura dos estados existentes).

Avalia, a cada ``SIAA_ALERTAS_INTERVALO_S``, os registros que a API, o keepalive e o executor já
gravam no volume ``cookies`` -- nunca consulta o SIAA, nunca grava nos arquivos deles:

- ``renovacao``: última execução final ``falhou``/``incerta``/``interrompida`` com o episódio ainda
  aberto, ou episódio/módulo bloqueado;
- ``executor``: ``executor.visto_em`` (o renovador sonda a API a cada ~30 s, com a agenda aberta ou
  fechada) mais velho que ``SIAA_ALERTA_EXECUTOR_MAX_S``;
- ``keepalive``: ``worker.visto_em`` (gravado a cada tick, inclusive fora da agenda) mais velho que
  ``SIAA_ALERTA_KEEPALIVE_MAX_S``;
- ``estado_ilegivel`` / ``status_ilegivel``: o arquivo da fonte não pôde ser lido.

Incidentes: cada condição tem uma referência estável derivada dos próprios dados (o ``visto_em``
parado, o início do episódio), e a chave de entrega (``id_entrega``) é ``sha256(tipo, referência,
evento)``: a mesma abertura ou recuperação tem sempre o mesmo id, mesmo depois de reinício do
serviço ou de perda do arquivo de estado. O destino (ex.: n8n) deve deduplicar por ``id_entrega``:
a entrega é **pelo menos uma vez** -- um timeout depois de o webhook aceitar o POST faz reenviar.

Fonte ilegível nunca encerra incidente: só se fecha um incidente quando a fonte dele foi lida e a
condição sumiu. O estado é gravado logo após cada entrega confirmada (``cookies/alertas_estado.json``,
o único arquivo gravado aqui).

Limitação: o serviço não detecta a própria queda nem a do host inteiro (sem processo, nada avalia).
Isso exige um monitor externo (ex.: verificação periódica de ``/health`` a partir de outro lugar).

Transporte: ``SIAA_ALERTAS_MODO=registro`` (padrão) só imprime; ``webhook`` faz POST JSON em
``SIAA_ALERTAS_WEBHOOK_URL``. Mensagens sem cookie, token, cURL, ViewState, CPF ou ids internos.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Protocol

from src import conexao, renovacao, session_store

FALHAS = ("falhou", "incerta", "interrompida")
EXECUTOR_MAX_PADRAO_S = 180   # ~6 sondas perdidas (o renovador sonda a cada 30 s)
KEEPALIVE_MAX_PADRAO_S = conexao.VISTO_MAX_S  # mesmo limite que já marca "desatualizada"
INTERVALO_PADRAO_S = 60
_ROTULO_MODULO = {"academico": "Acadêmico", "financeiro": "Financeiro", "inscricoes": "Inscrições"}
_ROTULO_ESTADO = {"falhou": "falhou", "incerta": "ficou incerta", "interrompida": "foi interrompida"}
# Fonte de dados de cada tipo de incidente: sem leitura da fonte, o incidente não abre nem fecha.
FONTE = {"renovacao": "renovacao", "executor": "renovacao", "estado_ilegivel": "renovacao",
         "keepalive": "status", "status_ilegivel": "status"}


@dataclass(frozen=True)
class Config:
    executor_max_s: int = EXECUTOR_MAX_PADRAO_S
    keepalive_max_s: int = KEEPALIVE_MAX_PADRAO_S
    intervalo_s: int = INTERVALO_PADRAO_S
    modo: str = "registro"
    webhook_url: str = ""

    @classmethod
    def do_ambiente(cls) -> "Config":
        def inteiro(nome: str, padrao: int, minimo: int) -> int:
            try:
                return max(minimo, int(os.environ.get(nome, "") or padrao))
            except ValueError:
                return padrao

        modo = (os.environ.get("SIAA_ALERTAS_MODO") or "registro").strip().lower()
        return cls(
            executor_max_s=inteiro("SIAA_ALERTA_EXECUTOR_MAX_S", EXECUTOR_MAX_PADRAO_S, 60),
            keepalive_max_s=inteiro("SIAA_ALERTA_KEEPALIVE_MAX_S", KEEPALIVE_MAX_PADRAO_S, 60),
            intervalo_s=inteiro("SIAA_ALERTAS_INTERVALO_S", INTERVALO_PADRAO_S, 15),
            modo=modo if modo in ("registro", "webhook") else "registro",
            webhook_url=(os.environ.get("SIAA_ALERTAS_WEBHOOK_URL") or "").strip(),
        )


@dataclass(frozen=True)
class Condicao:
    tipo: str            # renovacao | executor | keepalive | estado_ilegivel | status_ilegivel
    referencia: str      # estável enquanto a mesma ocorrência dura (visto_em parado, início do episódio);
                         # vazia quando os dados não têm identidade: vale a 1ª detecção (persistida)
    texto: str           # mensagem de abertura (sem dado sensível)
    rotulo: str          # nome curto para a mensagem de recuperação
    discriminador: str = ""  # só para a chave quando a referência é vazia

    @property
    def chave(self) -> str:
        if not self.referencia:
            return f"{self.tipo}:{self.discriminador or 'atual'}"
        return f"{self.tipo}:{_hash(self.referencia)}"


def _hash(texto: str, n: int = 12) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[:n]


def id_entrega(tipo: str, referencia: str, evento: str) -> str:
    """Mesma ocorrência + mesmo evento -> mesmo id (deduplicação no destino)."""
    return _hash(f"{tipo}|{referencia}|{evento}", 20)


class Transporte(Protocol):
    def enviar(self, mensagem: dict) -> bool: ...


class TransporteRegistro:
    """Só registra na saída do processo (padrão; nada sai do servidor)."""

    def enviar(self, mensagem: dict) -> bool:
        print(f"[alerta:{mensagem['evento']}:{mensagem['id_entrega']}] {mensagem['texto']}", flush=True)
        return True


class TransporteWebhook:
    """POST JSON no webhook configurado (ex.: n8n). Só 2xx conta como entregue.

    Timeout ou erro depois de o destino aceitar o POST -> False -> reenvio no próximo ciclo com o
    mesmo ``id_entrega``: o destino precisa deduplicar por ele (entrega pelo menos uma vez).
    """

    def __init__(self, url: str, post: Callable | None = None, timeout_s: float = 10.0) -> None:
        if not url.startswith(("https://", "http://")):
            raise ValueError("SIAA_ALERTAS_WEBHOOK_URL inválida")
        self.url = url
        self.timeout_s = timeout_s
        if post is None:
            import requests

            post = requests.post
        self._post = post

    def enviar(self, mensagem: dict) -> bool:
        try:
            r = self._post(self.url, json=mensagem, timeout=self.timeout_s,
                           headers={"Idempotency-Key": mensagem["id_entrega"]})
        except Exception as exc:  # rede/timeout: tenta de novo no próximo ciclo (mesmo id)
            print(f"[alertas] webhook sem confirmação: {type(exc).__name__}", flush=True)
            return False
        ok = 200 <= getattr(r, "status_code", 0) < 300
        if not ok:
            print(f"[alertas] webhook respondeu {getattr(r, 'status_code', '?')}", flush=True)
        return ok


def transporte_de(cfg: Config) -> Transporte:
    if cfg.modo == "webhook" and cfg.webhook_url:
        return TransporteWebhook(cfg.webhook_url)
    return TransporteRegistro()


# ---------------------------------------------------------------------------
# Leitura (somente leitura dos arquivos da API/keepalive/executor)
# ---------------------------------------------------------------------------

def coletar() -> dict:
    """Recorte dos estados atuais. Fonte com erro de leitura fica ``None`` (= ilegível)."""
    instantaneo: dict = {}
    try:
        estado, ilegivel = renovacao.ler_estado()
        instantaneo["renovacao"] = None if ilegivel else estado
    except Exception:
        instantaneo["renovacao"] = None
    try:
        instantaneo["execucoes"] = list(renovacao._ler_execucoes_registradas().values())
    except Exception:
        instantaneo["execucoes"] = []
    try:
        status = conexao.ler_status()
        instantaneo["status"] = status if isinstance(status, dict) else None
    except Exception:
        instantaneo["status"] = None
    try:
        agenda, ilegivel = conexao.ler_agenda()
        instantaneo["agenda"] = None if ilegivel else agenda  # None -> "agenda ilegível" na mensagem
    except Exception:
        instantaneo["agenda"] = None
    return instantaneo


# ---------------------------------------------------------------------------
# Regras (funções puras)
# ---------------------------------------------------------------------------

def _hora(dt: datetime | None) -> str:
    if dt is None:
        return "—"
    return dt.astimezone(conexao.FUSO).strftime("%d/%m %H:%M")


def _agenda_txt(agenda: dict | None, agora: datetime) -> str:
    if not isinstance(agenda, dict):
        return "agenda ilegível"
    try:
        return "agenda aberta" if conexao.janela_aberta(agenda, agora) else "agenda fechada"
    except Exception:
        return "agenda ilegível"


def _heartbeat(tipo: str, rotulo: str, visto, limite_s: int, agora: datetime, agenda: dict | None,
               nota: str) -> Condicao | None:
    dt = conexao.parse_iso(visto)
    if dt is not None and (agora - dt).total_seconds() <= limite_s:
        return None
    idade = "sem registro" if dt is None else f"há {int((agora - dt).total_seconds() // 60)} min"
    texto = (f"SIAA: {rotulo} sem sinal ({idade}; último sinal {_hora(dt)}). "
             f"{_agenda_txt(agenda, agora).capitalize()} — {nota}")
    # O visto_em fica parado durante a queda: é a identidade da ocorrência. Sem registro algum, não há
    # identidade nos dados: vale a 1ª detecção (cada ocorrência recebe o seu id).
    return Condicao(tipo, conexao.iso(dt) if dt else "", texto, rotulo, discriminador="sem-registro")


def _ultima_final(execucoes: list[dict], estado: dict | None) -> dict | None:
    candidatas = [e for e in execucoes if isinstance(e, dict) and e.get("estado") in renovacao.ESTADOS_FINAIS]
    if isinstance(estado, dict) and isinstance(estado.get("ultima_execucao"), dict):
        u = estado["ultima_execucao"]
        if u.get("estado") in renovacao.ESTADOS_FINAIS:
            candidatas.append(u)
    candidatas = [e for e in candidatas if conexao.parse_iso(e.get("fim") or e.get("criada_em"))]
    if not candidatas:
        return None
    return max(candidatas, key=lambda e: conexao.parse_iso(e.get("fim") or e.get("criada_em")))


def _do_episodio(ex: dict, ep: dict) -> bool:
    """A execução pertence ao episódio aberto: mesmo ``episodio_id``; sem id (ex.: manual), criada
    depois do início do episódio. Falha de um episódio anterior não é atribuída ao atual."""
    if ex.get("episodio_id") and ep.get("id"):
        return ex["episodio_id"] == ep["id"]
    criada, desde = conexao.parse_iso(ex.get("criada_em")), conexao.parse_iso(ep.get("desde"))
    return criada is not None and desde is not None and criada >= desde


def _modulos_txt(ex: dict) -> str:
    partes = []
    for m in ex.get("modulos_solicitados") or [m for m in ("academico", "financeiro") if m in (ex.get("modulos") or {})]:
        d = (ex.get("modulos") or {}).get(m) or {}
        pub = d.get("publicacao") or "—"
        partes.append(f"{_ROTULO_MODULO.get(m, m)}: publicação {pub}")
    return "; ".join(partes)


def condicoes(inst: dict, agora: datetime, cfg: Config) -> tuple[dict[str, Condicao], set[str]]:
    """Condições ativas agora (por chave) e as fontes que puderam ser lidas."""
    ativas: dict[str, Condicao] = {}
    fontes: set[str] = set()
    agenda = inst.get("agenda")
    estado = inst.get("renovacao")
    status = inst.get("status")

    if isinstance(status, dict):
        fontes.add("status")
        worker = status.get("worker") or {}
        c = _heartbeat("keepalive", "keepalive", worker.get("visto_em"), cfg.keepalive_max_s, agora, agenda,
                       "o keepalive grava sinal mesmo fora da agenda; provável serviço parado.")
        if c is not None:
            ativas[c.chave] = c
    else:
        c = Condicao("status_ilegivel", "", "SIAA: status do keepalive ausente ou ilegível "
                     "(conexao_status.json); o sinal do keepalive não pode ser avaliado.",
                     "leitura do status do keepalive")
        ativas[c.chave] = c

    if not isinstance(estado, dict):
        c = Condicao("estado_ilegivel", "", "SIAA: estado da renovação ilegível; a renovação automática "
                     "fica bloqueada. Revisar no painel (Conexão SIAA).", "leitura do estado da renovação")
        ativas[c.chave] = c
        return ativas, fontes
    fontes.add("renovacao")

    executor = estado.get("executor") or {}
    c = _heartbeat("executor", "executor/renovador", executor.get("visto_em"), cfg.executor_max_s, agora,
                   agenda, "o renovador dá sinal mesmo com a agenda fechada; provável serviço parado.")
    if c is not None:
        ativas[c.chave] = c

    ultima = _ultima_final(inst.get("execucoes") or [], estado)
    ep = estado.get("episodio") if isinstance(estado.get("episodio"), dict) else None
    bloqueados = []
    if ep is not None:
        me = ep.get("modulos_estado") if isinstance(ep.get("modulos_estado"), dict) else {}
        bloqueados = [(m, d.get("bloqueio_motivo")) for m, d in me.items() if isinstance(d, dict) and d.get("bloqueado")]
        if ep.get("bloqueado") and not bloqueados:
            bloqueados = [("episodio", ep.get("bloqueio_motivo"))]
    # A falha só pede atenção enquanto o episódio continua aberto: se as sessões voltaram e o
    # episódio fechou (21/11 22:27), o incidente se encerra ("normalizado").
    falhou = ep is not None and ultima is not None and ultima.get("estado") in FALHAS and _do_episodio(ultima, ep)
    if falhou or bloqueados:
        partes = ["SIAA: renovação precisa de atenção."]
        if falhou:
            fim = conexao.parse_iso(ultima.get("fim") or ultima.get("criada_em"))
            erro = ultima.get("erro") or "sem erro informado"
            partes.append(f"Última execução {_ROTULO_ESTADO.get(ultima['estado'], ultima['estado'])} "
                          f"({erro}) em {_hora(fim)}. {_modulos_txt(ultima)}.")
        if bloqueados:
            itens = ", ".join(f"{_ROTULO_MODULO.get(m, m)} ({mot or 'sem motivo'})" for m, mot in bloqueados)
            partes.append(f"Bloqueado: {itens}; nova tentativa só pelo painel (\"Liberar\").")
        partes.append(f"{_agenda_txt(agenda, agora).capitalize()}. Revisar no painel (Conexão SIAA).")
        # Um incidente por episódio: nova falha no mesmo episódio não repete a mensagem.
        c = Condicao("renovacao", str((ep or {}).get("desde") or "sem-referencia"), " ".join(partes), "renovação")
        ativas[c.chave] = c
    return ativas, fontes


# ---------------------------------------------------------------------------
# Incidentes (deduplicação e recuperação)
# ---------------------------------------------------------------------------

def estado_path() -> Path:
    return Path(session_store.COOKIES_DIR) / "alertas_estado.json"


def ler_incidentes(path: Path | None = None) -> dict:
    """Estado dos alertas. Ausente -> vazio. Corrompido -> vazio, avisando no log: as aberturas
    voltam a ser enviadas com o MESMO ``id_entrega`` (o destino deduplica) e nada é dado como
    recuperado (recuperação só sai para incidente conhecido)."""
    path = path or estado_path()
    if not path.exists():
        return {"incidentes": {}}
    try:
        dados = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(dados, dict) and isinstance(dados.get("incidentes"), dict):
            return dados
    except (OSError, ValueError):
        pass
    print("[alertas] estado dos alertas ilegível; recriado (aberturas reenviadas com o mesmo id)", flush=True)
    return {"incidentes": {}}


def _enviar(transporte: Transporte, msg: dict) -> bool:
    try:
        return bool(transporte.enviar(msg))
    except Exception as exc:  # transporte com erro inesperado: não perde o estado, tenta de novo
        print(f"[alertas] transporte com erro: {type(exc).__name__}", flush=True)
        return False


def ciclo(inst: dict, agora: datetime, cfg: Config, transporte: Transporte, estado: dict,
          persistir: Callable[[dict], None] | None = None) -> list[dict]:
    """Abre/fecha incidentes; no máximo uma abertura e uma recuperação confirmadas por ocorrência.

    - Abertura só conta como avisada depois de confirmada (2xx); senão, reenvio com o mesmo id.
    - Incidente só fecha se a FONTE dele foi lida e a condição sumiu (fonte ilegível não fecha).
    - Incidente que some antes de ser avisado é descartado em silêncio.
    - ``persistir`` grava o estado logo após cada entrega confirmada (reinício não repete).
    """
    incidentes: dict = estado.setdefault("incidentes", {})
    ativas, fontes = condicoes(inst, agora, cfg)
    enviadas: list[dict] = []
    for chave, cond in ativas.items():
        inc = incidentes.get(chave)
        if inc is None:
            inc = incidentes[chave] = {"tipo": cond.tipo, "referencia": cond.referencia or f"detectado:{conexao.iso(agora)}",
                                       "rotulo": cond.rotulo, "aberto_em": conexao.iso(agora), "avisado": False}
        if not inc["avisado"]:
            msg = {"evento": "alerta", "tipo": cond.tipo, "texto": cond.texto, "em": conexao.iso(agora),
                   "id_entrega": id_entrega(cond.tipo, inc["referencia"], "alerta")}
            if _enviar(transporte, msg):
                inc["avisado"] = True
                enviadas.append(msg)
                if persistir:
                    persistir(estado)
    for chave in [k for k in incidentes if k not in ativas]:
        inc = incidentes[chave]
        if FONTE.get(inc.get("tipo"), "") not in fontes:
            continue  # fonte ilegível neste ciclo: nem fecha nem recupera
        if not inc.get("avisado"):
            del incidentes[chave]
            continue
        aberto = conexao.parse_iso(inc.get("aberto_em"))
        msg = {"evento": "recuperado", "tipo": inc.get("tipo"), "em": conexao.iso(agora),
               "id_entrega": id_entrega(str(inc.get("tipo")), str(inc.get("referencia")), "recuperado"),
               "texto": f"SIAA: {inc.get('rotulo', chave)} normalizado às {_hora(agora)} "
                        f"(incidente aberto em {_hora(aberto)})."}
        if _enviar(transporte, msg):
            del incidentes[chave]
            enviadas.append(msg)
            if persistir:
                persistir(estado)
    return enviadas


def executar_uma_vez(cfg: Config, transporte: Transporte, agora: datetime | None = None,
                     path: Path | None = None) -> list[dict]:
    path = path or estado_path()
    agora = agora or datetime.now(timezone.utc)
    estado = ler_incidentes(path)
    enviadas = ciclo(coletar(), agora, cfg, transporte, estado,
                     persistir=lambda e: conexao.gravar_json_atomico(path, e))
    conexao.gravar_json_atomico(path, estado)
    return enviadas


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Alertas operacionais da conexão SIAA")
    parser.add_argument("--uma-vez", action="store_true", help="avalia uma vez e sai")
    args = parser.parse_args(argv)
    cfg = Config.do_ambiente()
    transporte = transporte_de(cfg)
    print(f"[alertas] modo={'webhook' if isinstance(transporte, TransporteWebhook) else 'registro'} "
          f"executor_max_s={cfg.executor_max_s} keepalive_max_s={cfg.keepalive_max_s} "
          f"intervalo_s={cfg.intervalo_s}", flush=True)
    while True:
        try:
            executar_uma_vez(cfg, transporte)
        except Exception as exc:  # um ciclo com erro não derruba o processo
            print(f"[alertas] ciclo com erro: {type(exc).__name__}", flush=True)
        if args.uma_vez:
            return 0
        time.sleep(cfg.intervalo_s)


if __name__ == "__main__":
    sys.exit(main())
