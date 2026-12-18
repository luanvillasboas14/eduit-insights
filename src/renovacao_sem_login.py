"""Repetição da coleta SEM login depois de uma falha visual (R4). Protótipo, desligado por padrão.

Liga só com ``SIAA_RENOVACAO_SEM_LOGIN=1`` **e** a política de repetição já existente
(``SIAA_RENOVACAO_REPETICAO=1``). Regras:

- O módulo que falhou continua **bloqueado como hoje**. A permissão fica à parte, em
  ``episodio["sem_login"]``: com a opção desligada, com a API anterior de volta ou com um executor
  antigo, o resultado é exatamente o bloqueio atual (nunca uma execução comum, com login).
- Só entra com evidência explícita do executor (``evidencia.falha_coleta``) de uma classe visual desta
  lista, com login confirmado na execução e sem HTTP, publicação incerta ou interrupção.
  ``coleta_falhou`` sem essa evidência continua não repetível.
- A execução vai só para o executor que anunciou a capacidade **naquela mesma sondagem** e leva
  ``sem_autenticacao=true``: o executor usa o portal já autenticado ou encerra, sem login.
- Usa o limite de 3 execuções por episódio e as esperas de 5 e 15 min já existentes. No máximo
  ``LIMITE`` repetições, e nunca depois de duas falhas iguais (mesmo módulo, etapa e motivo).
- Nenhum limite de autenticação muda.
"""

from __future__ import annotations

import os

ATIVA_ENV = "SIAA_RENOVACAO_SEM_LOGIN"
CAPACIDADE = "coleta_sem_login_v1"
LIMITE = 2
CLASSES_VISUAIS = ("leitura_rede", "leitura_menu")
# Outras classes que o executor informa e que NÃO repetem aqui (só distinguem a causa).
CLASSES_OUTRAS = ("carregamento", "navegacao", "modulo_indisponivel", "indisponivel_siaa", "sessao_expirada",
                  "exige_login", "desconhecida")
MOTIVOS = (
    "nome_nao_exato", "nome_ambiguo", "lista_ilegivel", "tipo_nao_xhr", "item_ausente", "item_ilegivel",
    "cabecalho_ilegivel", "arvore_incerta", "outro",
)
ETAPAS_COLETA = ("inicio", "menu", "confirmacao", "rede", "formulario", "limpeza", "busca", "copia",
                 "reabertura", "consulta", "desconhecida")


def ativa() -> bool:
    from src import renovacao

    return renovacao.repeticao_ativa() and os.environ.get(ATIVA_ENV, "").strip() == "1"


def validar_falha(valor, modulos) -> dict | None:
    """``evidencia.falha_coleta`` só com valores das listas. Devolve None se não for válida."""
    if not isinstance(valor, dict) or set(valor) != {"modulo", "etapa", "classe", "motivo", "portal_autenticado"}:
        return None
    if valor["modulo"] not in modulos or valor["etapa"] not in ETAPAS_COLETA or valor["motivo"] not in MOTIVOS:
        return None
    if valor["classe"] not in CLASSES_VISUAIS + CLASSES_OUTRAS or type(valor["portal_autenticado"]) is not bool:
        return None
    return dict(valor)


def _assinatura(falha: dict) -> str:
    return f"{falha['modulo']}:{falha['etapa']}:{falha['motivo']}"


def elegivel(ex: dict, m: str) -> bool:
    """A execução parou por falha visual comprovada e o módulo ``m`` foi atingido por ela."""
    falha = (ex.get("evidencia") or {}).get("falha_coleta")
    if (not falha or ex.get("estado") != "falhou" or ex.get("tipo") != "automatica"
            or ex.get("erro") != "coleta_falhou" or ex.get("login") != "ok"
            or falha["classe"] not in CLASSES_VISUAIS or falha["portal_autenticado"] is not True):
        return False
    dados = ex["modulos"].get(m) or {}
    if dados.get("http") is not None or dados.get("publicacao", "nao_executada") != "nao_executada":
        return False
    if m == falha["modulo"]:
        return dados.get("coleta") != "ok"
    # Outro módulo só entra se nem chegou a ser tentado por causa dessa parada.
    return dados.get("coleta", "nao_executada") == "nao_executada"


def registrar(ep: dict, ex: dict, solicitados) -> None:
    """No fim da execução: guarda ou apaga a permissão. Não muda bloqueio nem orçamento."""
    falha = (ex.get("evidencia") or {}).get("falha_coleta")
    anterior = ep.pop("sem_login", None) or {}
    if not ativa() or ex.get("episodio_id") != ep["id"]:
        return
    me = ep["modulos_estado"]
    alvo = [m for m in solicitados if m in me and not me[m]["resolvido"] and elegivel(ex, m)]
    if not alvo or not falha or falha["modulo"] not in alvo:
        return
    usadas = int(anterior.get("usadas", 0)) + (1 if ex.get("_sem_autenticacao") else 0)
    vistas = list(anterior.get("assinaturas", []))
    if usadas >= LIMITE or _assinatura(falha) in vistas:
        return  # sem progresso: a mesma falha voltou depois de uma repetição
    ep["sem_login"] = {"modulos": alvo, "usadas": usadas, "assinaturas": (vistas + [_assinatura(falha)])[-5:]}


def alvos(estado: dict, obs: dict, agora, capacidades) -> list[str]:
    """Módulos para uma execução sem login agora, ou lista vazia."""
    from src import renovacao as r

    ep = estado.get("episodio")
    if not ativa() or CAPACIDADE not in capacidades or ep is None or not isinstance(ep.get("sem_login"), dict):
        return []
    ok, motivo = r._elegivel_automatica(estado, obs, agora)
    # O bloqueio do episódio é o estado esperado aqui; qualquer outro impedimento continua valendo.
    if ok or motivo != "episodio_bloqueado":
        return []
    cancelada = r.parse_iso(ep.get("ultima_cancelada_em"))
    if cancelada is not None and (agora - cancelada).total_seconds() < r.ESPERA_APOS_CANCELADA_S:
        return []
    if ep.get("canceladas_automaticas", 0) >= r.CANCELADAS_MAX:
        return []
    orc = ep["orcamento"]
    proxima = r.parse_iso(orc["proxima_em"])
    if orc["execucoes"] >= orc["limite"] or proxima is None or agora < proxima:
        return []
    me, saida = ep["modulos_estado"], []
    for m in r.modulos_ativos():
        if m not in ep["sem_login"].get("modulos", []) or m not in me:
            continue
        d = me[m]
        if d["resolvido"] or not d["bloqueado"] or d.get("recuperacao_vista_em"):
            continue
        # Sonda nova, feita depois da espera: a sessão do módulo continua mesmo expirada.
        if r._modulo_fresco(m, obs, agora, ep, estado) and obs["modulos"][m]["em"] >= proxima:
            saida.append(m)
    return saida
