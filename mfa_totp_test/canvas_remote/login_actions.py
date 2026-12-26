"""Ações de login dentro do canvas remoto. Não coleta e não usa clique por HWND.

Cada passo confirma o estado atual e a etapa seguinte precisa ser outra tela.
Etapas que a sessão já passou não são exigidas. Segredos só entram com o
canvas do link direto e com a conta esperada confirmada nesta execução.
"""

from __future__ import annotations

import argparse
import re
import time
from dataclasses import dataclass, field, replace
from datetime import datetime

from canvas_remote.login_gate import (
    account_status,
    canvas_phase,
    configured_account,
    configured_entry,
    credential_target,
    entry_match,
    page_layer,
)
from remoteapp_ocr import OcrLine, OcrPage
from totp_algorithm import seconds_remaining, totp_at

_CLICKS = {
    "entrar_office365": "entrar com office365",
    "escolha_conta": "conta institucional",
    "aprovar_entrada": "use sua senha",
    "tempo_limite_push": "use sua senha",
    "forma_de_entrar": "usar minha senha",
    "aprovar_solicitacao": "nao consigo usar o authenticator",
    "verifique_identidade": "metodo de codigo",
    "falha_verificacao_conta": "metodo de codigo",
}
_UNSUPPORTED = {
    "desafio_expirado": "desafio expirado",
    "transacao_invalida": "transacao de autenticacao invalida",
    "solicitacao_negada": "solicitacao negada",
    "desconhecida": "estado nao suportado",
    "erro": "tela de erro",
    "canvas_ausente": "canvas remoto ausente",
    "desconectado": "desconectado",
    "codigo_rejeitado": "erro de codigo",
    "conta_bloqueada": "conta bloqueada",
    "senha_rejeitada": "credencial rejeitada",
}
_TERMINAL = frozenset(
    {
        "desafio_expirado",
        "transacao_invalida",
        "solicitacao_negada",
        "erro",
        "desconectado",
        "codigo_rejeitado",
        "conta_bloqueada",
        "senha_rejeitada",
    }
)
_OCR_NOISE = frozenset({"desconhecida", "canvas_ausente"})
# Passos que entregam credencial no Edge remoto (senha, código, Entrar com senha preenchida).
_ENVIA_CREDENCIAL = frozenset({"senha", "totp", "entrar", "entrar_preenchido"})
# Marca, no log da prova, que esta versão registra a intenção antes de cada envio de credencial.
INSTRUMENTACAO_CREDENCIAL = "instrumentacao credencial ativa"
_SENHA_JA_ENVIADA = frozenset(
    {"aprovar_solicitacao", "verifique_identidade", "falha_verificacao_conta", "inserir_codigo"}
)


@dataclass(frozen=True)
class Observation:
    url: str
    configured_url: str
    expected_account: str
    canvas_present: bool
    state_id: str
    ambiguous: bool
    blob: str
    confirmed_in_run: bool = False
    point: tuple[float, float] | None = None
    account_view: str = ""
    fill_view: str = ""
    capture_id: int = 0
    caixas: tuple[tuple[str, int, int, int, int], ...] = ()
    botao: tuple[float, float] | None = None
    vista: object = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class Step:
    kind: str
    reason: str
    state_id: str = ""
    confirms_account: bool = False


@dataclass(frozen=True)
class Outcome:
    status: str
    reason: str
    actions: int
    capture_id: int = 0
    caixas: tuple[tuple[str, int, int, int, int], ...] = ()
    vista: object = field(default=None, compare=False, repr=False)


class AcaoNaoConfirmada(RuntimeError):
    """A captura da ação não repetiu a decisão. Nenhum clique nem tecla saiu."""

    def __init__(self, motivo: str, observacao: Observation | None = None) -> None:
        super().__init__(motivo)
        self.motivo = motivo
        self.observacao = observacao


_MARGEM_CODIGO = 15


def one_time_code(secret: bytes, unix_time: int) -> str:
    """Código de 6 dígitos. Espera a janela seguinte se faltam 15s ou menos."""
    wait = seconds_remaining(unix_time)
    if wait <= _MARGEM_CODIGO:
        unix_time += wait
    return totp_at(secret, unix_time)


def decide(obs: Observation, sent: frozenset[str] = frozenset()) -> Step:
    """Próxima ação, ou parada, para a tela já classificada."""
    layer = page_layer(obs.url)
    if layer == "autenticacao_microsoft":
        return Step("parar", "autenticacao do windows app local", obs.state_id)

    match = entry_match(obs.url, obs.configured_url)
    if match == "ausente":
        return Step("parar", "link nao configurado", obs.state_id)
    if match == "invalida":
        return Step("parar", "link configurado invalido", obs.state_id)
    if match != "reutilizada":
        return Step("parar", "link divergente da aba", obs.state_id)

    if layer != "sessao_avd":
        return Step("parar", "fora do edge remoto", obs.state_id)
    if not obs.canvas_present:
        return Step("parar", "canvas remoto ausente", obs.state_id)

    phase = canvas_phase(obs.url, obs.state_id)
    if obs.state_id == "siaa_autenticado" and phase == "siaa_autenticado":
        return Step("concluir", "siaa autenticado", obs.state_id)
    if obs.state_id in _TERMINAL:
        return Step("parar", _UNSUPPORTED[obs.state_id], obs.state_id)
    if obs.ambiguous and obs.point is None and obs.state_id in {"aprovar_entrada", "tempo_limite_push"}:
        return Step("esperar", "alvo nao localizado", obs.state_id)
    if obs.ambiguous and not (obs.state_id == "aprovar_solicitacao" and obs.point is not None):
        return Step("parar", "estado ambiguo", obs.state_id)
    if obs.state_id in _UNSUPPORTED:
        return Step("parar", _UNSUPPORTED[obs.state_id], obs.state_id)
    if phase != "login_office_siaa":
        return Step("parar", "estado nao suportado", obs.state_id)

    if obs.state_id in _CLICKS:
        return _click_step(obs)
    if obs.state_id == "insira_senha":
        return _secret_step(obs, sent, "senha", "senha ja enviada")
    if obs.state_id == "inserir_codigo":
        return _secret_step(obs, sent, "totp", "totp ja enviado")
    return Step("parar", "estado nao suportado", obs.state_id)


_LOADING = frozenset({"desconhecida", "canvas_ausente"})
_ACCOUNT_STATES = frozenset({"escolha_conta", "insira_senha", "inserir_codigo"})


def observed_account(obs: Observation) -> str:
    if obs.account_view:
        return obs.account_view
    return account_status(obs.blob, obs.expected_account)


_CONTA_REMOTA = frozenset(
    {
        "insira_senha",
        "aprovar_entrada",
        "tempo_limite_push",
        "aprovar_solicitacao",
        "verifique_identidade",
        "falha_verificacao_conta",
        "inserir_codigo",
    }
)


def observar(view, *, url: str, configured: str, expected: str, confirmed: bool, mark=None) -> Observation:
    """Estado, conta e alvos da mesma captura. A decisão e a ação leem por aqui."""
    from canvas_remote.login_gate import _ocr_page
    from siaa_login_states import classify_login_state

    nota = mark if mark is not None else (lambda _m: None)
    fim = _marcar_duracao(nota, "ocr canvas")
    ocr = _ocr_page(view)
    fim()
    state = classify_login_state(ocr)
    state_id = state.state_id
    ambiguous = state.ambiguous
    point = None
    botao = None
    account_view = ""
    fill_view = ""
    caixas: tuple[tuple[str, int, int, int, int], ...] = ()
    if state_id == "escolha_conta":
        from escolha_conta_selection import formato_variantes, read_account_card

        caixas = caixas_da_escolha(ocr)
        trilha: list[tuple[str, str]] = []
        account_view, card_line = read_account_card(ocr, expected, view.bgr, trace=trilha)
        if trilha:
            nota(f"variantes {formato_variantes(trilha)}")
        if card_line is not None:
            point = (card_line.center_x, card_line.center_y)
    elif state_id in _CONTA_REMOTA:
        account_view = remote_account_view(ocr, view, expected)
    if state_id in {"aprovar_entrada", "tempo_limite_push"}:
        point = ponto_use_senha(view, ocr, nota)
        if point is not None:
            ambiguous = False
    elif state_id == "insira_senha":
        from canvas_remote.password_fill import assess_remote_password

        avaliacao = assess_remote_password(view, ocr)
        fill_view = avaliacao.fill
        botao = avaliacao.enter_xy
        point = _password_point(view, ocr)
    elif state_id == "inserir_codigo":
        point = _code_point(view, ocr)
    elif state_id == "aprovar_solicitacao":
        point = ponto_metodo_alternativo(view, ocr, nota)
    elif state_id != "escolha_conta":
        point = _point_for(ocr, state_id, expected)
    return Observation(
        url,
        configured,
        expected,
        True,
        state_id,
        ambiguous,
        ocr.blob,
        confirmed_in_run=confirmed,
        point=point,
        account_view=account_view,
        fill_view=fill_view,
        capture_id=view.capture_id,
        caixas=caixas,
        botao=botao,
        vista=view,
    )


def confirmar_acao(step: Step, atual: Observation) -> Step:
    """A captura que recebe a ação repete a decisão, ou nada é enviado."""
    if atual.state_id in _TERMINAL:
        raise RuntimeError(_UNSUPPORTED[atual.state_id])
    if atual.state_id in _OCR_NOISE:
        raise AcaoNaoConfirmada("tela em transicao", atual)
    novo = decide(atual)
    if (novo.kind, novo.state_id) == (step.kind, step.state_id):
        return novo
    if novo.kind == "parar":
        raise RuntimeError(novo.reason)
    if novo.state_id != step.state_id:
        raise AcaoNaoConfirmada("estado mudou antes da acao", atual)
    raise AcaoNaoConfirmada(novo.reason, atual)


def _leitura_util(read, anterior: Observation) -> Observation:
    """Quadro de carregamento não substitui a tela que está sendo esperada."""
    novo = read()
    return anterior if novo.state_id in _OCR_NOISE else novo


def transition_kind(obs: Observation, previous: str) -> str:
    """proximo, bloqueio ou espera. Carregamento e a tela anterior continuam em espera."""
    if page_layer(obs.url) == "autenticacao_microsoft" or obs.state_id in _TERMINAL:
        return "bloqueio"
    mesma_escolha = previous == "escolha_conta" and obs.state_id == "escolha_conta"
    if (
        obs.state_id in _ACCOUNT_STATES
        and observed_account(obs) == "divergente"
        and not mesma_escolha
    ):
        return "bloqueio"
    if (
        obs.canvas_present
        and obs.state_id != previous
        and obs.state_id not in _LOADING
    ):
        return "proximo"
    return "espera"


def wait_for_next_state(
    read,
    previous: str,
    *,
    deadline: float,
    transition_sec: float = 30.0,
    now=time.monotonic,
    sleep=time.sleep,
    mark=None,
) -> tuple[Observation, str]:
    """Relê a captura atual sem repetir clique nem envio de segredo."""
    end = min(deadline, now() + transition_sec)
    latest = None
    seen = None
    while True:
        latest = read()
        if mark is not None and latest.state_id != seen:
            mark(
                f"espera estado={latest.state_id} "
                f"ambiguo={'sim' if latest.ambiguous else 'nao'} "
                f"canvas={'sim' if latest.canvas_present else 'nao'}"
            )
            seen = latest.state_id
        if (
            mark is not None
            and previous == "escolha_conta"
            and latest.state_id == "escolha_conta"
            and observed_account(latest) == "divergente"
        ):
            mark("divergencia na espera conta confirmada preservada")
        kind = transition_kind(latest, previous)
        if kind in {"proximo", "bloqueio"} or now() >= end:
            return latest, kind if kind in {"proximo", "bloqueio"} else "expirada"
        sleep(min(0.8, max(0.0, end - now())))


def drive(
    read,
    perform,
    *,
    max_actions: int = 8,
    deadline: float | None = None,
    transition_sec: float = 30.0,
    now=time.monotonic,
    sleep=time.sleep,
    mark=None,
    sent: set[str] | None = None,
    inicial: Observation | None = None,
) -> Outcome:
    """Executa o estado atual e espera a próxima tela reconhecida."""
    confirmed = False
    sent = set() if sent is None else sent
    actions = 0
    reread = None
    instavel = None
    if deadline is None:
        deadline = now() + 180.0
    obs = read() if inicial is None else inicial
    while True:
        obs = replace(obs, confirmed_in_run=confirmed or obs.confirmed_in_run)
        step = decide(obs, frozenset(sent))
        if step.kind == "concluir":
            return Outcome("concluido", step.reason, actions)
        if step.kind == "esperar":
            if step.reason == "nenhum endereco detectado" and reread is not None:
                return Outcome("parado", "conta nao selecionada", actions)
            if reread is None:
                reread = now()
            if now() - reread >= transition_sec or now() >= deadline:
                return _parada(step.reason, actions, obs)
            if mark is not None:
                mark(f"releitura {step.reason}")
            sleep(min(0.8, transition_sec))
            obs = _leitura_util(read, obs)
            continue
        reread = None
        if step.kind == "parar":
            return _parada(step.reason, actions, obs)
        if actions >= max_actions:
            return Outcome("parado", "limite de acoes", actions)
        if now() >= deadline:
            return Outcome("parado", "tempo esgotado", actions)
        inicio_acao = time.perf_counter()
        try:
            perform(step, obs)
        except AcaoNaoConfirmada as exc:
            atual = exc.observacao or obs
            if instavel is None:
                instavel = now()
            if now() - instavel >= transition_sec or now() >= deadline:
                return _parada(exc.motivo, actions, atual)
            if mark is not None:
                mark(f"confirmacao sem acao {exc.motivo}")
            if atual.state_id not in _OCR_NOISE:
                obs = atual
            sleep(min(0.8, transition_sec))
            continue
        instavel = None
        actions += 1
        if mark is not None:
            mark(f"fim acao duracao={time.perf_counter() - inicio_acao:.1f}s")
        if step.confirms_account:
            confirmed = True
        if step.kind in {"senha", "entrar_preenchido"}:
            sent.add("senha")
        elif step.kind == "totp":
            sent.add("totp")
        inicio_transicao = time.perf_counter()
        after, kind = wait_for_next_state(
            read,
            obs.state_id,
            deadline=deadline,
            transition_sec=transition_sec,
            now=now,
            sleep=sleep,
            mark=mark,
        )
        if mark is not None:
            mark(
                f"fim transicao {obs.state_id} "
                f"duracao={time.perf_counter() - inicio_transicao:.1f}s "
                f"resultado={kind}"
            )
        if kind == "expirada":
            motivo = "transicao nao ocorreu"
            if step.kind == "totp" and after.state_id == "inserir_codigo":
                motivo = "ausencia de resposta"
            elif (
                obs.state_id == "escolha_conta"
                and after.state_id == "escolha_conta"
                and observed_account(after) == "divergente"
            ):
                motivo = "outro endereco confirmado"
            return _parada(motivo, actions, after)
        obs = after


def _parada(motivo: str, actions: int, obs: Observation) -> Outcome:
    return Outcome(
        "parado",
        motivo,
        actions,
        capture_id=obs.capture_id,
        caixas=obs.caixas,
        vista=obs.vista,
    )


def navigation_center(page: OcrPage, state_id: str, account: str) -> tuple[float, float] | None:
    """Centro na captura atual. Não clica na janela nativa."""
    if state_id == "escolha_conta":
        from escolha_conta_selection import (
            AccountListStatus,
            resolve_account_list_selection,
        )

        selection = resolve_account_list_selection(page, account)
        if selection.status != AccountListStatus.OK or selection.target is None:
            return None
        return selection.target.center_x, selection.target.center_y

    from siaa_login_states import passo_click_target

    hit, _err = passo_click_target(state_id, page, account)
    if hit is None:
        return None
    return hit.center_x, hit.center_y


def client_action(urls: list[str], configured: str) -> str:
    """abrir, reutilizar, microsoft ou ausente. Não devolve endereço."""
    from canvas_remote.login_gate import entry_match, page_layer

    layers = [page_layer(url) for url in urls]
    matches = [entry_match(url, configured) for url in urls]
    if "conexao_recurso" in layers:
        index = layers.index("conexao_recurso")
        if matches[index] == "reutilizada":
            return "reutilizar"
        return "abrir"
    if "reutilizada" in matches:
        return "reutilizar"
    if "autenticacao_microsoft" in layers:
        return "microsoft"
    return "ausente"


@dataclass
class SinalLogin:
    """Estado do login local compartilhado por toda a execução (obrigatório nos chamadores).

    ``credenciais``: senha/TOTP locais já enviados; nunca são reenviados.
    ``reinicios``: transações locais novas abertas pela execução (no máximo uma)."""

    credenciais: set[str] = field(default_factory=set)
    reinicios: int = 0
    # Link direto reaberto depois do login local, quando o Windows App assentou no catálogo
    # (no máximo uma vez por execução; nunca em laço).
    link_retomado: bool = False

    def pode_reiniciar(self) -> bool:
        return self.reinicios < _MAX_REINICIOS_LOCAIS


_MAX_REINICIOS_LOCAIS = 1


def _goto_no_prazo(page, configured: str, deadline: float) -> None:
    restante_ms = int(max(0.0, deadline - time.monotonic()) * 1000)
    page.goto(configured, wait_until="domcontentloaded", timeout=max(1000, min(45000, restante_ms)))


def _finish_local(page, expected: str, configured: str, deadline: float, mark, *, sinal: SinalLogin) -> str:
    """Conclui o DOM local. Um desafio expirado abre o link configurado uma vez, só se nenhuma
    credencial (senha ou código) foi enviada nesta transação e a execução ainda não reiniciou:
    sem repetir credencial e sem retomar MFA herdado (a transação nova começa do zero).

    ``sinal``: estado compartilhado da execução; recebe as credenciais locais enviadas
    (``senha``/``totp``), inclusive quando a chamada termina em falha."""
    from canvas_remote.local_microsoft import CREDENCIAIS_LOCAIS, complete_local, restart_after

    sent: set[str] = set()
    try:
        result = complete_local(page, expected, deadline, mark=mark, sent=sent)
    finally:
        sinal.credenciais.update(sent & CREDENCIAIS_LOCAIS)
    credencial = bool(sent & CREDENCIAIS_LOCAIS)
    if not restart_after(result, credencial):
        if result == "desafio expirado" and credencial:
            mark("parado transacao expirada apos credencial")
        return result
    if not sinal.pode_reiniciar():
        mark("parado transacao expirada sem reinicio disponivel")
        return result
    if time.monotonic() >= deadline:
        mark("parado tempo esgotado")
        return "tempo esgotado"
    sinal.reinicios += 1
    mark("acao nova autenticacao apos desafio expirado")
    _goto_no_prazo(page, configured, deadline)
    if page_layer(page.url or "") != "autenticacao_microsoft":
        mark("observado retorno ao windows app")
        return "ok"
    novo: set[str] = set()
    try:
        return complete_local(page, expected, deadline, mark=mark, sent=novo)
    finally:
        sinal.credenciais.update(novo & CREDENCIAIS_LOCAIS)


def _camada_legivel(layer: str) -> str:
    return {
        "autenticacao_microsoft": "Microsoft local",
        "conexao_recurso": "Windows App",
        "sessao_avd": "recurso ou canvas",
        "fora_do_cliente": "fora do cliente",
    }.get(layer, layer)


class CapturaInsegura(RuntimeError):
    """A captura não pôde ser sanitizada com segurança: grava-se só o diagnóstico textual."""


# Tela de logon/logoff do Windows no host remoto (nome do usuário acima do status).
_STATUS_LOGON = (
    "fslogix",
    "aguarde o",
    "bem-vindo",
    "bem vindo",
    "welcome",
    "preparando o windows",
    "preparing windows",
    "please wait for",
    "fazendo logoff",
    "signing out",
)


def _linhas_dos_dados(dados) -> list[tuple[str, int, int, int, int]]:
    """Linhas do Tesseract (texto, x0, y0, x1, y1), agrupando as palavras."""
    grupos: dict[tuple, list[int]] = {}
    for indice, texto in enumerate(dados.get("text") or []):
        if not (texto or "").strip():
            continue
        chave = (dados["block_num"][indice], dados["par_num"][indice], dados["line_num"][indice])
        grupos.setdefault(chave, []).append(indice)
    linhas = []
    for indices in grupos.values():
        x0 = min(int(dados["left"][i]) for i in indices)
        y0 = min(int(dados["top"][i]) for i in indices)
        x1 = max(int(dados["left"][i]) + int(dados["width"][i]) for i in indices)
        y1 = max(int(dados["top"][i]) + int(dados["height"][i]) for i in indices)
        texto = " ".join(dados["text"][i].strip() for i in indices)
        linhas.append((texto, x0, y0, x1, y1))
    return linhas


def regioes_do_nome_logon(linhas, largura: int, altura: int):
    """(cobrir, conferir) numa tela de logon do Windows; None se não for tela de logon.

    O nome fica centralizado entre o avatar e o status ("Aguarde o(a) FSLogix..."). Cobre a
    faixa central acima do status e confere uma faixa mais larga.
    """
    from remoteapp_ocr import normalize_text

    status = [
        linha for linha in linhas if any(token in normalize_text(linha[0]) for token in _STATUS_LOGON)
    ]
    if not status:
        return None
    topo = min(linha[2] for linha in status)
    cobrir = (int(largura * 0.25), max(0, topo - int(altura * 0.25)), int(largura * 0.75), topo - 2)
    conferir = (int(largura * 0.12), max(0, int(altura * 0.10)), int(largura * 0.88), topo - 2)
    return cobrir, conferir


def _cobrir_nome_logon(imagem, linhas) -> None:
    """Cobre o nome numa tela de logon e confere por novo OCR. Levanta CapturaInsegura."""
    import cv2
    import pytesseract

    altura, largura = imagem.shape[:2]
    regioes = regioes_do_nome_logon(linhas, largura, altura)
    if regioes is None:
        return
    (cx0, cy0, cx1, cy1), (vx0, vy0, vx1, vy1) = regioes
    if cy1 <= cy0 or vy1 <= vy0:
        raise CapturaInsegura("faixa do nome indefinida")
    cv2.rectangle(imagem, (cx0, cy0), (cx1, cy1), (0, 0, 0), thickness=-1)
    # Linhas de texto centralizadas acima do status também saem (nome mais alto que o comum).
    for _texto, x0, y0, x1, y1 in linhas:
        centro_x, centro_y = (x0 + x1) / 2, (y0 + y1) / 2
        if vx0 <= centro_x <= vx1 and vy0 <= centro_y <= vy1:
            cv2.rectangle(imagem, (x0 - 4, y0 - 4), (x1 + 4, y1 + 4), (0, 0, 0), thickness=-1)
    restante = pytesseract.image_to_string(imagem[vy0:vy1, vx0:vx1])
    if re.search(r"[^\W\d_]{3,}", restante or ""):
        raise CapturaInsegura("texto restante na faixa do nome")


def _ocultar_captura(png: bytes) -> bytes:
    """Apaga da imagem trechos que parecem conta, identificador ou nome no logon do Windows.

    Não altera a página. Levanta CapturaInsegura quando não consegue garantir a sanitização
    (imagem ilegível ou texto restante na faixa do nome): o chamador grava só o texto.
    """
    import cv2
    import numpy as np
    import pytesseract
    from pytesseract import Output

    from tesseract_paths import configure_pytesseract

    configure_pytesseract()
    imagem = cv2.imdecode(np.frombuffer(png, dtype=np.uint8), cv2.IMREAD_COLOR)
    if imagem is None:
        raise CapturaInsegura("imagem ilegivel")
    dados = pytesseract.image_to_data(imagem, output_type=Output.DICT)
    _cobrir_nome_logon(imagem, _linhas_dos_dados(dados))
    for indice, texto in enumerate(dados.get("text") or []):
        bruto = texto or ""
        if "@" not in bruto and len(bruto) < 24 and not re.fullmatch(r"\d{6}", bruto.strip()):
            continue
        x = int(dados["left"][indice])
        y = int(dados["top"][indice])
        largura = int(dados["width"][indice])
        altura = int(dados["height"][indice])
        if largura <= 0 or altura <= 0:
            continue
        cv2.rectangle(imagem, (x, y), (x + largura, y + altura), (0, 0, 0), thickness=-1)
    ok, codificada = cv2.imencode(".png", imagem)
    if not ok:
        raise CapturaInsegura("codificacao recusada")
    return codificada.tobytes()


# 15/12/2026 (revisão do #80): o diagnóstico não depende só do OCR para ocultar dados pessoais —
# a falha investigada é justamente de OCR. Segunda camada, independente do OCR: a imagem inteira é
# pixelada em blocos de ``_BLOCO_ESTRUTURAL`` (≥ 30 px na largura de 1920), o que torna ilegível
# qualquer texto de até esse tamanho (nomes, contas, dados do aluno) e mantém o leiaute (molduras,
# painéis, cores), que é o que a investigação de tela desconhecida/canvas antigo precisa. Nenhuma
# região do canvas remoto tem conteúdo garantidamente não pessoal (abas e títulos podem ter nome),
# então não há região em resolução cheia. Sem imagem decodificável: só os dados técnicos.
_BLOCO_ESTRUTURAL_MIN = 30


def _bloco_estrutural(largura: int) -> int:
    return max(_BLOCO_ESTRUTURAL_MIN, int(round(largura / 64)))


def imagem_estrutural(bgr):
    """Pixelação em blocos EXATOS de ``bloco`` px (média de cada bloco): ilegível por construção, sem
    OCR. As bordas incompletas são preenchidas por replicação antes da média e cortadas depois."""
    import numpy as np

    altura, largura = bgr.shape[:2]
    bloco = _bloco_estrutural(largura)
    ah, al = -(-altura // bloco) * bloco, -(-largura // bloco) * bloco
    img = bgr if bgr.ndim == 3 else bgr[:, :, None]
    cheia = np.pad(img, ((0, ah - altura), (0, al - largura), (0, 0)), mode="edge").astype(np.float32)
    medias = cheia.reshape(ah // bloco, bloco, al // bloco, bloco, img.shape[2]).mean(axis=(1, 3))
    saida = np.repeat(np.repeat(medias, bloco, axis=0), bloco, axis=1)[:altura, :largura]
    saida = np.clip(np.rint(saida), 0, 255).astype(np.uint8)
    return saida if bgr.ndim == 3 else saida[:, :, 0]


def dados_tecnicos_imagem(bgr) -> str:
    """Só números: tamanho, dHash, brilho médio e densidade de bordas numa grade 4x4 (0–f)."""
    import cv2

    from canvas_remote.canvas_actions import dhash

    altura, largura = bgr.shape[:2]
    cinza = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    bordas = cv2.Canny(cinza, 60, 160)
    grade = ""
    for gy in range(4):
        for gx in range(4):
            cel = bordas[gy * altura // 4:(gy + 1) * altura // 4, gx * largura // 4:(gx + 1) * largura // 4]
            grade += "%x" % min(15, int(cel.mean() / 255 * 100))
    return (f"tamanho={largura}x{altura} dhash={dhash(bgr):016x} brilho={int(cinza.mean())} "
            f"bordas4x4={grade}")


def sanitizar_diagnostico(png: bytes) -> tuple[bytes, str]:
    """(png estrutural, dados técnicos). Primeira camada: o OCR de ``_ocultar_captura`` (se o OCR
    falhar, segue — a segunda camada não depende dele). Segunda: pixelação por blocos. Levanta
    CapturaInsegura só quando a imagem não decodifica: o chamador grava só o texto."""
    import cv2
    import numpy as np

    original = cv2.imdecode(np.frombuffer(png, dtype=np.uint8), cv2.IMREAD_COLOR)
    if original is None:
        raise CapturaInsegura("imagem ilegivel")
    tecnico = dados_tecnicos_imagem(original)
    try:
        coberta = cv2.imdecode(np.frombuffer(_ocultar_captura(png), dtype=np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        coberta = None
    base = coberta if coberta is not None and coberta.shape == original.shape else original
    ok, saida = cv2.imencode(".png", imagem_estrutural(base))
    if not ok:
        raise CapturaInsegura("codificacao recusada")
    return saida.tobytes(), tecnico + f" sanitizacao=estrutural bloco={_bloco_estrutural(original.shape[1])}"


def tela_de_codigo_restaurada(state_id: str) -> bool:
    """A primeira leitura remota já é a tela de código. Fechar o Chrome não a renova."""
    return state_id == "inserir_codigo"


def diagnostico_da_parada(
    motivo: str,
    capture_id: int,
    caixas: tuple[tuple[str, int, int, int, int], ...],
) -> str:
    """Texto da decisão. Caixas e captura, sem endereço nem segredo."""
    linhas = [f"motivo={motivo}", f"captura={capture_id}"]
    linhas.extend(
        f"{nome}={x0},{y0},{x1},{y1}" for nome, x0, y0, x1, y1 in caixas
    )
    return "\n".join(linhas) + "\n"


def caixas_da_escolha(page: OcrPage) -> tuple[tuple[str, int, int, int, int], ...]:
    """Regiões do cartão e da lista nesta captura. Sem o texto lido."""
    from escolha_conta_selection import account_card_box, account_picker_list_roi

    saida: list[tuple[str, int, int, int, int]] = []
    for nome, leitor in (("cartao", account_card_box), ("lista", account_picker_list_roi)):
        caixa, _erro = leitor(page)
        if caixa is None:
            continue
        saida.append(
            (nome, int(caixa.x0), int(caixa.y0), int(caixa.x1), int(caixa.y1))
        )
    return tuple(saida)


def _guardar_diagnostico(outcome: Outcome) -> bool:
    """Texto e imagem da captura que decidiu a parada. Devolve se a imagem foi gravada."""
    from pathlib import Path

    pasta = Path(__file__).resolve().parent / "diagnostics"
    pasta.mkdir(parents=True, exist_ok=True)
    texto = diagnostico_da_parada(outcome.reason, outcome.capture_id, outcome.caixas)
    (pasta / "parada-decisao.txt").write_text(texto, encoding="utf-8")
    bgr = getattr(outcome.vista, "bgr", None)
    if bgr is None:
        return False
    import cv2

    from canvas_remote.paradas import preservar

    (pasta / "parada-decisao.png").unlink(missing_ok=True)
    ok, png = cv2.imencode(".png", bgr)
    try:
        if not ok:
            raise CapturaInsegura("codificacao recusada")
        sanitizada, tecnico = sanitizar_diagnostico(png.tobytes())
    except CapturaInsegura:
        preservar(None, texto + "captura=omitida sanitizacao insegura\n", origem="login-decisao")
        return False
    texto += tecnico + "\n"
    (pasta / "parada-decisao.txt").write_text(texto, encoding="utf-8")
    (pasta / "parada-decisao.png").write_bytes(sanitizada)
    preservar(sanitizada, texto, origem="login-decisao")
    return True


def _registrar_parada(page, mark, motivo: str) -> None:
    from pathlib import Path

    pasta = Path(__file__).resolve().parent / "diagnostics"
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "parada-decisao.txt").write_text(motivo.strip() + "\n", encoding="utf-8")
    sanitizada = None
    texto = motivo.strip()
    try:
        sanitizada, tecnico = _guardar_parada(page, "parada-decisao.png")
        texto += "\n" + tecnico
        mark("captura sanitizada parada-decisao")
    except CapturaInsegura:
        texto += "\ncaptura=omitida sanitizacao insegura"
        mark("captura omitida sanitizacao insegura")
    except Exception:
        mark("captura sanitizada indisponivel")
    from canvas_remote.paradas import preservar

    nome = preservar(sanitizada, texto, origem="login")
    mark(f"parada preservada {nome}" if nome else "parada nao preservada")


def _guardar_parada(page, nome: str) -> tuple[bytes, str]:
    from pathlib import Path

    destino = Path(__file__).resolve().parent / "diagnostics" / nome
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.unlink(missing_ok=True)  # nunca deixa a imagem de outra parada no lugar desta
    png = page.screenshot(type="png", timeout=15000)
    sanitizada, tecnico = sanitizar_diagnostico(png)
    destino.write_bytes(sanitizada)
    return sanitizada, tecnico


def _observar_sem_acao(page, mark, segundos: float = 20.0) -> None:
    """Depois da decisão de parar. Só lê a URL; não clica e não navega."""
    ultimo = ""
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        try:
            url = page.url or ""
            nota = f"{_camada_legivel(page_layer(url))} {_location(url)}"
        except Exception:
            nota = "navegando"
        if nota != ultimo:
            mark(f"observacao sem acao {nota}")
            ultimo = nota
        time.sleep(1)
    mark(f"observacao encerrada {ultimo or 'sem leitura'}")


def _location(url: str) -> str:
    """Host e caminho, sem query nem fragmento."""
    from urllib.parse import urlsplit

    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower()
    path = parts.path or "/"
    return f"{host}{path}"


# Com credencial local já enviada, quanto tempo o login local pode ficar na tela (redirecionamento
# silencioso) antes de a execução parar sem repetir credencial.
_ESPERA_LOCAL_REPETIDA = 30.0


def settle_after_local(
    page,
    configured: str,
    expected: str,
    deadline: float,
    mark,
    *,
    link_opened: bool,
    sinal: SinalLogin,
):
    """Catálogo abre o link uma vez. AVD em conexão espera. Canvas segue ao remoto.

    ``sinal`` (obrigatório): com credencial local já enviada nesta execução, outro pedido de
    login local só é observado e para, sem repetir credencial."""
    from canvas_remote.canvas_actions import canvas_ready, canvas_size
    from canvas_remote.local_microsoft import _during_navigation
    from canvas_remote.login_gate import direct_entry
    from canvas_remote.resource_connect import (
        aviso_boas_vindas,
        classify_resource,
        em_transicao_de_retorno,
        follow_client,
        handoff_after_link,
        read_resource_snapshot,
        rota_do_spa,
    )

    seen = ""
    seen_diag = None
    aguardando_canvas = False
    local_bloqueado_desde: float | None = None
    while time.monotonic() < deadline:
        # Vale só a última iteração: a parada por prazo diz "canvas" apenas se a última
        # observação foi a espera do canvas no recurso conectando.
        aguardando_canvas = False
        try:
            pages = list(page.context.pages)
            layers = [page_layer(item.url or "") for item in pages]
        except Exception as exc:
            if not _during_navigation(exc):
                raise
            time.sleep(0.8)
            continue
        bruto = follow_client(layers, link_opened)
        choice = handoff_after_link(bruto, layers)
        assinatura = (
            choice,
            link_opened,
            tuple(layers),
            tuple(_location(item.url or "") for item in pages),
        )
        if assinatura != seen_diag:
            enderecos = ",".join(assinatura[3]) or "sem aba"
            mark(
                "diag "
                f"camada={_camada_legivel(layers[0] if layers else '')} "
                f"url={enderecos} "
                f"estado={choice} "
                f"motivo=follow={bruto} link_aberto={'sim' if link_opened else 'nao'} "
                f"acao=nenhuma esperado=proxima decisao {choice}"
            )
            seen_diag = assinatura
        if choice in {"abrir", "catalogo"} and em_transicao_de_retorno(
            [item.url or "" for item in pages],
            layers,
        ):
            if seen != "transicao":
                mark(f"observado transicao {_location(pages[layers.index('conexao_recurso')].url)}")
                seen = "transicao"
            pronto = _aba_de_recurso(pages, expected)
            if pronto is not None:
                return _seguir_recurso(pronto, mark)
            time.sleep(0.8)
            continue
        if choice == "abrir":
            if not direct_entry(configured):
                mark("parado link configurado invalido")
                return None
            catalog = pages[layers.index("conexao_recurso")]
            catalog.bring_to_front()
            mark(f"observado catalogo {_location(catalog.url)} canvas=ausente")
            catalog.goto(configured, wait_until="domcontentloaded", timeout=45000)
            link_opened = True
            mark("acao abrir link direto")
            page = catalog
            time.sleep(0.8)
            continue
        if choice == "catalogo":
            catalog = pages[layers.index("conexao_recurso")]
            # Catálogo estável (lista de aplicativos/dispositivos, inclusive o callback assentado
            # numa rota do SPA) e, à parte, o aviso de boas-vindas por cima dele: só leitura.
            rota = rota_do_spa(catalog.url or "") or "-"
            aviso = aviso_boas_vindas(catalog)
            if sinal.credenciais and not sinal.link_retomado and direct_entry(configured):
                # 14/12/2026 (rn-c42bcd7f): depois do login local o Windows App assentou no
                # catálogo em vez de voltar ao recurso. Retoma o link direto UMA vez por execução
                # (sem credencial; um novo pedido de login local cai na guarda acima e para).
                sinal.link_retomado = True
                mark(f"observado catalogo {_location(catalog.url)} rota={rota} aviso_boas_vindas={aviso}")
                catalog.bring_to_front()
                catalog.goto(configured, wait_until="domcontentloaded", timeout=45000)
                mark("acao retomar link direto unica")
                page = catalog
                time.sleep(0.8)
                continue
            mark(
                "diag "
                f"camada=Windows App url={_location(catalog.url)} "
                "estado=catalogo "
                "motivo=link ja aberto e nenhuma aba em /webclient/avd/ "
                "acao=parar esperado=nao ha botao conectar nesta decisao"
            )
            mark(
                f"parado catalogo {_location(catalog.url)} canvas={_safe_size(catalog)} conectar=0 "
                f"rota={rota} aviso_boas_vindas={aviso} "
                f"retomada={'sim' if sinal.link_retomado else 'nao'}"
            )
            try:
                _guardar_parada(catalog, "diag-parada.png")
                mark("captura diag-parada.png")
            except Exception as exc:
                mark(f"captura indisponivel {type(exc).__name__}")
            _observar_sem_acao(catalog, mark)
            return None
        if choice == "acompanhar":
            current = _prefer_avd(pages, layers)
            try:
                current.bring_to_front()
                if page_layer(current.url or "") == "autenticacao_microsoft":
                    choice = "autenticar_local"
                    page = current
                else:
                    ready = canvas_ready(current)
                    size = canvas_size(current)
            except Exception as exc:
                if not _during_navigation(exc):
                    raise
                time.sleep(0.8)
                continue
            if choice == "autenticar_local":
                pass
            elif ready:
                mark(f"observado canvas {_location(current.url)} canvas={size}")
                return current
            else:
                snap = read_resource_snapshot(current, expected)
                state = classify_resource(snap)
                if state != "indefinida":
                    mark(
                        f"observado {state} {_location(current.url)} canvas={size} conectar={int(snap.connect_visible)}"
                    )
                    return current
                note = f"{_location(current.url)} canvas={size} conectar=0"
                if note != seen:
                    mark(f"observado conectando {note}")
                    seen = note
                # Canvas ausente, oculto ou trocado: só nova observação, sem nenhuma ação.
                aguardando_canvas = True
                page = current
                time.sleep(0.8)
                continue
        if choice == "autenticar_local":
            # O sinal compartilhado vale também dentro desta chamada: depois de um login local
            # que enviou senha/TOTP, outro pedido nunca chama _finish_local de novo.
            if sinal.credenciais:
                # Pode ser só um redirecionamento silencioso: observa sem agir; para se persistir.
                if local_bloqueado_desde is None:
                    local_bloqueado_desde = time.monotonic()
                    mark("observado autenticacao do windows app local sem nova credencial")
                if time.monotonic() - local_bloqueado_desde >= _ESPERA_LOCAL_REPETIDA:
                    mark("parado autenticacao do windows app local repetida")
                    return None
                time.sleep(0.8)
                continue
            if page_layer(page.url or "") != "autenticacao_microsoft":
                page = pages[layers.index("autenticacao_microsoft")]
            page.bring_to_front()
            mark(f"observado autenticacao microsoft {_location(page.url)}")
            if _finish_local(page, expected, configured, deadline, mark, sinal=sinal) != "ok":
                return None
            continue
        time.sleep(0.8)
    try:
        pages = list(page.context.pages)
    except Exception as exc:
        if not _during_navigation(exc):
            raise
        pages = []
    if _aba_de_recurso(pages, expected) is not None:
        mark("recurso pronto no limite")
    if aguardando_canvas:
        # Prazo global esgotado esperando o canvas do recurso: distinto de credencial recusada.
        mark(f"parado canvas nao ficou pronto {seen}".rstrip())
        return None
    mark(f"parado tempo esgotado {seen}".rstrip())
    return None


def _aba_de_recurso(pages, expected):
    """Canvas pronto ou recurso já classificado. O callback restante fica para depois."""
    from canvas_remote.canvas_actions import canvas_ready
    from canvas_remote.local_microsoft import _during_navigation
    from canvas_remote.resource_connect import classify_resource, read_resource_snapshot

    classificado = None
    for item in pages:
        try:
            if canvas_ready(item):
                return item, "canvas", None
            snap = read_resource_snapshot(item, expected)
            state = classify_resource(snap)
        except Exception as exc:
            if not _during_navigation(exc):
                raise
            continue
        if state != "indefinida" and classificado is None:
            classificado = (item, state, snap)
    return classificado


def _seguir_recurso(pronto, mark):
    """Devolve a aba ao fluxo que já trata Conectar, Entrar e canvas."""
    item, state, snap = pronto
    try:
        item.bring_to_front()
    except Exception:
        pass
    if state == "canvas":
        mark(f"observado canvas {_location(item.url)} canvas={_safe_size(item)}")
    else:
        mark(
            f"observado {state} {_location(item.url)} "
            f"canvas={_safe_size(item)} conectar={int(snap.connect_visible)}"
        )
    return item


def _prefer_avd(pages, layers):
    avd = [item for item, layer in zip(pages, layers) if layer == "sessao_avd"]
    return avd[-1]


def _safe_size(page) -> str:
    from canvas_remote.canvas_actions import canvas_size
    from canvas_remote.local_microsoft import _during_navigation

    try:
        return canvas_size(page)
    except Exception as exc:
        if not _during_navigation(exc):
            raise
        return "ausente"


def execute(cdp_url: str, *, timeout_sec: float = 180.0) -> int:
    """Uma passagem: link direto, recurso e login remoto. Não coleta."""
    from canvas_remote.canvas_actions import CanvasNaoConfirmado, click_shot, open_direct_link, refresh
    from canvas_remote.login_gate import readiness_line
    from canvas_remote.resource_connect import (
        canvas_dispensa_recurso,
        etapa_linha,
        fluxo_linux,
        open_resource,
        read_resource_snapshot,
    )

    configured = configured_entry()
    expected = configured_account()
    holder = {"confirmed": False, "acted": False}
    # Estado explícito da execução: credenciais locais enviadas (nunca reenviar) e reinícios.
    sinal = SinalLogin()
    remote_done: list[str] = []
    resource_done: set[str] = set()
    vistos: set[str] = set()
    started = time.perf_counter()
    deadline = time.monotonic() + timeout_sec
    pw = None

    def mark(message: str) -> None:
        if message.startswith("acao ") and not holder["acted"]:
            holder["acted"] = True
            print(
                f"primeira_acao {datetime.now().isoformat(timespec='seconds')}",
                flush=True,
            )
        print(
            f"{datetime.now().isoformat(timespec='seconds')} "
            f"t={time.perf_counter() - started:.1f}s {message}",
            flush=True,
        )

    print(f"inicio_execucao {datetime.now().isoformat(timespec='seconds')}", flush=True)
    print(INSTRUMENTACAO_CREDENCIAL, flush=True)
    print(readiness_line(), flush=True)

    try:
        pw, page, opened = open_direct_link(cdp_url, configured)
        mark(
            "diag "
            f"camada={_camada_legivel(page_layer(page.url or ''))} "
            f"url={_location(page.url or '')} "
            "estado=entrada motivo=aba escolhida acao=nenhuma esperado=classificar a camada"
        )
        link_opened = opened
        if page_layer(page.url or "") == "autenticacao_microsoft":
            # Login herdado de antes desta execução (nenhuma ação dela ainda): a transação pode
            # estar velha ou no meio de um MFA. Sem presumir idade, abre uma transação nova pelo
            # endereço configurado antes de qualquer credencial (conta como o único reinício).
            if time.monotonic() >= deadline:
                mark("parado tempo esgotado")
                mark(f"etapas {etapa_linha(resource_done, set(remote_done), observed=vistos)}")
                return 1
            sinal.reinicios += 1
            mark("acao nova transacao local na entrada (login herdado)")
            _goto_no_prazo(page, configured, deadline)
            link_opened = True
        if page_layer(page.url or "") == "autenticacao_microsoft":
            mark("autenticacao microsoft local")
            if _finish_local(page, expected, configured, deadline, mark, sinal=sinal) != "ok":
                mark(f"etapas {etapa_linha(resource_done, set(remote_done), observed=vistos)}")
                return 1
            link_opened = False
        elif link_opened and not opened:
            mark("link direto aberto na nova transacao")
        else:
            mark("link direto aberto" if opened else "link direto ja aberto")
        _diagnosticar_windows_app(page, mark)
        from canvas_remote import windows_app_estado as _wae

        inicial = estado_inicial(lambda: _wae.ler(page), mark, deadline)
        if inicial is None:
            mark(f"etapas {etapa_linha(resource_done, set(remote_done), observed=vistos)}")
            return 1
        # Diálogo local estável no início: vai direto à etapa do recurso, sem deixar um canvas
        # momentâneo dispensar a conexão (sequência de 15/12).
        forcar_recurso = inicial in ESTADOS_INICIAIS_DE_RECURSO
        local_na_conexao = False
        retomada = {"feita": False}
        while True:  # uma passagem; no máximo uma retomada da conexão local (CamadaLocalAtiva)
            while True:
                page = settle_after_local(
                    page, configured, expected, deadline, mark, link_opened=link_opened,
                    sinal=sinal,
                )
                if page is None:
                    mark(f"etapas {etapa_linha(resource_done, set(remote_done), observed=vistos)}")
                    return 1
                canvas_up = False
                if not fluxo_linux():
                    try:
                        refresh(page)
                        canvas_up = True
                    except RuntimeError:
                        canvas_up = False
                if forcar_recurso:
                    forcar_recurso = False
                    mark(f"estado inicial {inicial}; etapa do recurso")
                    status, feitos, confirmed = open_resource(page, expected, deadline, mark=mark)
                    resource_done = resource_done | feitos
                elif canvas_dispensa_recurso(canvas_up, read_resource_snapshot(page, expected)):
                    mark("canvas remoto ja visivel; conexao do recurso nao repetida")
                    status, confirmed = "canvas", False
                else:
                    status, feitos, confirmed = open_resource(
                        page, expected, deadline, mark=mark
                    )
                    # Acumula entre passagens: a retomada precisa saber se Conectar ou alguma
                    # credencial do recurso já saiu nesta execução.
                    resource_done = resource_done | feitos
                if status != "autenticar_local":
                    break
                # Login Microsoft local durante "conectando": uma vez por execução e só sem
                # credencial local já enviada (nunca repete senha nem código).
                if local_na_conexao or sinal.credenciais:
                    mark("parado autenticacao do windows app local repetida")
                    mark(f"etapas {etapa_linha(resource_done, set(remote_done), observed=vistos)}")
                    return 1
                local_na_conexao = True
                mark("autenticacao microsoft local durante a conexao")
                if _finish_local(page, expected, configured, deadline, mark, sinal=sinal) != "ok":
                    mark(f"etapas {etapa_linha(resource_done, set(remote_done), observed=vistos)}")
                    return 1
                link_opened = False
            holder["confirmed"] = confirmed
            if status != "canvas":
                mark(f"etapas {etapa_linha(resource_done, set(remote_done), observed=vistos)}")
                return 1
            if time.monotonic() >= deadline:
                mark("parado tempo esgotado")
                mark(f"etapas {etapa_linha(resource_done, set(remote_done), observed=vistos)}")
                return 1

            def read() -> Observation:
                if time.monotonic() >= deadline:
                    raise RuntimeError("tempo esgotado")
                url = page.url or ""
                try:
                    fim = _marcar_duracao(mark, "captura canvas")
                    view = refresh(page)
                    fim()
                except RuntimeError as exc:
                    holder["view"] = None
                    _camada_local_persistente(page, holder, mark)
                    if isinstance(exc, CanvasNaoConfirmado) and str(exc) != holder.get("recusa"):
                        # Identidade do canvas não confirmada: nenhuma captura, nenhuma ação; a espera
                        # segue passiva (canvas_ausente) até o prazo da transição.
                        holder["recusa"] = str(exc)
                        mark(f"observado {exc}")
                    return Observation(
                        url, configured, expected, False, "canvas_ausente", True, ""
                    )
                holder["view"] = view
                if view.escolha and view.escolha != holder.get("escolha"):
                    holder["escolha"] = view.escolha
                    mark(f"observado {view.escolha}")
                obs = observar(
                    view,
                    url=url,
                    configured=configured,
                    expected=expected,
                    confirmed=holder["confirmed"],
                    mark=mark,
                )
                if obs.state_id not in _LOADING:
                    vistos.add(obs.state_id)
                return obs

            def perform(step: Step, obs: Observation) -> None:
                fim = _marcar_duracao(mark, "captura confirmacao")
                view = refresh(page)
                fim()
                atual = observar(
                    view,
                    url=page.url or "",
                    configured=configured,
                    expected=expected,
                    confirmed=holder["confirmed"],
                    mark=mark,
                )
                confirmar_acao(step, atual)
                if step.kind in _ENVIA_CREDENCIAL:
                    # Instrumentação: intenção antes do envio (ver renovador.evidencia_da_etapa).
                    holder["credencial_remota"] = True  # antes do envio: na dúvida, conta como enviada
                    mark(f"intencao credencial {step.kind} remoto")
                if step.kind == "totp":
                    resultado = _enviar_totp(page, mark)
                    if resultado != "enviado":
                        raise RuntimeError(resultado)
                elif step.kind == "senha":
                    from canvas_remote.password_fill import substituir_senha_remota

                    def substituir() -> None:
                        _type_secret(page, _load_password(), confirmar=False)

                    resultado = substituir_senha_remota(
                        atual.point,
                        atual.botao,
                        lambda xy: click_shot(view, xy[0], xy[1]),
                        substituir,
                        lambda xy: click_shot(view, xy[0], xy[1]),
                    )
                    if resultado != "substituida":
                        raise RuntimeError(resultado)
                else:
                    click_shot(view, atual.point[0], atual.point[1])
                if step.confirms_account:
                    holder["confirmed"] = True
                remote_done.append(
                    "senha" if step.kind in {"senha", "entrar_preenchido"} else step.kind if step.kind == "totp" else step.reason
                )
                mark(f"acao {step.kind} {step.reason}")

            from canvas_remote.janela_remota import PreparoJanela

            preparo = PreparoJanela(
                lambda: refresh(page),
                lambda vista, ponto: click_shot(vista, ponto[0], ponto[1]),
                mark,
            )

            def ajustar(obs: Observation) -> bool:
                vista = holder.get("view")
                if vista is None:
                    return False
                return preparo.ajustar(vista, obs.state_id not in _OCR_NOISE)

            em_branco = _leitor_em_branco(page)  # None com a opção desligada: chamada igual à de antes
            try:
                opening = _wait_known_remote(read, deadline, mark, ajustar=ajustar,
                                             diagnosticar=lambda obs: diagnosticar_desconhecida(page, obs, mark),
                                             **({"em_branco": em_branco} if em_branco else {}))
                if opening is None:
                    mark("parado tempo esgotado")
                    mark(f"etapas {etapa_linha(resource_done, set(remote_done), observed=vistos)}")
                    return 1
                if tela_de_codigo_restaurada(opening.state_id):
                    mark("parado tela antiga de inserir codigo")
                    _registrar_parada(page, mark, "tela antiga de inserir codigo")
                    mark(f"etapas {etapa_linha(resource_done, set(remote_done), observed=vistos)}")
                    return 1
                already = {"senha"} if opening.state_id in _SENHA_JA_ENVIADA else set()
                if already:
                    holder["credencial_remota"] = True  # senha herdada: trata como enviada
                    mark("senha desta sessao nao sera repetida")
                outcome = drive(
                    read,
                    perform,
                    deadline=deadline,
                    mark=mark,
                    sent=already,
                    inicial=opening,
                )
            except RuntimeError as exc:
                from canvas_remote.resource_connect import _CREDENCIAL_RECURSO

                motivo = motivo_sem_retomada(
                    exc,
                    retomada_feita=retomada["feita"],
                    credencial_enviada=bool(sinal.credenciais or (resource_done & _CREDENCIAL_RECURSO)
                                            or holder.get("credencial_remota")),
                    conectar_acionado="configuracoes_sessao" in resource_done,
                    prazo_esgotado=time.monotonic() >= deadline,
                )
                if motivo is None:
                    retomada["feita"] = True
                    link_opened = False  # mesma aba, sem reabrir o link
                    holder.update(camada_local=None, camada_local_n=0, view=None, recusa=None)
                    mark("retomada conexao local unica (configuracoes da sessao, nenhuma credencial, "
                         "conectar nao acionado)")
                    continue
                if isinstance(exc, CamadaLocalAtiva):
                    mark(f"retomada recusada {motivo}")
                mark(f"parado {exc}")
                _registrar_parada(page, mark, str(exc))
                mark(f"etapas {etapa_linha(resource_done, set(remote_done), observed=vistos)}")
                return 1
            break
        omissao = (
            "nao_exercitada"
            if outcome.status == "concluido" and outcome.actions == 0
            else "nao_alcancada"
        )
        if omissao == "nao_exercitada":
            mark("login nao reiniciado")
        mark(f"etapas {etapa_linha(resource_done, set(remote_done), omissao=omissao, observed=vistos)}")
        mark(f"{outcome.status} {outcome.reason} acoes {outcome.actions}")
        if outcome.status != "concluido":
            if outcome.capture_id:
                imagem = _guardar_diagnostico(outcome)
                mark(
                    f"diagnostico captura={outcome.capture_id} "
                    f"caixas={len(outcome.caixas)} "
                    f"imagem={'sim' if imagem else 'nao'}"
                )
            else:
                _registrar_parada(page, mark, outcome.reason)
        if outcome.reason == "falha ao verificar a conta":
            anterior = remote_done[-1] if remote_done else "nenhuma"
            mark(f"etapa anterior {anterior}")
            try:
                _guardar_parada(page, "falha-verificacao.png")
                mark("captura sanitizada falha-verificacao")
            except Exception:
                mark("captura sanitizada indisponivel")
        return 0 if outcome.status == "concluido" else 1
    finally:
        if pw is not None:
            pw.stop()
        print(f"termino_execucao {datetime.now().isoformat(timespec='seconds')}", flush=True)


_UNKNOWN_LIMIT = 20.0
# Carregamento reconhecido do Windows App (10/12/2026, rn-f85bf395): a tela "Carregar seu
# aplicativo está demorando um pouco mais do que o esperado" era lida como desconhecida e parava
# no limite de 20 s. Nas 24 aberturas bem-sucedidas o desconhecido durou 4,1–18,9 s. O limite
# próprio só vale com a frase explícita; tela em branco e outras desconhecidas continuam em 20 s.
_LOADING_LIMIT = 90.0
# A espera acima corre dentro do orçamento de login (180 s, prova_sessao._LOGIN_BUDGET), que ainda
# precisa do login remoto depois dela: da tela do Office até "login concluido" foram 38–101 s
# (execuções de 03/12 a 12/12; amostra, não máximo garantido). Depois de uma espera de
# carregamento, nenhum quadro de espera entra nessa reserva: a execução para com
# ``carregamento_lento reserva_login``. Carregamento visto pela 1ª vez já dentro da reserva não
# ganha espera própria e segue a regra de 20 s da tela desconhecida (comportamento anterior).
_RESERVA_LOGIN_REMOTO = 105.0
_CARREGAMENTO = (
    r"carregar seu aplicativo esta demorando",
    r"demorando um pouco mais do que o esperado",
    r"loading your app is taking longer than expected",
    r"taking a little longer than expected",
)


def carregamento_reconhecido(blob: str) -> bool:
    """Frase explícita de carregamento do Windows App; nunca a palavra "carregar" sozinha."""
    from siaa_login_states import _match

    return _match(blob or "", *_CARREGAMENTO)


def diagnosticar_desconhecida(page, obs: "Observation", mark) -> None:
    """Na parada por tela desconhecida (15/12/2026, três automáticas sobre a mesma tela): registra
    os critérios do portal (0/1 e nomes fixos), os canvas da página local, a diferença entre o canvas
    classificado e a página inteira, e preserva a captura CLASSIFICADA (sanitizada). Antes só a
    página inteira, tirada depois, era guardada — não necessariamente os pixels da decisão."""
    import cv2
    import numpy as np

    from canvas_remote.canvas_actions import diferenca_canvas_pagina, dhash, inventario_canvas
    from siaa_login_states import criterios_portal

    mark(f"diagnostico {criterios_portal(obs.blob)}")
    mark(f"diagnostico {inventario_canvas(page)}")
    vista = getattr(obs, "vista", None)
    pagina = None
    try:
        png = page.screenshot(type="png", timeout=15000)
        pagina = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        pagina = None
    if vista is not None:
        mark(f"diagnostico captura canvas_x_pagina {diferenca_canvas_pagina(vista, pagina)} "
             f"canvas={vista.shot_w}x{vista.shot_h} tela_dhash={dhash(vista.bgr):016x}")
        _preservar_vista(vista, "login-canvas")


def _preservar_vista(vista, origem: str) -> None:
    import cv2

    from canvas_remote.paradas import preservar

    texto = f"captura={vista.capture_id} origem=canvas_classificado"
    try:
        ok, png = cv2.imencode(".png", vista.bgr)
        if not ok:
            raise CapturaInsegura("codificacao recusada")
        sanitizada, tecnico = sanitizar_diagnostico(png.tobytes())
        preservar(sanitizada, texto + "\n" + tecnico, origem=origem)
    except Exception:
        # Sem sanitização garantida: só os dados técnicos (quando a imagem ainda é lida).
        try:
            texto += "\n" + dados_tecnicos_imagem(vista.bgr)
        except Exception:
            pass
        preservar(None, texto + "\ncaptura=omitida sanitizacao insegura", origem=origem)


class CamadaLocalAtiva(RuntimeError):
    """O laço remoto perdeu o canvas e a camada local do Windows App mostra um estado conhecido."""

    def __init__(self, estado: str) -> None:
        super().__init__(f"camada local ativa {estado}")
        self.estado = estado


# Retomada da conexão local (15/12/2026): o diálogo "Nas configurações da sessão" voltou depois que o
# fluxo já estava no reconhecimento remoto. Uma única volta à etapa do recurso (que clica Conectar no
# máximo uma vez), só sem nenhuma credencial enviada na execução e com Conectar ainda não acionado.
ESTADO_RETOMAVEL = "dialogo:configuracoes_sessao"


def motivo_sem_retomada(exc: BaseException, *, retomada_feita: bool, credencial_enviada: bool,
                        conectar_acionado: bool, prazo_esgotado: bool) -> str | None:
    """None = pode retomar; senão o motivo (registrado) de não retomar. Função pura."""
    if not isinstance(exc, CamadaLocalAtiva):
        return "nao e camada local"
    if exc.estado != ESTADO_RETOMAVEL:
        return f"estado {exc.estado} nao retomavel"
    if retomada_feita:
        return "retomada ja feita"
    if credencial_enviada:
        return "credencial ja enviada"
    if conectar_acionado:
        return "conectar ja acionado"
    if prazo_esgotado:
        return "prazo esgotado"
    return None


# Estado inicial estável (15/12/2026): escolhe o caminho antes de qualquer ação. Estado conhecido e
# estável segue na hora. Diálogo não reconhecido ou dois canvas ativos (ambiguidade) que persistem até
# ``LIMITE_ESTADO_INICIAL`` interrompem a execução sem ação. Página em branco, ilegível ou instável
# (canvas que aparece e some) segue para o fluxo existente, que tem esperas e paradas próprias.
ESTADOS_INICIAIS_ACEITOS = frozenset({
    "sessao_ativa", "carregando", "catalogo", "autenticacao_microsoft", "desconectada",
    "dialogo:configuracoes_sessao", "dialogo:login_recurso",
})
ESTADOS_INICIAIS_DE_RECURSO = frozenset({"dialogo:configuracoes_sessao", "dialogo:login_recurso"})
LIMITE_ESTADO_INICIAL = 20.0


def _ambigua(leitura) -> bool:
    ativos = [c for c in (leitura or {}).get("canvases") or ()
              if c.get("w", 0) >= 400 and c.get("h", 0) >= 300]
    return len(ativos) > 1


def estado_inicial(ler_uma, mark, deadline: float, *, limite: float = LIMITE_ESTADO_INICIAL,
                   dormir=None, agora=None) -> str | None:
    """Estado estável aceito, ``indefinido`` (segue o fluxo existente) ou None (parada registrada)."""
    from canvas_remote import windows_app_estado as wae

    dormir = dormir or time.sleep
    agora = agora or time.monotonic
    fim = min(deadline, agora() + limite)
    anterior = None
    while True:
        ultima: dict = {}

        def ler_e_guardar():
            ultima["v"] = ler_uma()
            return ultima["v"]

        estado, seq = wae.estado_estavel(ler_e_guardar, leituras=3, intervalo=0.5, dormir=dormir)
        if estado == "desconhecido" and _ambigua(ultima.get("v")):
            estado = "canvas_ambiguo"
        if estado != anterior:
            mark(f"windows_app estado={estado} leituras={seq}")
            anterior = estado
        if estado in ESTADOS_INICIAIS_ACEITOS:
            return estado
        if agora() >= fim:
            if estado in {"dialogo:outro", "canvas_ambiguo"}:
                mark(f"parado windows_app estado {estado}")
                return None
            mark(f"windows_app estado inicial indefinido ({estado}); segue o fluxo existente")
            return "indefinido"
        dormir(1.0)


# 15/12/2026 (prova do #80): sem canvas utilizável, o laço remoto agora confere a camada LOCAL do
# Windows App. Um diálogo local conhecido (configurações da sessão, login do recurso) ou a sessão
# desconectada, visto em ``LEITURAS_CAMADA_LOCAL`` leituras seguidas (~1 s cada), encerra o
# reconhecimento remoto com motivo explícito, em vez de esperar 20 s como "tela desconhecida". Não
# clica: voltar à etapa do recurso dentro da mesma execução é a fase 2 da proposta.
LEITURAS_CAMADA_LOCAL = 3


def _camada_local_persistente(page, holder: dict, mark) -> None:
    from canvas_remote import windows_app_estado as wae

    estado = wae.classificar(wae.ler(page))
    interrompe = estado in wae.LOCAIS_CONHECIDOS or estado == "dialogo:outro"
    if interrompe and estado == holder.get("camada_local"):
        holder["camada_local_n"] = holder.get("camada_local_n", 1) + 1
    else:
        holder["camada_local"], holder["camada_local_n"] = estado, 1
    if interrompe and holder["camada_local_n"] == 1:
        mark(f"observado camada local {estado}")
    if interrompe and holder["camada_local_n"] >= LEITURAS_CAMADA_LOCAL:
        raise CamadaLocalAtiva(estado)


def _diagnosticar_windows_app(page, mark) -> None:
    """Etapa inicial (só leitura): estado estável do Windows App antes de qualquer decisão. Nesta
    fase só registra; não muda o caminho."""
    from canvas_remote import windows_app_estado as wae

    ultima: dict = {}

    def ler_uma():
        ultima["l"] = wae.ler(page)
        return ultima["l"]

    try:
        estado, seq = wae.estado_estavel(ler_uma, leituras=3, intervalo=0.5)
    except Exception as exc:  # noqa: BLE001
        mark(f"windows_app estado=indisponivel {type(exc).__name__}")
        return
    l = ultima.get("l") or {}
    # Idade da aba (carga do cliente web) e canvas do cliente: para medir se o reaproveitamento
    # prolongado da mesma aba acompanha os estados inválidos.
    canvas = l.get("canvases") or []
    mark(f"windows_app estado={estado} leituras={seq} aba_carregada_ha_s={l.get('carregada_ha_s', '?')} "
         f"canvas_total={len(canvas)} canvas_unused={sum(1 for c in canvas if c.get('unused'))}")


def unknown_should_stop(elapsed: float) -> bool:
    """Estado desconhecido repetido não ocupa o prazo inteiro da prova."""
    return elapsed >= _UNKNOWN_LIMIT


def unknown_diagnosis(blob: str) -> str:
    """Sinais da leitura, sem o texto da conta."""
    from siaa_login_states import _match

    def flag(name: str, *patterns: str) -> str:
        return f"{name}={int(_match(blob, *patterns))}"

    return " ".join(
        (
            flag("tempo_limite", r"solicitar tempo limite", r"nao recebemos sua aprovacao"),
            flag("use_sua_senha", r"use sua senha", r"use your password"),
            flag("avancar", r"toque em avancar", r"enviar outra solicitacao"),
            flag("transacao_invalida", r"nao e mais valida", r"transacao de autenticacao"),
            flag("aprovar_entrada", r"aprovar entrada"),
        )
    )


def _leitor_em_branco(page):
    """Edge remoto em branco **e** sessão local ativa no DOM do Windows App. None com a opção desligada.
    Desconexão, diálogo local ou DOM sem resposta: não é espera de carregamento."""
    from canvas_remote import edge_em_branco as eb
    from canvas_remote import windows_app_estado as wae

    if not eb.ligada():
        return None
    return lambda obs: eb.em_branco(obs.vista) and wae.classificar(wae.ler(page)) == "sessao_ativa"


def _wait_known_remote(read, deadline: float, mark, ajustar=None, diagnosticar=None,
                       em_branco=None) -> Observation | None:
    """Espera o Edge remoto classificar. Devolve a leitura já feita.

    Só clica por `ajustar` (janela do Edge remoto restaurada e aviso "Restaurar páginas"),
    antes de qualquer credencial remota. Depois de um ajuste a tela é lida de novo.

    ``em_branco(obs)`` (opcional, ver ``edge_em_branco``) reconhece o Edge aberto e ainda sem
    conteúdo, que ganha espera própria sem nenhuma ação.
    """
    from canvas_remote import edge_em_branco as eb

    last = None
    unknown_since = None
    loading_since = None
    branco_since = None
    ruido_since = None  # início da sequência sem tela conhecida; a espera em branco não o reinicia
    reserva_avisada = False
    while time.monotonic() < deadline:
        obs = read()
        if obs.state_id != last:
            mark(
                f"observado remoto estado={obs.state_id} "
                f"ambiguo={'sim' if obs.ambiguous else 'nao'} "
                f"canvas={'sim' if obs.canvas_present else 'nao'}"
            )
            last = obs.state_id
        carregando = obs.state_id == "desconhecida" and carregamento_reconhecido(obs.blob)
        restante = deadline - time.monotonic()
        if loading_since is not None and obs.state_id in _OCR_NOISE and restante <= _RESERVA_LOGIN_REMOTO:
            # Depois de uma espera de carregamento, nenhum quadro de espera (carregamento ou
            # desconhecida) entra na reserva do login remoto: para aqui, antes de credencial remota.
            mark(f"parado diagnostico carregamento_lento reserva_login restante={restante:.0f}s")
            raise RuntimeError(f"diagnostico carregamento_lento reserva_login restante={restante:.0f}s")
        if carregando and restante <= _RESERVA_LOGIN_REMOTO:
            # Carregamento visto pela primeira vez já sem a reserva: nada de espera própria; o
            # quadro segue a regra da tela desconhecida (20 s), exatamente como antes do #73.
            if not reserva_avisada:
                mark(f"observado remoto carregamento sem espera propria reserva_login={_RESERVA_LOGIN_REMOTO:.0f}s")
                reserva_avisada = True
            carregando = False
        if carregando:
            # Mensagem explícita do Windows App: o aplicativo remoto ainda está abrindo. Espera
            # própria e limitada (contada desde a 1ª vez, nunca reiniciada), sem ação nenhuma;
            # não consome o limite de tela desconhecida. Prazo global continua no laço.
            agora = time.monotonic()
            if loading_since is None:
                loading_since = agora
                mark(f"observado remoto carregamento_reconhecido limite={_LOADING_LIMIT:.0f}s")
            elif agora - loading_since >= _LOADING_LIMIT:
                mark(f"parado diagnostico carregamento_lento decorrido={agora - loading_since:.0f}s")
                raise RuntimeError(f"diagnostico carregamento_lento decorrido={agora - loading_since:.0f}s")
            unknown_since = None
            time.sleep(1.0)
            continue
        agora = time.monotonic()
        if obs.state_id not in _OCR_NOISE:
            ruido_since = None
        elif ruido_since is None:
            ruido_since = agora
        branco = em_branco is not None and obs.state_id == "desconhecida" and obs.canvas_present and em_branco(obs)
        if branco and branco_since is None:
            branco_since = agora
            mark(f"observado remoto edge_em_branco limite={eb.LIMITE_S:.0f}s")
        if branco_since is not None and ruido_since is not None:
            # Só depois dos 20 s de sempre: esta espera nunca para antes do que a regra atual pararia.
            alem = unknown_should_stop(agora - ruido_since)
            motivo = ("limite" if branco and agora - branco_since >= eb.LIMITE_S
                      else "reserva_login" if restante <= _RESERVA_LOGIN_REMOTO else "")
            if alem and motivo:
                detalhe = f"edge_em_branco {motivo} decorrido={agora - branco_since:.0f}s restante={restante:.0f}s"
                mark(f"parado diagnostico {detalhe}")
                raise RuntimeError(f"diagnostico {detalhe}")
        if branco:
            unknown_since = None
            time.sleep(1.0)
            continue
        if ajustar is not None and obs.canvas_present and ajustar(obs):
            # Reclassifica a tela depois do ajuste; a espera limitada recomeça.
            last = None
            unknown_since = None
            ruido_since = None
            continue
        if obs.canvas_present and obs.state_id not in _OCR_NOISE:
            return obs
        if obs.state_id in _OCR_NOISE:
            if unknown_since is None:
                unknown_since = time.monotonic()
            elif unknown_should_stop(time.monotonic() - unknown_since):
                detail = unknown_diagnosis(obs.blob)
                if eb.erro_da_pagina(obs.blob):
                    detail = f"erro_pagina=1 {detail}"
                if diagnosticar is not None:
                    try:
                        diagnosticar(obs)  # só registro; nunca muda a decisão
                    except Exception as exc:  # pragma: no cover - diagnóstico não derruba a parada
                        mark(f"diagnostico portal indisponivel {type(exc).__name__}")
                mark(f"parado diagnostico {detail}")
                raise RuntimeError(f"diagnostico {detail}")
        else:
            unknown_since = None
        time.sleep(1.0)
    mark("observado remoto estado indefinido ate o limite")
    return None


def _marcar_duracao(mark, nome: str):
    inicio = time.perf_counter()
    mark(f"inicio {nome}")

    def fim(**campos: str) -> None:
        extra = "".join(f" {chave}={valor}" for chave, valor in campos.items())
        mark(f"fim {nome} duracao={time.perf_counter() - inicio:.1f}s{extra}")

    return fim


def faixa_dialogo(largura: int, altura: int) -> tuple[int, int, int, int]:
    """Centro do canvas, onde o diálogo da Microsoft aparece."""
    return (
        int(largura * 0.32),
        int(altura * 0.35),
        int(largura * 0.68),
        int(altura * 0.78),
    )


def faixa_link_senha(titulo: OcrLine, largura: int) -> tuple[int, int, int, int] | None:
    """Faixa fina abaixo do título. O link azul tem poucos pixels de altura."""
    y0 = int(titulo.box_bottom + 145)
    y1 = int(titulo.box_bottom + 200)
    x0 = int(largura * 0.36)
    x1 = int(largura * 0.58)
    if y1 <= y0 or x1 <= x0:
        return None
    return x0, y0, x1, y1


def faixa_link_ampliada(
    titulo: OcrLine, largura: int, altura: int
) -> tuple[int, int, int, int] | None:
    """Faixa alta ancorada no título. Cobre o cartão de número de Aprovar entrada."""
    x0 = max(0, int(titulo.box_left) - 24)
    x1 = min(largura, int(titulo.box_left) + 220)
    y0 = max(0, int(titulo.box_bottom) + 120)
    y1 = min(altura, int(titulo.box_bottom) + 280)
    if y1 <= y0 or x1 <= x0:
        return None
    return x0, y0, x1, y1


def titulo_use_senha(lines) -> OcrLine | None:
    achados = [
        line
        for line in lines
        if line.has_box()
        and (
            ("tempo" in line.normalized() and "limite" in line.normalized())
            or ("aprovar" in line.normalized() and "entrada" in line.normalized())
        )
    ]
    if len(achados) != 1:
        return None
    return achados[0]


def ponto_unico_use_senha(lines) -> tuple[float, float] | None:
    from siaa_login_states import _lines_use_sua_senha

    found = _lines_use_sua_senha(OcrPage(tuple(lines), 1, 1))
    if len(found) != 1 or not found[0].has_box():
        return None
    return found[0].center_x, found[0].center_y


def localizar_link_use_senha(view, titulo: OcrLine):
    """Primeiro a faixa fina. Se ela não lê o link, a faixa alta do mesmo título.

    O ponto volta nas coordenadas da captura. O recorte ampliado não muda a escala.
    """
    faixa = faixa_link_senha(titulo, view.shot_w)
    if faixa is not None:
        ponto = ponto_unico_use_senha(_ler_cinza(view, faixa, psm=7))
        if ponto is not None:
            return ponto, "faixa", faixa
    ampla = faixa_link_ampliada(titulo, view.shot_w, view.shot_h)
    if ampla is None:
        return None, "ausente", None
    ponto = ponto_unico_use_senha(_ler_cinza(view, ampla, psm=6))
    if ponto is None:
        return None, "ausente", ampla
    return ponto, "ampliada", ampla


def faixa_metodo_alternativo(
    titulo: OcrLine, largura: int, altura: int
) -> tuple[int, int, int, int] | None:
    """Abaixo do quadro do número até o fim do cartão. Cobre o diálogo a 100 % e a 125 %."""
    x0 = max(0, int(titulo.box_left) - 24)
    x1 = min(largura, int(titulo.box_left) + 480)
    y0 = max(0, int(titulo.box_bottom) + 160)
    y1 = min(altura, int(titulo.box_bottom) + 420)
    if y1 <= y0 or x1 <= x0:
        return None
    return x0, y0, x1, y1


def ponto_metodo_alternativo(view, page: OcrPage, mark=None) -> tuple[float, float] | None:
    """Link do método alternativo. Sem o título de Aprovar solicitação não há ponto.

    O link azul fino some na leitura da página inteira; a faixa do título o relê.
    """
    from siaa_login_states import (
        linhas_metodo_alternativo,
        linhas_metodo_alternativo_na_faixa,
        titulo_aprovar_solicitacao,
    )

    titulo = titulo_aprovar_solicitacao(page)
    ponto = None
    origem = "sem_titulo"
    if titulo is not None:
        achados = linhas_metodo_alternativo(page)
        origem = "pagina"
        if not achados:
            faixa = faixa_metodo_alternativo(titulo, view.shot_w, view.shot_h)
            lidas = _ler_cinza(view, faixa, psm=6) if faixa is not None else []
            achados = linhas_metodo_alternativo_na_faixa(OcrPage(tuple(lidas), view.shot_w, view.shot_h))
            origem = "faixa"
        if len(achados) == 1 and achados[0].has_box():
            ponto = (achados[0].center_x, achados[0].center_y)
        elif len(achados) > 1:
            origem = "varios"
    if mark is not None:
        mark(
            f"ocr_link metodo_alternativo titulo={'sim' if titulo is not None else 'nao'} "
            f"alvo={'sim' if ponto is not None else 'nao'} origem={origem}"
        )
    return ponto


def _ler_cinza(view, box: tuple[int, int, int, int], psm: int = 7):
    """Leitura sem contraste. O contraste apaga o link azul fino."""
    import cv2
    from remoteapp_ocr import _read_crop_gray

    x0, y0, x1, y1 = box
    x1 = min(view.shot_w, max(x0 + 1, x1))
    y1 = min(view.shot_h, max(y0 + 1, y1))
    x0 = max(0, min(x0, x1 - 1))
    y0 = max(0, min(y0, y1 - 1))
    crop = view.bgr[y0:y1, x0:x1]
    if crop.size == 0:
        return []
    enlarged = cv2.resize(crop, None, fx=3.0, fy=3.0, interpolation=cv2.INTER_CUBIC)
    gray = cv2.cvtColor(enlarged, cv2.COLOR_BGR2GRAY)
    lines, _words = _read_crop_gray(
        gray, view.shot_w, view.shot_h, x0, y0, 3.0, psm
    )
    return lines


def ponto_use_senha(view, page: OcrPage, mark=None) -> tuple[float, float] | None:
    """Link pelo título do diálogo e faixas abaixo dele. A página inteira só sem título."""
    from canvas_remote.canvas_actions import read_region

    linhas = read_region(view, faixa_dialogo(view.shot_w, view.shot_h), psm=6)
    titulo = titulo_use_senha(linhas)
    if titulo is None:
        ponto, origem = locate_use_password_link(view, page), "pagina"
    else:
        ponto, origem, _faixa = localizar_link_use_senha(view, titulo)
    if mark is not None:
        mark(
            f"ocr_link use_senha titulo={'sim' if titulo is not None else 'nao'} "
            f"alvo={'sim' if ponto is not None else 'nao'} origem={origem}"
        )
    return ponto


def locate_use_password_link(view, page: OcrPage):
    """Uma linha Use sua senha. A faixa inferior só entra se a página inteira não a viu."""
    from canvas_remote.canvas_actions import read_region
    from siaa_login_states import _lines_use_sua_senha, password_link_box

    lines = _lines_use_sua_senha(page)
    if len(lines) == 1:
        return lines[0].center_x, lines[0].center_y
    if len(lines) > 1:
        return None
    box = password_link_box(page)
    if box is None:
        return None
    extra = read_region(view, box, psm=6)
    found = _lines_use_sua_senha(OcrPage(tuple(extra), page.width, page.height))
    if len(found) != 1:
        return None
    return found[0].center_x, found[0].center_y


def veredito_das_leituras(expected: str, passes: list[list[str]]) -> str:
    """Igualdade exata. Leituras diferentes não confirmam nem viram outra conta.

    Outra conta exige que todas as leituras com endereço completo tragam o
    mesmo endereço, diferente do esperado. Um endereço só do mesmo domínio
    não confirma. Uma leitura que recupera o endereço inteiro confirma.
    """
    from senha_field_account import account_emails_equal, normalize_account_compare

    groups: list[list[str]] = []
    for tokens in passes:
        found: list[str] = []
        for token in tokens:
            key = normalize_account_compare(token)
            if not key or "@" not in key or key in found:
                continue
            found.append(key)
        groups.append(found)
    if any(account_emails_equal(expected, token) for group in groups for token in group):
        return "confirmada"
    present = [group for group in groups if group]
    if not present:
        return "nao_visivel"
    if any(len(group) != 1 for group in present) or len({tuple(group) for group in present}) != 1:
        return "insuficiente"
    if len(present) == 1 and len(groups) > 1:
        return "insuficiente"
    return "divergente"


def remote_account_view(page: OcrPage, view, expected: str) -> str:
    """Leituras do cartão, mais o recorte em cinza ampliado sem contraste."""
    from canvas_remote.canvas_actions import read_region, read_words
    from remoteapp_ocr import ocr_account_line_plain
    from senha_field_account import extract_email_addresses_from_ocr

    first = list(extract_email_addresses_from_ocr(page.blob))
    if veredito_das_leituras(expected, [first]) == "confirmada":
        return "confirmada"
    second: list[str] = []
    plain: list[str] = []
    saw_mark = False
    for line in page.lines:
        if "@" not in line.text or not line.has_box():
            continue
        saw_mark = True
        box = (
            max(0, int(line.box_left) - 8),
            max(0, int(line.box_top) - 6),
            min(view.shot_w - 1, int(line.box_right) + 8),
            min(view.shot_h - 1, int(line.box_bottom) + 6),
        )
        if box[2] <= box[0] or box[3] <= box[1]:
            continue
        again = read_region(view, box, psm=7)
        second.extend(extract_email_addresses_from_ocr(" ".join(item.text for item in again)))
        if box[2] - box[0] > 800 and not extract_email_addresses_from_ocr(line.text):
            continue
        simple = ocr_account_line_plain(
            view.bgr, box[0], box[1], box[2], box[3], view.shot_w, view.shot_h
        )
        plain.extend(extract_email_addresses_from_ocr(" ".join(item.text for item in simple)))
        word_box = (
            max(0, int(line.box_left) - 4),
            max(0, int(line.box_top) - 4),
            min(view.shot_w - 2, int(line.box_right) + 4),
            min(view.shot_h - 2, int(line.box_bottom) + 4),
        )
        for word in read_words(view, word_box, psm=7):
            if "@" not in word.text or not word.has_box():
                continue
            tight = (
                max(0, int(word.box_left) - 12),
                max(0, int(word.box_top) - 8),
                min(view.shot_w - 1, int(word.box_right) + 12),
                min(view.shot_h - 1, int(word.box_bottom) + 8),
            )
            if tight[2] - tight[0] >= word_box[2] - word_box[0] or tight[2] <= tight[0] or tight[3] <= tight[1]:
                continue
            focused = ocr_account_line_plain(
                view.bgr, tight[0], tight[1], tight[2], tight[3], view.shot_w, view.shot_h
            )
            plain.extend(extract_email_addresses_from_ocr(" ".join(item.text for item in focused)))
    passes = [first]
    if saw_mark:
        passes.extend((second, plain))
    return veredito_das_leituras(expected, passes)


def method_switch_account(blob: str, expected: str) -> str:
    """Conta na troca de método. Um caractere a mais ou a menos não confirma nem autoriza."""
    status = account_status(blob, expected)
    if status != "divergente":
        return status
    from senha_field_account import (
        extract_email_addresses_from_ocr,
        normalize_account_compare,
    )

    expected_norm = normalize_account_compare(expected)
    if "@" not in expected_norm:
        return status
    local, domain = expected_norm.split("@", 1)
    other = False
    uncertain = False
    for token in extract_email_addresses_from_ocr(blob):
        got = normalize_account_compare(token)
        if "@" not in got:
            continue
        got_local, got_domain = got.split("@", 1)
        if got_domain == domain and _one_character_gap(local, got_local):
            uncertain = True
            continue
        other = True
    if other:
        return "divergente"
    if uncertain:
        return "insuficiente"
    return "divergente"


def _one_character_gap(left: str, right: str) -> bool:
    shorter, longer = (left, right) if len(left) <= len(right) else (right, left)
    if len(longer) != len(shorter) + 1:
        return False
    index = 0
    skipped = False
    for char in longer:
        if index < len(shorter) and char == shorter[index]:
            index += 1
        elif skipped:
            return False
        else:
            skipped = True
    return index == len(shorter)


def _click_step(obs: Observation) -> Step:
    status = observed_account(obs)
    if obs.state_id in {"aprovar_solicitacao", "verifique_identidade"} and not obs.account_view:
        status = method_switch_account(obs.blob, obs.expected_account)
    if obs.state_id == "escolha_conta":
        if status == "divergente":
            return Step("parar", "outro endereco confirmado", obs.state_id)
        if status == "ambiguo":
            return Step("parar", "endereco em varios alvos", obs.state_id)
        if status == "insuficiente":
            return Step("esperar", "leituras conflitantes", obs.state_id)
        if status != "confirmada":
            return Step("esperar", "nenhum endereco detectado", obs.state_id)
        if obs.point is None:
            return Step("esperar", "alvo nao localizado", obs.state_id)
        return Step("clicar", _CLICKS[obs.state_id], obs.state_id, True)
    if obs.state_id == "falha_verificacao_conta":
        if status == "divergente":
            return Step("parar", "conta divergente", obs.state_id)
        continuity = obs.confirmed_in_run and status in {"nao_visivel", "insuficiente"}
        if status != "confirmada" and not continuity:
            return Step(
                "parar",
                "leitura insuficiente" if status == "insuficiente" else "conta nao visivel",
                obs.state_id,
            )
        if obs.point is None:
            return Step("esperar", "metodo de codigo ausente", obs.state_id)
        return Step("clicar", _CLICKS[obs.state_id], obs.state_id, False)
    if obs.state_id in {"aprovar_entrada", "tempo_limite_push"}:
        continuity = obs.confirmed_in_run and status in {"nao_visivel", "insuficiente"}
        if status == "divergente":
            return Step("parar", "outro endereco confirmado", obs.state_id)
        if status == "insuficiente":
            return Step("parar", "leitura insuficiente", obs.state_id)
        if status != "confirmada" and not continuity:
            return Step("parar", "nenhum endereco detectado", obs.state_id)
        if obs.point is None:
            return Step("esperar", "alvo nao localizado", obs.state_id)
        return Step(
            "clicar",
            _CLICKS[obs.state_id],
            obs.state_id,
            status == "confirmada" or continuity,
        )
    if obs.state_id == "forma_de_entrar":
        continuity = obs.confirmed_in_run and status in {"nao_visivel", "insuficiente"}
        if status == "divergente":
            return Step("parar", "outro endereco confirmado", obs.state_id)
        if status == "insuficiente" and not continuity:
            return Step("parar", "leitura insuficiente", obs.state_id)
        if status not in {"confirmada", "nao_visivel"} and not continuity:
            return Step("parar", "nenhum endereco detectado", obs.state_id)
        if obs.point is None:
            return Step("esperar", "alvo nao localizado", obs.state_id)
        return Step("clicar", _CLICKS[obs.state_id], obs.state_id, True)
    if obs.state_id in {"aprovar_solicitacao", "verifique_identidade"} and status == "divergente":
        return Step("parar", "conta divergente", obs.state_id)
    if obs.point is None:
        return Step("esperar", "alvo nao localizado", obs.state_id)
    confirms = status == "confirmada" and obs.state_id in {
        "aprovar_solicitacao",
        "verifique_identidade",
    }
    return Step("clicar", _CLICKS[obs.state_id], obs.state_id, confirms)


def _secret_step(obs: Observation, sent: frozenset[str], kind: str, repeat: str) -> Step:
    status = observed_account(obs)
    if kind == "totp" and not obs.account_view:
        status = method_switch_account(obs.blob, obs.expected_account)
    if status == "divergente":
        return Step("parar", "conta divergente", obs.state_id)
    continuity = obs.confirmed_in_run and status in {"nao_visivel", "insuficiente"}
    if status == "insuficiente" and kind == "totp" and obs.state_id == "inserir_codigo" and not continuity:
        return Step("esperar", "leitura insuficiente", obs.state_id)
    if status == "insuficiente" and kind in {"senha", "totp"} and not continuity:
        return Step("parar", "leitura insuficiente", obs.state_id)
    if kind in sent:
        return Step("parar", repeat, obs.state_id)
    if status == "ausente":
        return Step("parar", "conta esperada ausente", obs.state_id)
    continuity = obs.confirmed_in_run and status in {"nao_visivel", "insuficiente"}
    allowed = credential_target(
        "login_office_siaa",
        obs.state_id,
        obs.url,
        ambiguous=obs.ambiguous,
        canvas_present=obs.canvas_present,
        entry_matches=True,
        account_confirmed=status == "confirmada" or continuity,
    )
    if allowed is None:
        if status == "nao_visivel":
            return Step("parar", "conta nao visivel", obs.state_id)
        return Step("parar", "segredo nao autorizado", obs.state_id)
    if obs.point is None:
        return Step("esperar", "alvo nao localizado", obs.state_id)
    if kind == "senha" and obs.botao is None:
        return Step("esperar", "botao entrar ausente", obs.state_id)
    reason = "continuidade da conta ja confirmada" if continuity else allowed
    return Step(kind, reason, obs.state_id, status == "confirmada" or continuity)


def _point_for(page: OcrPage, state_id: str, account: str):
    if state_id in {
        "entrar_office365",
        "forma_de_entrar",
        "aprovar_solicitacao",
        "verifique_identidade",
        "falha_verificacao_conta",
    }:
        return navigation_center(page, state_id, account)
    return None


def _centro_do_campo(view, page: OcrPage, faixa) -> tuple[float, float] | None:
    from senha_field_roi import SearchRoi
    from senha_field_vision import detect_password_field_rect

    if faixa is None:
        return None
    x0, y0, x1, y1 = faixa
    rect, _err = detect_password_field_rect(
        view.bgr, SearchRoi(x0, y0, x1, y1), page.width, page.height
    )
    if rect is None:
        return None
    return (rect.x0 + rect.x1) / 2.0, (rect.y0 + rect.y1) / 2.0


def _password_point(view, page: OcrPage) -> tuple[float, float] | None:
    """Campo na faixa do título Insira a senha, a mesma do preenchimento.

    A conta é decidida uma vez, em decide. O localizador do RemoteApp nativo
    procura a ROI no canvas inteiro e não vê o campo do diálogo.
    """
    from canvas_remote.password_fill import _field_band, _title

    titulo = _title(page)
    if titulo is None:
        return None
    return _centro_do_campo(view, page, _field_band(page, titulo))


def faixa_do_codigo(page: OcrPage, titulo: OcrLine) -> tuple[int, int, int, int] | None:
    """Abaixo do título, na largura do diálogo. Com o canvas inteiro o traço do campo fica curto."""
    y0 = int(titulo.box_bottom + 12)
    y1 = min(page.height - 1, y0 + 160)
    x0 = max(0, int(titulo.box_left - 0.03 * page.width))
    x1 = min(page.width, int(titulo.box_left + 0.30 * page.width))
    if y1 - y0 < 28 or x1 <= x0:
        return None
    return x0, y0, x1, y1


def _code_point(view, page: OcrPage):
    from remoteapp_ocr import find_lines_regex

    titles = find_lines_regex(page, r"inserir.*codigo|enter.*code|verification code")
    if len(titles) != 1:
        return None
    return _centro_do_campo(view, page, faixa_do_codigo(page, titles[0]))


def _load_password() -> str:
    from login_password_store import load_password_utf8

    return load_password_utf8()


def _load_code() -> str:
    from protected_store import load_secret_bytes

    now = int(time.time())
    wait = seconds_remaining(now)
    if wait <= _MARGEM_CODIGO:
        time.sleep(wait)
        now = int(time.time())
    secret = load_secret_bytes()
    try:
        return one_time_code(secret, now)
    finally:
        del secret


def _type_secret(page, secret: str, *, confirmar: bool = True) -> None:
    try:
        page.keyboard.press("Control+A")
        page.keyboard.press("Backspace")
        page.keyboard.type(secret, delay=20)
        if confirmar:
            page.keyboard.press("Enter")
    finally:
        del secret


@dataclass(frozen=True)
class AlvoCodigo:
    state_id: str
    campo: tuple[float, float] | None
    botao: tuple[float, float] | None


_ESPERA_BOTAO = 8.0
_ROTULOS_BOTAO = frozenset({"verificar", "verify"})


def botao_verificar(page: OcrPage) -> tuple[float, float] | None:
    """Centro do único Verificar lido na captura. A cor do botão não entra."""
    ponto, _variante = escolher_botao_verificar(page.lines, None)
    return ponto


def _rotulos_exatos(lines) -> list:
    return [
        line
        for line in lines
        if line.normalized() in _ROTULOS_BOTAO and line.has_box()
    ]


def regiao_do_botao(page: OcrPage) -> tuple[int, int, int, int] | None:
    """Faixa abaixo do título, em fração desta captura. Sem deslocamento fixo."""
    from remoteapp_ocr import find_lines_regex

    titulos = find_lines_regex(page, r"inserir.*codigo|enter.*code|verification code")
    if len(titulos) != 1 or not titulos[0].has_box():
        return None
    titulo = titulos[0]
    y0 = int(titulo.box_bottom)
    y1 = min(page.height - 1, int(titulo.box_bottom + 0.35 * page.height))
    x0 = max(0, int(titulo.box_left - 0.08 * page.width))
    x1 = min(page.width, int(titulo.box_left + 0.55 * page.width))
    if y1 - y0 < 24 or x1 - x0 < 24:
        return None
    return x0, y0, x1, y1


def botao_verificar_por_cor(bgr, regiao, shot_w: int, shot_h: int) -> tuple[float, float] | None:
    """Plano B do botão Verificar: caixa azul única na faixa, com o rótulo exato lido invertido.

    O OCR de texto claro sobre azul depende do conteúdo ao redor (binarização global): num
    quadro vivo de 14/11/2026 o recorte com psm 6 não leu o botão, desenhado normalmente.
    Aqui a localização é pela cor e só vale com UMA caixa e o texto "verificar"/"verify".
    """
    import cv2
    import numpy as np
    from remoteapp_ocr import ocr_lines_from_bgr_crop

    x0, y0, x1, y1 = regiao
    recorte = bgr[y0:y1, x0:x1].astype(int)
    if not recorte.size:
        return None
    azul = ((recorte[:, :, 0] - recorte[:, :, 2]) > 50) & (recorte[:, :, 0] > 120)
    _total, _rotulos, estatisticas, _centros = cv2.connectedComponentsWithStats(azul.astype(np.uint8))
    caixas = [
        (x0 + int(x), y0 + int(y), int(w), int(h))
        for x, y, w, h, area in estatisticas[1:]
        if 90 <= w <= 400 and 24 <= h <= 70 and area / (w * h) > 0.6
    ]
    if len(caixas) != 1:
        return None
    cx, cy, largura, altura = caixas[0]
    linhas = ocr_lines_from_bgr_crop(
        cv2.bitwise_not(bgr), cx, cy, cx + largura, cy + altura, shot_w, shot_h, scale=4.0, psm=7
    )
    textos = [linha.normalized() for linha in linhas]
    if len(textos) == 1 and textos[0] in _ROTULOS_BOTAO:
        return cx + largura / 2, cy + altura / 2
    return None


def escolher_botao_verificar(linhas_pagina, linhas_recorte):
    """Um rótulo exato. Frase que só contém a palavra não é o botão."""
    pagina = _rotulos_exatos(linhas_pagina)
    if len(pagina) == 1:
        linha = pagina[0]
        return (linha.center_x, linha.center_y), "pagina=exato recorte=nao_executado"
    if len(pagina) > 1:
        return None, "pagina=varios recorte=nao_executado"
    if linhas_recorte is None:
        return None, "pagina=ausente recorte=nao_executado"
    recorte = _rotulos_exatos(linhas_recorte)
    if len(recorte) == 1:
        linha = recorte[0]
        return (linha.center_x, linha.center_y), "pagina=ausente recorte=exato"
    if len(recorte) > 1:
        return None, "pagina=ausente recorte=varios"
    return None, "pagina=ausente recorte=ausente"


def aguardar_codigo(ler, *, prazo: float, now, sleep) -> AlvoCodigo:
    """Relê enquanto a tela de código ainda não mostra campo e botão."""
    limite = now() + prazo
    atual = ler()
    while (
        atual.state_id == "inserir_codigo"
        and (atual.campo is None or atual.botao is None)
        and now() < limite
    ):
        restante = limite - now()
        if restante <= 0:
            break
        sleep(min(0.8, restante))
        atual = ler()
    return atual


def submeter_codigo(localizar, gerar, preencher, clicar) -> str:
    """Gera o código só com campo e botão vistos. O clique usa a captura seguinte."""
    antes = localizar()
    if antes.state_id == "desconectado":
        return "desconectado"
    if antes.state_id == "codigo_rejeitado":
        return "erro de codigo"
    if antes.state_id != "inserir_codigo":
        return "estado mudou antes da acao"
    if antes.campo is None:
        return "alvo nao localizado"
    if antes.botao is None:
        return "botao verificar ausente"
    codigo = gerar()
    try:
        preencher(codigo, antes.campo)
    finally:
        del codigo
    atual = localizar()
    if atual.state_id == "desconectado":
        return "desconectado"
    if atual.state_id == "codigo_rejeitado":
        return "erro de codigo"
    if atual.state_id != "inserir_codigo":
        return "estado mudou antes da acao"
    if atual.campo is None:
        return "alvo nao localizado"
    if atual.botao is None:
        return "botao verificar ausente"
    clicar(atual.botao)
    return "enviado"


def _enviar_totp(page, mark=None) -> str:
    from canvas_remote.canvas_actions import click_shot, refresh
    from canvas_remote.login_gate import _ocr_page
    from remoteapp_ocr import ocr_lines_from_bgr_crop
    from siaa_login_states import classify_login_state

    captura: dict = {}

    def ler() -> AlvoCodigo:
        view = refresh(page)
        captura["view"] = view
        ocr = _ocr_page(view)
        state = classify_login_state(ocr)
        if state.state_id != "inserir_codigo":
            return AlvoCodigo(state.state_id, None, None)
        linhas_recorte = None
        if len(_rotulos_exatos(ocr.lines)) == 0:
            regiao = regiao_do_botao(ocr)
            if regiao is not None:
                x0, y0, x1, y1 = regiao
                linhas_recorte = ocr_lines_from_bgr_crop(
                    view.bgr, x0, y0, x1, y1, view.shot_w, view.shot_h, scale=3.0, psm=6
                )
        campo = _code_point(view, ocr)
        botao, variante = escolher_botao_verificar(ocr.lines, linhas_recorte)
        if botao is None and variante.endswith("recorte=ausente"):
            regiao_cor = regiao_do_botao(ocr)
            if regiao_cor is not None:
                por_cor = botao_verificar_por_cor(view.bgr, regiao_cor, view.shot_w, view.shot_h)
                if por_cor is not None:
                    botao, variante = por_cor, variante + " cor=exato"
        if mark is not None:
            mark("campo " + ("localizado" if campo else "ausente"))
            mark(f"variantes botao {variante}")
        return AlvoCodigo(state.state_id, campo, botao)

    def localizar() -> AlvoCodigo:
        return aguardar_codigo(
            ler, prazo=_ESPERA_BOTAO, now=time.monotonic, sleep=time.sleep
        )

    def gerar() -> str:
        codigo = _load_code()
        if mark is not None:
            mark("totp gerado")
        return codigo

    def preencher(codigo: str, campo: tuple[float, float]) -> None:
        if mark is not None:
            mark("campo preenchido")
        click_shot(captura["view"], campo[0], campo[1])
        _type_secret(page, codigo, confirmar=False)

    def clicar(botao: tuple[float, float]) -> None:
        if mark is not None:
            mark("clique verificar")
        click_shot(captura["view"], botao[0], botao[1])

    return submeter_codigo(localizar, gerar, preencher, clicar)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Login no canvas remoto do link direto, sem coletar."
    )
    parser.add_argument("--cdp", default="http://127.0.0.1:9222")
    args = parser.parse_args(argv)
    try:
        return execute(args.cdp.rstrip("/"))
    except RuntimeError as exc:
        print(f"etapa_interrompida {exc}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
