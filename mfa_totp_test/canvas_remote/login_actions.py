"""Ações de login dentro do canvas remoto. Não coleta e não usa clique por HWND.

Cada passo confirma o estado atual e a etapa seguinte precisa ser outra tela.
Etapas que a sessão já passou não são exigidas. Segredos só entram com o
canvas do link direto e com a conta esperada confirmada nesta execução.
"""

from __future__ import annotations

import argparse
import time
from dataclasses import dataclass, replace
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
from remoteapp_ocr import OcrPage
from totp_algorithm import seconds_remaining, totp_at

_CLICKS = {
    "entrar_office365": "entrar com office365",
    "escolha_conta": "conta institucional",
    "aprovar_entrada": "use sua senha",
    "tempo_limite_push": "use sua senha",
    "forma_de_entrar": "usar minha senha",
    "aprovar_solicitacao": "nao consigo usar o authenticator",
    "verifique_identidade": "metodo de codigo",
}
_UNSUPPORTED = {
    "desafio_expirado": "desafio expirado",
    "transacao_invalida": "transacao de autenticacao invalida",
    "solicitacao_negada": "solicitacao negada",
    "desconhecida": "estado nao suportado",
    "erro": "tela de erro",
    "canvas_ausente": "canvas remoto ausente",
}
_TERMINAL = frozenset({"desafio_expirado", "transacao_invalida", "solicitacao_negada", "erro"})
_OCR_NOISE = frozenset({"desconhecida", "canvas_ausente"})
_SENHA_JA_ENVIADA = frozenset(
    {"aprovar_solicitacao", "verifique_identidade", "inserir_codigo"}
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


def one_time_code(secret: bytes, unix_time: int) -> str:
    """Código de 6 dígitos. Não registra o valor."""
    wait = seconds_remaining(unix_time)
    if wait <= 5:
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


def recapture_decision(expected: str, new_state: str, ambiguous: bool) -> str:
    """seguir, mudou ou terminal. Oscilação de OCR não é troca de tela."""
    if new_state in _TERMINAL:
        return "terminal"
    if new_state == expected or ambiguous or new_state in _OCR_NOISE:
        return "seguir"
    return "mudou"


def transition_kind(obs: Observation, previous: str) -> str:
    """proximo, bloqueio ou espera. Carregamento e a tela anterior continuam em espera."""
    if page_layer(obs.url) == "autenticacao_microsoft" or obs.state_id in _TERMINAL:
        return "bloqueio"
    if obs.state_id in _ACCOUNT_STATES and observed_account(obs) == "divergente":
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
) -> Outcome:
    """Executa o estado atual e espera a próxima tela reconhecida."""
    confirmed = False
    sent = set() if sent is None else sent
    actions = 0
    reread = None
    if deadline is None:
        deadline = now() + 180.0
    obs = read()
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
                return Outcome("parado", step.reason, actions)
            if mark is not None:
                mark(f"releitura {step.reason}")
            sleep(min(0.8, transition_sec))
            obs = read()
            continue
        reread = None
        if step.kind == "parar":
            return Outcome("parado", step.reason, actions)
        if actions >= max_actions:
            return Outcome("parado", "limite de acoes", actions)
        if now() >= deadline:
            return Outcome("parado", "tempo esgotado", actions)
        perform(step, obs)
        actions += 1
        if step.confirms_account:
            confirmed = True
        if step.kind in {"senha", "entrar_preenchido"}:
            sent.add("senha")
        elif step.kind == "totp":
            sent.add("totp")
        after, kind = wait_for_next_state(
            read,
            obs.state_id,
            deadline=deadline,
            transition_sec=transition_sec,
            now=now,
            sleep=sleep,
            mark=mark,
        )
        if kind == "expirada":
            return Outcome("parado", "transicao nao ocorreu", actions)
        obs = after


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


def _finish_local(page, expected: str, configured: str, deadline: float, mark) -> str:
    """Conclui o DOM local. Um desafio expirado abre o link configurado uma vez."""
    from canvas_remote.local_microsoft import complete_local, restart_after

    result = complete_local(page, expected, deadline, mark=mark)
    if not restart_after(result, False):
        return result
    mark("acao nova autenticacao apos desafio expirado")
    page.goto(configured, wait_until="domcontentloaded", timeout=45000)
    if page_layer(page.url or "") != "autenticacao_microsoft":
        mark("observado retorno ao windows app")
        return "ok"
    return complete_local(page, expected, deadline, mark=mark)


def _location(url: str) -> str:
    """Host e caminho, sem query nem fragmento."""
    from urllib.parse import urlsplit

    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower()
    path = parts.path or "/"
    return f"{host}{path}"


def settle_after_local(page, configured: str, expected: str, deadline: float, mark, *, link_opened: bool):
    """Catálogo abre o link uma vez. AVD em conexão espera. Canvas segue ao remoto."""
    from canvas_remote.canvas_actions import canvas_ready, canvas_size
    from canvas_remote.local_microsoft import _during_navigation
    from canvas_remote.login_gate import direct_entry
    from canvas_remote.resource_connect import (
        classify_resource,
        follow_client,
        handoff_after_link,
        read_resource_snapshot,
    )

    seen = ""
    while time.monotonic() < deadline:
        try:
            pages = list(page.context.pages)
            layers = [page_layer(item.url or "") for item in pages]
        except Exception as exc:
            if not _during_navigation(exc):
                raise
            time.sleep(0.8)
            continue
        choice = handoff_after_link(follow_client(layers, link_opened), layers)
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
            mark(
                f"parado catalogo {_location(catalog.url)} canvas={_safe_size(catalog)} conectar=0"
            )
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
                page = current
                time.sleep(0.8)
                continue
        if choice == "autenticar_local":
            if page_layer(page.url or "") != "autenticacao_microsoft":
                page = pages[layers.index("autenticacao_microsoft")]
            page.bring_to_front()
            mark(f"observado autenticacao microsoft {_location(page.url)}")
            if _finish_local(page, expected, configured, deadline, mark) != "ok":
                return None
            continue
        time.sleep(0.8)
    mark(f"parado tempo esgotado {seen}".rstrip())
    return None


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
    from canvas_remote.canvas_actions import click_shot, open_direct_link, refresh
    from canvas_remote.login_gate import _ocr_page, readiness_line
    from canvas_remote.resource_connect import etapa_linha, open_resource
    from siaa_login_states import classify_login_state

    configured = configured_entry()
    expected = configured_account()
    holder = {"confirmed": False, "acted": False}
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
        print(f"t={time.perf_counter() - started:.1f}s {message}", flush=True)

    print(f"inicio_execucao {datetime.now().isoformat(timespec='seconds')}", flush=True)
    print(readiness_line(), flush=True)

    try:
        pw, page, opened = open_direct_link(cdp_url, configured)
        if page_layer(page.url or "") == "autenticacao_microsoft":
            mark("autenticacao microsoft local")
            if _finish_local(page, expected, configured, deadline, mark) != "ok":
                mark(f"etapas {etapa_linha(resource_done, set(remote_done), observed=vistos)}")
                return 1
            link_opened = False
        else:
            mark("link direto aberto" if opened else "link direto ja aberto")
            link_opened = opened
        page = settle_after_local(
            page, configured, expected, deadline, mark, link_opened=link_opened
        )
        if page is None:
            mark(f"etapas {etapa_linha(resource_done, set(remote_done), observed=vistos)}")
            return 1
        try:
            refresh(page)
            canvas_up = True
        except RuntimeError:
            canvas_up = False
        if canvas_up:
            mark("canvas remoto ja visivel; conexao do recurso nao repetida")
            status, resource_done, confirmed = "canvas", set(), False
        else:
            status, resource_done, confirmed = open_resource(
                page, expected, deadline, mark=mark
            )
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
                view = refresh(page)
            except RuntimeError:
                return Observation(
                    url, configured, expected, False, "canvas_ausente", True, ""
                )
            ocr = _ocr_page(view)
            state = classify_login_state(ocr)
            if state.state_id not in _LOADING:
                vistos.add(state.state_id)
            status = account_status(ocr.blob, expected)
            continuity = holder["confirmed"] and status == "nao_visivel"
            point = _point_for(
                view, ocr, state.state_id, expected, continuity=continuity
            )
            account_view = ""
            fill_view = ""
            if state.state_id == "escolha_conta":
                from escolha_conta_selection import read_account_card

                account_view, card_line = read_account_card(ocr, expected, view.bgr)
                if card_line is not None:
                    point = (card_line.center_x, card_line.center_y)
                else:
                    point = None
            elif state.state_id in {
                "insira_senha",
                "aprovar_entrada",
                "tempo_limite_push",
                "aprovar_solicitacao",
                "verifique_identidade",
                "inserir_codigo",
            }:
                account_view = remote_account_view(ocr, view, expected)
            if state.state_id == "insira_senha":
                from canvas_remote.password_fill import assess_remote_password

                assessed = assess_remote_password(view, ocr)
                fill_view = assessed.fill
                if assessed.fill == "mascarado":
                    point = assessed.enter_xy
                elif assessed.fill == "vazio":
                    point = assessed.field_xy
                else:
                    point = None
            ambiguous = state.ambiguous
            if state.state_id in {"aprovar_entrada", "tempo_limite_push"}:
                link_xy = locate_use_password_link(view, ocr)
                if link_xy is not None:
                    point = link_xy
                    ambiguous = False
            return Observation(
                url,
                configured,
                expected,
                True,
                state.state_id,
                ambiguous,
                ocr.blob,
                confirmed_in_run=holder["confirmed"],
                point=point,
                account_view=account_view,
                fill_view=fill_view,
            )

        def perform(step: Step, obs: Observation) -> None:
            view = refresh(page)
            ocr = _ocr_page(view)
            state = classify_login_state(ocr)
            decision = recapture_decision(obs.state_id, state.state_id, state.ambiguous)
            if decision == "terminal":
                raise RuntimeError(_UNSUPPORTED[state.state_id])
            if decision == "mudou":
                raise RuntimeError("estado mudou antes da acao")
            effective = obs.state_id
            if effective == "escolha_conta":
                from escolha_conta_selection import read_account_card

                account_view, card_line = read_account_card(ocr, expected, view.bgr)
                if account_view != "confirmada" or card_line is None:
                    raise RuntimeError(
                        "leitura insuficiente"
                        if account_view == "insuficiente"
                        else "outro endereco confirmado"
                        if account_view == "divergente"
                        else "nenhum endereco detectado"
                    )
                point = (card_line.center_x, card_line.center_y)
            elif effective == "insira_senha" and step.kind == "entrar_preenchido":
                from canvas_remote.password_fill import assess_remote_password

                assessed = assess_remote_password(view, ocr)
                if assessed.fill != "mascarado" or assessed.enter_xy is None:
                    raise RuntimeError("preenchimento incerto")
                point = assessed.enter_xy
            elif effective == "insira_senha" and step.kind == "senha":
                from canvas_remote.password_fill import assess_remote_password

                assessed = assess_remote_password(view, ocr)
                if assessed.fill != "vazio" or assessed.field_xy is None:
                    raise RuntimeError("preenchimento incerto")
                point = assessed.field_xy
            elif effective in {"aprovar_entrada", "tempo_limite_push"}:
                link_xy = locate_use_password_link(view, ocr)
                if link_xy is None:
                    raise RuntimeError("estado ambiguo")
                point = link_xy
            else:
                status = account_status(ocr.blob, expected)
                if effective in {
                    "insira_senha",
                    "aprovar_solicitacao",
                    "verifique_identidade",
                    "inserir_codigo",
                }:
                    status = remote_account_view(ocr, view, expected)
                continuity = holder["confirmed"] and status in {"nao_visivel", "insuficiente"}
                secret = step.kind in {"senha", "totp", "entrar_preenchido"}
                if status == "divergente" and effective in {
                    "aprovar_solicitacao",
                    "verifique_identidade",
                    "inserir_codigo",
                    "insira_senha",
                } and (secret or not holder["confirmed"]):
                    raise RuntimeError("conta divergente")
                if effective == "inserir_codigo" and not (
                    status == "confirmada" or continuity
                ):
                    raise RuntimeError(
                        "leitura insuficiente" if status == "insuficiente" else "conta nao visivel"
                    )
                point = _point_for(
                    view, ocr, effective, expected, continuity=continuity
                )
            if point is None:
                raise RuntimeError("alvo nao localizado")
            click_shot(view, point[0], point[1])
            if step.kind == "senha":
                _type_secret(page, _load_password())
            elif step.kind == "totp":
                _type_secret(page, _load_code())
            if step.confirms_account:
                holder["confirmed"] = True
            remote_done.append(
                "senha" if step.kind in {"senha", "entrar_preenchido"} else step.kind if step.kind == "totp" else step.reason
            )
            mark(f"acao {step.kind} {step.reason}")

        try:
            _wait_known_remote(read, deadline, mark)
            opening = read()
            already = {"senha"} if opening.state_id in _SENHA_JA_ENVIADA else set()
            if already:
                mark("senha desta sessao nao sera repetida")
            outcome = drive(
                read, perform, deadline=deadline, mark=mark, sent=already
            )
        except RuntimeError as exc:
            mark(f"parado {exc}")
            mark(f"etapas {etapa_linha(resource_done, set(remote_done), observed=vistos)}")
            return 1
        omissao = (
            "nao_exercitada"
            if outcome.status == "concluido" and outcome.actions == 0
            else "nao_alcancada"
        )
        if omissao == "nao_exercitada":
            mark("login nao reiniciado")
        mark(f"etapas {etapa_linha(resource_done, set(remote_done), omissao=omissao, observed=vistos)}")
        mark(f"{outcome.status} {outcome.reason} acoes {outcome.actions}")
        return 0 if outcome.status == "concluido" else 1
    finally:
        if pw is not None:
            pw.stop()
        print(f"termino_execucao {datetime.now().isoformat(timespec='seconds')}", flush=True)


_UNKNOWN_LIMIT = 20.0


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


def _wait_known_remote(read, deadline: float, mark) -> None:
    """Espera o Edge remoto classificar. Não clica."""
    last = None
    unknown_since = None
    while time.monotonic() < deadline:
        obs = read()
        if obs.state_id != last:
            mark(
                f"observado remoto estado={obs.state_id} "
                f"ambiguo={'sim' if obs.ambiguous else 'nao'} "
                f"canvas={'sim' if obs.canvas_present else 'nao'}"
            )
            last = obs.state_id
        if obs.canvas_present and obs.state_id not in _OCR_NOISE:
            return
        if obs.state_id in _OCR_NOISE:
            if unknown_since is None:
                unknown_since = time.monotonic()
            elif unknown_should_stop(time.monotonic() - unknown_since):
                detail = unknown_diagnosis(obs.blob)
                mark(f"parado diagnostico {detail}")
                raise RuntimeError(f"diagnostico {detail}")
        else:
            unknown_since = None
        time.sleep(1.0)
    mark("observado remoto estado indefinido ate o limite")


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


def remote_account_view(page: OcrPage, view, expected: str) -> str:
    """Duas leituras do cartão. Discordância é insuficiente, não outra conta."""
    from canvas_remote.canvas_actions import read_region
    from escolha_conta_selection import verdict_from_passes
    from senha_field_account import extract_email_addresses_from_ocr

    first = list(extract_email_addresses_from_ocr(page.blob))
    second: list[str] = []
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
    passes = [first]
    if saw_mark:
        passes.append(second)
    return verdict_from_passes(expected, passes)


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
        if status == "insuficiente":
            return Step("parar", "leitura insuficiente", obs.state_id)
        if status != "confirmada":
            return Step("esperar", "nenhum endereco detectado", obs.state_id)
        if obs.point is None:
            return Step("parar", "alvo nao localizado", obs.state_id)
        return Step("clicar", _CLICKS[obs.state_id], obs.state_id, True)
    if obs.state_id in {"aprovar_entrada", "tempo_limite_push"}:
        continuity = obs.confirmed_in_run and status in {"nao_visivel", "insuficiente"}
        if status == "divergente":
            return Step("parar", "outro endereco confirmado", obs.state_id)
        if status == "insuficiente":
            return Step("parar", "leitura insuficiente", obs.state_id)
        if status != "confirmada" and not continuity:
            return Step("parar", "nenhum endereco detectado", obs.state_id)
        if obs.point is None:
            return Step("parar", "alvo nao localizado", obs.state_id)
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
            return Step("parar", "alvo nao localizado", obs.state_id)
        return Step("clicar", _CLICKS[obs.state_id], obs.state_id, True)
    if obs.state_id in {"aprovar_solicitacao", "verifique_identidade"} and status == "divergente":
        return Step("parar", "conta divergente", obs.state_id)
    if obs.point is None:
        return Step("parar", "alvo nao localizado", obs.state_id)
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
    if kind == "senha" and obs.fill_view == "incerto":
        return Step("parar", "preenchimento incerto", obs.state_id)
    if kind == "senha" and obs.fill_view == "mascarado":
        if obs.point is None:
            return Step("parar", "botao entrar ausente", obs.state_id)
        return Step("entrar_preenchido", "senha ja preenchida", obs.state_id, status == "confirmada" or continuity)
    if obs.point is None:
        return Step("parar", "alvo nao localizado", obs.state_id)
    reason = "continuidade da conta ja confirmada" if continuity else allowed
    return Step(kind, reason, obs.state_id, status == "confirmada" or continuity)


def _point_for(view, page: OcrPage, state_id: str, account: str, *, continuity: bool):
    if state_id in {
        "entrar_office365",
        "escolha_conta",
        "aprovar_entrada",
        "tempo_limite_push",
        "forma_de_entrar",
        "aprovar_solicitacao",
        "verifique_identidade",
    }:
        return navigation_center(page, state_id, account)
    if state_id == "insira_senha":
        return _password_point(view, page, account, continuity=continuity)
    if state_id == "inserir_codigo":
        return _code_point(view, page)
    return None


def _password_point(view, page: OcrPage, account: str, *, continuity: bool):
    from login_session import LoginSession
    from remoteapp_dpi import CaptureContext
    from senha_field import locate_password_field

    session = None
    if continuity:
        session = LoginSession(conta=account, account_confirmed_in_run=True)
    ctx = CaptureContext(
        hwnd=0,
        rect=(0, 0, view.shot_w, view.shot_h),
        width=view.shot_w,
        height=view.shot_h,
        monitor_scale=1.0,
    )
    hit, _rect, _err, _work, _acc = locate_password_field(
        page, ctx, view.bgr, account, session=session
    )
    if hit is None:
        return None
    return hit.center_x, hit.center_y


def _code_point(view, page: OcrPage):
    from remoteapp_ocr import find_lines_regex
    from senha_field_roi import SearchRoi
    from senha_field_vision import detect_password_field_rect

    titles = find_lines_regex(page, r"inserir.*codigo|enter.*code|verification code")
    if len(titles) != 1:
        return None
    title = titles[0]
    y0 = int(title.box_bottom + 12)
    y1 = min(page.height - 1, y0 + 160)
    x0 = int(page.width * 0.2)
    x1 = int(page.width * 0.8)
    if y1 - y0 < 28 or x1 <= x0:
        return None
    rect, _err = detect_password_field_rect(
        view.bgr, SearchRoi(x0, y0, x1, y1), page.width, page.height
    )
    if rect is None:
        return None
    return (rect.x0 + rect.x1) / 2.0, (rect.y0 + rect.y1) / 2.0


def _load_password() -> str:
    from login_password_store import load_password_utf8

    return load_password_utf8()


def _load_code() -> str:
    from protected_store import load_secret_bytes

    now = int(time.time())
    wait = seconds_remaining(now)
    if wait <= 5:
        time.sleep(wait)
        now = int(time.time())
    secret = load_secret_bytes()
    try:
        return one_time_code(secret, now)
    finally:
        del secret


def _type_secret(page, secret: str) -> None:
    try:
        page.keyboard.press("Control+A")
        page.keyboard.press("Backspace")
        page.keyboard.type(secret, delay=20)
        page.keyboard.press("Enter")
    finally:
        del secret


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
