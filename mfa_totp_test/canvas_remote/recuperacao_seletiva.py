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
  * no máximo um N1 POR QUEDA (módulo, evidência) entre execuções diferentes, inclusive depois de
    reinício, reentrega do mesmo pedido, pedido concorrente e falha de persistência: a reserva da
    queda é gravada ANTES de qualquer credencial (``RegistroN1``) e, se a gravação falhar, não há
    credencial. Reserva sem desfecho (reinício no meio) conta como tentada. A API também pode
    repassar as quedas já tentadas (``Pedido.n1_ja_tentados``);
  * ``sem_progresso_autenticado`` bloqueia a queda até uma pessoa liberar;
  * pedido contraditório (alvo também listado como saudável): o alvo fica registrado como
    ``pedido_contraditorio``, não é tocado e a execução não autentica;
  * nenhuma credencial é enviada se a API negar saldo/teto, se a agenda estiver fechada, se faltar
    tempo para o N1 inteiro ou se a execução já tiver enviado credencial;
  * módulo saudável (válido na API e não pedido) nunca é aberto, coletado, publicado nem alvo de R2;
  * publicar exige probe 200 + consumidor sem login (regra atual);
  * cancelamento da API antes de credencial interrompe; depois de credencial, termina e relata;
  * 302 depois de autenticação nova confirmada não repete: bloqueio ``sem_progresso_autenticado``.
"""
from __future__ import annotations

import copy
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
CONTRADITORIO = "pedido_contraditorio"


class RegistroIndisponivel(Exception):
    """A reserva da queda não pôde ser gravada: nenhuma credencial."""


class RegistroN1:
    """Registro durável das quedas que já receberam N1 (simulado; proposta para a API persistir).

    Chave = (módulo, evidência da queda). Estados: ``reservada`` (gravada antes da credencial),
    ``sem_progresso`` (bloqueio que exige pessoa) e ``concluida``. Toda chave presente nega novo N1
    para a mesma queda, qualquer que seja a execução. ``persistir`` recebe o conteúdo inteiro a cada
    mudança (gravação atômica no serviço real); se lançar, a mudança é desfeita e a reserva falha.
    """

    def __init__(self, dados: dict | None = None, persistir=None) -> None:
        self._dados: dict = copy.deepcopy(dados) if dados else {}
        self._persistir = persistir

    @staticmethod
    def _k(chave: tuple) -> str:
        return f"{chave[0]}|{chave[1]}"

    def dados(self) -> dict:
        return copy.deepcopy(self._dados)

    def situacao(self, chave: tuple) -> str | None:
        d = self._dados.get(self._k(chave))
        return d.get("estado") if isinstance(d, dict) else None

    def _gravar(self, antes: dict) -> None:
        if self._persistir is None:
            return
        try:
            self._persistir(copy.deepcopy(self._dados))
        except Exception as exc:  # disco cheio, permissão, I/O: desfaz e falha fechado
            self._dados = antes
            raise RegistroIndisponivel(type(exc).__name__) from exc

    def reservar(self, chaves: list[tuple], execucao_id: str) -> None:
        """Compara-e-reserva: se alguma chave já existe, nada é reservado (pedido concorrente)."""
        if any(self._k(c) in self._dados for c in chaves):
            raise RegistroIndisponivel("ja_reservada")
        antes = copy.deepcopy(self._dados)
        for c in chaves:
            self._dados[self._k(c)] = {"estado": "reservada", "execucao_id": execucao_id}
        self._gravar(antes)

    def desfecho(self, chave: tuple, estado: str) -> bool:
        """Registra o desfecho depois da credencial. Falha aqui não libera nada (a reserva já nega)."""
        antes = copy.deepcopy(self._dados)
        d = self._dados.setdefault(self._k(chave), {"estado": "reservada", "execucao_id": ""})
        d["estado"] = estado
        try:
            self._gravar(antes)
            return True
        except RegistroIndisponivel:
            return False

    def soltar_sem_credencial(self, chave: tuple, execucao_id: str) -> bool:
        """Solta a reserva desta execução quando NENHUMA credencial saiu. Falha ao gravar: a reserva
        fica (lado seguro; só uma pessoa libera)."""
        d = self._dados.get(self._k(chave))
        if not isinstance(d, dict) or d.get("estado") != "reservada" or d.get("execucao_id") != execucao_id:
            return False
        antes = copy.deepcopy(self._dados)
        del self._dados[self._k(chave)]
        try:
            self._gravar(antes)
            return True
        except RegistroIndisponivel:
            return False

    def liberar_por_pessoa(self, chave: tuple) -> None:
        """Só o painel (ação humana) libera uma queda bloqueada para novo N1."""
        antes = copy.deepcopy(self._dados)
        self._dados.pop(self._k(chave), None)
        self._gravar(antes)


@dataclass
class Pedido:
    """O que a API entrega no ``renovar`` (proposta: + motivo e evidência por módulo, sem cookie)."""
    alvos: dict[str, str]                     # módulo -> motivo ("sessao_expirada", "reexpirado", "manual")
    evidencia: dict[str, str]                 # módulo -> hash curto da evidência 302
    saudaveis: frozenset[str] = frozenset()   # válidos na API e fora do pedido
    credencial_permitida: bool = True         # saldo, teto de falhas de login e limite global (API)
    agenda_aberta: bool = True
    tipo: str = "automatica"
    execucao_id: str = ""
    n1_ja_tentados: frozenset = frozenset()   # quedas (módulo, evidência) que a API já viu receber N1


@dataclass
class Contexto:
    pedido: Pedido
    registro: RegistroN1 | None = None   # sem registro durável, não há N1 (falha fechado)
    estado: str = INICIO
    credencial_enviada: bool = False
    n1_usados: set = field(default_factory=set)        # chaves (módulo, classe, evidência)
    resultado: dict = field(default_factory=dict)      # módulo -> "publicado" | motivo do bloqueio
    pendentes: list = field(default_factory=list)
    motivo_parada: str | None = None
    historico: list = field(default_factory=list)
    contraditorio: bool = False
    reservadas: dict = field(default_factory=dict)     # módulo -> chave da queda reservada nesta execução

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
    for m in p.alvos:
        if m in p.saudaveis:  # pedido contraditório: registra, não toca e não autentica
            ctx.resultado[m] = CONTRADITORIO
            ctx.contraditorio = True
    if not ctx.pendentes:
        ctx.motivo_parada = CONTRADITORIO if ctx.contraditorio else "sem_alvo"
        return ctx.ir(PARADO, ctx.motivo_parada)
    if not portal_autenticado:
        return ctx.ir(LOGIN_NORMAL)
    return ctx.ir(N0)


def _chave(ctx: Contexto, m: str, classe: str) -> tuple:
    return (m, classe, ctx.pedido.evidencia.get(m, "-"))


def _queda(ctx: Contexto, m: str) -> tuple | None:
    """Identidade da queda entre execuções. Sem evidência, não há como limitar por queda: None."""
    ev = ctx.pedido.evidencia.get(m)
    return (m, ev) if ev else None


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
        if depois_de_n1 and m in ctx.reservadas and ctx.registro is not None:
            # Desfecho da queda: sem progresso vira bloqueio que exige pessoa. Falha ao gravar o
            # desfecho não libera nada: a reserva já nega novo N1 para a mesma queda.
            r = ctx.resultado.get(m)
            ctx.registro.desfecho(ctx.reservadas[m], "sem_progresso" if r == "sem_progresso_autenticado"
                                  else "concluida" if r == "publicado" else "falhou")
        elif classe in GATILHOS_N1:
            gatilho.append((m, classe))
    if not ctx.pendentes:
        return ctx.ir(CONCLUIDO)
    if depois_de_n1:
        return ctx.ir(CONCLUIDO)
    novos = [(m, c) for m, c in gatilho if _chave(ctx, m, c) not in ctx.n1_usados]
    # Limite por queda entre execuções: queda já tentada (registro durável ou API) não recebe outro N1.
    for m, c in list(novos):
        q = _queda(ctx, m)
        situacao = ctx.registro.situacao(q) if (q and ctx.registro is not None) else None
        if q is not None and (situacao is not None or q in ctx.pedido.n1_ja_tentados):
            ctx.resultado[m] = ("bloqueio_humano_sem_progresso" if situacao == "sem_progresso"
                                else "n1_ja_tentado_nesta_queda")
            ctx.pendentes.remove(m)
            novos.remove((m, c))
    if not ctx.pendentes:
        return ctx.ir(CONCLUIDO, "queda_ja_tentada")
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
    elif ctx.contraditorio:
        negado = CONTRADITORIO
    elif ctx.registro is None:
        negado = "registro_ausente"
    elif any(_queda(ctx, m) is None for m in ctx.pendentes):
        negado = "sem_identidade_da_queda"
    elif not p.credencial_permitida:
        negado = "limite_de_autenticacao"
    elif not p.agenda_aberta and p.tipo == "automatica":
        negado = "agenda_fechada"
    elif restante_s < RESERVA_N1_S:
        negado = "sem_tempo"
    if negado is None:
        # Reserva durável ANTES de qualquer credencial; falhou -> nenhuma credencial.
        chaves = {m: _queda(ctx, m) for m in ctx.pendentes}
        try:
            ctx.registro.reservar(list(chaves.values()), p.execucao_id)
            ctx.reservadas.update(chaves)
        except RegistroIndisponivel as exc:
            negado = "ja_tentado_concorrente" if str(exc) == "ja_reservada" else "registro_indisponivel"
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


def _soltar_reservas(ctx: Contexto) -> None:
    if ctx.credencial_enviada or ctx.registro is None:
        return
    for m, chave in list(ctx.reservadas.items()):
        ctx.registro.soltar_sem_credencial(chave, ctx.pedido.execucao_id)
        del ctx.reservadas[m]


def apos_encerrar(ctx: Contexto, ok: bool) -> str:
    if ctx.estado not in (N1_ENCERRAR, N1_LOGOFF_SIAA):
        raise ValueError(ctx.estado)
    if not ok:  # nada enviado: para sem credencial
        _soltar_reservas(ctx)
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
        if credencial_enviada:
            for m, chave in ctx.reservadas.items():
                ctx.registro.desfecho(chave, "falhou")
        else:
            _soltar_reservas(ctx)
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
    _soltar_reservas(ctx)
    for m in ctx.pendentes:
        ctx.resultado[m] = "cancelada"
    ctx.pendentes = []
    ctx.motivo_parada = "cancelada"
    return ctx.ir(PARADO, "cancelada")


def modulos_tocados(ctx: Contexto) -> set[str]:
    """Módulos que a execução abriu/coletou: nunca inclui saudáveis (nem o alvo contraditório)."""
    return {m for m, r in ctx.resultado.items() if r != CONTRADITORIO} | set(ctx.pendentes)
