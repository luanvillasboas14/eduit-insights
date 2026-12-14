"""Conexão do recurso Windows App, sem navegador e sem segredo."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from canvas_remote.resource_connect import (
    CONNECT_SELECTOR,
    ResourceSnapshot,
    _linhas_decisao,
    canvas_dispensa_recurso,
    classify_resource,
    etapa_linha,
    follow_client,
    open_resource,
    resource_action,
)

_CONTA = "aluno@example.com"


def _snap(**kwargs) -> ResourceSnapshot:
    base = dict(
        connect_visible=False,
        sign_in_visible=False,
        password_present=False,
        password_filled=False,
        account="nao_visivel",
    )
    base.update(kwargs)
    return ResourceSnapshot(**base)


class ResourceConnectTest(unittest.TestCase):
    def test_canvas_grande_nao_dispensa_conectar_nem_entrar(self) -> None:
        dialogo = _snap(connect_visible=True)
        entrar = _snap(
            sign_in_visible=True,
            password_present=True,
            password_filled=True,
            account="confirmada",
        )
        self.assertFalse(canvas_dispensa_recurso(True, dialogo))
        self.assertFalse(canvas_dispensa_recurso(True, entrar))
        with patch("canvas_remote.resource_connect.fluxo_linux", return_value=False):
            self.assertTrue(canvas_dispensa_recurso(True, _snap()))
        with patch("canvas_remote.resource_connect.fluxo_linux", return_value=True):
            self.assertFalse(canvas_dispensa_recurso(True, _snap()))
            self.assertFalse(canvas_dispensa_recurso(True, dialogo))
        self.assertFalse(canvas_dispensa_recurso(False, _snap()))
        self.assertEqual(resource_action(dialogo).reason, "conectar")
        self.assertEqual(
            resource_action(_snap(sign_in_visible=True, password_present=True)).reason,
            "conta nao visivel",
        )
    def test_depois_do_mfa_abre_o_catalogo_uma_vez_e_acompanha_o_avd(self) -> None:
        self.assertEqual(follow_client(["conexao_recurso"], False), "abrir")
        self.assertEqual(follow_client(["conexao_recurso"], True), "catalogo")
        self.assertEqual(
            follow_client(["conexao_recurso", "sessao_avd"], False),
            "acompanhar",
        )
        self.assertEqual(follow_client(["autenticacao_microsoft"], False), "aguardar")
        import inspect

        from canvas_remote.login_actions import settle_after_local

        fonte = inspect.getsource(settle_after_local)
        # Dois caminhos, cada um com sua guarda: abrir (link ainda não aberto) e a retomada
        # única depois do login local (``sinal.link_retomado``); comportamento nos testes abaixo.
        self.assertEqual(fonte.count(".goto("), 2)
        self.assertIn("not sinal.link_retomado", fonte)
        self.assertIn("sinal.link_retomado = True", fonte)
        self.assertIn("canvas_ready", fonte)
        self.assertIn("_finish_local", fonte)
        self.assertNotIn("nao reiniciada", fonte)

    def test_link_aberto_entrega_escolha_de_conta_ao_tratamento_local(self) -> None:
        from canvas_remote.local_microsoft import LocalView, local_action
        from canvas_remote.resource_connect import handoff_after_link

        self.assertEqual(follow_client(["conexao_recurso"], False), "abrir")
        aberto = True
        self.assertEqual(follow_client(["conexao_recurso"], aberto), "catalogo")
        self.assertEqual(
            handoff_after_link("catalogo", ["conexao_recurso"]),
            "catalogo",
        )
        self.assertEqual(follow_client(["sessao_avd"], aberto), "acompanhar")
        layers = ["autenticacao_microsoft"]
        choice = follow_client(layers, aberto)
        self.assertEqual(choice, "aguardar")
        self.assertEqual(handoff_after_link(choice, layers), "autenticar_local")
        step = local_action(LocalView("escolha_conta", "confirmada"), frozenset())
        self.assertEqual((step.kind, step.reason), ("conta", "conta institucional"))

    def test_configuracoes_clicam_conectar_sem_mexer_nas_opcoes(self) -> None:
        snap = _snap(connect_visible=True)
        step = resource_action(snap)
        self.assertEqual(classify_resource(snap), "configuracoes_sessao")
        self.assertEqual((step.kind, step.reason), ("clicar", "conectar"))
        self.assertEqual(CONNECT_SELECTOR, "#resources-connect")
        self.assertNotIn("checkbox", CONNECT_SELECTOR)

    def test_login_do_recurso_nao_repete_conectar(self) -> None:
        snap = _snap(
            connect_visible=True,
            sign_in_visible=True,
            password_present=True,
            password_filled=True,
            account="confirmada",
        )
        step = resource_action(snap)
        self.assertEqual(classify_resource(snap), "login_recurso")
        self.assertEqual(step.reason, "entrar no recurso")

    def test_senha_vazia_ou_conta_divergente_param(self) -> None:
        vazia = resource_action(
            _snap(sign_in_visible=True, password_present=True, account="confirmada")
        )
        outra = resource_action(
            _snap(
                sign_in_visible=True,
                password_present=True,
                password_filled=True,
                account="divergente",
            )
        )
        self.assertEqual(vazia.reason, "senha do recurso vazia")
        self.assertEqual(outra.reason, "conta divergente")
        self.assertNotIn(_CONTA, vazia.reason + outra.reason)

    def test_conta_ausente_no_login_nao_e_tratada_como_divergente(self) -> None:
        step = resource_action(
            _snap(
                sign_in_visible=True,
                password_present=True,
                password_filled=True,
                account="nao_visivel",
            )
        )
        self.assertEqual(step.reason, "conta nao visivel")

    def test_siaa_autenticado_lista_etapas_nao_exercitadas(self) -> None:
        linha = etapa_linha({"configuracoes_sessao"}, set())
        self.assertIn("conectar=executada", linha)
        self.assertIn("entrar_recurso=nao_alcancada", linha)
        self.assertIn("senha_siaa=nao_alcancada", linha)
        self.assertIn("totp=nao_alcancada", linha)
        self.assertNotIn("dispensada", linha)
        self.assertNotIn("@", linha)

    def test_tela_observada_nao_fica_como_nao_alcancada(self) -> None:
        linha = etapa_linha(set(), {"entrar com office365"}, observed={"escolha_conta"})
        self.assertIn("office365=executada", linha)
        self.assertIn("escolha_conta=alcancada", linha)
        self.assertNotIn("escolha_conta=nao_alcancada", linha)
        self.assertIn("senha_siaa=nao_alcancada", linha)

    def test_inicio_ja_autenticado_marca_etapas_nao_exercitadas(self) -> None:
        linha = etapa_linha(set(), set(), omissao="nao_exercitada")
        self.assertIn("conectar=nao_exercitada", linha)
        self.assertIn("senha_siaa=nao_exercitada", linha)
        self.assertIn("totp=nao_exercitada", linha)
        self.assertNotIn("nao_alcancada", linha)
        self.assertNotIn("dispensada", linha)


_CALLBACK = "https://windows.cloud.microsoft/spa-signin-oidc"
_CATALOGO = "https://windows.cloud.microsoft/webclient/feed"
_RECURSO = "https://windows.cloud.microsoft/webclient/avd/arm/subscriptions"


class _Abas:
    def __init__(self, itens: list) -> None:
        self._itens = itens

    @property
    def pages(self):
        return list(self._itens)


class _Pagina:
    def __init__(self, url: str) -> None:
        self.url = url
        self.context = self
        self.falhas = 0
        self.gotos: list[str] = []

    @property
    def pages(self):
        if self.falhas:
            self.falhas -= 1
            raise RuntimeError("Execution context was destroyed")
        return [self]

    def bring_to_front(self) -> None:
        return None

    def goto(self, url: str, **_kwargs) -> None:
        self.gotos.append(url)
        self.url = url


class RetornoLocalTest(unittest.TestCase):
    def _rodar(self, pagina: _Pagina, *, link_aberto: bool, prazo: float, roteiro=None, sinal=None):
        from canvas_remote import login_actions
        from canvas_remote.resource_connect import ResourceSnapshot

        relogio = {"t": 0.0}
        marcas: list[str] = []

        def dormir(segundos: float) -> None:
            relogio["t"] += segundos
            if roteiro and "/spa-signin-oidc" in pagina.url:
                pagina.url = roteiro.pop(0)
            gancho = getattr(pagina, "apos_espera", None)
            if gancho is not None:
                gancho(relogio["t"])

        def agora() -> float:
            return relogio["t"]

        def pronto(alvo) -> bool:
            return "/webclient/avd/" in (alvo.url or "") and getattr(alvo, "canvas", False)

        def tamanho(_alvo) -> str:
            return "sim" if getattr(_alvo, "canvas", False) else "ausente"

        def leitura(alvo, _esperado) -> ResourceSnapshot:
            visivel = bool(getattr(alvo, "connect", False))
            if (
                not visivel
                and "/webclient/avd/" in (alvo.url or "")
                and not getattr(alvo, "canvas", False)
            ):
                visivel = True
            return ResourceSnapshot(visivel, False, False, False, "nao_visivel")

        with (
            patch.object(login_actions.time, "monotonic", agora),
            patch.object(login_actions.time, "sleep", dormir),
            patch("canvas_remote.canvas_actions.canvas_ready", pronto),
            patch("canvas_remote.canvas_actions.canvas_size", tamanho),
            patch("canvas_remote.resource_connect.read_resource_snapshot", leitura),
            patch("canvas_remote.login_actions._guardar_parada"),
            patch("canvas_remote.login_actions._observar_sem_acao"),
        ):
            pagina_final = login_actions.settle_after_local(
                pagina,
                _RECURSO,
                _CONTA,
                prazo,
                marcas.append,
                link_opened=link_aberto,
                sinal=sinal if sinal is not None else login_actions.SinalLogin(),
            )
        return pagina_final, marcas

    def test_callback_chega_ao_recurso_sem_novo_goto(self) -> None:
        pagina = _Pagina(_CALLBACK)
        final, marcas = self._rodar(pagina, link_aberto=True, prazo=5, roteiro=[_RECURSO])
        self.assertIs(final, pagina)
        self.assertEqual(pagina.gotos, [])
        self.assertTrue(any(linha.startswith("observado transicao") for linha in marcas))
        self.assertTrue(any("configuracoes_sessao" in linha for linha in marcas))
        self.assertFalse(any(linha.startswith("parado") for linha in marcas))
        self.assertNotIn("totp", " ".join(marcas))

    def test_callback_depois_catalogo_estavel_abre_o_recurso_uma_vez(self) -> None:
        pagina = _Pagina(_CALLBACK)
        final, marcas = self._rodar(pagina, link_aberto=False, prazo=5, roteiro=[_CATALOGO])
        self.assertIs(final, pagina)
        self.assertEqual(pagina.gotos, [_RECURSO])
        self.assertEqual(sum(1 for linha in marcas if linha == "acao abrir link direto"), 1)
        self.assertNotIn("totp", " ".join(marcas))

    def test_callback_chega_ao_canvas(self) -> None:
        pagina = _Pagina(_CALLBACK)
        pagina.canvas = True
        final, marcas = self._rodar(pagina, link_aberto=True, prazo=5, roteiro=[_RECURSO])
        self.assertIs(final, pagina)
        self.assertEqual(pagina.gotos, [])
        self.assertTrue(any(linha.startswith("observado canvas") for linha in marcas))

    def test_callback_persistente_espera_ate_o_prazo(self) -> None:
        pagina = _Pagina(_CALLBACK)
        final, marcas = self._rodar(pagina, link_aberto=True, prazo=1.6, roteiro=[])
        self.assertIsNone(final)
        self.assertEqual(pagina.gotos, [])
        self.assertTrue(any(linha.startswith("parado tempo esgotado") for linha in marcas))
        self.assertFalse(any(linha.startswith("parado catalogo") for linha in marcas))

    def test_rota_devices_depois_do_callback_para_sem_gastar_o_prazo(self) -> None:
        # rn-c42bcd7f (14/12): depois do TOTP local a aba ficou em /spa-signin-oidc#/devices e a
        # espera da transição consumiu o orçamento de login inteiro (157 s) até "tempo esgotado".
        pagina = _Pagina(_CALLBACK)
        final, marcas = self._rodar(pagina, link_aberto=True, prazo=180, roteiro=[_CALLBACK + "#/devices"])
        self.assertIsNone(final)
        self.assertEqual(pagina.gotos, [])
        self.assertTrue(any(linha.startswith("parado catalogo") for linha in marcas), marcas)
        self.assertFalse(any(linha.startswith("parado tempo esgotado") for linha in marcas))
        self.assertNotIn("totp", " ".join(marcas))

    def test_rota_devices_reproduz_o_prazo_com_o_criterio_antigo(self) -> None:
        from canvas_remote import resource_connect as rc

        def antigo(url: str) -> bool:
            from urllib.parse import urlsplit

            return "/spa-signin-oidc" in (urlsplit(url).path or "").lower()

        pagina = _Pagina(_CALLBACK)
        with patch.object(rc, "retorno_em_transicao", antigo):
            final, marcas = self._rodar(pagina, link_aberto=True, prazo=180, roteiro=[_CALLBACK + "#/devices"])
        self.assertIsNone(final)
        self.assertIn("parado tempo esgotado transicao", marcas)

    def test_rota_devices_sem_link_aberto_abre_o_recurso_uma_vez(self) -> None:
        pagina = _Pagina(_CALLBACK)
        final, marcas = self._rodar(pagina, link_aberto=False, prazo=5, roteiro=[_CALLBACK + "#/devices"])
        self.assertIs(final, pagina)
        self.assertEqual(pagina.gotos, [_RECURSO])
        self.assertNotIn("totp", " ".join(marcas))

    def test_depois_do_login_local_retoma_o_link_uma_vez(self) -> None:
        from canvas_remote.login_actions import SinalLogin

        sinal = SinalLogin(credenciais={"senha", "totp"})
        pagina = _Pagina(_CALLBACK)
        final, marcas = self._rodar(pagina, link_aberto=True, prazo=180, roteiro=[_CALLBACK + "#/devices"], sinal=sinal)
        self.assertIs(final, pagina)
        self.assertEqual(pagina.gotos, [_RECURSO])
        self.assertTrue(sinal.link_retomado)
        self.assertEqual(marcas.count("acao retomar link direto unica"), 1)
        self.assertTrue(any(l.startswith("observado catalogo") and "rota=/devices" in l for l in marcas), marcas)
        self.assertFalse(any(l.startswith("parado") for l in marcas))
        self.assertNotIn("acao totp", " ".join(marcas))

    def test_retomada_nao_entra_em_laco(self) -> None:
        from canvas_remote.login_actions import SinalLogin

        class Volta(_Pagina):
            def goto(self, url: str, **_kw) -> None:
                self.gotos.append(url)
                self.url = _CALLBACK + "#/apps"  # o Windows App volta ao catálogo de novo

        sinal = SinalLogin(credenciais={"senha", "totp"})
        pagina = Volta(_CALLBACK)
        final, marcas = self._rodar(pagina, link_aberto=True, prazo=180, roteiro=[_CALLBACK + "#/devices"], sinal=sinal)
        self.assertIsNone(final)
        self.assertEqual(pagina.gotos, [_RECURSO])  # uma única retomada
        parada = [l for l in marcas if l.startswith("parado catalogo")]
        self.assertEqual(len(parada), 1)
        self.assertIn("retomada=sim", parada[0])
        self.assertIn("rota=/apps", parada[0])
        self.assertFalse(any(l.startswith("parado tempo esgotado") for l in marcas))

    def test_retomada_vale_uma_vez_por_execucao(self) -> None:
        from canvas_remote.login_actions import SinalLogin

        sinal = SinalLogin(credenciais={"senha", "totp"}, link_retomado=True)
        pagina = _Pagina(_CALLBACK)
        final, marcas = self._rodar(pagina, link_aberto=True, prazo=180, roteiro=[_CALLBACK + "#/devices"], sinal=sinal)
        self.assertIsNone(final)
        self.assertEqual(pagina.gotos, [])

    def test_estados_distintos(self) -> None:
        from canvas_remote.resource_connect import aviso_boas_vindas, retorno_em_transicao, rota_do_spa

        # Callback em transição: sem rota; catálogo: rota do SPA; o aviso é lido à parte.
        self.assertEqual((retorno_em_transicao(_CALLBACK), rota_do_spa(_CALLBACK)), (True, None))
        self.assertEqual((retorno_em_transicao(_CALLBACK + "#/devices"), rota_do_spa(_CALLBACK + "#/devices")),
                         (False, "/devices"))
        self.assertIsNone(rota_do_spa(_CATALOGO))

        class ComAviso:
            def __init__(self, texto):
                self.texto = texto

            def evaluate(self, _js):
                if isinstance(self.texto, Exception):
                    raise self.texto
                return self.texto

        self.assertEqual(aviso_boas_vindas(ComAviso("Sua experiência com o Windows, onde quer que você esteja | Próximo")), "sim")
        self.assertEqual(aviso_boas_vindas(ComAviso("Melhorar a sua experiência com um tour guiado Agora não")), "sim")
        self.assertEqual(aviso_boas_vindas(ComAviso("Nas Configurações da Sessão Conectar")), "nao")
        self.assertEqual(aviso_boas_vindas(ComAviso(RuntimeError("contexto destruido"))), "indefinido")
        self.assertEqual(aviso_boas_vindas(_Pagina(_CALLBACK)), "indefinido")

    def test_resposta_oidc_no_fragmento_continua_transicao(self) -> None:
        from canvas_remote.resource_connect import retorno_em_transicao

        self.assertTrue(retorno_em_transicao(_CALLBACK))
        self.assertTrue(retorno_em_transicao(_CALLBACK + "#code=abc&state=xyz"))
        self.assertTrue(retorno_em_transicao(_CALLBACK + "?x=1#state=xyz"))
        self.assertFalse(retorno_em_transicao(_CALLBACK + "#/devices"))
        self.assertFalse(retorno_em_transicao(_CALLBACK + "#/apps"))
        self.assertFalse(retorno_em_transicao(_CATALOGO))

    def test_contexto_destruido_na_navegacao_nao_encerra(self) -> None:
        pagina = _Pagina(_RECURSO)
        pagina.falhas = 1
        final, marcas = self._rodar(pagina, link_aberto=True, prazo=5, roteiro=[])
        self.assertIs(final, pagina)
        self.assertEqual(pagina.gotos, [])
        self.assertFalse(any(linha.startswith("parado") for linha in marcas))

    def test_callback_mostra_conectar_antes_de_trocar_a_url(self) -> None:
        pagina = _Pagina(_CALLBACK)

        def aparecer(instante: float) -> None:
            if instante >= 0.8:
                pagina.connect = True

        pagina.apos_espera = aparecer
        final, marcas = self._rodar(pagina, link_aberto=True, prazo=5, roteiro=[])
        self.assertIs(final, pagina)
        self.assertEqual(pagina.gotos, [])
        self.assertTrue(any("configuracoes_sessao" in linha for linha in marcas))
        self.assertFalse(any(linha.startswith("parado") for linha in marcas))
        self.assertNotIn("recurso pronto no limite", marcas)

    def test_duas_abas_priorizam_o_recurso_pronto(self) -> None:
        callback = _Pagina(_CALLBACK)
        recurso = _Pagina(_RECURSO)
        recurso.connect = True
        abas = _Abas([callback, recurso])
        callback.context = abas
        recurso.context = abas
        final, marcas = self._rodar(callback, link_aberto=True, prazo=5, roteiro=[])
        self.assertIs(final, recurso)
        self.assertEqual(callback.gotos, [])
        self.assertTrue(any("configuracoes_sessao" in linha for linha in marcas))
        self.assertFalse(any(linha.startswith("observado transicao") for linha in marcas))

    def test_recurso_no_limite_nao_recebe_acao(self) -> None:
        pagina = _Pagina(_CALLBACK)

        def aparecer(instante: float) -> None:
            if instante >= 1.6:
                pagina.connect = True

        pagina.apos_espera = aparecer
        final, marcas = self._rodar(pagina, link_aberto=True, prazo=1.6, roteiro=[])
        self.assertIsNone(final)
        self.assertEqual(pagina.gotos, [])
        self.assertIn("recurso pronto no limite", marcas)
        self.assertTrue(any(linha.startswith("parado tempo esgotado") for linha in marcas))

    def test_catalogo_estavel_continua_encerrando_sem_outro_goto(self) -> None:
        pagina = _Pagina(_CATALOGO)
        final, marcas = self._rodar(pagina, link_aberto=True, prazo=5, roteiro=[])
        self.assertIsNone(final)
        self.assertEqual(pagina.gotos, [])
        self.assertTrue(any(linha.startswith("parado catalogo") for linha in marcas))


class _FrameHtml:
    def __init__(self, frases: list[str]) -> None:
        self.frases = frases

    def evaluate(self, _script: str, timeout=None) -> str:
        if len(self.frases) > 1:
            return self.frases.pop(0)
        return self.frases[0]


class _TelaRecurso:
    def __init__(self) -> None:
        self.url = _RECURSO
        self.frames: list = []


class EsperaSenhaRecursoTest(unittest.TestCase):
    def _rodar(
        self,
        leituras: list[ResourceSnapshot],
        *,
        prazo: float,
        desconectado: bool = False,
        linux: bool = False,
        frases: list[str] | None = None,
        canvas_falha: bool = False,
    ):
        from canvas_remote import resource_connect

        relogio = {"t": 0.0}
        fila = list(leituras)
        marcas: list[str] = []
        cliques: list[str] = []
        decisoes: list[str] = []
        preenchimentos: list[str] = []
        refreshes: list[str] = []

        def agora() -> float:
            return relogio["t"]

        def dormir(segundos: float) -> None:
            relogio["t"] += segundos

        def ler(_pagina, _esperado) -> ResourceSnapshot:
            if len(fila) > 1:
                return fila.pop(0)
            return fila[0]

        def clicar(_pagina, passo) -> None:
            cliques.append(passo.reason)

        def registrar(_pagina, snap, motivo, _mark) -> None:
            decisoes.append(_linhas_decisao(snap, motivo))

        def preencher(_pagina) -> None:
            preenchimentos.append("cofre")

        def atualizar(_pagina):
            refreshes.append("canvas")
            if canvas_falha:
                raise RuntimeError("canvas ausente")
            return object()

        tela = _TelaRecurso()
        if frases is not None:
            tela.frames = [_FrameHtml(frases)]
        with (
            patch.object(resource_connect.time, "monotonic", agora),
            patch.object(resource_connect.time, "sleep", dormir),
            patch.object(resource_connect, "read_resource_snapshot", ler),
            patch.object(resource_connect, "_desconectado", return_value=desconectado),
            patch.object(resource_connect, "_expired_challenge", return_value=False),
            patch.object(resource_connect, "click_resource", clicar),
            patch.object(resource_connect, "_registrar_decisao_recurso", registrar),
            patch.object(resource_connect, "_preencher_senha_recurso", preencher),
            patch.object(resource_connect, "fluxo_linux", return_value=linux),
            patch("canvas_remote.canvas_actions.refresh", atualizar),
        ):
            status, _done, _confirmed = open_resource(
                tela, _CONTA, prazo, mark=marcas.append
            )
        self.preenchimentos = preenchimentos
        self.refreshes = refreshes
        return status, marcas, cliques, decisoes, relogio["t"]

    def _login(
        self,
        *,
        filled: bool,
        account: str = "confirmada",
        blocked: bool = False,
    ) -> ResourceSnapshot:
        return _snap(
            sign_in_visible=True,
            password_present=True,
            password_filled=filled,
            account=account,
            frame_id="painel",
            blocked=blocked,
        )

    def test_preenchimento_atrasado_clica_entrar_uma_vez(self) -> None:
        status, marcas, cliques, _decisoes, instante = self._rodar(
            [self._login(filled=False), self._login(filled=False), self._login(filled=True), _snap()],
            prazo=30,
        )
        texto = "\n".join(marcas)
        self.assertEqual(status, "canvas")
        self.assertEqual(cliques, ["entrar no recurso"])
        self.assertIn("frame=painel senha=vazia", texto)
        self.assertIn("frame=painel senha=preenchida", texto)
        self.assertLess(instante, 10)
        self.assertNotIn("segredo-teste", texto)
        self.assertNotRegex(texto, r"senha=\d")

    def test_vazio_persistente_para_sem_clicar(self) -> None:
        status, marcas, cliques, decisoes, instante = self._rodar(
            [self._login(filled=False)],
            prazo=30,
        )
        texto = "\n".join(marcas + decisoes)
        self.assertEqual(status, "parado")
        self.assertEqual(cliques, [])
        self.assertEqual(self.preenchimentos, [])
        self.assertTrue(any(item.startswith("parado senha do recurso vazia") for item in marcas))
        self.assertGreaterEqual(instante, 10)
        self.assertLess(instante, 11)
        self.assertIn("senha=vazia", texto)
        self.assertNotIn("segredo-teste", texto)
        self.assertNotIn("@", texto)

    def test_vazio_respeita_o_prazo_global(self) -> None:
        _status, marcas, cliques, _decisoes, instante = self._rodar(
            [self._login(filled=False)],
            prazo=4,
        )
        self.assertEqual(cliques, [])
        self.assertTrue(any(item.startswith("parado senha do recurso vazia") for item in marcas))
        self.assertLess(instante, 10)
        self.assertGreaterEqual(instante, 4)

    def test_preenchido_desde_o_inicio_clica_uma_vez(self) -> None:
        status, marcas, cliques, _decisoes, instante = self._rodar(
            [self._login(filled=True), _snap()],
            prazo=30,
        )
        self.assertEqual(status, "canvas")
        self.assertEqual(cliques, ["entrar no recurso"])
        self.assertIn("senha=preenchida", "\n".join(marcas))
        self.assertLess(instante, 2)
        self.assertFalse(any(item.startswith("parado senha") for item in marcas))

    def test_conta_divergente_para_sem_clique(self) -> None:
        status, marcas, cliques, decisoes, instante = self._rodar(
            [self._login(filled=True, account="divergente")],
            prazo=30,
        )
        texto = "\n".join(marcas + decisoes)
        self.assertEqual(status, "parado")
        self.assertEqual(cliques, [])
        self.assertEqual(instante, 0)
        self.assertTrue(any(item.startswith("parado conta divergente") for item in marcas))
        self.assertIn("conta=divergente", texto)
        self.assertNotIn(_CONTA, texto)

    def test_desconexao_para_sem_clique(self) -> None:
        status, marcas, cliques, decisoes, instante = self._rodar(
            [self._login(filled=True)],
            prazo=30,
            desconectado=True,
        )
        texto = "\n".join(marcas + decisoes)
        self.assertEqual(status, "parado")
        self.assertEqual(cliques, [])
        self.assertEqual(instante, 0)
        self.assertTrue(any(item.startswith("parado desconectado") for item in marcas))
        self.assertIn("motivo=desconectado", texto)
        self.assertNotIn("entrar no recurso", texto)

    def test_diagnostico_final_nao_expoe_segredo(self) -> None:
        snap = self._login(filled=False)
        texto = _linhas_decisao(snap, "senha do recurso vazia")
        self.assertIn("motivo=senha do recurso vazia", texto)
        self.assertIn("frame=painel", texto)
        self.assertIn("senha=vazia", texto)
        self.assertIn("campo=visivel", texto)
        self.assertIn("entrar=visivel", texto)
        self.assertNotIn(_CONTA, texto)
        self.assertNotRegex(texto, r"senha=\d")

    def test_linux_preenche_senha_vazia_e_so_depois_clica(self) -> None:
        status, marcas, cliques, _decisoes, instante = self._rodar(
            [self._login(filled=False), self._login(filled=True), _snap()],
            prazo=30,
            linux=True,
        )
        texto = "\n".join(marcas)
        self.assertEqual(status, "canvas")
        self.assertEqual(self.preenchimentos, ["cofre"])
        self.assertEqual(cliques, ["entrar no recurso"])
        self.assertLess(texto.index("acao preencher senha do cofre"), texto.index("acao clicar entrar no recurso"))
        self.assertLess(instante, 10)
        self.assertNotIn("segredo-teste", texto)
        self.assertNotIn(_CONTA, texto)

    def test_linux_nao_espera_nem_repete_se_o_campo_continua_vazio(self) -> None:
        status, marcas, cliques, _decisoes, instante = self._rodar(
            [self._login(filled=False)],
            prazo=30,
            linux=True,
        )
        self.assertEqual(status, "parado")
        self.assertEqual(self.preenchimentos, ["cofre"])
        self.assertEqual(cliques, [])
        self.assertLess(instante, 2)
        self.assertTrue(any(item.startswith("parado senha do recurso vazia") for item in marcas))

    def test_linux_sem_conta_confirmada_nao_preenche(self) -> None:
        status, _marcas, cliques, _decisoes, instante = self._rodar(
            [self._login(filled=False, account="nao_visivel")],
            prazo=30,
            linux=True,
        )
        self.assertEqual(status, "parado")
        self.assertEqual(self.preenchimentos, [])
        self.assertEqual(cliques, [])
        self.assertEqual(instante, 0)

    def test_linux_html_de_carregamento_nao_entrega_o_canvas(self) -> None:
        status, marcas, cliques, _decisoes, _instante = self._rodar(
            [_snap(), _snap()],
            prazo=30,
            linux=True,
            frases=["carregando cliente", ""],
        )
        self.assertEqual(status, "canvas")
        self.assertEqual(cliques, [])
        self.assertEqual(self.preenchimentos, [])
        self.assertEqual(self.refreshes, ["canvas"])
        self.assertIn("observado html=carregando canvas=nao", marcas)

    def test_linux_abrindo_porta_tambem_segura_o_canvas(self) -> None:
        from canvas_remote.resource_connect import _html_em_espera

        class _Frame:
            def evaluate(self, _script: str, timeout=None) -> str:
                return "status da conexao: abrindo porta remota"

        class _Pagina:
            frames = [_Frame()]

        self.assertEqual(_html_em_espera(_Pagina()), "abrindo_porta")

    def test_carregamento_nao_esconde_entrar_interativo(self) -> None:
        status, marcas, cliques, _decisoes, _instante = self._rodar(
            [self._login(filled=False), self._login(filled=True), _snap()],
            prazo=30,
            linux=True,
            frases=["abrindo porta remota", ""],
        )
        texto = "\n".join(marcas)
        self.assertEqual(status, "canvas")
        self.assertEqual(self.preenchimentos, ["cofre"])
        self.assertEqual(cliques, ["entrar no recurso"])
        self.assertLess(
            texto.index("acao preencher senha do cofre"),
            texto.index("acao clicar entrar no recurso"),
        )
        self.assertNotIn("tela de recurso nao suportada", texto)

    def test_overlay_espera_prazo_curto_sem_clique(self) -> None:
        status, marcas, cliques, _decisoes, instante = self._rodar(
            [self._login(filled=False, blocked=True)],
            prazo=30,
            linux=True,
            frases=["abrindo porta remota"],
        )
        texto = "\n".join(marcas)
        self.assertEqual(status, "parado")
        self.assertEqual(cliques, [])
        self.assertEqual(self.preenchimentos, [])
        self.assertIn("bloqueio overlay", texto)
        self.assertTrue(any(item.startswith("parado dialogo bloqueado") for item in marcas))
        self.assertNotIn("tela de recurso nao suportada", texto)
        self.assertGreaterEqual(instante, 15)
        self.assertLess(instante, 17)

    def test_carregamento_sem_dialogo_nao_clica(self) -> None:
        status, marcas, cliques, _decisoes, instante = self._rodar(
            [_snap()],
            prazo=5,
            linux=True,
            frases=["carregando cliente"],
            canvas_falha=True,
        )
        texto = "\n".join(marcas)
        self.assertEqual(status, "parado")
        self.assertEqual(cliques, [])
        self.assertEqual(self.preenchimentos, [])
        self.assertIn("observado html=carregando canvas=nao", texto)
        self.assertNotIn("tela de recurso nao suportada", texto)
        self.assertTrue(any(item.startswith("parado tempo esgotado") for item in marcas))
        self.assertGreaterEqual(instante, 5)

    def test_dialogo_conhecido_nao_vira_tela_nao_suportada(self) -> None:
        status, marcas, cliques, _decisoes, instante = self._rodar(
            [_snap(connect_visible=True), _snap()],
            prazo=40,
            linux=True,
            frases=["", ""],
            canvas_falha=True,
        )
        texto = "\n".join(marcas)
        self.assertEqual(cliques, ["conectar"])
        self.assertNotIn("tela de recurso nao suportada", texto)
        self.assertTrue(any(item.startswith("parado tempo esgotado") for item in marcas))
        self.assertEqual(status, "parado")
        self.assertGreaterEqual(instante, 40)

    def test_conta_divergente_vence_o_texto_de_carregamento(self) -> None:
        status, marcas, cliques, _decisoes, instante = self._rodar(
            [self._login(filled=False, account="divergente")],
            prazo=30,
            linux=True,
            frases=["abrindo porta remota"],
        )
        self.assertEqual(status, "parado")
        self.assertEqual(cliques, [])
        self.assertEqual(self.preenchimentos, [])
        self.assertEqual(instante, 0)
        self.assertTrue(any(item.startswith("parado conta divergente") for item in marcas))

    def test_desconexao_vence_o_texto_de_carregamento(self) -> None:
        status, marcas, cliques, _decisoes, instante = self._rodar(
            [self._login(filled=True)],
            prazo=30,
            linux=True,
            frases=["abrindo porta remota"],
            desconectado=True,
        )
        self.assertEqual(status, "parado")
        self.assertEqual(cliques, [])
        self.assertEqual(self.preenchimentos, [])
        self.assertEqual(instante, 0)
        self.assertTrue(any(item.startswith("parado desconectado") for item in marcas))

    def test_controle_visivel_so_e_interativo_se_o_ponto_o_alcanca(self) -> None:
        from canvas_remote.resource_connect import _estado_controle

        class _Alvo:
            def __init__(self, hit: str) -> None:
                self.hit = hit

            def is_visible(self) -> bool:
                return True

            def is_enabled(self) -> bool:
                return True

            def bounding_box(self, timeout=None) -> dict:
                return {"x": 1, "y": 2, "width": 40, "height": 16}

            def evaluate(self, _script: str, timeout=None) -> str:
                return self.hit

        class _Locator:
            def __init__(self, hit: str) -> None:
                self.first = _Alvo(hit)

            def count(self) -> int:
                return 1

        self.assertEqual(_estado_controle(_Locator("interativo")), "interativo")
        self.assertEqual(_estado_controle(_Locator("bloqueado")), "bloqueado")


_MICROSOFT = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"


class LoginLocalDuranteConexaoTest(unittest.TestCase):
    """20/11: a sessão local do Windows App expirou e o login Microsoft apareceu em "conectando"."""

    def _open_resource(self, leituras, troca_apos_clique: bool):
        from canvas_remote import resource_connect

        relogio = {"t": 0.0}
        tela = _TelaRecurso()
        cliques: list[str] = []
        marcas: list[str] = []
        fila = list(leituras)

        def dormir(segundos: float) -> None:
            relogio["t"] += segundos

        def ler(_pagina, _esperado):
            return fila.pop(0) if len(fila) > 1 else fila[0]

        def clicar(_pagina, passo) -> None:
            cliques.append(passo.reason)
            if troca_apos_clique:
                tela.url = _MICROSOFT

        if not troca_apos_clique:
            tela.url = _MICROSOFT
        with (
            patch.object(resource_connect.time, "monotonic", lambda: relogio["t"]),
            patch.object(resource_connect.time, "sleep", dormir),
            patch.object(resource_connect, "read_resource_snapshot", ler),
            patch.object(resource_connect, "_desconectado", return_value=False),
            patch.object(resource_connect, "_expired_challenge", return_value=False),
            patch.object(resource_connect, "click_resource", clicar),
            patch.object(resource_connect, "_registrar_decisao_recurso"),
            patch.object(resource_connect, "_preencher_senha_recurso"),
            patch.object(resource_connect, "fluxo_linux", return_value=False),
            patch("canvas_remote.canvas_actions.refresh", side_effect=RuntimeError("canvas ausente")),
        ):
            status, done, _c = open_resource(tela, _CONTA, 30, mark=marcas.append)
        return status, done, cliques, marcas

    def test_login_local_em_conectando_devolve_ao_chamador(self) -> None:
        status, _done, cliques, marcas = self._open_resource([_snap()], troca_apos_clique=False)
        self.assertEqual(status, "autenticar_local")
        self.assertEqual(cliques, [])
        self.assertFalse(any(m.startswith("parado") for m in marcas))

    def test_depois_de_conectar_ainda_devolve(self) -> None:
        status, done, cliques, _m = self._open_resource([_snap(connect_visible=True)], troca_apos_clique=True)
        self.assertEqual(status, "autenticar_local")
        self.assertEqual(len(cliques), 1)  # só Conectar, nenhuma senha do recurso
        self.assertNotIn("login_recurso", done)

    def test_depois_da_senha_do_recurso_para(self) -> None:
        login = _snap(sign_in_visible=True, password_present=True, password_filled=True, account="confirmada",
                      frame_id="painel")
        status, done, _cl, marcas = self._open_resource([login], troca_apos_clique=True)
        self.assertIn("login_recurso", done)
        self.assertEqual(status, "parado")
        self.assertIn("parado autenticacao do windows app local", marcas)

    def test_settle_sem_permissao_local_para_sem_credencial(self) -> None:
        from canvas_remote import login_actions

        marcas: list[str] = []
        pagina = _Pagina(_MICROSOFT)
        relogio = {"t": 0.0}

        def dormir(segundos: float) -> None:
            relogio["t"] += segundos

        with (
            patch.object(login_actions.time, "monotonic", lambda: relogio["t"]),
            patch.object(login_actions.time, "sleep", dormir),
            patch.object(login_actions, "_finish_local") as finish,
            patch("canvas_remote.canvas_actions.canvas_ready", return_value=False),
            patch("canvas_remote.canvas_actions.canvas_size", return_value="ausente"),
            patch("canvas_remote.login_actions._guardar_parada"),
            patch("canvas_remote.login_actions._observar_sem_acao"),
        ):
            final = login_actions.settle_after_local(pagina, _RECURSO, _CONTA, 60, marcas.append,
                                                     link_opened=True,
                                                     sinal=login_actions.SinalLogin(credenciais={"senha"}))
        self.assertIsNone(final)
        finish.assert_not_called()
        self.assertIn("parado autenticacao do windows app local repetida", marcas)
        self.assertGreaterEqual(relogio["t"], 30)  # esperou o redirecionamento silencioso antes de parar

    def test_settle_sem_permissao_segue_se_o_login_local_sai_sozinho(self) -> None:
        from canvas_remote import login_actions

        marcas: list[str] = []
        pagina = _Pagina(_MICROSOFT)
        relogio = {"t": 0.0}

        def dormir(segundos: float) -> None:
            relogio["t"] += segundos
            if relogio["t"] > 3:
                pagina.url = _RECURSO
                pagina.canvas = True

        with (
            patch.object(login_actions.time, "monotonic", lambda: relogio["t"]),
            patch.object(login_actions.time, "sleep", dormir),
            patch.object(login_actions, "_finish_local") as finish,
            patch("canvas_remote.canvas_actions.canvas_ready",
                  lambda alvo: "/webclient/avd/" in alvo.url and getattr(alvo, "canvas", False)),
            patch("canvas_remote.canvas_actions.canvas_size", return_value="sim"),
            patch("canvas_remote.resource_connect.read_resource_snapshot", return_value=_snap()),
            patch("canvas_remote.login_actions._guardar_parada"),
            patch("canvas_remote.login_actions._observar_sem_acao"),
        ):
            final = login_actions.settle_after_local(pagina, _RECURSO, _CONTA, 60, marcas.append,
                                                     link_opened=True,
                                                     sinal=login_actions.SinalLogin(credenciais={"senha"}))
        self.assertIs(final, pagina)
        finish.assert_not_called()
        self.assertFalse(any(m.startswith("parado") for m in marcas))

    def _execute(self, status_recurso: list[str], credencial_no_local: bool = True):
        from unittest.mock import MagicMock

        from canvas_remote import login_actions

        pagina = MagicMock()
        pagina.url = _RECURSO
        settles: list[bool] = []
        locais: list[str] = []
        fila = list(status_recurso)
        marcas: list[str] = []

        def settle(page, *_a, sinal, **_k):
            settles.append(not sinal.credenciais)
            return page

        def recurso(*_a, **_k):
            return fila.pop(0), set(), False

        def finish(page, expected, configured, deadline, mark, *, sinal):
            locais.append("local")
            if credencial_no_local:
                sinal.credenciais.add("senha")  # sinal explícito; nenhuma linha de log é lida
            return "ok"

        def imprimir(*args, **_k):
            marcas.append(" ".join(str(a) for a in args))

        relogio = {"t": 0.0}

        def dormir(segundos: float) -> None:
            relogio["t"] += segundos

        with (
            patch.object(login_actions.time, "monotonic", lambda: relogio["t"]),
            patch.object(login_actions.time, "sleep", dormir),
            patch("canvas_remote.canvas_actions.open_direct_link", return_value=(MagicMock(), pagina, False)),
            patch("canvas_remote.login_gate.readiness_line", return_value="pronto"),
            patch.object(login_actions, "configured_entry", return_value=_RECURSO),
            patch.object(login_actions, "configured_account", return_value=_CONTA),
            patch.object(login_actions, "settle_after_local", settle),
            patch("canvas_remote.resource_connect.open_resource", recurso),
            patch("canvas_remote.resource_connect.canvas_dispensa_recurso", return_value=False),
            patch("canvas_remote.resource_connect.read_resource_snapshot", return_value=_snap()),
            patch("canvas_remote.resource_connect.fluxo_linux", return_value=True),
            patch.object(login_actions, "fluxo_linux", return_value=True, create=True),
            patch.object(login_actions, "_finish_local", finish),
            patch("builtins.print", imprimir),
        ):
            rc = login_actions.execute("http://127.0.0.1:9222", timeout_sec=60)
        return rc, settles, locais, marcas

    def test_execucao_autentica_local_uma_vez_e_retoma(self) -> None:
        rc, settles, locais, marcas = self._execute(["autenticar_local", "parado"])
        self.assertEqual(rc, 1)  # o segundo recurso para por outro motivo no teste
        self.assertEqual(locais, ["local"])
        self.assertEqual(settles, [True, False])  # depois da credencial, outro login local não é permitido
        self.assertTrue(any("autenticacao microsoft local durante a conexao" in m for m in marcas))

    def test_segundo_pedido_local_na_conexao_para_sem_repetir(self) -> None:
        rc, _s, locais, marcas = self._execute(["autenticar_local", "autenticar_local"])
        self.assertEqual((rc, locais), (1, ["local"]))
        self.assertTrue(any("parado autenticacao do windows app local repetida" in m for m in marcas))

    def test_sinal_nao_depende_do_texto_do_log(self) -> None:
        import inspect

        from canvas_remote import login_actions

        self.assertFalse(hasattr(login_actions, "_CREDENCIAL_LOCAL"))
        fonte = inspect.getsource(login_actions.execute)
        self.assertNotIn(".match(message)", fonte)
        self.assertEqual(fonte.count("sinal=sinal"), 3)
