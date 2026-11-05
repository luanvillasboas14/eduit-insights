"""Conexão do Windows App antes do Edge remoto. Só seletores DOM, sem OCR."""

from __future__ import annotations

import time
from dataclasses import dataclass

CONNECT_SELECTOR = "#resources-connect"
SIGN_IN_NAME = "Entrar"


@dataclass(frozen=True)
class ResourceSnapshot:
    connect_visible: bool
    sign_in_visible: bool
    password_present: bool
    password_filled: bool
    account: str


@dataclass(frozen=True)
class ResourceStep:
    kind: str
    reason: str
    state_id: str


def retorno_em_transicao(url: str) -> bool:
    """Callback do Windows App. Ainda não é o catálogo estável nem o recurso."""
    from urllib.parse import urlsplit

    path = (urlsplit((url or "").strip()).path or "").lower()
    return "/spa-signin-oidc" in path


def em_transicao_de_retorno(urls: list[str], layers: list[str]) -> bool:
    """Verdadeiro só quando toda aba do cliente ainda é o callback."""
    recursos = [url for url, layer in zip(urls, layers) if layer == "conexao_recurso"]
    return bool(recursos) and all(retorno_em_transicao(url) for url in recursos)


def follow_client(layers: list[str], link_opened: bool) -> str:
    """Aba a acompanhar depois do MFA local. Não reabre um link já usado."""
    if "sessao_avd" in layers:
        return "acompanhar"
    if "conexao_recurso" in layers and not link_opened:
        return "abrir"
    if "conexao_recurso" in layers:
        return "catalogo"
    return "aguardar"


def handoff_after_link(choice: str, layers: list[str]) -> str:
    """Link já aberto não navega de novo. O login Microsoft visível segue o tratamento local."""
    if choice == "aguardar" and "autenticacao_microsoft" in layers:
        return "autenticar_local"
    return choice


def classify_resource(snap: ResourceSnapshot) -> str:
    """O login do recurso prevalece para não clicar Conectar de novo."""
    if snap.sign_in_visible and snap.password_present:
        return "login_recurso"
    if snap.connect_visible:
        return "configuracoes_sessao"
    return "indefinida"


def resource_action(snap: ResourceSnapshot) -> ResourceStep:
    state = classify_resource(snap)
    if state == "login_recurso":
        if snap.account == "divergente":
            return ResourceStep("parar", "conta divergente", state)
        if snap.account == "ausente":
            return ResourceStep("parar", "conta esperada ausente", state)
        if snap.account != "confirmada":
            return ResourceStep("parar", "conta nao visivel", state)
        if not snap.password_filled:
            return ResourceStep("parar", "senha do recurso vazia", state)
        return ResourceStep("clicar", "entrar no recurso", state)
    if state == "configuracoes_sessao":
        return ResourceStep("clicar", "conectar", state)
    return ResourceStep("esperar", "recurso indefinido", state)


def etapa_linha(
    resource_done: set[str],
    remote_done: set[str],
    *,
    omissao: str = "nao_alcancada",
    observed: set[str] | None = None,
) -> str:
    vistos = observed or set()

    def flag(name: str, done: bool) -> str:
        return f"{name}={'executada' if done else omissao}"

    def remoto(name: str, done: bool, keys: tuple[str, ...]) -> str:
        if done:
            return f"{name}=executada"
        if any(key in vistos for key in keys):
            return f"{name}=alcancada"
        return f"{name}={omissao}"

    remote = {
        "office365": ("entrar com office365" in remote_done, ("entrar_office365",)),
        "escolha_conta": ("conta institucional" in remote_done, ("escolha_conta",)),
        "use_sua_senha": ("use sua senha" in remote_done, ("aprovar_entrada", "tempo_limite_push")),
        "senha_siaa": ("senha" in remote_done, ("insira_senha",)),
        "metodo_alternativo": (
            "nao consigo usar o authenticator" in remote_done,
            ("aprovar_solicitacao",),
        ),
        "metodo_codigo": ("metodo de codigo" in remote_done, ("verifique_identidade",)),
        "totp": ("totp" in remote_done, ("inserir_codigo",)),
    }
    parts = [
        flag("conectar", "configuracoes_sessao" in resource_done),
        flag("entrar_recurso", "login_recurso" in resource_done),
    ]
    parts.extend(remoto(name, done, keys) for name, (done, keys) in remote.items())
    return " ".join(parts)


def read_resource_snapshot(page, expected: str) -> ResourceSnapshot:
    """Lê página e frames. O valor da senha não sai do navegador."""
    connect = False
    sign_in = False
    password_present = False
    password_filled = False
    statuses: list[str] = []
    for frame in page.frames:
        try:
            button = frame.locator(CONNECT_SELECTOR)
            if button.count() and button.first.is_visible():
                connect = True
            entrar = frame.get_by_role("button", name=SIGN_IN_NAME, exact=True)
            if entrar.count() and entrar.first.is_visible():
                sign_in = True
            fields = frame.locator("input[type='password']")
            for index in range(fields.count()):
                field = fields.nth(index)
                if not field.is_visible():
                    continue
                password_present = True
                filled = field.evaluate("element => (element.value || '').length > 0")
                password_filled = password_filled or bool(filled)
            statuses.append(_account_in_frame(frame, expected))
        except Exception:
            continue
    return ResourceSnapshot(
        connect,
        sign_in,
        password_present,
        password_filled,
        _merge_account(statuses),
    )


def click_resource(page, step: ResourceStep) -> None:
    if step.state_id == "configuracoes_sessao":
        _click_connect(page)
        return
    if step.state_id == "login_recurso":
        _click_sign_in(page)
        return
    raise RuntimeError("acao de recurso nao suportada")


def open_resource(page, expected: str, deadline: float, *, mark) -> tuple[str, set[str], bool]:
    """Clica Conectar ou Entrar no máximo uma vez. Devolve canvas, etapas e conta confirmada."""
    from canvas_remote.canvas_actions import refresh

    done: set[str] = set()
    clicked: set[str] = set()
    confirmed = False
    last = None
    changed = time.monotonic()
    while time.monotonic() < deadline:
        try:
            from canvas_remote.login_gate import page_layer

            if page_layer(page.url or "") == "autenticacao_microsoft":
                mark("parado autenticacao do windows app local")
                return "parado", done, confirmed
        except Exception:
            pass
        snap = read_resource_snapshot(page, expected)
        if _expired_challenge(page):
            mark("parado desafio expirado")
            return "parado", done, confirmed
        state = classify_resource(snap)
        if state != last:
            filled = "sim" if snap.password_filled else "nao"
            mark(
                f"observado recurso={state} conta={snap.account} senha_preenchida={filled}"
            )
            last = state
            changed = time.monotonic()
        action = resource_action(snap)
        if action.kind == "parar":
            mark(f"parado {action.reason}")
            return "parado", done, confirmed
        if action.kind == "clicar":
            if action.state_id in clicked:
                if time.monotonic() - changed >= 20:
                    reason = (
                        "login do recurso rejeitado"
                        if action.state_id == "login_recurso"
                        else "transicao nao ocorreu"
                    )
                    mark(f"parado {reason}")
                    return "parado", done, confirmed
            else:
                click_resource(page, action)
                clicked.add(action.state_id)
                done.add(action.state_id)
                if action.state_id == "login_recurso":
                    confirmed = True
                mark(f"acao clicar {action.reason}")
                changed = time.monotonic()
        else:
            try:
                refresh(page)
                mark("observado canvas=sim")
                return "canvas", done, confirmed
            except RuntimeError:
                if time.monotonic() - changed >= 25:
                    mark("parado tela de recurso nao suportada")
                    return "parado", done, confirmed
        time.sleep(0.8)
    mark("parado tempo esgotado")
    return "parado", done, confirmed


def _expired_challenge(page) -> bool:
    for frame in page.frames:
        try:
            expired = frame.evaluate(
                """() => {
                    const text = (document.body && document.body.innerText || '').toLowerCase();
                    return text.includes('sessão expirou')
                        || text.includes('sessao expirou')
                        || text.includes('solicitação expirou')
                        || text.includes('solicitacao expirou')
                        || text.includes('código expirou')
                        || text.includes('codigo expirou')
                        || text.includes('has expired');
                }"""
            )
        except Exception:
            continue
        if expired:
            return True
    return False


def _account_in_frame(frame, expected: str) -> str:
    """Compara a conta no frame e devolve só o status."""
    try:
        return frame.evaluate(
            """(expected) => {
                const norm = (value) => (value || '').replace(/\\s+/g, '').toLowerCase();
                const wanted = norm(expected);
                if (!wanted.includes('@')) return 'ausente';
                const visible = (element) => {
                    const box = element.getBoundingClientRect();
                    const style = getComputedStyle(element);
                    return box.width > 0 && box.height > 0
                        && style.visibility !== 'hidden' && style.display !== 'none';
                };
                const found = [];
                document.querySelectorAll('input:not([type=password])').forEach((element) => {
                    if (!visible(element)) return;
                    const value = element.value || '';
                    if (value.includes('@')) found.push(value);
                });
                const body = document.body ? (document.body.innerText || '') : '';
                const matches = body.match(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\\.[A-Z]{2,}/ig) || [];
                found.push(...matches);
                if (found.some((item) => norm(item) === wanted)) return 'confirmada';
                if (found.length) return 'divergente';
                return 'nao_visivel';
            }""",
            expected,
        )
    except Exception:
        return "nao_visivel"


def _merge_account(statuses: list[str]) -> str:
    if not statuses:
        return "nao_visivel"
    if "confirmada" in statuses:
        return "confirmada"
    if "divergente" in statuses:
        return "divergente"
    if all(item == "ausente" for item in statuses):
        return "ausente"
    return "nao_visivel"


def _click_connect(page) -> None:
    for frame in page.frames:
        button = frame.locator(CONNECT_SELECTOR)
        if button.count() and button.first.is_visible() and button.first.is_enabled():
            button.first.click()
            return
    raise RuntimeError("alvo nao localizado")


def _click_sign_in(page) -> None:
    for frame in page.frames:
        fields = frame.locator("input[type='password']")
        visible = False
        for index in range(fields.count()):
            if fields.nth(index).is_visible():
                visible = True
                break
        if not visible:
            continue
        button = frame.get_by_role("button", name=SIGN_IN_NAME, exact=True)
        if button.count() and button.first.is_visible() and button.first.is_enabled():
            button.first.click()
            return
    raise RuntimeError("alvo nao localizado")
