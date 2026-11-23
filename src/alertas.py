"""Alertas operacionais da conexão SIAA (somente leitura dos estados existentes).

Avalia, a cada ``SIAA_ALERTAS_INTERVALO_S``, os registros que a API, o keepalive e o executor já
gravam no volume ``cookies`` -- nunca consulta o SIAA, nunca grava nos arquivos deles:

- ``renovacao``: última execução final ``falhou``/``incerta``/``interrompida`` ou episódio bloqueado;
- ``executor``: ``executor.visto_em`` (o renovador sonda a API a cada ~30 s, com a agenda aberta ou
  fechada) mais velho que ``SIAA_ALERTA_EXECUTOR_MAX_S``;
- ``keepalive``: ``worker.visto_em`` (gravado a cada tick, inclusive fora da agenda) mais velho que
  ``SIAA_ALERTA_KEEPALIVE_MAX_S``.

Cada condição vira um incidente com chave própria: uma mensagem na abertura e uma na recuperação,
nunca repetidas (estado em ``cookies/alertas_estado.json``, o único arquivo gravado aqui). Agenda
fechada não é falha: as mensagens dizem se a agenda está aberta ou fechada, e os heartbeats só
alertam quando o serviço parou de dar sinal.

Transporte: ``SIAA_ALERTAS_MODO=registro`` (padrão) só imprime; ``webhook`` faz POST JSON em
``SIAA_ALERTAS_WEBHOOK_URL`` (ex.: webhook do n8n que repassa ao WhatsApp). Mensagens sem cookie,
token, cURL, ViewState, CPF ou identificadores internos.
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
    tipo: str            # renovacao | executor | keepalive
    texto: str           # mensagem de abertura (sem dado sensível)
    rotulo: str          # nome curto para a mensagem de recuperação


class Transporte(Protocol):
    def enviar(self, mensagem: dict) -> bool: ...


class TransporteRegistro:
    """Só registra na saída do processo (padrão; nada sai do servidor)."""

    def enviar(self, mensagem: dict) -> bool:
        print(f"[alerta:{mensagem['evento']}] {mensagem['texto']}", flush=True)
        return True


class TransporteWebhook:
    """POST JSON no webhook configurado (ex.: n8n). Falha -> False (reenvio no próximo ciclo)."""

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
            r = self._post(self.url, json=mensagem, timeout=self.timeout_s)
        except Exception as exc:  # rede: tenta de novo no próximo ciclo
            print(f"[alertas] webhook indisponível: {type(exc).__name__}", flush=True)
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
    """Recorte dos estados atuais. Erro de leitura vira ``ilegivel`` (não derruba o ciclo)."""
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
        instantaneo["status"] = conexao.ler_status() or {}
    except Exception:
        instantaneo["status"] = {}
    try:
        agenda, _ilegivel = conexao.ler_agenda()
        instantaneo["agenda"] = agenda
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
    return Condicao(tipo, texto, rotulo)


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


def _modulos_txt(ex: dict) -> str:
    partes = []
    for m in ex.get("modulos_solicitados") or [m for m in ("academico", "financeiro") if m in (ex.get("modulos") or {})]:
        d = (ex.get("modulos") or {}).get(m) or {}
        pub = d.get("publicacao") or "—"
        partes.append(f"{_ROTULO_MODULO.get(m, m)}: publicação {pub}")
    return "; ".join(partes)


def condicoes(inst: dict, agora: datetime, cfg: Config) -> dict[str, Condicao]:
    """Condições ativas agora, por chave de incidente."""
    ativas: dict[str, Condicao] = {}
    agenda = inst.get("agenda")
    estado = inst.get("renovacao")
    status = inst.get("status") or {}

    executor = (estado or {}).get("executor") or {}
    c = _heartbeat("executor", "executor/renovador", executor.get("visto_em"), cfg.executor_max_s, agora,
                   agenda, "o renovador dá sinal mesmo com a agenda fechada; provável serviço parado.")
    if c is not None and estado is not None:
        ativas["executor"] = c

    worker = status.get("worker") or {}
    c = _heartbeat("keepalive", "keepalive", worker.get("visto_em"), cfg.keepalive_max_s, agora, agenda,
                   "o keepalive grava sinal mesmo fora da agenda; provável serviço parado.")
    if c is not None and status:
        ativas["keepalive"] = c

    if estado is None:
        ativas["estado_ilegivel"] = Condicao(
            "renovacao", "SIAA: estado da renovação ilegível; a renovação automática fica bloqueada. "
            "Revisar no painel (Conexão SIAA).", "leitura do estado da renovação")
        return ativas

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
    falhou = ep is not None and ultima is not None and ultima.get("estado") in FALHAS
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
        base = (ep or {}).get("desde") or "sem-referencia"
        chave = "renovacao:" + hashlib.sha256(str(base).encode("utf-8")).hexdigest()[:12]
        ativas[chave] = Condicao("renovacao", " ".join(partes), "renovação")
    return ativas


# ---------------------------------------------------------------------------
# Incidentes (deduplicação e recuperação)
# ---------------------------------------------------------------------------

def estado_path() -> Path:
    return Path(session_store.COOKIES_DIR) / "alertas_estado.json"


def ler_incidentes(path: Path | None = None) -> dict:
    path = path or estado_path()
    try:
        dados = json.loads(path.read_text(encoding="utf-8"))
        return dados if isinstance(dados, dict) and isinstance(dados.get("incidentes"), dict) else {"incidentes": {}}
    except (OSError, ValueError):
        return {"incidentes": {}}


def ciclo(inst: dict, agora: datetime, cfg: Config, transporte: Transporte, estado: dict) -> list[dict]:
    """Abre/fecha incidentes e envia no máximo uma mensagem por abertura e uma por recuperação.

    A abertura só conta como avisada depois de entregue (falha de envio -> nova tentativa no
    próximo ciclo, sem duplicar). Incidente que some antes de ser avisado é descartado em silêncio.
    """
    incidentes: dict = estado.setdefault("incidentes", {})
    ativas = condicoes(inst, agora, cfg)
    enviadas: list[dict] = []
    for chave, cond in ativas.items():
        inc = incidentes.get(chave)
        if inc is None:
            inc = incidentes[chave] = {"tipo": cond.tipo, "rotulo": cond.rotulo, "aberto_em": conexao.iso(agora),
                                       "avisado": False}
        if not inc["avisado"]:
            msg = {"evento": "alerta", "tipo": cond.tipo, "texto": cond.texto, "em": conexao.iso(agora),
                   "incidente": hashlib.sha256(chave.encode("utf-8")).hexdigest()[:12]}
            if transporte.enviar(msg):
                inc["avisado"] = True
                enviadas.append(msg)
    for chave in [k for k in incidentes if k not in ativas]:
        inc = incidentes[chave]
        if not inc.get("avisado"):
            del incidentes[chave]
            continue
        aberto = conexao.parse_iso(inc.get("aberto_em"))
        msg = {"evento": "recuperado", "tipo": inc.get("tipo"), "em": conexao.iso(agora),
               "incidente": hashlib.sha256(chave.encode("utf-8")).hexdigest()[:12],
               "texto": f"SIAA: {inc.get('rotulo', chave)} normalizado às {_hora(agora)} "
                        f"(incidente aberto em {_hora(aberto)})."}
        if transporte.enviar(msg):
            del incidentes[chave]
            enviadas.append(msg)
    return enviadas


def executar_uma_vez(cfg: Config, transporte: Transporte, agora: datetime | None = None,
                     path: Path | None = None) -> list[dict]:
    path = path or estado_path()
    agora = agora or datetime.now(timezone.utc)
    estado = ler_incidentes(path)
    enviadas = ciclo(coletar(), agora, cfg, transporte, estado)
    conexao.gravar_json_atomico(path, estado)
    return enviadas


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Alertas operacionais da conexão SIAA")
    parser.add_argument("--uma-vez", action="store_true", help="avalia uma vez e sai")
    args = parser.parse_args(argv)
    cfg = Config.do_ambiente()
    transporte = transporte_de(cfg)
    print(f"[alertas] modo={cfg.modo if isinstance(transporte, TransporteWebhook) else 'registro'} "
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
