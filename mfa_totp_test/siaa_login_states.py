"""Classificação de telas do login SIAA / Entra (OCR, sem credenciais)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from remoteapp_ocr import (
    OcrLine,
    OcrPage,
    find_lines_matching,
    find_lines_regex,
    line_to_hit,
    normalize_text,
)
from remoteapp_dpi import CaptureContext
from remoteapp_window import RelativeHit


@dataclass(frozen=True)
class StateResult:
    state_id: str
    title: str
    next_action: str
    ambiguous: bool
    detail: str = ""


_ENTRA_MARKERS = (
    "microsoft",
    "entrar",
    "senha",
    "password",
    "aprovar",
    "verifique",
    "authenticator",
    "office 365",
    "office365",
    "conta",
    "sign in",
)


def _blob_has_entra(blob: str) -> bool:
    return any(m in blob for m in _ENTRA_MARKERS)


# O modelo eng lê "ç" como c/g e "ã" como a/d: solicitagao, solicitacdo.
_TITULO_APROVAR_SOLICITACAO = re.compile(
    r"^(?:aprovar solicita[cg][ad]o\b|approve (?:sign in )?request\b)"
)
# "Não" sai como nao, ndo, "N&o" (n o) ou no.
_NAO_CONSIGO_USAR = r"\bn[ad ]?o consigo usar\b"
_EVIDENCIA_AUTHENTICATOR = (
    r"\bauthenticator\b.{0,40}\bapp?rove\b",
    _NAO_CONSIGO_USAR + r".{0,60}\bauthenticator\b",
    r"\bcan t use\b.{0,40}\bauthenticator\b",
)


def titulo_aprovar_solicitacao(page: OcrPage) -> OcrLine | None:
    """Uma única linha que começa pelo título. Frase que só cita a solicitação não conta."""
    achados = [
        line for line in page.lines if _TITULO_APROVAR_SOLICITACAO.search(line.normalized())
    ]
    return achados[0] if len(achados) == 1 else None


def linhas_metodo_alternativo(page: OcrPage) -> list[OcrLine]:
    return find_lines_regex(
        page,
        _NAO_CONSIGO_USAR + r"|can t use.*authenticator|different verification",
    )


def linhas_metodo_alternativo_na_faixa(page: OcrPage) -> list[OcrLine]:
    """Releitura da faixa abaixo do título de Aprovar solicitação.

    15/11/2026 (p7): o OCR da faixa leu "consigo usar meu aplicativo microsoft authenticator",
    sem o "Não" inicial. Só aqui, e só para a linha que começa por "consigo usar" e cita o
    Authenticator; a unicidade continua com quem chama.
    """
    return find_lines_regex(
        page,
        _NAO_CONSIGO_USAR
        + r"|^consigo usar\b.*\bauthenticator\b|can t use.*authenticator|different verification",
    )


# "Usar um código de verificação" no OCR `eng` (observado em 14/11/2026: "usar um cddigo de
# verificagao"): o acento vira uma letra a mais e "ç/ã" viram c/g e a/d/e. Só este estado usa isto.
_OPCAO_CODIGO = (
    r"verification code",
    r"usar um c\w{1,2}digo",
    r"c\w{1,2}digo de verifica[cg][ad]o",
)
_OPCAO_CODIGO_RE = "|".join(_OPCAO_CODIGO)


def classify_login_state(page: OcrPage) -> StateResult:
    blob = page.blob

    if _match(
        blob,
        r"nao e mais valida",
        r"no longer valid",
        r"transacao de autenticacao",
        r"authentication request is invalid",
    ):
        return StateResult(
            "transacao_invalida",
            "Transação inválida",
            "A transação de autenticação não continua.",
            False,
            "transacao invalida",
        )

    # Recusas e bloqueio explícitos: só param (nenhum clique). Frases específicas, nunca a
    # palavra "incorreto" sozinha.
    if _match(
        blob,
        r"conta (esta |foi )?(temporariamente )?bloqueada",
        r"account (has been |is )?(temporarily )?locked",
        r"aadsts50053",
    ):
        return StateResult(
            "conta_bloqueada",
            "Conta bloqueada",
            "A conta está bloqueada; não enviar credencial nem repetir.",
            False,
        )
    if _match(
        blob,
        r"conta ou senha (esta )?incorreta",
        r"senha (esta )?incorreta",
        r"account or password is incorrect",
        r"password is incorrect",
    ):
        return StateResult(
            "senha_rejeitada",
            "Senha rejeitada",
            "A senha foi recusada; não repetir.",
            False,
        )

    has_use_sua_senha = _match(blob, r"use sua senha", r"use your password")
    if _match(
        blob,
        r"solicitar tempo limite",
        r"nao recebemos sua aprovacao",
        r"request timed out",
        r"didn t receive your approval",
    ):
        if has_use_sua_senha:
            return StateResult(
                "tempo_limite_push",
                "Tempo limite do push",
                "Clicar em Use sua senha. Não clicar em Avançar.",
                False,
            )
        return StateResult(
            "tempo_limite_push",
            "Tempo limite do push",
            "A aprovação não chegou e o link de senha não foi visto.",
            True,
            "link use sua senha ausente",
        )

    # Ordem: telas mais específicas primeiro.
    if _match(
        blob,
        r"sessao expirou",
        r"solicitacao expirou",
        r"codigo expirou",
        r"session has expired",
        r"request has expired",
        r"code has expired",
    ):
        return StateResult(
            "desafio_expirado",
            "Desafio expirado",
            "O desafio expirou; não abrir outro automaticamente.",
            False,
        )

    if _match(blob, r"solicitacao negada", r"request denied", r"denied the request"):
        return StateResult(
            "solicitacao_negada",
            "Solicitação negada",
            "A solicitação foi negada; não enviar outra notificação.",
            False,
        )

    if _match(blob, r"\bdesconectado\b", r"\bdisconnected\b"):
        return StateResult(
            "desconectado",
            "Windows App desconectado",
            "A sessão remota caiu. Não preencher código nem senha.",
            False,
        )

    if _match(
        blob,
        r"codigo incorreto",
        r"codigo esta incorreto",
        r"code is incorrect",
        r"nao reconhecemos esse codigo",
        r"didn.?t recognize that code",
    ):
        return StateResult(
            "codigo_rejeitado",
            "Código rejeitado",
            "O código foi recusado. Não gerar outro automaticamente.",
            False,
        )

    if _match(blob, r"inserir.*codigo", r"\benter code\b", r"enter your code"):
        return StateResult(
            "inserir_codigo",
            "Inserir código",
            "A tela de código prevalece sobre o aviso de verificação já exibido.",
            False,
        )

    if _match(
        blob,
        r"problema ao verificar sua conta",
        r"problem verifying your account",
    ):
        return StateResult(
            "falha_verificacao_conta",
            "Falha ao verificar a conta",
            "Aviso da Microsoft. Não é conta divergente nem código rejeitado.",
            False,
        )

    if _match(blob, r"inserir.*codigo", r"enter.*code", r"verification code"):
        return StateResult(
            "inserir_codigo",
            "Inserir código",
            "Digite o código manualmente (TOTP não é preenchido por este utilitário).",
            False,
        )

    if _match(blob, r"verifique sua identidade", r"verify your identity"):
        if _match(blob, *_OPCAO_CODIGO):
            return StateResult(
                "verifique_identidade",
                "Verifique sua identidade",
                "Opcional: clicar em “Usar um código de verificação” (--passo).",
                False,
            )
        return StateResult(
            "verifique_identidade",
            "Verifique sua identidade",
            "Revisar opções na tela (OCR não viu o link de código claramente).",
            True,
            "link de código ambíguo",
        )

    has_insira_titulo = _match(blob, r"insira a senha", r"enter your password")
    if _match(blob, r"escolha uma forma de entrar", r"choose a way to sign in") and not has_insira_titulo:
        if _match(blob, r"usar minha senha", r"use my password"):
            return StateResult(
                "forma_de_entrar",
                "Forma de entrar",
                "Clicar em Usar minha senha. Não escolher a notificação.",
                False,
            )
        return StateResult(
            "forma_de_entrar",
            "Forma de entrar",
            "A opção Usar minha senha não foi vista.",
            True,
            "usar minha senha ausente",
        )

    if _match(blob, r"aprovar solicitacao", r"approve sign in", r"approve request") or (
        titulo_aprovar_solicitacao(page) is not None
        and _match(blob, *_EVIDENCIA_AUTHENTICATOR)
    ):
        if _match(
            blob,
            r"nao consigo usar",
            r"authenticator",
            r"can t use",
            r"different verification",
        ):
            return StateResult(
                "aprovar_solicitacao",
                "Aprovar solicitação",
                "Opcional: clicar em “Não consigo usar meu aplicativo Microsoft Authenticator agora” (--passo).",
                False,
            )
        return StateResult(
            "aprovar_solicitacao",
            "Aprovar solicitação",
            "Aguardar aprovação no Authenticator ou procurar link alternativo manualmente.",
            True,
            "link alternativo ambíguo",
        )

    has_aprovar_entrada = _match(blob, r"aprovar entrada", r"approve sign in")
    has_use_sua_senha = _match(blob, r"use sua senha", r"use your password")

    if has_insira_titulo and has_aprovar_entrada:
        return StateResult(
            "desconhecida",
            "Tela desconhecida",
            "Evidências conflitantes (Insira a senha × Aprovar entrada).",
            True,
            "estados conflitantes",
        )

    if has_aprovar_entrada:
        if has_use_sua_senha:
            return StateResult(
                "aprovar_entrada",
                "Aprovar entrada",
                "Opcional: clicar em “Use sua senha” (--passo).",
                False,
            )
        return StateResult(
            "aprovar_entrada",
            "Aprovar entrada",
            "Link “Use sua senha” não visto claramente no OCR.",
            True,
            "link use sua senha ausente",
        )

    if has_insira_titulo and not has_use_sua_senha:
        return StateResult(
            "insira_senha",
            "Insira a senha",
            "Digite a senha manualmente ou use --enviar-senha (senha em DPAPI, com --conta).",
            False,
        )

    if _match(blob, r"escolha uma conta", r"pick an account", r"choose an account"):
        return StateResult(
            "escolha_conta",
            "Escolha uma conta",
            "Selecionar a conta configurada (--conta) com --passo; não escolhe outra conta.",
            False,
        )

    if _match(blob, r"office\s*365", r"office365") and _match(blob, r"entrar"):
        return StateResult(
            "entrar_office365",
            "Entrar com Office365",
            "Opcional: clicar no botão “Entrar com Office365” (--passo).",
            False,
        )

    if _is_siaa_authenticated(blob):
        return StateResult(
            "siaa_autenticado",
            "SIAA autenticado",
            "Portal SIAA visível; nenhuma ação de login necessária.",
            False,
        )

    if _match(
        blob,
        r"access denied",
        r"access_denied",
        r"nao foi possivel",
        r"couldn t sign",
        r"erro",
        r"something went wrong",
    ):
        return StateResult(
            "erro",
            "Erro",
            "Revisar mensagem na tela; não automatizar.",
            True,
            "tela de erro",
        )

    return StateResult(
        "desconhecida",
        "Tela desconhecida",
        "Revisar manualmente; OCR não classificou com segurança.",
        True,
    )


def _match(blob: str, *patterns: str) -> bool:
    for p in patterns:
        if re.search(p, blob, re.IGNORECASE):
            return True
    return False


def _moldura_do_portal(blob: str) -> bool:
    """Endereço lido na própria moldura do portal, quando a URL não foi lida.

    07/12/2026 (rn-51a21e23): SIAA autenticado, aba "Consulta Alunos - Caf" ativa e DevTools
    aberto, recusado como ``desconhecida`` porque nem "siaa" nem "cruzeirodosul" foram lidos.
    Vale só com tudo isto junto: a marca "Cruzeiro do Sul", o controle "sair" do usuário, a aba
    "Início" e o nome de uma aba de consulta. Qualquer marcador do login Microsoft anula.
    """
    if _blob_has_entra(blob):
        return False
    return (
        _match(blob, r"cruzeiro do sul")
        and _match(blob, r"\bsair\b")
        and _match(blob, r"\binicio\b")
        and _match(blob, r"consulta academica", r"consulta alunos\W{0,3}caf", r"consulta de candidatos")
    )


# Diagnóstico da tela desconhecida (15/12/2026): três automáticas seguidas (14/12 20:58, 21:06,
# 21:27) pararam em ``desconhecida`` diante do SIAA autenticado, e o log só trazia sinais de MFA.
# Estes critérios são os mesmos de ``_is_siaa_authenticated``/``_moldura_do_portal``, um a um, como
# 0/1, e os nomes dos marcadores do Entra encontrados (palavras fixas do código). Nenhum texto lido
# da tela entra na linha.
_EXCLUSOES_PORTAL = (
    ("verifique", r"verifique sua identidade"),
    ("entrar_office", r"entrar com office"),
    ("escolha_conta", r"escolha uma conta"),
    ("insira_senha", r"insira a senha"),
    ("inserir_codigo", r"inserir codigo"),
    ("aprovar", r"aprovar solicitacao"),
    ("negada", r"solicitacao negada"),
)


def criterios_portal(blob: str) -> str:
    """``portal endereco=0 moldura=0 marca=1 sair=1 inicio=1 aba=1 sessao=1 modulos=1
    entra=- exclusao=- linhas=N``. Só nomes e 0/1."""
    entra = [m.replace(" ", "_") for m in _ENTRA_MARKERS if m in blob]
    exclusao = [nome for nome, padrao in _EXCLUSOES_PORTAL if _match(blob, padrao)]
    campos = (
        ("endereco", _match(blob, r"siaa", r"cruzeirodosul")),
        ("moldura", _moldura_do_portal(blob)),
        ("marca", _match(blob, r"cruzeiro do sul")),
        ("sair", _match(blob, r"\bsair\b")),
        ("inicio", _match(blob, r"\binicio\b")),
        ("aba", _match(blob, r"consulta academica", r"consulta alunos\W{0,3}caf", r"consulta de candidatos")),
        ("sessao", _match(blob, r"\bportal\b", r"\binicio\b", r"\bsair\b", r"\bmenu\b", r"\bhome\b")),
        ("modulos", _match(blob, r"academico", r"financeiro", r"tesouraria", r"consulta academica", r"modulo")),
    )
    return " ".join(
        ["portal", *(f"{nome}={int(bool(v))}" for nome, v in campos),
         f"entra={','.join(entra) or '-'}", f"exclusao={','.join(exclusao) or '-'}",
         f"caracteres={len(blob)}"]
    )


def _is_siaa_authenticated(blob: str) -> bool:
    """Endereço do SIAA, controle da sessão e um módulo. Um termo isolado não basta."""
    if _match(
        blob,
        r"verifique sua identidade",
        r"entrar com office",
        r"escolha uma conta",
        r"insira a senha",
        r"inserir codigo",
        r"aprovar solicitacao",
        r"solicitacao negada",
    ):
        return False
    has_address = _match(blob, r"siaa", r"cruzeirodosul") or _moldura_do_portal(blob)
    has_session = _match(blob, r"\bportal\b", r"\binicio\b", r"\bsair\b", r"\bmenu\b", r"\bhome\b")
    has_modules = _match(
        blob,
        r"academico",
        r"financeiro",
        r"tesouraria",
        r"consulta academica",
        r"modulo",
    )
    return has_address and has_session and has_modules


def passo_click_target(
    state_id: str,
    page: OcrPage,
    conta_hint: str,
    ctx: CaptureContext | None = None,
    *,
    bgr=None,
) -> tuple[RelativeHit | None, str | None]:
    """Um único clique de navegação seguro para o estado atual."""
    if state_id == "entrar_office365":
        lines = find_lines_matching(page, "entrar", "office")
        if not lines:
            lines = find_lines_regex(page, r"entrar.*office|office.*entrar")
        return _unique(lines, "entrar_office365", ctx)

    if state_id == "escolha_conta":
        from escolha_conta_selection import account_list_click_target

        hit, err, _sel = account_list_click_target(page, conta_hint, ctx, bgr=bgr)
        return hit, err

    if state_id == "aprovar_entrada" or state_id == "tempo_limite_push":
        lines = _lines_use_sua_senha(page)
        return _unique(lines, "use_sua_senha", ctx)

    if state_id == "forma_de_entrar":
        return _unique(_lines_usar_minha_senha(page), "usar_minha_senha", ctx)

    if state_id == "aprovar_solicitacao":
        return _unique(linhas_metodo_alternativo(page), "nao_authenticator", ctx)

    if state_id in {"verifique_identidade", "falha_verificacao_conta"}:
        lines = find_lines_regex(
            page,
            _OPCAO_CODIGO_RE,
        )
        return _unique(lines, "usar_codigo_verificacao", ctx)

    return None, "nenhum clique automático para este estado"


def password_link_box(page: OcrPage) -> tuple[int, int, int, int] | None:
    """Faixa do link Use sua senha, fora do bloco usado para a conta."""
    titles = find_lines_regex(page, r"aprovar entrada|approve sign in")
    if titles:
        title = min(titles, key=lambda ln: ln.center_y)
        y0 = int(title.box_bottom + 160)
        y1 = int(min(page.height - 2, title.box_bottom + 360))
    else:
        y0 = int(page.height * 0.58)
        y1 = int(page.height * 0.82)
    x0 = int(page.width * 0.2)
    x1 = int(page.width * 0.8)
    if y1 - y0 < 40 or x1 <= x0:
        return None
    return x0, y0, x1, y1


def _lines_usar_minha_senha(page: OcrPage) -> list[OcrLine]:
    """A opção de senha na escolha de método. Não é a notificação."""
    out: list[OcrLine] = []
    for line in page.lines:
        norm = line.normalized()
        if any(token in norm for token in ("solicitacao", "authenticator", "aplicativo", "aprov")):
            continue
        if re.search(r"usar\s+minha\s+senha|use\s+my\s+password", norm):
            out.append(line)
    return out


def _lines_use_sua_senha(page: OcrPage) -> list[OcrLine]:
    """Linhas do link de navegação “Use sua senha” (não o título Insira a senha)."""
    out: list[OcrLine] = []
    for line in page.lines:
        norm = line.normalized()
        if "insira" in norm and "senha" in norm:
            continue
        if "avancar" in norm or "another request" in norm or "outra solicitacao" in norm:
            continue
        if re.search(r"use\s+(sua\s+)?senha|use\s+your\s+password", norm):
            out.append(line)
    if not out:
        for line in page.lines:
            norm = line.normalized()
            if "insira" in norm:
                continue
            if "avancar" in norm or "outra solicitacao" in norm:
                continue
            if "use" in norm and "senha" in norm:
                out.append(line)
    return out


def _unique(
    lines: list[OcrLine], label: str, ctx: CaptureContext | None
) -> tuple[RelativeHit | None, str | None]:
    if not lines:
        return None, "alvo de clique não encontrado"
    if len(lines) > 1:
        return None, "clique ambíguo (várias linhas correspondem)"
    return line_to_hit(lines[0], label=label, ctx=ctx), None
