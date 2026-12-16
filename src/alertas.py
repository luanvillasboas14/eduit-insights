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
parado, o início do episódio) e um id de ocorrência (``ocorrencia`` = ``sha256(tipo, referência,
"alerta")``): a mesma ocorrência tem sempre o mesmo id, mesmo depois de reinício do serviço ou de
perda do arquivo de estado (exceto quando a referência é a 1ª detecção).

Destino: o painel (Avisos) puxa ``GET /alertas`` da session-api (``publico``) e deduplica pela
``ocorrencia``. Aqui não há envio para fora do servidor: o "transporte" só registra no log.

Fonte ilegível nunca encerra incidente: só se fecha um incidente quando a fonte dele foi lida e a
condição sumiu. A recuperação é explícita (lista ``recuperados``, limitada a ``RECUPERADOS_MAX``); o
painel nunca deduz recuperação da ausência. O estado é gravado a cada ciclo
(``cookies/alertas_estado.json``, o único arquivo gravado aqui).

Limitação: o serviço não detecta a própria queda nem a do host inteiro (sem processo, nada avalia).
O ``avaliado_em`` exposto permite ao painel mostrar que a avaliação parou.

Textos sem cookie, token, cURL, ViewState, CPF ou dados de alunos (só estados, módulos, motivos e
horários em BRT).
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
RECUPERADOS_MAX = 50
_ROTULO_MODULO = {"academico": "Acadêmico", "financeiro": "Financeiro", "inscricoes": "Inscrições"}
_ROTULO_ESTADO = {"falhou": "falhou", "incerta": "ficou incerta", "interrompida": "foi interrompida"}
# Motivos (códigos da renovação) em linguagem do operador. Código desconhecido aparece como está.
_MOTIVO = {
    "prazo_excedido": "a renovação passou do prazo",
    "reinicio_executor": "o executor reiniciou durante a renovação",
    "mfa_herdado_ou_ambiguo": "o login pediu MFA de forma inesperada (aprovação pendente ou ambígua)",
    "conta_divergente": "a conta exibida no login não é a esperada",
    "autenticacao_recusada": "a autenticação foi recusada",
    "politica_inesperada": "apareceu uma tela de política inesperada no login",
    "login_falhou": "o login não foi concluído",
    "falha_login": "o login não foi concluído",
    "coleta_falhou": "a coleta das sessões falhou",
    "falha_antes_da_coleta": "a execução parou antes da coleta",
    "publicacao_incerta": "não houve confirmação da publicação das sessões",
    "resultado_incerto": "o resultado da execução não pôde ser confirmado",
    "nao_publicada": "a sessão não foi publicada",
    "navegador_falhou": "o navegador do executor falhou",
    "canvas_indisponivel": "a tela remota (Windows App) não respondeu",
    "saida_inesperada": "a execução terminou de forma inesperada",
    "sem_heartbeat": "a execução parou de dar sinal",
    "lease_expirado": "a execução parou de dar sinal",
    "execucao_interrompida": "a execução foi interrompida",
    "execucao_encerrada": "a execução foi encerrada pela API",
    "cancelamentos_repetidos": "cancelamentos repetidos",
    "ultima_execucao_falhou": "a última execução falhou",
    "intervencao_humana": "precisa de intervenção humana",
    "revisar_e_liberar": "precisa de revisão e liberação no painel",
    "sessao_expirada": "a sessão expirou",
    "evidencia_nao_fresca": "a sessão coletada não estava fresca",
    "sem_evidencia": "não houve evidência de sessão válida",
    "tela_desconhecida": "o login parou numa tela não reconhecida",
    "desafio_expirado": "o desafio de login expirou",
    "transacao_invalida": "a transação de login ficou inválida",
    "credencial_rejeitada": "a senha foi recusada",
    "conta_bloqueada": "a conta está bloqueada",
    "codigo_rejeitado": "o código de verificação foi recusado",
    "solicitacao_negada": "a solicitação de login foi negada",
    "orcamento_esgotado": "as tentativas automáticas do episódio se esgotaram",
    "sem_progresso": "duas tentativas seguidas pararam na mesma tela, sem progresso",
    "limite_global_logins": "o limite global de logins automáticos foi atingido",
    "aguardando_repeticao": "aguardando a próxima tentativa automática",
    "confirmando_recuperacao": "confirmando a recuperação da sessão",
}


def _politica_ativa() -> bool:
    try:
        from src import renovacao

        return renovacao.repeticao_ativa()
    except Exception:
        return False


def _orcamento_por_modulo() -> bool:
    try:
        return renovacao.orcamento_por_modulo()
    except Exception:
        return False


def _repeticao_prevista(ep: dict | None, estado: dict | None = None, agora: datetime | None = None) -> bool:
    """Política ativa, saldo no orçamento e algum módulo pendente marcado para repetir."""
    if not ep or not _politica_ativa():
        return False
    orc = ep.get("orcamento") if isinstance(ep.get("orcamento"), dict) else {}
    me = ep.get("modulos_estado") if isinstance(ep.get("modulos_estado"), dict) else {}
    if _orcamento_por_modulo() and estado is not None and agora is not None:
        # Mesma regra da decisão: saldo do próprio módulo, teto de falhas de login e limite global.
        try:
            return any(isinstance(d, dict) and d.get("repetir") and not d.get("resolvido") and not d.get("bloqueado")
                       and renovacao.modulo_com_saldo(estado, ep, m, agora) for m, d in me.items())
        except Exception:
            return False
    saldo = (orc.get("limite") or 0) - (orc.get("execucoes") or 0)
    return saldo > 0 and any(isinstance(d, dict) and d.get("repetir") and not d.get("resolvido") for d in me.values())


def motivo_txt(codigo) -> str:
    if not codigo:
        return "sem motivo informado"
    return _MOTIVO.get(str(codigo), str(codigo).replace("_", " "))
# Fonte de dados de cada tipo de incidente: sem leitura da fonte, o incidente não abre nem fecha.
FONTE = {"renovacao": "renovacao", "executor": "renovacao", "estado_ilegivel": "renovacao",
         "keepalive": "status", "status_ilegivel": "status"}


@dataclass(frozen=True)
class Config:
    executor_max_s: int = EXECUTOR_MAX_PADRAO_S
    keepalive_max_s: int = KEEPALIVE_MAX_PADRAO_S
    intervalo_s: int = INTERVALO_PADRAO_S

    @classmethod
    def do_ambiente(cls) -> "Config":
        def inteiro(nome: str, padrao: int, minimo: int) -> int:
            try:
                return max(minimo, int(os.environ.get(nome, "") or padrao))
            except ValueError:
                return padrao

        return cls(
            executor_max_s=inteiro("SIAA_ALERTA_EXECUTOR_MAX_S", EXECUTOR_MAX_PADRAO_S, 60),
            keepalive_max_s=inteiro("SIAA_ALERTA_KEEPALIVE_MAX_S", KEEPALIVE_MAX_PADRAO_S, 60),
            intervalo_s=inteiro("SIAA_ALERTAS_INTERVALO_S", INTERVALO_PADRAO_S, 15),
        )


@dataclass(frozen=True)
class Condicao:
    tipo: str            # renovacao | executor | keepalive | estado_ilegivel | status_ilegivel
    referencia: str      # estável enquanto a mesma ocorrência dura (visto_em parado, início do episódio);
                         # vazia quando os dados não têm identidade: vale a 1ª detecção (persistida)
    texto: str           # mensagem de abertura (sem dado sensível)
    rotulo: str          # nome curto para a mensagem de recuperação
    discriminador: str = ""  # só para a chave quando a referência é vazia
    titulo: str = ""     # título curto do aviso
    modulo: str = ""     # módulo(s) afetado(s), legível
    motivo: str = ""     # motivo compreensível (sem dado sensível)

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


def ocorrencia_id(tipo: str, referencia: str) -> str:
    """Id da ocorrência (o mesmo da abertura): é a chave de deduplicação no painel."""
    return id_entrega(tipo, referencia, "alerta")


class Transporte(Protocol):
    def enviar(self, mensagem: dict) -> bool: ...


class TransporteRegistro:
    """Só registra na saída do processo (padrão; nada sai do servidor)."""

    def enviar(self, mensagem: dict) -> bool:
        print(f"[alerta:{mensagem['evento']}:{mensagem['id_entrega']}] {mensagem['texto']}", flush=True)
        return True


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
               nota: str, titulo: str, modulo: str) -> Condicao | None:
    dt = conexao.parse_iso(visto)
    if dt is not None and (agora - dt).total_seconds() <= limite_s:
        return None
    idade = "sem registro" if dt is None else f"há {int((agora - dt).total_seconds() // 60)} min"
    texto = (f"SIAA: {rotulo} sem sinal ({idade}; último sinal {_hora(dt)}). "
             f"{_agenda_txt(agenda, agora).capitalize()} — {nota}")
    # O visto_em fica parado durante a queda: é a identidade da ocorrência. Sem registro algum, não há
    # identidade nos dados: vale a 1ª detecção (cada ocorrência recebe o seu id).
    motivo = (f"Sem sinal {'(sem registro)' if dt is None else idade} — último sinal {_hora(dt)}; "
              f"{_agenda_txt(agenda, agora)}; {nota}")
    return Condicao(tipo, conexao.iso(dt) if dt else "", texto, rotulo, discriminador="sem-registro",
                    titulo=titulo, modulo=modulo, motivo=motivo)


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
                       "o keepalive grava sinal mesmo fora da agenda; provável serviço parado.",
                       "Keepalive SIAA sem sinal", "Acadêmico e Financeiro (keepalive)")
        if c is not None:
            ativas[c.chave] = c
    else:
        c = Condicao("status_ilegivel", "", "SIAA: status do keepalive ausente ou ilegível "
                     "(conexao_status.json); o sinal do keepalive não pode ser avaliado.",
                     "leitura do status do keepalive", titulo="Keepalive SIAA sem sinal avaliável",
                     modulo="Acadêmico e Financeiro (keepalive)",
                     motivo="O status do keepalive está ausente ou ilegível; o sinal não pode ser avaliado.")
        ativas[c.chave] = c

    if not isinstance(estado, dict):
        c = Condicao("estado_ilegivel", "", "SIAA: estado da renovação ilegível; a renovação automática "
                     "fica bloqueada. Revisar no painel (Conexão SIAA).", "leitura do estado da renovação",
                     titulo="Renovação SIAA bloqueada", modulo="Renovação automática",
                     motivo="O estado da renovação está ilegível; a renovação automática fica bloqueada.")
        ativas[c.chave] = c
        return ativas, fontes
    fontes.add("renovacao")

    executor = estado.get("executor") or {}
    c = _heartbeat("executor", "executor/renovador", executor.get("visto_em"), cfg.executor_max_s, agora,
                   agenda, "o renovador dá sinal mesmo com a agenda fechada; provável serviço parado.",
                   "Executor SIAA sem sinal", "Renovação automática (executor/renovador)")
    if c is not None:
        ativas[c.chave] = c

    ultima = _ultima_final(inst.get("execucoes") or [], estado)
    ep = estado.get("episodio") if isinstance(estado.get("episodio"), dict) else None
    bloqueados = []
    if ep is not None:
        me = ep.get("modulos_estado") if isinstance(ep.get("modulos_estado"), dict) else {}
        # Só módulos ativos: um desligado (Inscrições com a renovação automática desligada) não é
        # renovado nem liberado por aqui e não mantém o alerta aberto.
        ativos = renovacao.modulos_ativos()
        bloqueados = [(m, d.get("bloqueio_motivo")) for m, d in me.items()
                      if m in ativos and isinstance(d, dict) and d.get("bloqueado")]
        if ep.get("bloqueado") and not bloqueados:
            bloqueados = [("episodio", ep.get("bloqueio_motivo"))]
    # A falha só pede atenção enquanto o episódio continua aberto: se as sessões voltaram e o
    # episódio fechou (21/11 22:27), o incidente se encerra ("normalizado").
    falhou = ep is not None and ultima is not None and ultima.get("estado") in FALHAS and _do_episodio(ultima, ep)
    if falhou and not bloqueados and _repeticao_prevista(ep, estado, agora):
        # Política ativa e nova tentativa automática prevista: ninguém precisa agir ainda. O
        # incidente só abre quando houver bloqueio/orçamento esgotado (uma vez por episódio).
        falhou = False
    # Proposta (orçamento por módulo): o limite global de logins segura um módulo pendente sem
    # bloqueio próprio; sem isto a sessão ficaria expirada até a janela liberar, sem aviso.
    limite_global = False
    if ep is not None and _politica_ativa() and _orcamento_por_modulo():
        try:
            me_ = ep.get("modulos_estado") or {}
            livres_ = [m for m in renovacao.modulos_ativos() if m in me_ and not me_[m].get("resolvido")
                       and not me_[m].get("bloqueado")]
            limite_global = bool(livres_) and renovacao._limite_global_atingido(estado, agora)
        except Exception:
            limite_global = False
    if falhou or bloqueados or limite_global:
        partes = ["SIAA: renovação precisa de atenção."]
        motivos, modulos = [], []
        if falhou:
            fim = conexao.parse_iso(ultima.get("fim") or ultima.get("criada_em"))
            erro = ultima.get("erro") or "sem erro informado"
            estado_txt = _ROTULO_ESTADO.get(ultima['estado'], ultima['estado'])
            partes.append(f"Última execução {estado_txt} ({erro}) em {_hora(fim)}. {_modulos_txt(ultima)}.")
            motivos.append(f"Última execução {estado_txt} em {_hora(fim)}: {motivo_txt(ultima.get('erro'))}.")
            modulos += [m for m in (ultima.get("modulos_solicitados") or (ultima.get("modulos") or {}).keys())]
        orc = (ep or {}).get("orcamento") if isinstance((ep or {}).get("orcamento"), dict) else None
        if (bloqueados or limite_global) and orc and _politica_ativa() and _orcamento_por_modulo():
            me_ = ep.get("modulos_estado") or {}
            usadas = ", ".join(f"{_ROTULO_MODULO.get(m, m)} {(me_.get(m) or {}).get('execucoes', 0)} de "
                               f"{renovacao.LIMITE_EXECUCOES_POR_MODULO}"
                               for m in renovacao.modulos_ativos() if m in me_)
            motivos.append(f"Tentativas automáticas desde o último sucesso: {usadas}. Falhas do login "
                           f"compartilhado no episódio: {renovacao.falhas_teto_login(ep)} de "
                           f"{renovacao.LIMITE_EXECUCOES_AUTOMATICAS}. Falhas de interface sem credencial: "
                           f"{orc.get('falhas_interface', 0)} de {renovacao.LIMITE_FALHAS_INTERFACE}. "
                           f"Logins automáticos em 24 h: "
                           f"{len(renovacao._logins_recentes(estado, agora))} de {renovacao.LIMITE_LOGINS_AUTOMATICOS}.")
        elif bloqueados and orc and _politica_ativa():
            motivos.append(f"Tentativas automáticas usadas: {orc.get('execucoes')} de {orc.get('limite')}.")
        if limite_global:
            partes.append("Limite global de logins automáticos atingido; nova tentativa automática só quando "
                          "a janela de 24 h liberar, ou pelo painel (\"Renovar agora\").")
            motivos.append(f"{motivo_txt('limite_global_logins').capitalize()}; nova tentativa automática só "
                           "quando a janela de 24 h liberar, ou pelo painel (Renovar agora).")
            modulos += [m for m in livres_]
        if bloqueados:
            itens = ", ".join(f"{_ROTULO_MODULO.get(m, m)} ({mot or 'sem motivo'})" for m, mot in bloqueados)
            partes.append(f"Bloqueado: {itens}; nova tentativa só pelo painel (\"Liberar\").")
            motivos.append("Bloqueado: " + ", ".join(
                f"{_ROTULO_MODULO.get(m, m) if m != 'episodio' else 'renovação'} ({motivo_txt(mot)})"
                for m, mot in bloqueados) + "; nova tentativa só pelo painel (Liberar).")
            if any(mot == "sem_progresso" for _m, mot in bloqueados):
                minutos = renovacao.RECUPERACAO_SEM_PROGRESSO_S // 60
                partes.append(f"Duas tentativas seguidas pararam na mesma tela, sem progresso; no máximo uma "
                              f"nova tentativa automática depois de {minutos} min, e só se a tela mudar ela segue.")
            modulos += [m for m, _ in bloqueados if m != "episodio"]
        partes.append(f"{_agenda_txt(agenda, agora).capitalize()}. Revisar no painel (Conexão SIAA).")
        motivos.append(f"{_agenda_txt(agenda, agora).capitalize()}.")
        if bloqueados:
            titulo = "Renovação SIAA bloqueada"
        elif limite_global and not falhou:
            titulo = "Renovação SIAA no limite de logins automáticos"
        else:
            titulo = f"Renovação SIAA {_ROTULO_ESTADO.get(ultima['estado'], ultima['estado'])}"
        vistos = list(dict.fromkeys(str(m) for m in modulos))
        modulo_txt = ", ".join(_ROTULO_MODULO.get(m, m) for m in vistos) or "Renovação automática"
        # Um incidente por episódio: nova falha no mesmo episódio não repete a mensagem.
        c = Condicao("renovacao", str((ep or {}).get("desde") or "sem-referencia"), " ".join(partes), "renovação",
                     titulo=titulo, modulo=modulo_txt, motivo=" ".join(motivos))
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
            ref = base = cond.referencia or f"detectado:{conexao.iso(agora)}"
            # Mesma referência já recuperada (ex.: nova falha no mesmo episódio depois de normalizar):
            # é outra ocorrência e precisa de outro id (o painel cria um aviso por ocorrência).
            ja = {r.get("ocorrencia") for r in estado.get("recuperados") or [] if isinstance(r, dict)}
            n = 1
            while ocorrencia_id(cond.tipo, ref) in ja:
                n += 1
                ref = f"{base}#{n}"
            inc = incidentes[chave] = {"tipo": cond.tipo, "referencia": ref,
                                       "rotulo": cond.rotulo, "aberto_em": conexao.iso(agora), "avisado": False}
        # Campos de exibição: os da 1ª detecção (o aviso nasce com eles e não muda a cada ciclo).
        for campo in ("titulo", "modulo", "motivo"):
            inc.setdefault(campo, getattr(cond, campo) or cond.rotulo)
        inc["ocorrencia"] = ocorrencia_id(cond.tipo, inc["referencia"])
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
            rec = estado.setdefault("recuperados", [])
            rec.append({"ocorrencia": ocorrencia_id(str(inc.get("tipo")), str(inc.get("referencia"))),
                        "tipo": inc.get("tipo"), "titulo": inc.get("titulo") or inc.get("rotulo"),
                        "modulo": inc.get("modulo") or "", "aberto_em": inc.get("aberto_em"),
                        "recuperado_em": conexao.iso(agora)})
            del rec[:-RECUPERADOS_MAX]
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
    estado["avaliado_em"] = conexao.iso(agora)
    estado["intervalo_s"] = cfg.intervalo_s
    conexao.gravar_json_atomico(path, estado)
    return enviadas


_CAMPOS_ABERTO = ("ocorrencia", "tipo", "titulo", "modulo", "motivo", "aberto_em")
_CAMPOS_RECUPERADO = ("ocorrencia", "tipo", "titulo", "modulo", "aberto_em", "recuperado_em")


def publico(path: Path | None = None) -> tuple[dict, int]:
    """Visão para ``GET /alertas`` (o painel deduplica por ``ocorrencia``). Só campos de exibição
    (sem referência interna). Arquivo ilegível -> 503: o painel não abre nem fecha nada."""
    path = path or estado_path()
    if not path.exists():
        return {"ok": True, "existe": False, "avaliado_em": None, "abertos": [], "recuperados": []}, 200
    try:
        dados = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(dados, dict) or not isinstance(dados.get("incidentes"), dict):
            raise ValueError
    except (OSError, ValueError):
        return {"ok": False, "erro": "estado_ilegivel"}, 503
    abertos = [{k: inc.get(k) for k in _CAMPOS_ABERTO}
               for inc in dados["incidentes"].values()
               if isinstance(inc, dict) and inc.get("avisado") and inc.get("ocorrencia")]
    abertos.sort(key=lambda x: str(x.get("aberto_em") or ""))
    rec = [r for r in dados.get("recuperados") or [] if isinstance(r, dict) and r.get("ocorrencia")]
    return {"ok": True, "existe": True, "avaliado_em": dados.get("avaliado_em"),
            "intervalo_s": dados.get("intervalo_s"), "abertos": abertos,
            "recuperados": [{k: r.get(k) for k in _CAMPOS_RECUPERADO} for r in rec]}, 200


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Alertas operacionais da conexão SIAA")
    parser.add_argument("--uma-vez", action="store_true", help="avalia uma vez e sai")
    args = parser.parse_args(argv)
    cfg = Config.do_ambiente()
    transporte = TransporteRegistro()
    print(f"[alertas] destino=painel (GET /alertas) executor_max_s={cfg.executor_max_s} "
          f"keepalive_max_s={cfg.keepalive_max_s} intervalo_s={cfg.intervalo_s}", flush=True)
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
