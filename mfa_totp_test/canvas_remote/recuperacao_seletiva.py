"""Máquina de estados da recuperação seletiva "portal autenticado × módulo expirado" (PROPOSTA).

Somente decisão. Não executa ação nenhuma, não importa Playwright nem o fluxo de login e não está
ligada ao ``prova_sessao``/``renovador``. Ligação futura, com prova supervisionada e aval explícito.

Contexto (ops/portal-autenticado-modulo-expirado-20261216.md): o pedido de renovação nasce de um 302
do keepalive no cookie publicado do módulo. O executor vê o portal "autenticado" e reaproveita a
sessão (2 de 19 automáticas publicaram). A escada abaixo usa só caminhos oficiais e os limites atuais:

  N0  reentrada pelo menu do portal, sem credencial; decide pelo probe do cURL coletado.
  N1  uma autenticação completa NA MESMA execução, pelo fluxo de login existente, depois de
      encerrar a sessão do aplicativo remoto (R1). O logoff do SIAA (R2) só é permitido quando
      não há módulo saudável a preservar.

Invariantes:
  * no máximo um N1 por execução e por chave de evidência (módulo, classe, hash curto da evidência);
  * nenhuma credencial é enviada se a API negar saldo/teto, se a agenda estiver fechada, se faltar
    tempo para o N1 inteiro ou se a execução já tiver enviado credencial;
  * módulo saudável (válido na API e não pedido) nunca é aberto, coletado, publicado nem alvo de R2;
  * publicar exige probe 200 + consumidor sem login (regra atual);
  * cancelamento da API antes de credencial interrompe; depois de credencial, termina e relata;
  * 302 depois de autenticação nova confirmada não repete: bloqueio ``sem_progresso_autenticado``.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# Estados
INICIO = "inicio"
LOGIN_NORMAL = "login_normal"          # portal não autenticado: fluxo atual, sem escada
N0 = "n0_reentrada"
N1_GUARDA = "n1_guarda"
N1_ENCERRAR = "n1_encerrar_sessao_remota"
N1_LOGOFF_SIAA = "n1_logoff_siaa"
N1_LOGIN = "n1_login"
N1_COLETA = "n1_coleta"
CONCLUIDO = "concluido"
PARADO = "parado"

# Resultados de coleta (classe do probe ou da parada), já produzidos pelo executor de hoje
PROBE_200 = "probe_200"                 # 200 JSF + consumidor sem login
PROBE_302 = "probe_302"                 # redirect de sessão/APM
AVISO_EXPIRADA = "aviso_sessao_expirada"
AVISO_INDISPONIVEL = "aviso_indisponivel_persistente"   # depois da reabertura única
INTERFACE_COM_SESSAO_VIVA = "interface_sessao_viva"     # formulário + Rede 200 vistos: OCR falhou
INDETERMINADA = "indeterminada"                         # parou antes do probe sem prova de sessão

GATILHOS_N1 = (PROBE_302, AVISO_EXPIRADA, AVISO_INDISPONIVEL, INDETERMINADA)
RESERVA_N1_S = 240.0


@dataclass
class Pedido:
    """O que a API entrega no ``renovar`` (proposta: + motivo e evidência por módulo, sem cookie)."""
    alvos: dict[str, str]                     # módulo -> motivo ("sessao_expirada", "reexpirado", "manual")
    evidencia: dict[str, str]                 # módulo -> hash curto da evidência 302
    saudaveis: frozenset[str] = frozenset()   # válidos na API e fora do pedido
    credencial_permitida: bool = True         # saldo, teto de falhas de login e limite global (API)
    agenda_aberta: bool = True
    tipo: str = "automatica"


@dataclass
class Contexto:
    pedido: Pedido
    estado: str = INICIO
    credencial_enviada: bool = False
    n1_usados: set = field(default_factory=set)        # chaves (módulo, classe, evidência)
    resultado: dict = field(default_factory=dict)      # módulo -> "publicado" | motivo do bloqueio
    pendentes: list = field(default_factory=list)
    motivo_parada: str | None = None
    historico: list = field(default_factory=list)

    def ir(self, estado: str, nota: str = "") -> str:
        self.historico.append((self.estado, estado, nota))
        self.estado = estado
        return estado


def iniciar(ctx: Contexto, portal_autenticado: bool) -> str:
    """Entrada. Sem portal autenticado, a escada não se aplica: login normal (fluxo atual)."""
    p = ctx.pedido
    if not p.agenda_aberta and p.tipo == "automatica":
        ctx.motivo_parada = "agenda_fechada"
        return ctx.ir(PARADO, "agenda_fechada")
    ctx.pendentes = [m for m in p.alvos if m not in p.saudaveis]
    if not ctx.pendentes:
        ctx.motivo_parada = "sem_alvo"
        return ctx.ir(PARADO, "sem_alvo")
    if not portal_autenticado:
        return ctx.ir(LOGIN_NORMAL)
    return ctx.ir(N0)


def _chave(ctx: Contexto, m: str, classe: str) -> tuple:
    return (m, classe, ctx.pedido.evidencia.get(m, "-"))


def apos_coleta(ctx: Contexto, resultados: dict[str, str], *, restante_s: float) -> str:
    """Saída do N0 (ou do N1_COLETA). ``resultados``: módulo -> classe da coleta."""
    if ctx.estado not in (N0, N1_COLETA):
        raise ValueError(f"coleta fora de N0/N1: {ctx.estado}")
    depois_de_n1 = ctx.estado == N1_COLETA
    gatilho = []
    for m in list(ctx.pendentes):
        classe = resultados.get(m, INDETERMINADA)
        if classe == PROBE_200:
            ctx.resultado[m] = "publicado"
            ctx.pendentes.remove(m)
        elif classe == INTERFACE_COM_SESSAO_VIVA:
            ctx.resultado[m] = "falha_interface"       # sessão viva: autenticar não ajuda
            ctx.pendentes.remove(m)
        elif depois_de_n1:
            ctx.resultado[m] = "sem_progresso_autenticado" if classe in (PROBE_302, AVISO_EXPIRADA) \
                else "falha_execucao"
            ctx.pendentes.remove(m)
        elif classe in GATILHOS_N1:
            gatilho.append((m, classe))
    if not ctx.pendentes:
        return ctx.ir(CONCLUIDO)
    if depois_de_n1:
        return ctx.ir(CONCLUIDO)
    novos = [(m, c) for m, c in gatilho if _chave(ctx, m, c) not in ctx.n1_usados]
    if not novos:
        for m in ctx.pendentes:
            ctx.resultado[m] = "sem_progresso"
        ctx.pendentes = []
        return ctx.ir(CONCLUIDO, "evidencia_ja_tentada")
    for m, c in novos:
        ctx.n1_usados.add(_chave(ctx, m, c))
    return guarda_n1(ctx, restante_s=restante_s)


def guarda_n1(ctx: Contexto, *, restante_s: float) -> str:
    ctx.ir(N1_GUARDA)
    p = ctx.pedido
    negado = None
    if ctx.credencial_enviada:
        negado = "credencial_ja_enviada"
    elif not p.credencial_permitida:
        negado = "limite_de_autenticacao"
    elif not p.agenda_aberta and p.tipo == "automatica":
        negado = "agenda_fechada"
    elif restante_s < RESERVA_N1_S:
        negado = "sem_tempo"
    if negado:
        for m in ctx.pendentes:
            ctx.resultado[m] = f"n1_negado_{negado}"
        ctx.pendentes = []
        ctx.motivo_parada = f"n1_negado_{negado}"
        return ctx.ir(PARADO, negado)
    # Logoff do SIAA derruba a sessão APM de todos os módulos: só sem módulo saudável.
    if not p.saudaveis:
        return ctx.ir(N1_LOGOFF_SIAA, "sem_saudavel")
    return ctx.ir(N1_ENCERRAR, "preserva_saudavel")


def apos_encerrar(ctx: Contexto, ok: bool) -> str:
    if ctx.estado not in (N1_ENCERRAR, N1_LOGOFF_SIAA):
        raise ValueError(ctx.estado)
    if not ok:  # nada enviado: para sem credencial
        ctx.motivo_parada = "encerramento_falhou"
        for m in ctx.pendentes:
            ctx.resultado[m] = "falha_execucao"
        ctx.pendentes = []
        return ctx.ir(PARADO, "encerramento_falhou")
    return ctx.ir(N1_LOGIN)


def apos_login(ctx: Contexto, *, credencial_enviada: bool, ok: bool) -> str:
    if ctx.estado != N1_LOGIN:
        raise ValueError(ctx.estado)
    ctx.credencial_enviada = ctx.credencial_enviada or credencial_enviada
    if not ok:
        for m in ctx.pendentes:
            ctx.resultado[m] = "falha_login" if credencial_enviada else "falha_execucao"
        ctx.pendentes = []
        ctx.motivo_parada = "login_falhou"
        return ctx.ir(PARADO, "login_falhou")
    return ctx.ir(N1_COLETA)


def cancelar(ctx: Contexto) -> str:
    """Cancelamento da API (409/404 no progresso). Antes de credencial: interrompe. Depois: segue."""
    if ctx.credencial_enviada:
        ctx.historico.append((ctx.estado, ctx.estado, "cancelamento_ignorado_pos_credencial"))
        return ctx.estado
    for m in ctx.pendentes:
        ctx.resultado[m] = "cancelada"
    ctx.pendentes = []
    ctx.motivo_parada = "cancelada"
    return ctx.ir(PARADO, "cancelada")


def modulos_tocados(ctx: Contexto) -> set[str]:
    """Módulos que a execução abriu/coletou: nunca inclui saudáveis."""
    return set(ctx.resultado) | set(ctx.pendentes)
