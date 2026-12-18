"""Recuperação técnica em níveis (R0 a R5) e independência entre módulos. Protótipo, desligado por padrão.

``SIAA_RECUPERACAO=1`` liga o R3 e a independência dentro da execução; ``SIAA_COLETA_SEM_LOGIN=1`` liga o
R4 (execução só da coleta, pedida pela API). Desligado, a coleta para na primeira falha, como hoje.

| Nível | O que é | Onde está |
|---|---|---|
| R0 | outra leitura da MESMA captura | ``rede_limpa`` (células), ``menu_arvore`` (variantes), ``visao`` |
| R1 | captura nova, leitura nova | laços de espera existentes, com limite |
| R2 | correção local (desselecionar, fechar aviso) | ``rede_limpa._desselecionar_se_preciso`` (#103) |
| R3 | fechar as abas de consulta e reabrir o módulo pelo menu | aqui (``reconstruir``) |
| R4 | nova execução só da coleta, sem login | API + ``sem_login`` |
| R5 | parar e chamar uma pessoa | aqui (``parar``) |

Regras: cada nível só entra se a falha é da classe dele, se há tempo e se ainda não foi usado nesta
situação. Nunca a mesma ação duas vezes sobre a mesma tela com o mesmo motivo. Autenticação, sessão
expirada, resultado incerto e motivo desconhecido vão direto para R5.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass, field

# --- classes de falha (lista fechada; o que não casa é ``desconhecida`` e não recupera) --------

LEITURA_REDE, LEITURA_MENU = "leitura_rede", "leitura_menu"
CARREGAMENTO, NAVEGACAO = "carregamento", "navegacao"
MODULO_INDISPONIVEL, SIAA_INDISPONIVEL = "modulo_indisponivel", "indisponivel_siaa"
SESSAO_EXPIRADA, DESCONHECIDA = "sessao_expirada", "desconhecida"

# (texto exato da parada, classe, motivo do contrato). Os textos vêm dos ``raise`` da coleta.
_MOTIVOS = (
    (r"rede limpa (?:copia )?nome nao exato", LEITURA_REDE, "nome_nao_exato"),
    (r"rede limpa (?:copia )?nome ambiguo", LEITURA_REDE, "nome_ambiguo"),
    (r"rede limpa (?:copia )?lista ilegivel", LEITURA_REDE, "lista_ilegivel"),
    (r"rede limpa (?:copia )?tipo nao xhr", LEITURA_REDE, "tipo_nao_xhr"),
    (r"lista sem coluna nome", LEITURA_REDE, "lista_ilegivel"),
    (r"item de consulta ausente", LEITURA_MENU, "item_ausente"),
    (r"item de consulta ilegivel", LEITURA_MENU, "item_ilegivel"),
    (r"consultas ausente no grupo", LEITURA_MENU, "item_ausente"),
    (r"cabecalho do modulo ilegivel", LEITURA_MENU, "cabecalho_ilegivel"),
    (r"menu do modulo ausente", LEITURA_MENU, "cabecalho_ilegivel"),
    (r"arvore incerta \([a-z ]+\)", LEITURA_MENU, "arvore_incerta"),
    (r"buscar ausente", CARREGAMENTO, "outro"),
    (r"formulario (?:ausente|carregado).*", CARREGAMENTO, "outro"),
    (r"rede limpa sem requisicao", CARREGAMENTO, "outro"),
    (r"(?:cabecalho do modulo|consultas) nao abriu", NAVEGACAO, "outro"),
    (r"abertura do menu sem conclusao", NAVEGACAO, "outro"),
    (r"rede ausente", NAVEGACAO, "outro"),
)
VISUAIS = frozenset({LEITURA_REDE, LEITURA_MENU})
RECONSTRUTIVEIS = frozenset({LEITURA_REDE, LEITURA_MENU, CARREGAMENTO, NAVEGACAO})


def classificar(falha: str) -> tuple[str, str]:
    """(classe, motivo) de ``etapa_interrompida <etapa> <falha>``. Só texto inteiro, nunca pedaço."""
    texto = re.sub(r"^(RuntimeError|FlowStopped)\s+", "", (falha or "").strip())
    if texto in ("sessao_expirada", "sessao expirada"):
        return SESSAO_EXPIRADA, "outro"
    if texto in ("modulo_indisponivel", "modulo indisponivel"):
        return MODULO_INDISPONIVEL, "outro"
    if texto == "indisponivel_siaa":
        return SIAA_INDISPONIVEL, "outro"
    for padrao, classe, motivo in _MOTIVOS:
        if re.fullmatch(padrao, texto):
            return classe, motivo
    return DESCONHECIDA, "outro"


ETAPAS_COLETA = ("inicio", "menu", "confirmacao", "rede", "formulario", "limpeza", "busca", "copia",
                 "reabertura", "consulta")


def etapa_curta(etapa: str | None) -> str:
    """``academico_busca`` → ``busca`` (o contrato da API já leva o módulo à parte)."""
    curta = (etapa or "").rsplit("_", 1)[-1]
    return curta if curta in ETAPAS_COLETA else "desconhecida"


def ligada() -> bool:
    return os.environ.get("SIAA_RECUPERACAO", "").strip() == "1"


def sem_login_ligado() -> bool:
    return os.environ.get("SIAA_COLETA_SEM_LOGIN", "").strip() == "1"


# --- máquina ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Nivel:
    nome: str
    classes: frozenset
    limite: int            # usos por módulo e por execução
    reserva_s: float       # tempo mínimo restante para começar


# R3: fechar abas e reabrir (~10 s) + menu, Rede, limpeza, busca e cópia. Medido na coleta: 149 s no
# Acadêmico e 178 s no Financeiro; a Rede já está aberta na segunda vez. 150 s é o mínimo para começar.
R3 = Nivel("R3", RECONSTRUTIVEIS, 1, 150.0)
# Financeiro depois de uma falha do Acadêmico: coleta inteira medida em 178 s, mais a validação.
RESERVA_PROXIMO_MODULO_S = 190.0
RAIZES_MINIMAS = 3


@dataclass(frozen=True)
class Passo:
    nivel: str
    motivo: str


@dataclass
class Maquina:
    """Decide o próximo nível. Pura: não captura, não clica e não mede tempo sozinha."""
    usos: dict = field(default_factory=dict)
    vistas: set = field(default_factory=set)
    registro: list = field(default_factory=list)

    def proximo(self, modulo: str, etapa: str, classe: str, motivo: str, assinatura: str, restante_s: float) -> Passo:
        situacao = (modulo, etapa, motivo, assinatura)
        if classe not in R3.classes:
            passo = Passo("R5", f"classe_{classe}")
        elif situacao in self.vistas:
            passo = Passo("R5", "sem_progresso")
        elif self.usos.get((modulo, R3.nome), 0) >= R3.limite:
            passo = Passo("R5", "limite_r3")
        elif restante_s < R3.reserva_s:
            passo = Passo("R5", "sem_tempo")
        else:
            self.usos[(modulo, R3.nome)] = self.usos.get((modulo, R3.nome), 0) + 1
            passo = Passo("R3", motivo)
        self.vistas.add(situacao)
        self.registro.append((modulo, etapa, classe, motivo, passo.nivel, passo.motivo))
        return passo


def pode_seguir(classe: str, restante_s: float, estado_conhecido: bool, autenticado: bool, seletiva: bool) -> tuple[bool, str]:
    """O módulo seguinte pode começar depois da falha do anterior? Na dúvida, não."""
    if not seletiva:
        # Sem módulos pedidos, a publicação é uma só, no fim: um módulo não pode valer sozinho.
        return False, "publicacao_conjunta"
    if classe not in RECONSTRUTIVEIS | {MODULO_INDISPONIVEL}:
        return False, f"classe_{classe}"
    if not autenticado:
        return False, "sessao_nao_confirmada"
    if not estado_conhecido:
        return False, "estado_desconhecido"
    if restante_s < RESERVA_PROXIMO_MODULO_S:
        return False, "sem_tempo"
    return True, "ok"


# --- ação do R3 -------------------------------------------------------------------------------

@dataclass(frozen=True)
class Estado:
    conhecido: bool
    autenticado: bool
    motivo: str
    assinatura: str = ""


def portal_confirmado(arv) -> bool:
    """Evidência positiva do portal autenticado: a árvore do menu do SIAA fecha e pelo menos três das
    raízes conhecidas foram lidas. A tela de login e a de sessão expirada não têm essa árvore."""
    from canvas_remote import menu_arvore as ma

    if arv.incerta:
        return False
    lidas = {c for c in ma.RAIZES_CONHECIDAS for i in arv.raizes() if not ma._desconhecido(arv.itens[i].texto, (c,))}
    return len(lidas) >= RAIZES_MINIMAS


def assinatura_da_tela(view) -> str:
    """Impressão da tela em 64 bits (tons médios), para saber se algo mudou. Não guarda imagem."""
    import cv2

    p = cv2.resize(cv2.cvtColor(view.bgr, cv2.COLOR_BGR2GRAY), (9, 8), interpolation=cv2.INTER_AREA)
    bits = (p[:, 1:] > p[:, :-1]).flatten()
    return f"{sum(1 << i for i, b in enumerate(bits) if b):016x}"


def observar_estado(view, proximo: dict) -> Estado:
    """Estado objetivo antes de abrir ``proximo``: sessão sem aviso, nenhuma aba de consulta aberta e a
    árvore do menu lida por inteiro, com uma decisão de abertura válida. Não presume que voltar ao
    Início recolha a árvore: 18/12/2026 mostrou que não recolhe."""
    from canvas_remote import collect_flow as cf

    sinal = assinatura_da_tela(view)
    try:
        cf._raise_if_expired(view)
    except cf.SessionExpired:
        return Estado(False, False, "sessao_expirada", sinal)
    arv, decisao = cf._decisao_do_menu(view, proximo)
    if not portal_confirmado(arv):
        return Estado(False, False, "portal_nao_confirmado", sinal)
    if any(cf._module_tabs(view, s) for s in cf._MODULES):
        return Estado(False, True, "aba_aberta", sinal)
    if decisao.acao not in ("clicar_filho", "abrir_consultas", "abrir_cabecalho"):
        return Estado(False, True, "menu_" + decisao.motivo.replace(" ", "_"), sinal)
    return Estado(True, True, "ok", sinal)


def reconstruir(page, proximo: dict, log, deadline: float | None) -> Estado:
    """R3: fecha (uma vez cada) as abas de consulta abertas e confere o estado em duas capturas.

    Só o "×" da aba já identificado sem dúvida por ``_fechar_aba_modulo``. Nada de F5, logoff, login ou
    clique no Início. Qualquer dúvida: estado não conhecido, sem outra tentativa."""
    from canvas_remote import collect_flow as cf

    try:
        for spec in cf._MODULES:
            cf.ensure_deadline(deadline)
            if cf._module_tabs(cf.refresh(page), spec):
                cf._fechar_aba_modulo(page, spec, deadline)
                log.recoveries.append(f"r3 aba {spec['modulo']} fechada")
        primeiro = observar_estado(cf.refresh(page), proximo)
        if not primeiro.conhecido:
            return primeiro
        cf._pause(0.5, deadline)
        return observar_estado(cf.refresh(page), proximo)
    except cf.SessionExpired:
        return Estado(False, False, "sessao_expirada")
    except cf.FlowStopped as exc:
        return Estado(False, False, str(exc).replace(" ", "_")[:40])


def nota(log, texto: str) -> None:
    log.diagnostics.append(texto)
    print(texto, flush=True)


def coletar_com_recuperacao(page, spec: dict, log, deadline: float, coletar, maquina: Maquina, *,
                            agora=time.perf_counter):
    """``coletar()`` com no máximo um R3. Falha que não recupera sai com a exceção original."""
    from canvas_remote import collect_flow as cf

    modulo = spec["modulo"]
    while True:
        try:
            return coletar()
        except Exception as exc:
            onde = log.stages[-1][0] if log.stages else None
            etapa = etapa_curta(onde)
            classe, motivo = _da_excecao(exc, cf)
            try:
                sinal = assinatura_da_tela(cf.refresh(page))
            except Exception:  # noqa: BLE001 - sem captura não há progresso a provar
                nota(log, f"recuperacao modulo={modulo} etapa={etapa} classe={classe} nivel=R5 motivo=sem_captura")
                raise exc from None
            passo = maquina.proximo(modulo, etapa, classe, motivo, sinal, deadline - agora())
            nota(log, f"recuperacao modulo={modulo} etapa={etapa} classe={classe} motivo={motivo} "
                      f"nivel={passo.nivel} decisao={passo.motivo} restante={deadline - agora():.0f}s")
            if passo.nivel != "R3":
                raise
            log.held_cookie = ""
            inicio = agora()
            with log.stage(f"{modulo}_reabertura"):
                estado = reconstruir(page, spec, log, deadline)
            nota(log, f"recuperacao modulo={modulo} nivel=R3 estado={'conhecido' if estado.conhecido else 'nao'} "
                      f"motivo={estado.motivo} tela_mudou={'sim' if estado.assinatura != sinal else 'nao'} "
                      f"dur={agora() - inicio:.1f}s")
            if not estado.conhecido:
                # A causa é a da falha original: "reabertura" aqui faria a API ver uma falha nova.
                log.etapa_da_falha = onde
                raise


def _da_excecao(exc: BaseException, cf) -> tuple[str, str]:
    if isinstance(exc, cf.SessionExpired):
        return SESSAO_EXPIRADA, "outro"
    if isinstance(exc, cf.ModuloIndisponivel):
        return MODULO_INDISPONIVEL, "outro"
    if cf._eh_indisponibilidade_siaa(exc):
        return SIAA_INDISPONIVEL, "outro"
    return classificar(str(exc))


def linha_da_falha(modulo: str, etapa: str | None, falha: str, portal_autenticado: bool) -> str:
    """Linha de contrato para o renovador: só valores das listas, nunca texto da tela."""
    classe, motivo = classificar(falha)
    return (f"falha_coleta modulo={modulo} etapa={etapa_curta(etapa)} classe={classe} motivo={motivo} "
            f"portal_autenticado={'sim' if portal_autenticado else 'nao'}")


_LINHA = re.compile(r"^falha_coleta modulo=(academico|financeiro|inscricoes) etapa=([a-z]+) classe=([a-z_]+) "
                    r"motivo=([a-z_]+) portal_autenticado=(sim|nao)$")


def ler_linha_da_falha(textos) -> dict | None:
    """A primeira falha da coleta, para ``evidencia.falha_coleta``."""
    for t in textos:
        m = _LINHA.match(t)
        if m:
            return {"modulo": m[1], "etapa": m[2], "classe": m[3], "motivo": m[4], "portal_autenticado": m[5] == "sim"}
    return None
