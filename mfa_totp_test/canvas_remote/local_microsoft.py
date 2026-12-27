"""Autenticação Microsoft da aba local. Só DOM, sem OCR e sem canvas.

A conta precisa coincidir com a configurada antes de qualquer segredo.
Os cofres são os mesmos do login remoto; o fluxo do canvas não entra aqui.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from canvas_remote.login_gate import page_layer

_PHRASES = {
    "use_senha": ("use sua senha", "use your password"),
    "alternativa": ("nao consigo usar", "cant use"),
    "metodo": ("codigo de verificacao", "verification code", "usar um codigo"),
}
_CONTROLS = {
    "use_senha": "#idA_PWD_SwitchToPassword",
    "alternativa": "#signInAnotherWay",
    "metodo": "[data-value='PhoneAppOTP']",
}


@dataclass(frozen=True)
class LocalView:
    state: str
    account: str


@dataclass(frozen=True)
class LocalStep:
    kind: str
    reason: str


_STOP = {
    "bloqueada": "conta bloqueada",
    "negada": "solicitacao negada",
    "expirada": "desafio expirado",
    "rejeitada": "credencial rejeitada",
    "codigo_rejeitado": "erro de codigo",
    # Página com "incorreto"/"não corresponde" sem frase nem campo que diga o que foi recusado:
    # para como antes, mas não afirma que a senha foi recusada.
    "recusa_sem_contexto": "recusa sem contexto",
    "aprovacao_obrigatoria": "aprovacao obrigatoria",
    "nao_suportado": "metodo local nao suportado",
}


def classify_local(signals: dict) -> str:
    """Prioridade das telas locais. Aprovação com alternativa não vira método recusado.

    A recusa só é atribuída à senha (ou ao código) com a frase específica E o campo
    correspondente visível; a palavra genérica para como antes, com motivo neutro.
    """
    if signals.get("locked"):
        return "bloqueada"
    if signals.get("denied"):
        return "negada"
    if signals.get("expired"):
        return "expirada"
    if signals.get("rejected"):
        if signals.get("rejected_password") and signals.get("password"):
            return "rejeitada"
        if signals.get("rejected_code") and signals.get("code"):
            return "codigo_rejeitado"
        return "recusa_sem_contexto"
    if signals.get("code"):
        return "codigo"
    if signals.get("password"):
        return "senha_preenchida" if signals.get("filled") else "senha_vazia"
    if signals.get("email") == "divergente":
        return "email_divergente"
    if signals.get("email") == "vazia":
        return "informar_conta"
    if signals.get("email") == "confirmada":
        return "avancar_conta"
    if signals.get("pick"):
        return "escolha_conta"
    if signals.get("stay"):
        return "permanecer"
    if signals.get("use_password") or signals.get("use_my_password"):
        return "use_senha"
    if signals.get("other_method"):
        return "alternativa"
    if signals.get("verification"):
        return "metodo_codigo"
    if signals.get("approve"):
        return "aprovacao_obrigatoria"
    return "aguardando"


def password_switch_choice(known: int, password_buttons: int, phrase_buttons: int) -> tuple[str, str, int]:
    """Variante A, variante B, ou não clicar. O terceiro valor é a contagem vista."""
    if known == 1:
        return "known", "#idA_PWD_SwitchToPassword", known
    if known > 1:
        return "", "#idA_PWD_SwitchToPassword", known
    if password_buttons == 1:
        return "password", '[role="button"][data-value="Password"]', password_buttons
    if password_buttons > 1:
        return "", '[data-value="Password"]', password_buttons
    if phrase_buttons == 1:
        return "phrase", '[role="button"]', phrase_buttons
    if phrase_buttons > 1:
        return "", '[role="button"]', phrase_buttons
    return "", "ausente", 0


def _during_navigation(exc: Exception) -> bool:
    text = str(exc).lower()
    return "destroyed" in text or "navigation" in text or "target closed" in text


# Ações do login local que entregam credencial (senha ou código). Depois de qualquer uma delas,
# uma transação expirada não reabre a autenticação: reabrir repetiria a credencial.
CREDENCIAIS_LOCAIS = frozenset({"senha", "totp"})


def restart_after(reason: str, used: bool) -> bool:
    """Só um desafio já expirado abre outra autenticação, uma vez e sem credencial já enviada
    (``used``). Rejeição não reinicia."""
    return reason == "desafio expirado" and not used


def local_action(
    view: LocalView, sent: frozenset[str], *, confirmed: bool = False
) -> LocalStep:
    """Uma ação, ou espera/parada. Não repete envio já feito."""
    if view.state in _STOP:
        return LocalStep("parar", _STOP[view.state])
    if view.account == "divergente" or view.state == "email_divergente":
        return LocalStep("parar", "conta divergente")
    if view.state == "informar_conta":
        if "conta_inicial" in sent:
            return LocalStep("esperar", "conta ja informada")
        return LocalStep("conta_inicial", "conta configurada")
    if view.state == "avancar_conta":
        if "conta_inicial" in sent:
            return LocalStep("esperar", "conta ja informada")
        return LocalStep("avancar_conta", "conta ja preenchida")
    if view.state == "aguardando":
        return LocalStep("esperar", "aguardando")
    account = view.account
    if account == "nao_visivel" and confirmed and view.state != "escolha_conta":
        account = "confirmada"
    if view.state == "escolha_conta":
        if "conta" in sent:
            return LocalStep("esperar", "conta ja selecionada")
        if account != "confirmada":
            return LocalStep("parar", "conta nao visivel")
        return LocalStep("conta", "conta institucional")
    if account != "confirmada":
        return LocalStep("parar", "conta nao visivel")
    if view.state == "use_senha":
        if "use_senha" in sent:
            return LocalStep("esperar", "use senha ja acionada")
        return LocalStep("use_senha", "use sua senha")
    if view.state == "senha_preenchida":
        if "senha" in sent:
            return LocalStep("esperar", "senha ja enviada")
        return LocalStep("entrar", "senha ja preenchida")
    if view.state == "senha_vazia":
        if "senha" in sent:
            return LocalStep("esperar", "senha ja enviada")
        return LocalStep("senha", "senha do cofre")
    if view.state == "alternativa":
        if "alternativa" in sent:
            return LocalStep("esperar", "metodo alternativo ja acionado")
        return LocalStep("alternativa", "nao consigo usar o authenticator")
    if view.state == "metodo_codigo":
        if "metodo" in sent:
            return LocalStep("esperar", "metodo ja selecionado")
        return LocalStep("metodo", "metodo de codigo")
    if view.state == "codigo":
        if "totp" in sent:
            return LocalStep("esperar", "totp ja enviado")
        return LocalStep("totp", "codigo do cofre")
    if view.state == "permanecer":
        if "permanecer" in sent:
            return LocalStep("esperar", "permanecer ja confirmado")
        return LocalStep("permanecer", "permanecer conectado")
    return LocalStep("esperar", "aguardando")


def linha_de_retorno(url: str) -> str:
    """Linha do fim do login local. Só a URL do próprio cliente, sem erro, comprova o retorno: página de
    erro do navegador ou outro host também saem da Microsoft, mas não mostram que o login foi aceito."""
    partes = urlsplit(url)
    erro = re.search(r"(?:^|[?&#])error=", f"{partes.query}&{partes.fragment}") is not None
    if page_layer(url) in ("sessao_avd", "conexao_recurso") and not erro:
        return "observado retorno ao windows app"
    return "observado saida do login local fora do windows app"


def complete_local(page, expected: str, deadline: float, *, mark, sent: set[str] | None = None) -> str:
    """Conta, senha, MFA e permanecer conectado. Uma vez cada. Devolve ok ou o motivo.

    ``sent`` (opcional) recebe as ações feitas, para o chamador saber se houve credencial."""
    if sent is None:
        sent = set()
    confirmed = False
    last = None
    seen_account = None
    changed = time.monotonic()
    while time.monotonic() < deadline:
        try:
            if page_layer(page.url or "") != "autenticacao_microsoft":
                mark(linha_de_retorno(page.url or ""))
                return "ok"
            view = read_local(page, expected)
        except Exception as exc:
            if not _during_navigation(exc):
                raise
            view = LocalView("aguardando", "nao_visivel")
        if view.account == "confirmada":
            confirmed = True
        if view.state != last or view.account != seen_account:
            mark(f"observado local={view.state} conta={view.account}")
            last = view.state
            seen_account = view.account
            changed = time.monotonic()
        step = local_action(view, frozenset(sent), confirmed=confirmed)
        if step.kind == "parar":
            mark(f"parado {step.reason}")
            return step.reason
        if step.kind == "esperar":
            if time.monotonic() - changed >= 30:
                mark("parado transicao nao ocorreu")
                return "transicao nao ocorreu"
            time.sleep(0.8)
            continue
        chave = "senha" if step.kind == "entrar" else step.kind
        if chave in CREDENCIAIS_LOCAIS:
            # Registrado antes do envio: uma falha no meio (navegação, erro do Playwright) nunca
            # deixa a credencial fora do sinal e, por isso, nunca permite reenviá-la.
            sent.add(chave)
            # Instrumentação: intenção antes do envio. Sem a linha "acao" depois, o envio fica
            # em dúvida (desconhecido), nunca "não enviado".
            mark(f"intencao credencial {chave} local")
        try:
            detail = _perform(page, expected, step, deadline)
        except RuntimeError as exc:
            mark(f"parado {exc}")
            return str(exc)
        sent.add(chave)
        mark(f"acao {step.kind} {step.reason}{(' ' + detail) if detail else ''}")
        changed = time.monotonic()
        time.sleep(0.8)
    mark("parado tempo esgotado")
    return "tempo esgotado"


def read_local(page, expected: str) -> LocalView:
    """Lê a página. O valor da senha e o código não saem do navegador."""
    status = page.evaluate(
        """(expected) => {
            const fold = (value) => (value || '')
                .normalize('NFD')
                .replace(/[\\u0300-\\u036f]/g, '')
                .replace(/['’]/g, '')
                .toLowerCase();
            const norm = (value) => fold(value).replace(/\\s+/g, '');
            const wanted = norm(expected);
            const text = fold((document.body && document.body.innerText) || '');
            const identity = [...document.querySelectorAll('#displayName, #userDisplayName')]
                .map((el) => ((el.innerText || '') + ' ' + (el.getAttribute('title') || '')))
                .join(' ');
            const emails = (identity.match(/[^\\s@]+@[^\\s@]+/g) || []).map(norm);
            let account = 'nao_visivel';
            if (emails.includes(wanted)) account = 'confirmada';
            else if (emails.length) account = 'divergente';
            const tiles = [...document.querySelectorAll('[role="button"]')];
            const exact = tiles.filter((el) => norm(el.getAttribute('data-test-id') || '') === wanted);
            if (account === 'nao_visivel' && exact.length === 1) account = 'confirmada';
            if (account === 'nao_visivel' && exact.length === 0 && tiles.some((el) => (el.innerText || '').includes('@'))) {
                account = 'divergente';
            }
            const visible = (el) => !!(el && (el.offsetParent !== null || el.getClientRects().length));
            const shown = (el) => {
                if (!el) return false;
                const style = getComputedStyle(el);
                if (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity) === 0) {
                    return false;
                }
                if (el.getAttribute('aria-hidden') === 'true') return false;
                for (let node = el.parentElement; node; node = node.parentElement) {
                    const parent = getComputedStyle(node);
                    if (
                        parent.display === 'none'
                        || parent.visibility === 'hidden'
                        || node.getAttribute('aria-hidden') === 'true'
                    ) return false;
                }
                const rect = el.getBoundingClientRect();
                return rect.width >= 40 && rect.height >= 16;
            };
            const password = [...document.querySelectorAll('input[name="passwd"], #i0118, input[type="password"]')]
                .find(shown) || null;
            const emailEl = document.querySelector('#i0116, input[name="loginfmt"]');
            let email = 'ausente';
            if (shown(emailEl)) {
                const atual = norm(emailEl.value || '');
                if (atual && atual !== wanted && account !== 'confirmada') account = 'divergente';
                email = !atual ? 'vazia' : (atual === wanted ? 'confirmada' : 'divergente');
            }
            const code = [...document.querySelectorAll(
                'input[name="otc"], #idTxtBx_SAOTCC_OTC, input[autocomplete="one-time-code"]'
            )].find(visible) || null;
            return {
                account,
                denied: text.includes('solicitacao negada') || text.includes('request denied'),
                // "Sorry, your sign-in timed out": transação do login já expirada (página antiga).
                expired: text.includes('expirou') || text.includes('has expired')
                    || text.includes('timed out') || text.includes('tempo limite'),
                rejected: text.includes('incorret') || text.includes('nao corresponde'),
                rejected_password: text.includes('senha esta incorreta') || text.includes('senha incorreta')
                    || text.includes('password is incorrect'),
                rejected_code: text.includes('codigo incorreto') || text.includes('codigo esta incorreto')
                    || text.includes('code is incorrect') || text.includes('codigo nao corresponde'),
                locked: text.includes('conta esta bloqueada') || text.includes('conta foi bloqueada')
                    || text.includes('temporariamente bloqueada') || text.includes('account has been locked')
                    || text.includes('account is locked') || text.includes('aadsts50053'),
                code: !!code,
                email,
                password: !!password,
                filled: !!password && (password.value || '').length > 0,
                pick: text.includes('escolha uma conta') || text.includes('pick an account'),
                stay: text.includes('permanecer conectado') || text.includes('stay signed in'),
                use_password: text.includes('use sua senha') || text.includes('use your password'),
                use_my_password: text.includes('usar minha senha') || text.includes('use my password'),
                other_method: text.includes('nao consigo usar') || text.includes('cant use'),
                verification: text.includes('codigo de verificacao')
                    || text.includes('verification code')
                    || text.includes('usar um codigo'),
                approve: text.includes('aprovar') || text.includes('approve'),
            };
        }""",
        expected,
    )
    return LocalView(classify_local(status), str(status["account"]))


def _click_submit(page) -> None:
    clicked = page.evaluate(
        """() => {
            const fold = (value) => (value || '')
                .normalize('NFD')
                .replace(/[\\u0300-\\u036f]/g, '')
                .replace(/['’]/g, '')
                .toLowerCase()
                .trim();
            const visible = (el) => !!(el && (el.offsetParent !== null || el.getClientRects().length));
            for (const sel of ['#idSIButton9', '#idSubmit_SAOTCC_Continue']) {
                const known = document.querySelector(sel);
                if (visible(known)) {
                    known.click();
                    return true;
                }
            }
            const labels = ['entrar', 'next', 'proximo', 'verificar', 'verify', 'sim', 'yes'];
            const hit = [...document.querySelectorAll('button, input[type="submit"], [role="button"]')]
                .find((el) => visible(el) && labels.includes(fold(el.innerText || el.value || '')));
            if (!hit) return false;
            hit.click();
            return true;
        }"""
    )
    if not clicked:
        raise RuntimeError("alvo nao localizado")


def _click_phrase(page, phrases: tuple[str, ...], control: str) -> None:
    clicked = page.evaluate(
        """([phrases, control]) => {
            const fold = (value) => (value || '')
                .normalize('NFD')
                .replace(/[\\u0300-\\u036f]/g, '')
                .replace(/['’]/g, '')
                .toLowerCase();
            const visible = (el) => !!(el && (el.offsetParent !== null || el.getClientRects().length));
            const known = control ? document.querySelector(control) : null;
            if (visible(known)) {
                known.click();
                return true;
            }
            const nodes = [...document.querySelectorAll('a, button, [role="button"], [role="link"]')];
            const hits = nodes.filter((el) => {
                const text = fold(el.innerText || '');
                return visible(el) && text.length > 0 && text.length <= 160
                    && phrases.some((phrase) => text.includes(phrase));
            });
            if (!hits.length) return false;
            hits.sort((a, b) => (a.innerText || '').length - (b.innerText || '').length);
            hits[0].click();
            return true;
        }""",
        [list(phrases), control],
    )
    if not clicked:
        raise RuntimeError("alvo nao localizado")


def _password_switch_counts(page) -> dict:
    return page.evaluate(
        """() => {
            const fold = (value) => (value || '')
                .normalize('NFD')
                .replace(/[\\u0300-\\u036f]/g, '')
                .replace(/['’]/g, '')
                .toLowerCase();
            const visible = (el) => !!(el && (el.offsetParent !== null || el.getClientRects().length));
            const known = [...document.querySelectorAll('#idA_PWD_SwitchToPassword')].filter(visible);
            const owners = [];
            for (const node of document.querySelectorAll('[data-value]')) {
                if ((node.getAttribute('data-value') || '').toLowerCase() !== 'password') continue;
                const owner = node.closest('a, button, [role="button"], [role="link"]');
                if (owner && visible(owner) && !owners.includes(owner)) owners.push(owner);
            }
            const phrases = ['usar minha senha', 'use my password', 'use sua senha', 'use your password'];
            const phraseHits = [...document.querySelectorAll('a, button, [role="button"], [role="link"]')]
                .filter((el) => {
                    const text = fold(el.innerText || '');
                    return visible(el) && text.length > 0 && text.length <= 120
                        && phrases.some((phrase) => text.includes(phrase));
                });
            return {
                known: known.length,
                password_buttons: owners.length,
                phrase_buttons: phraseHits.length,
            };
        }"""
    )


def _click_password_switch(page, branch: str) -> int:
    return int(
        page.evaluate(
            """(branch) => {
                const fold = (value) => (value || '')
                    .normalize('NFD')
                    .replace(/[\\u0300-\\u036f]/g, '')
                    .replace(/['’]/g, '')
                    .toLowerCase();
                const visible = (el) => !!(el && (el.offsetParent !== null || el.getClientRects().length));
                const phrases = ['usar minha senha', 'use my password', 'use sua senha', 'use your password'];
                let hits = [];
                if (branch === 'known') {
                    hits = [...document.querySelectorAll('#idA_PWD_SwitchToPassword')].filter(visible);
                } else if (branch === 'password') {
                    for (const node of document.querySelectorAll('[data-value]')) {
                        if ((node.getAttribute('data-value') || '').toLowerCase() !== 'password') continue;
                        const owner = node.closest('a, button, [role="button"], [role="link"]');
                        if (owner && visible(owner) && !hits.includes(owner)) hits.push(owner);
                    }
                } else if (branch === 'phrase') {
                    hits = [...document.querySelectorAll('a, button, [role="button"], [role="link"]')]
                        .filter((el) => {
                            const text = fold(el.innerText || '');
                            return visible(el) && text.length > 0 && text.length <= 120
                                && phrases.some((phrase) => text.includes(phrase));
                        });
                }
                if (hits.length !== 1) return hits.length;
                hits[0].click();
                return 1;
            }""",
            branch,
        )
    )


def _password_visible(page) -> bool:
    return bool(
        page.evaluate(
            """() => {
                const visible = (el) => !!(el && (el.offsetParent !== null || el.getClientRects().length));
                return [...document.querySelectorAll('input[name="passwd"], #i0118, input[type="password"]')]
                    .some(visible);
            }"""
        )
    )


def _wait_password_field(page, deadline: float) -> str:
    limit = min(deadline, time.monotonic() + 30)
    while time.monotonic() < limit:
        if page_layer(page.url or "") != "autenticacao_microsoft":
            return "saiu da autenticacao"
        if _password_visible(page):
            return "campo visivel"
        time.sleep(0.4)
    return "campo ausente"


def _open_password_field(page, deadline: float) -> str:
    counts = _password_switch_counts(page)
    branch, selector, count = password_switch_choice(
        int(counts["known"]),
        int(counts["password_buttons"]),
        int(counts["phrase_buttons"]),
    )
    if not branch:
        raise RuntimeError(
            f"estado=use_senha seletor={selector} correspondencias={count} espera=nao clicou"
        )
    clicked = _click_password_switch(page, branch)
    if clicked != 1:
        raise RuntimeError(
            f"estado=use_senha seletor={selector} correspondencias={clicked} espera=nao clicou"
        )
    waited = _wait_password_field(page, deadline)
    if waited not in {"campo visivel", "saiu da autenticacao"}:
        raise RuntimeError(
            f"estado=use_senha seletor={selector} correspondencias={count} espera={waited}"
        )
    return f"seletor={selector} correspondencias={count} espera={waited}"


def _perform(page, expected: str, step: LocalStep, deadline: float) -> str:
    if step.kind == "conta_inicial":
        page.locator('#i0116, input[name="loginfmt"]').first.fill(expected)
        _click_submit(page)
        return ""
    if step.kind == "avancar_conta":
        _click_submit(page)
        return ""
    if step.kind == "conta":
        found = page.evaluate(
            """(expected) => {
                const norm = (value) => (value || '').replace(/\\s+/g, '').toLowerCase();
                const wanted = norm(expected);
                const hits = [...document.querySelectorAll('[role="button"]')]
                    .filter((el) => norm(el.getAttribute('data-test-id') || '') === wanted);
                if (hits.length !== 1) return hits.length;
                hits[0].click();
                return 1;
            }""",
            expected,
        )
        if found != 1:
            raise RuntimeError("conta nao visivel" if found == 0 else "conta divergente")
        return ""
    if step.kind == "use_senha":
        return _open_password_field(page, deadline)
    if step.kind in {"alternativa", "metodo"}:
        _click_phrase(page, _PHRASES[step.kind], _CONTROLS[step.kind])
        return ""
    if step.kind == "entrar":
        _click_submit(page)
        return ""
    if step.kind == "senha":
        from canvas_remote.login_actions import _load_password

        secret = _load_password()
        try:
            page.locator('input[name="passwd"], #i0118, input[type="password"]').first.fill(secret)
            _click_submit(page)
        finally:
            del secret
        return ""
    if step.kind == "totp":
        from canvas_remote.login_actions import _load_code

        secret = _load_code()
        try:
            page.locator(
                'input[name="otc"], #idTxtBx_SAOTCC_OTC, input[autocomplete="one-time-code"]'
            ).first.fill(secret)
            _click_submit(page)
        finally:
            del secret
        return ""
    if step.kind == "permanecer":
        _click_submit(page)
        return ""
    raise RuntimeError("acao local nao suportada")
