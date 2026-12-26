"""Conexão do Windows App antes do Edge remoto. Só seletores DOM, sem OCR."""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass

# Teto de cada leitura de posição no laço de observação do recurso (ver
# canvas_actions.OBSERVACAO_CANVAS_MS): elemento sumido/trocado não consome 30 s.
_OBSERVACAO_MS = 1500

CONNECT_SELECTOR = "#resources-connect"
SIGN_IN_NAME = "Entrar"


_ESPERA_SENHA = 10.0
_ESPERA_OVERLAY = 15.0


@dataclass(frozen=True)
class ResourceSnapshot:
    connect_visible: bool
    sign_in_visible: bool
    password_present: bool
    password_filled: bool
    account: str
    frame_id: str = ""
    blocked: bool = False


@dataclass(frozen=True)
class ResourceStep:
    kind: str
    reason: str
    state_id: str


def retorno_em_transicao(url: str) -> bool:
    """Callback do Windows App. Ainda não é o catálogo estável nem o recurso."""
    from urllib.parse import urlsplit

    partes = urlsplit((url or "").strip())
    if "/spa-signin-oidc" not in (partes.path or "").lower():
        return False
    # 14/12/2026 (rn-c42bcd7f): o Windows App assentou em ``/spa-signin-oidc#/devices`` (lista de
    # dispositivos, com o aviso de boas-vindas aberto) sem trocar o caminho. Rota do SPA no
    # fragmento (``#/...``) é página estável, não callback em curso: segue a decisão do catálogo.
    # A resposta OIDC no fragmento (``#code=...``, ``#state=...``) continua sendo transição.
    return not (partes.fragment or "").startswith("/")


def rota_do_spa(url: str) -> str | None:
    """Rota do SPA no fragmento do callback (``/devices``, ``/apps``) ou None."""
    from urllib.parse import urlsplit

    partes = urlsplit((url or "").strip())
    if "/spa-signin-oidc" not in (partes.path or "").lower():
        return None
    frag = partes.fragment or ""
    return frag.split("?")[0] if frag.startswith("/") else None


# Títulos do carrossel de boas-vindas do Windows App (14/12/2026). Só para diagnóstico: o aviso
# fica por cima do catálogo; a decisão continua sendo a do catálogo e nada é clicado nele.
_AVISO_BOAS_VINDAS = (
    "sua experiencia com o windows, onde quer que voce esteja",
    "melhorar a sua experiencia com um tour guiado",
)


def aviso_boas_vindas(page) -> str:
    """``sim``/``nao`` pelo texto visível dos diálogos; ``indefinido`` se a leitura falhar."""
    import unicodedata

    try:
        texto = page.evaluate(
            "() => [...document.querySelectorAll('[role=dialog],[aria-modal=true]')]"
            ".filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0; })"
            ".map(e => e.innerText || '').join(' ')"
        )
    except Exception:
        return "indefinido"
    norm = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().lower()
    return "sim" if any(t in norm for t in _AVISO_BOAS_VINDAS) else "nao"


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


def fluxo_linux() -> bool:
    """No Windows o perfil lembra a senha e o canvas grande segue o atalho antigo."""
    return sys.platform != "win32"


def canvas_dispensa_recurso(canvas_pronto: bool, snap: ResourceSnapshot) -> bool:
    """Canvas grande não dispensa Conectar nem Entrar ainda visíveis."""
    if fluxo_linux() or not canvas_pronto:
        return False
    return classify_resource(snap) == "indefinida"


def classify_resource(snap: ResourceSnapshot) -> str:
    """O login do recurso prevalece para não clicar Conectar de novo."""
    if snap.sign_in_visible and snap.password_present and snap.blocked:
        return "entrar_bloqueado"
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
    if state == "entrar_bloqueado":
        if snap.account == "divergente":
            return ResourceStep("parar", "conta divergente", state)
        if snap.account == "ausente":
            return ResourceStep("parar", "conta esperada ausente", state)
        return ResourceStep("esperar", "dialogo bloqueado", state)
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
    blocked = False
    frame_id = ""
    statuses: list[str] = []
    for index, frame in enumerate(page.frames):
        try:
            button = frame.locator(CONNECT_SELECTOR)
            if button.count() and button.first.is_visible():
                connect = True
            entrar = frame.get_by_role("button", name=SIGN_IN_NAME, exact=True)
            botao = _estado_controle(entrar)
            fields = frame.locator("input[type='password']")
            ident = _id_do_frame(frame, index)
            senha = "ausente"
            for campo in range(fields.count()):
                field = fields.nth(campo)
                estado = _estado_controle(field)
                if estado == "ausente":
                    continue
                senha = "bloqueado" if senha == "bloqueado" or estado == "bloqueado" else estado
                filled = bool(field.evaluate("element => (element.value || '').length > 0", timeout=_OBSERVACAO_MS))
                if filled or not frame_id:
                    frame_id = ident
                password_filled = password_filled or filled
            if botao != "ausente" and senha != "ausente":
                sign_in = True
                password_present = True
                if botao == "bloqueado" or senha == "bloqueado":
                    blocked = True
            statuses.append(_account_in_frame(frame, expected))
        except Exception:
            continue
    return ResourceSnapshot(
        connect,
        sign_in,
        password_present,
        password_filled,
        _merge_account(statuses),
        frame_id,
        blocked,
    )


def click_resource(page, step: ResourceStep) -> None:
    if step.state_id == "configuracoes_sessao":
        _click_connect(page)
        return
    if step.state_id == "login_recurso":
        _click_sign_in(page)
        return
    raise RuntimeError("acao de recurso nao suportada")


# Etapas do recurso que já entregaram (ou podem ter entregado) a senha do recurso.
_CREDENCIAL_RECURSO = frozenset({"login_recurso", "senha_recurso"})


def open_resource(page, expected: str, deadline: float, *, mark) -> tuple[str, set[str], bool]:
    """Clica Conectar ou Entrar no máximo uma vez. Devolve canvas, etapas e conta confirmada.

    ``autenticar_local``: o login Microsoft local apareceu durante a conexão, antes de qualquer
    senha do recurso."""
    from canvas_remote.canvas_actions import refresh

    done: set[str] = set()
    clicked: set[str] = set()
    confirmed = False
    last = None
    html_visto = ""
    changed = time.monotonic()
    espera_senha: float | None = None
    overlay_desde: float | None = None
    dialogo_visto = False
    # SIAA_RECONEXAO_WINDOWS_APP (desligada por padrão): ver ``reconexao``. Desligada, nada muda.
    from canvas_remote import reconexao as rx

    reconexao = rx.ligada()
    reconectado_em: float | None = None  # clique desta chamada (o limite de um vale para a execução)
    dialogo_saiu = False
    uniforme_desde: float | None = None
    canvas_visto = ""
    canvas_espera_desde: float | None = None
    fase_vista = ""
    fase_desde: float | None = None
    # Extensão F (desligada por padrão; ``extensao_vm``): o prazo desta chamada cresce só com o
    # total EFETIVO (comprovado aqui e confirmado pela API) ganho desde a entrada, para não somar de
    # novo o que uma chamada anterior já entregou ao chamador.
    from canvas_remote import extensao_vm

    ext = extensao_vm.atual()
    ext_entrada = ext.efetiva()

    def prazo() -> float:
        if not ext.maximo:
            return deadline
        return deadline + max(0, ext.efetiva() - ext_entrada)

    conferir_em = 0.0  # fase ``conectando`` persistente com a sessão pronta: próxima conferência
    tela_conferida: str | None = None  # None: nenhuma conferência ainda (a primeira sempre é registrada)
    conferencias = 0
    while True:
        agora = time.monotonic()
        if agora >= prazo():
            if espera_senha is None:
                if reconexao and fase_vista and fase_desde is not None:
                    mark(f"parado tempo esgotado {fase_vista} decorrido={agora - fase_desde:.0f}s")
                else:
                    mark("parado tempo esgotado")
                return "parado", done, confirmed
            snap = read_resource_snapshot(page, expected)
            if _desconectado(page):
                _registrar_decisao_recurso(page, snap, "desconectado", mark)
                mark("parado desconectado")
                return "parado", done, confirmed
            action = resource_action(snap)
            if action.reason == "senha do recurso vazia":
                _encerrar_senha_vazia(page, snap, mark)
            elif action.kind == "parar":
                _registrar_decisao_recurso(page, snap, action.reason, mark)
                mark(f"parado {action.reason}")
            else:
                mark("parado tempo esgotado")
            return "parado", done, confirmed
        try:
            from canvas_remote.login_gate import page_layer

            if page_layer(page.url or "") == "autenticacao_microsoft":
                # Sessão local do Windows App expirou durante a conexão. Sem senha do recurso já
                # enviada, devolve ao chamador, que autentica o local uma vez e retoma a conexão.
                if done & _CREDENCIAL_RECURSO:
                    mark("parado autenticacao do windows app local")
                    return "parado", done, confirmed
                mark("observado autenticacao do windows app local durante a conexao")
                return "autenticar_local", done, confirmed
        except Exception:
            pass
        snap = read_resource_snapshot(page, expected)
        desconectado = _desconectado(page)
        if reconexao and reconectado_em is not None and not desconectado:
            dialogo_saiu = True
        if desconectado:
            if reconexao and reconectado_em is not None and not dialogo_saiu:
                # O diálogo pode seguir visível alguns segundos depois do clique: não é nova queda.
                if agora - reconectado_em < rx.ESPERA_DIALOGO_SAIR_S:
                    if html_visto != "desconectado_apos_clique":
                        mark("observado desconectado ainda visivel apos reconectar")
                        html_visto = "desconectado_apos_clique"
                    time.sleep(0.8)
                    continue
            if reconexao:
                leitura = rx.ler(page)
                decisao = rx.decidir_desconexao(
                    reconectado=rx.ja_reconectou(),
                    credencial_recurso=bool(done & _CREDENCIAL_RECURSO) or rx.credencial_recurso_enviada(),
                    dialogo=rx.dialogo_desconectado(leitura),
                    restante=prazo() - agora,
                )
                if decisao == "reconectar":
                    mark(f"observado desconectado canvas={rx.estado_canvas(leitura)}")
                    rx.registrar_reconexao()  # antes do clique: falha no clique também não repete
                    reconectado_em = agora
                    try:
                        rx.clicar_reconectar(page)
                    except Exception as exc:
                        # Só a mensagem do próprio clicar_reconectar (estrutura, sem texto da página).
                        if isinstance(exc, RuntimeError) and str(exc).startswith("reconectar "):
                            mark(f"observado {exc}")
                        _registrar_decisao_recurso(page, snap, "desconectado", mark)
                        mark("parado desconectado reconectar nao localizado")
                        return "parado", done, confirmed
                    mark("acao reconectar unica")
                    # Nova tentativa de conexão: Conectar não é credencial e pode reaparecer.
                    # Credenciais do recurso nunca saíram (condição acima) e não são apagadas.
                    clicked.discard("configuracoes_sessao")
                    last, html_visto, canvas_visto = None, "", ""
                    espera_senha = canvas_espera_desde = fase_desde = uniforme_desde = None
                    fase_vista = ""
                    changed = time.monotonic()
                    time.sleep(0.8)
                    continue
                _registrar_decisao_recurso(page, snap, "desconectado", mark)
                mark(f"parado desconectado {decisao}")
                return "parado", done, confirmed
            _registrar_decisao_recurso(page, snap, "desconectado", mark)
            mark("parado desconectado")
            return "parado", done, confirmed
        if _expired_challenge(page):
            mark("parado desafio expirado")
            return "parado", done, confirmed
        state = classify_resource(snap)
        if state in {"login_recurso", "configuracoes_sessao", "entrar_bloqueado"}:
            dialogo_visto = True
        if state == "login_recurso":
            if espera_senha is None:
                espera_senha = agora
            _marcar_leitura(mark, snap, espera_senha)
        else:
            espera_senha = None
        if state != last:
            filled = "sim" if snap.password_filled else "nao"
            mark(
                f"observado recurso={state} conta={snap.account} senha_preenchida={filled}"
            )
            last = state
            changed = time.monotonic()
        action = resource_action(snap)
        if action.reason == "senha do recurso vazia" and fluxo_linux():
            if "senha_recurso" in done:
                _encerrar_senha_vazia(page, snap, mark)
                return "parado", done, confirmed
            ext.encerrar()
            mark("intencao credencial senha recurso")
            try:
                _preencher_senha_recurso(page)
            except Exception:
                mark("parado senha do recurso nao preenchida")
                return "parado", done, confirmed
            done.add("senha_recurso")
            if reconexao:
                rx.registrar_credencial_recurso()
            mark("acao preencher senha do cofre")
            changed = time.monotonic()
            time.sleep(0.8)
            continue
        if action.reason == "senha do recurso vazia":
            limite = min(prazo(), espera_senha + _ESPERA_SENHA)
            if time.monotonic() >= limite:
                _encerrar_senha_vazia(page, snap, mark)
                return "parado", done, confirmed
            time.sleep(min(0.8, max(0.0, limite - time.monotonic())))
            continue
        if action.kind == "parar":
            _registrar_decisao_recurso(page, snap, action.reason, mark)
            mark(f"parado {action.reason}")
            return "parado", done, confirmed
        if action.reason == "dialogo bloqueado":
            if overlay_desde is None:
                overlay_desde = agora
                mark("bloqueio overlay")
            if agora - overlay_desde >= _ESPERA_OVERLAY:
                _registrar_decisao_recurso(page, snap, "dialogo bloqueado", mark)
                mark("parado dialogo bloqueado")
                return "parado", done, confirmed
            time.sleep(0.8)
            continue
        overlay_desde = None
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
                if action.state_id == "login_recurso":
                    ext.encerrar()
                    mark("intencao credencial entrar recurso")
                    if reconexao:
                        rx.registrar_credencial_recurso()
                click_resource(page, action)
                clicked.add(action.state_id)
                done.add(action.state_id)
                if action.state_id == "login_recurso":
                    confirmed = True
                mark(f"acao clicar {action.reason}")
                changed = time.monotonic()
        else:
            if fluxo_linux():
                frase_html = _html_em_espera(page)
                frase = frase_html
                leitura = rx.ler(page) if reconexao else None
                if reconexao and not frase and leitura:
                    frase = rx.fase_efetiva(leitura)
                if frase and not frase_html and rx.fase_persistente_com_sessao(leitura):
                    # O texto da fase pode ser antigo com a sessão já desenhada. Segue só com a tela
                    # remota reconhecida (OCR) em conferências seguidas; nunca só pelo canvas visível.
                    if agora >= conferir_em:
                        conferir_em = agora + rx.INTERVALO_CONFERENCIA_S
                        tela = _tela_remota_reconhecida(page)
                        conferencias = conferencias + 1 if tela and tela == tela_conferida else (1 if tela else 0)
                        if tela != tela_conferida:
                            mark(f"observado fase {frase} persistente tela remota={tela or 'nao_reconhecida'}")
                        tela_conferida = tela
                        if conferencias >= rx.CONFERENCIAS_TELA_PRONTA:
                            mark(f"observado sessao pronta com fase {frase} persistente estado={tela}")
                            frase = ""
                else:
                    conferir_em, tela_conferida, conferencias = 0.0, None, 0
                if frase:
                    if frase != html_visto:
                        mark(f"observado html={frase} canvas=nao")
                        html_visto = frase
                    if frase != fase_vista:
                        fase_vista, fase_desde = frase, agora
                    if frase == "inicializando_vm" and ext.ativa:
                        novo = ext.observar_vm(agora)
                        if novo is not None:
                            mark(f"observado extensao vm total={novo}s")
                    else:
                        ext.pausar()
                    canvas_espera_desde = None
                    time.sleep(0.8)
                    continue
                ext.pausar()  # sem a fase de VM nesta leitura: o próximo trecho recomeça
                if reconexao:
                    fase_vista, fase_desde = "", None
                    estado = rx.estado_canvas(leitura)
                    if estado != "utilizavel":
                        # Oculto, ausente ou ambíguo (``visivel``: mais de um, ``unused``): nenhuma
                        # captura. Espera curta, relendo diálogo e fase a cada volta.
                        if estado != canvas_visto:
                            mark(f"observado canvas={estado} captura=nao")
                            canvas_visto = estado
                        if canvas_espera_desde is None:
                            canvas_espera_desde = agora
                        if agora - canvas_espera_desde >= rx.LIMITE_CANVAS_OCULTO_S and not dialogo_visto:
                            from canvas_remote import windows_app_estado as wae

                            local = wae.classificar(wae.ler(page))
                            if local in ("dialogo:outro", "desconhecido"):
                                mark(f"parado windows_app estado={local} canvas={estado}")
                            else:
                                mark(f"parado canvas nao ficou pronto {estado} decorrido="
                                     f"{agora - canvas_espera_desde:.0f}s local={local}")
                            return "parado", done, confirmed
                        time.sleep(0.8)
                        continue
                    canvas_espera_desde = None
            try:
                view = refresh(page)
                if reconexao:
                    # O refresh aceita qualquer imagem e escolhe pelo topo: conferir a identidade do
                    # canvas escolhido e o conteúdo antes de entregar a etapa remota.
                    motivo = ""
                    if not rx.canvas_escolhido_valido(view.loc):
                        motivo = "escolhido invalido"
                    else:
                        cor = rx.imagem_uniforme(view.bgr)
                        motivo = f"uniforme_{cor}" if cor else ""
                    if motivo:
                        if canvas_visto != motivo:
                            mark(f"observado canvas={motivo} captura=sim")
                            canvas_visto = motivo
                        if uniforme_desde is None:
                            uniforme_desde = agora
                        if agora - uniforme_desde >= rx.LIMITE_CANVAS_UNIFORME_S:
                            mark(f"parado canvas nao ficou pronto {motivo} decorrido={agora - uniforme_desde:.0f}s")
                            return "parado", done, confirmed
                        time.sleep(0.8)
                        continue
                mark("observado canvas=sim")
                return "canvas", done, confirmed
            except RuntimeError:
                if time.monotonic() - changed >= 25 and not dialogo_visto:
                    mark("parado tela de recurso nao suportada")
                    return "parado", done, confirmed
            except Exception as exc:
                # Só o TimeoutError do Playwright (canvas sumiu durante a captura), só com a opção.
                # Qualquer outra exceção, ou a opção desligada, segue como antes (sobe).
                if not (reconexao and rx.e_timeout_playwright(exc)):
                    raise
                mark("observado canvas sumiu durante a captura")
                canvas_visto = ""
        time.sleep(0.8)


def _id_do_frame(frame, index: int) -> str:
    nome = str(getattr(frame, "name", "") or "").strip()
    if nome and "@" not in nome and "http" not in nome.lower() and len(nome) <= 40:
        return nome
    return f"frame-{index}"


def _marcar_leitura(mark, snap: ResourceSnapshot, inicio: float) -> None:
    estado = "preenchida" if snap.password_filled else "vazia"
    espera = max(0.0, time.monotonic() - inicio)
    mark(
        f"leitura recurso espera={espera:.1f}s "
        f"frame={snap.frame_id or 'ausente'} senha={estado}"
    )


def _encerrar_senha_vazia(page, snap: ResourceSnapshot, mark) -> None:
    _registrar_decisao_recurso(page, snap, "senha do recurso vazia", mark)
    mark("parado senha do recurso vazia")


def _linhas_decisao(snap: ResourceSnapshot, motivo: str) -> str:
    if not snap.password_present:
        senha = "ausente"
    elif snap.password_filled:
        senha = "preenchida"
    else:
        senha = "vazia"
    return "\n".join(
        [
            f"motivo={motivo}",
            f"frame={snap.frame_id or 'ausente'}",
            f"senha={senha}",
            f"campo={'visivel' if snap.password_present else 'ausente'}",
            f"entrar={'visivel' if snap.sign_in_visible else 'ausente'}",
            f"conta={snap.account}",
        ]
    )


def _registrar_decisao_recurso(page, snap: ResourceSnapshot, motivo: str, mark) -> None:
    """Texto e captura da decisão. Sem valor, comprimento ou conta."""
    from pathlib import Path

    pasta = Path(__file__).resolve().parent / "diagnostics"
    pasta.mkdir(parents=True, exist_ok=True)
    texto = _linhas_decisao(snap, motivo)
    (pasta / "parada-decisao.txt").write_text(texto + "\n", encoding="utf-8")
    try:
        from canvas_remote.login_actions import _ocultar_captura

        (pasta / "parada-decisao.png").unlink(missing_ok=True)
        png = page.screenshot(type="png", timeout=15000)
        png = _ocultar_captura(_cobrir_campos_senha(png, page))
        destino = pasta / "parada-decisao.png"
        destino.write_bytes(png)
        mark("captura sanitizada parada-decisao")
    except Exception:
        png = None
        mark("captura sanitizada indisponivel")
    from canvas_remote.paradas import preservar

    nome = preservar(png, texto, origem="recurso")
    mark(f"parada preservada {nome}" if nome else "parada nao preservada")


def _cobrir_campos_senha(png: bytes, page) -> bytes:
    """Apaga a área dos campos de senha. Não lê o valor."""
    import cv2
    import numpy as np

    imagem = cv2.imdecode(np.frombuffer(png, dtype=np.uint8), cv2.IMREAD_COLOR)
    if imagem is None:
        return png
    for frame in getattr(page, "frames", []):
        try:
            campos = frame.locator("input[type='password']")
            total = campos.count()
        except Exception:
            continue
        for indice in range(total):
            campo = campos.nth(indice)
            try:
                if not campo.is_visible():
                    continue
                caixa = campo.bounding_box(timeout=_OBSERVACAO_MS)
            except Exception:
                continue
            if not caixa:
                continue
            x0 = max(0, int(caixa.get("x", 0)))
            y0 = max(0, int(caixa.get("y", 0)))
            x1 = x0 + max(0, int(caixa.get("width", 0)))
            y1 = y0 + max(0, int(caixa.get("height", 0)))
            cv2.rectangle(imagem, (x0, y0), (x1, y1), (0, 0, 0), thickness=-1)
    ok, codificada = cv2.imencode(".png", imagem)
    if not ok:
        return png
    return codificada.tobytes()


def _desconectado(page) -> bool:
    for frame in getattr(page, "frames", []):
        try:
            aviso = frame.evaluate(
                """() => {
                    const text = (document.body && document.body.innerText || '').toLowerCase();
                    return text.includes('desconectado') || text.includes('disconnected');
                }"""
            )
        except Exception:
            continue
        if aviso:
            return True
    return False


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


def _preencher_senha_recurso(page) -> None:
    """Uma escrita no campo visível. O valor não volta no retorno nem no log."""
    from canvas_remote.login_actions import _load_password

    secret = _load_password()
    try:
        for frame in page.frames:
            fields = frame.locator("input[type='password']")
            for index in range(fields.count()):
                field = fields.nth(index)
                if field.is_visible():
                    field.fill(secret)
                    return
        raise RuntimeError("campo de senha ausente")
    finally:
        del secret


def _estado_controle(locator) -> str:
    """ausente, interativo ou bloqueado. Texto no HTML não conta como clique possível."""
    try:
        if not locator.count():
            return "ausente"
        item = locator.first
        if not item.is_visible() or not item.is_enabled():
            return "ausente"
        caixa = item.bounding_box(timeout=_OBSERVACAO_MS)
    except Exception:
        return "ausente"
    if not caixa or caixa.get("width", 0) < 2 or caixa.get("height", 0) < 2:
        return "ausente"
    try:
        topo = item.evaluate(
            """element => {
                const rect = element.getBoundingClientRect();
                const x = rect.left + rect.width / 2;
                const y = rect.top + rect.height / 2;
                const alvo = element.ownerDocument.elementFromPoint(x, y);
                if (!alvo) return "bloqueado";
                return elementoAlcancavel(element, alvo) ? "interativo" : "bloqueado";
                function elementoAlcancavel(origem, ponto) {
                    return origem === ponto || origem.contains(ponto);
                }
            }""",
            timeout=_OBSERVACAO_MS,
        )
    except Exception:
        return "ausente"
    if topo == "interativo":
        return "interativo"
    if topo == "bloqueado":
        return "bloqueado"
    return "ausente"


# Estados do OCR que não são uma tela remota pronta: transição, ausência e as telas de desconexão ou
# erro (podem ser o próprio Windows App, não a sessão).
_TELA_NAO_PRONTA = frozenset({"desconhecida", "canvas_ausente", "desconectado", "erro"})


def _tela_remota_reconhecida(page) -> str:
    """Estado da tela remota reconhecido sem ambiguidade na captura do canvas da sessão, ou "".

    As mesmas guardas da entrega da etapa (canvas escolhido válido, imagem não uniforme) e o
    classificador do login remoto. Nenhuma ação; qualquer falha na leitura vale como não reconhecida."""
    from canvas_remote import reconexao as rx
    from canvas_remote.canvas_actions import refresh

    try:
        view = refresh(page)
        if not rx.canvas_escolhido_valido(view.loc) or rx.imagem_uniforme(view.bgr):
            return ""
        from canvas_remote.login_gate import _ocr_page
        from siaa_login_states import classify_login_state

        estado = classify_login_state(_ocr_page(view))
    except Exception:
        return ""
    if estado.ambiguous or estado.state_id in _TELA_NAO_PRONTA:
        return ""
    return estado.state_id


def _html_em_espera(page) -> str:
    """Diálogo HTML que ainda não é a sessão remota. Não devolve o texto da página."""
    for frame in getattr(page, "frames", []) or []:
        try:
            texto = frame.evaluate(
                """() => {
                    const fold = (value) => (value || "")
                        .normalize("NFD").replace(/[\\u0300-\\u036f]/g, "").toLowerCase();
                    const visivel = (el) => {
                        const estilo = getComputedStyle(el);
                        if (estilo.display === "none" || estilo.visibility === "hidden")
                            return false;
                        if (Number(estilo.opacity) === 0) return false;
                        const rect = el.getBoundingClientRect();
                        return rect.width >= 2 && rect.height >= 2;
                    };
                    let porta = false;
                    let cliente = false;
                    for (const el of document.querySelectorAll("body *")) {
                        if (!visivel(el)) continue;
                        const texto = fold(
                            [...el.childNodes]
                                .filter((no) => no.nodeType === 3)
                                .map((no) => no.textContent || "")
                                .join(" ")
                        );
                        if (texto.includes("abrindo porta remota")) porta = true;
                        if (texto.includes("carregando cliente")) cliente = true;
                    }
                    if (porta) return "abrindo_porta";
                    if (cliente) return "carregando";
                    return "";
                }"""
            )
        except Exception:
            continue
        if not isinstance(texto, str):
            continue
        if texto in {"abrindo_porta", "carregando"}:
            return texto
        if "abrindo porta remota" in texto:
            return "abrindo_porta"
        if "carregando cliente" in texto:
            return "carregando"
    return ""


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
