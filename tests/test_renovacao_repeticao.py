"""Contrato novo e política de repetição da renovação (PR 1, desligada por padrão).

Offline, com os auxiliares de ``test_renovacao``: relógio injetado, status do keepalive
fictício, nenhuma requisição ao SIAA nem ao executor e nenhum cookie real.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import timedelta
from unittest.mock import patch

from src import conexao, renovacao, session_keepalive, session_store
from tests.test_renovacao import T0, _Base

ATIVA = {renovacao.REPETICAO_ENV: "1"}
# Evidência explícita do executor: nenhuma credencial na etapa identificada.
EV_NAO = {"credencial_na_etapa": "nao", "etapa": "login_remoto"}
MIN = timedelta(minutes=1)


def _mods(solicitados, **por_modulo) -> dict:
    saida = {}
    for m in solicitados:
        base = {"coleta": "nao_executada", "http": None, "publicacao": "nao_executada", "vinculo": None,
                "sessao_validada": None}
        base.update(por_modulo.get(m, {}))
        saida[m] = base
    return saida


_OK = {"coleta": "ok", "http": 200, "publicacao": "ok", "vinculo": "publicacao", "sessao_validada": True}
_C302 = {"coleta": "falhou", "http": 302, "publicacao": "nao_executada"}


class _Repeticao(_Base):
    def ligar(self) -> None:
        os.environ[renovacao.REPETICAO_ENV] = "1"

    def iniciar(self, agora, *modulos) -> str:
        self.expira(*(modulos or ("financeiro",)), em=agora - timedelta(seconds=2))
        r = self.sondar(agora)
        self.assertEqual(r["acao"], "renovar", r)
        return r["execucao_id"]

    def falhar(self, ex_id, agora, erro, *, evidencia=None, login="falhou", mods=None, estado="falhou",
               cred=True) -> dict:
        atual = renovacao.ler_estado()[0].get("execucao_atual") or {}
        sol = atual.get("modulos_solicitados") or list(session_store.VALID_MODULES)
        corpo = {"estado": estado, "login": login, "modulos": mods if mods is not None else _mods(sol),
                 "erro": erro, "credenciais_enviadas": cred, "duracao_ms": 1000}
        if evidencia is not None:
            corpo["evidencia"] = evidencia
        return renovacao.concluir(ex_id, corpo, agora)

    def ep(self, agora):
        return self.status(agora)["episodio"]


class ContratoCompativelTest(_Repeticao):
    """Política desligada (padrão): as classes novas são aceitas e nada repete."""

    def test_classes_novas_aceitas_e_bloqueiam_como_hoje(self) -> None:
        self.ativar()
        casos = {
            "tela_desconhecida": "revisar_e_liberar",
            "desafio_expirado": "revisar_e_liberar",
            "transacao_invalida": "revisar_e_liberar",
            "credencial_rejeitada": "intervencao_humana",
            "conta_bloqueada": "intervencao_humana",
            "codigo_rejeitado": "intervencao_humana",
            "solicitacao_negada": "intervencao_humana",
        }
        for i, (erro, acao) in enumerate(casos.items()):
            with self.subTest(erro=erro):
                self._novo_dir()
                self.ativar()
                ex_id = self.iniciar(T0)
                corpo = self.falhar(ex_id, T0 + MIN, erro, evidencia=EV_NAO)
                self.assertEqual(corpo["execucao"]["erro"], erro)
                self.assertEqual(corpo["execucao"]["proxima_acao"], acao)
                ep = self.ep(T0 + MIN)
                self.assertTrue(ep["bloqueado"])
                self.assertEqual(ep["bloqueio_motivo"], "falha_login")
                self.expira("financeiro", em=T0 + 10 * MIN)
                self.assertEqual(self.sondar(T0 + 10 * MIN + timedelta(seconds=5))["acao"], "nenhuma")

    def test_evidencia_ausente_fica_desconhecida_e_invalida_recusada(self) -> None:
        self.ativar()
        ex_id = self.iniciar(T0)
        with self.assertRaises(renovacao.Recusa):
            self.falhar(ex_id, T0 + MIN, "tela_desconhecida", evidencia={"credencial_na_etapa": "talvez"})
        with self.assertRaises(renovacao.Recusa):
            self.falhar(ex_id, T0 + MIN, "tela_desconhecida", evidencia={"outro": True})
        with self.assertRaises(renovacao.Recusa):
            self.falhar(ex_id, T0 + MIN, "erro_inventado")
        with self.assertRaises(renovacao.Recusa):
            self.falhar(ex_id, T0 + MIN, "tela_desconhecida", evidencia={"credencial_na_etapa": "nao", "etapa": "coleta"})
        corpo = self.falhar(ex_id, T0 + MIN, "tela_desconhecida")
        self.assertEqual(corpo["execucao"]["evidencia"], {"credencial_na_etapa": "desconhecido", "etapa": "desconhecida"})

    def test_estado_gravado_pela_versao_anterior_continua_legivel(self) -> None:
        self.ativar()
        ex_id = self.iniciar(T0)
        self.falhar(ex_id, T0 + MIN, "login_falhou")
        caminho = renovacao.estado_path()
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        dados["episodio"].pop("orcamento")
        for d in dados["episodio"]["modulos_estado"].values():
            for chave in ("repetir", "recuperacao_vista_em", "recuperacao_hash"):
                d.pop(chave)
        dados["ultima_execucao"].pop("evidencia")
        caminho.write_text(json.dumps(dados), encoding="utf-8")
        estado, ilegivel = renovacao.ler_estado()
        self.assertFalse(ilegivel)
        self.assertEqual(estado["episodio"]["orcamento"]["execucoes"], 0)
        self.assertTrue(estado["episodio"]["bloqueado"])

    def test_desligada_nao_repete_mesmo_com_evidencia(self) -> None:
        self.ativar()
        ex_id = self.iniciar(T0)
        self.falhar(ex_id, T0 + MIN, "tela_desconhecida", evidencia=EV_NAO)
        self.expira("financeiro", em=T0 + 20 * MIN)
        self.assertEqual(self.sondar(T0 + 20 * MIN + timedelta(seconds=5))["acao"], "nenhuma")
        self.assertEqual(self.status(T0 + 21 * MIN)["estado"], "bloqueada")


class PoliticaTest(_Repeticao):
    def setUp(self) -> None:
        super().setUp()
        self.ligar()
        self.ativar()

    def test_tela_desconhecida_sem_credencial_repete_depois_de_5_e_15_min(self) -> None:
        ex1 = self.iniciar(T0)
        self.falhar(ex1, T0 + MIN, "tela_desconhecida", evidencia=EV_NAO)
        ep = self.ep(T0 + MIN)
        self.assertFalse(ep["bloqueado"])
        self.assertEqual(ep["orcamento"]["execucoes"], 1)
        st = self.status(T0 + 2 * MIN)
        self.assertEqual(st["motivo_estado"], "aguardando_repeticao")
        # Antes de 5 min do fim: nada, mesmo com evidência fresca.
        self.expira("financeiro", em=T0 + 5 * MIN)
        self.assertEqual(self.sondar(T0 + 5 * MIN + timedelta(seconds=5))["acao"], "nenhuma")
        # Depois: conferência fresca, posterior à hora prevista.
        ex2 = self.iniciar(T0 + 6 * MIN + timedelta(seconds=10))
        self.assertEqual(self.ep(T0 + 7 * MIN)["orcamento"]["execucoes"], 2)
        self.falhar(ex2, T0 + 7 * MIN, "tela_desconhecida", evidencia=EV_NAO)
        proxima = conexao.parse_iso(self.ep(T0 + 7 * MIN)["orcamento"]["proxima_em"])
        self.assertEqual(proxima, T0 + 22 * MIN)
        self.expira("financeiro", em=T0 + 20 * MIN)
        self.assertEqual(self.sondar(T0 + 20 * MIN + timedelta(seconds=5))["acao"], "nenhuma")
        ex3 = self.iniciar(T0 + 23 * MIN)
        self.falhar(ex3, T0 + 24 * MIN, "tela_desconhecida", evidencia=EV_NAO)
        ep = self.ep(T0 + 24 * MIN)
        self.assertTrue(ep["bloqueado"])
        self.assertEqual(ep["bloqueio_motivo"], "orcamento_esgotado")
        self.assertEqual(ep["orcamento"]["execucoes"], 3)
        self.expira("financeiro", em=T0 + 60 * MIN)
        self.assertEqual(self.sondar(T0 + 60 * MIN + timedelta(seconds=5))["acao"], "nenhuma")

    def test_tela_desconhecida_com_credencial_ou_sem_prova_bloqueia(self) -> None:
        for ev in ({"credencial_na_etapa": "sim", "etapa": "login_remoto"},
                   {"credencial_na_etapa": "desconhecido", "etapa": "login_remoto"},
                   {"credencial_na_etapa": "nao"},                          # sem etapa
                   {"credencial_na_etapa": "nao", "etapa": "desconhecida"},  # etapa desconhecida
                   None):
            with self.subTest(evidencia=ev):
                self._novo_dir()
                self.ativar()
                ex_id = self.iniciar(T0)
                self.falhar(ex_id, T0 + MIN, "tela_desconhecida", evidencia=ev)
                ep = self.ep(T0 + MIN)
                self.assertTrue(ep["bloqueado"])
                self.assertEqual(ep["bloqueio_motivo"], "falha_login")

    def test_erros_genericos_e_recusas_nao_repetem(self) -> None:
        for erro in ("login_falhou", "desconhecido", "saida_inesperada", "prazo_excedido", "credencial_rejeitada",
                     "conta_bloqueada", "solicitacao_negada", "conta_divergente", "mfa_herdado_ou_ambiguo",
                     "politica_inesperada", "autenticacao_recusada"):
            with self.subTest(erro=erro):
                self._novo_dir()
                self.ativar()
                ex_id = self.iniciar(T0)
                self.falhar(ex_id, T0 + MIN, erro, evidencia=EV_NAO)
                self.assertTrue(self.ep(T0 + MIN)["bloqueado"])

    def test_totp_fica_desligado_mesmo_com_evidencia(self) -> None:
        ex_id = self.iniciar(T0)
        self.falhar(ex_id, T0 + MIN, "codigo_rejeitado",
                    evidencia={"credencial_na_etapa": "sim", "relogio_verificado": True, "codigo_novo": True})
        ep = self.ep(T0 + MIN)
        self.assertTrue(ep["bloqueado"])
        self.assertEqual(ep["orcamento"]["totp"], 0)

    def test_coleta_302_repete_uma_vez_so_o_modulo_pendente(self) -> None:
        ex1 = self.iniciar(T0, "academico", "financeiro")
        mods = _mods(["academico", "financeiro"], academico=_OK, financeiro=_C302)
        self.falhar(ex1, T0 + MIN, "coleta_falhou", login="ok", mods=mods)
        ep = self.ep(T0 + MIN)
        self.assertTrue(ep["modulos_estado"]["academico"]["resolvido"])
        self.assertFalse(ep["modulos_estado"]["financeiro"]["bloqueado"])
        self.assertEqual(ep["orcamento"]["coleta_302"], 1)
        r = None
        self.expira("financeiro", em=T0 + 7 * MIN)
        r = self.sondar(T0 + 7 * MIN + timedelta(seconds=5))
        self.assertEqual(r["acao"], "renovar")
        self.assertEqual(r["modulos"], ["financeiro"])
        self.falhar(r["execucao_id"], T0 + 8 * MIN, "coleta_falhou", login="ok",
                    mods=_mods(["financeiro"], financeiro=_C302))
        ep = self.ep(T0 + 8 * MIN)
        self.assertTrue(ep["modulos_estado"]["financeiro"]["bloqueado"])
        self.assertEqual(ep["modulos_estado"]["financeiro"]["bloqueio_motivo"], "orcamento_esgotado")
        self.assertEqual(ep["orcamento"]["execucoes"], 2)

    def test_modulo_que_entra_depois_nao_ganha_orcamento(self) -> None:
        agora = T0
        for i in range(3):
            ex_id = self.iniciar(agora)
            self.falhar(ex_id, agora + MIN, "tela_desconhecida", evidencia=EV_NAO)
            agora += 20 * MIN
        self.assertEqual(self.ep(agora)["orcamento"]["execucoes"], 3)
        self.expira("academico", "financeiro", em=agora)
        self.assertEqual(self.sondar(agora + timedelta(seconds=5))["acao"], "nenhuma")
        ep = self.ep(agora + timedelta(seconds=5))
        self.assertIn("academico", ep["modulos_estado"])
        self.assertEqual(ep["orcamento"]["execucoes"], 3)

    def test_reinicio_mantem_orcamento_e_espera(self) -> None:
        ex1 = self.iniciar(T0)
        self.falhar(ex1, T0 + MIN, "tela_desconhecida", evidencia=EV_NAO)
        gravado = json.loads(renovacao.estado_path().read_text(encoding="utf-8"))
        self.assertEqual(gravado["episodio"]["orcamento"]["execucoes"], 1)
        self.assertIsNotNone(gravado["episodio"]["orcamento"]["proxima_em"])
        # "Reinício": só o arquivo conta; nenhuma memória do processo.
        renovacao.estado_path().write_text(json.dumps(gravado), encoding="utf-8")
        self.expira("financeiro", em=T0 + 3 * MIN)
        self.assertEqual(self.sondar(T0 + 3 * MIN + timedelta(seconds=5))["acao"], "nenhuma")
        self.iniciar(T0 + 7 * MIN)

    def test_agenda_fechada_e_virada_do_dia_nao_renovam_orcamento(self) -> None:
        ex1 = self.iniciar(T0)
        self.falhar(ex1, T0 + MIN, "tela_desconhecida", evidencia=EV_NAO)
        self.agenda("08:00", "09:00")  # fechada às 12:00 de São Paulo
        self.expira("financeiro", em=T0 + 10 * MIN)
        self.assertEqual(self.sondar(T0 + 10 * MIN + timedelta(seconds=5))["acao"], "nenhuma")
        dia_seguinte = T0 + timedelta(days=1)
        self.agenda("00:00", "23:59")
        self.expira("financeiro", em=dia_seguinte)
        r = self.sondar(dia_seguinte + timedelta(seconds=5))
        self.assertEqual(r["acao"], "renovar")
        self.assertEqual(self.ep(dia_seguinte + timedelta(seconds=5))["orcamento"]["execucoes"], 2)

    def test_concorrencia_uma_atribuicao_por_repeticao(self) -> None:
        ex1 = self.iniciar(T0)
        self.falhar(ex1, T0 + MIN, "tela_desconhecida", evidencia=EV_NAO)
        agora = T0 + 7 * MIN
        self.expira("financeiro", em=agora - timedelta(seconds=2))
        respostas = []

        def sondar(executor):
            respostas.append(renovacao.sondar({"executor_id": executor, "trava_livre": True}, agora))

        threads = [threading.Thread(target=sondar, args=(f"{i:08x}",)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(1 for r in respostas if r["acao"] == "renovar"), 1)
        self.assertEqual(self.ep(agora)["orcamento"]["execucoes"], 2)

    def test_publicacao_incerta_nao_repete_e_reconcilia_com_duas_sondas(self) -> None:
        ex1 = self.iniciar(T0)
        incerta = {"coleta": "ok", "http": 200, "publicacao": "incerto", "vinculo": None, "sessao_validada": True}
        corpo = self.falhar(ex1, T0 + MIN, None, login="ok", estado="concluida",
                            mods=_mods(["financeiro"], financeiro=incerta))
        self.assertEqual(corpo["execucao"]["estado"], "incerta")
        ep = self.ep(T0 + MIN)
        self.assertEqual(ep["modulos_estado"]["financeiro"]["bloqueio_motivo"], "resultado_incerto")
        # Uma sonda autenticada na versão gravada: ainda não fecha.
        self.ka({}, T0 + 3 * MIN)
        self.assertIsNotNone(self.ep(T0 + 3 * MIN + timedelta(seconds=1)))
        # Segunda sonda, de ciclo posterior, na mesma versão: reconciliada e episódio encerrado.
        self.ka({}, T0 + 9 * MIN)
        self.assertIsNone(self.ep(T0 + 9 * MIN + timedelta(seconds=1)))
        self.assertEqual(len({x["id"] for x in self.linhas_execucoes()}), 1)

    def test_recuperacao_com_mesmo_hash_suspende_e_confirma(self) -> None:
        self.ativar(False)
        self.expira("financeiro", em=T0)
        self.ativar(True)
        self.ka({}, T0 + 3 * MIN)  # 200 autenticado, mesmo hash
        st = self.status(T0 + 3 * MIN + timedelta(seconds=1))
        self.assertEqual(st["motivo_estado"], "confirmando_recuperacao")
        self.assertIsNotNone(st["episodio"]["modulos_estado"]["financeiro"]["recuperacao_vista_em"])
        self.assertEqual(self.sondar(T0 + 3 * MIN + timedelta(seconds=2))["acao"], "nenhuma")
        # Nova expiração antes da confirmação: volta a pendente.
        self.expira("financeiro", em=T0 + 8 * MIN)
        ep = self.ep(T0 + 8 * MIN + timedelta(seconds=1))
        self.assertIsNone(ep["modulos_estado"]["financeiro"]["recuperacao_vista_em"])
        # Duas sondas autenticadas seguidas: encerra sem execução.
        self.ka({}, T0 + 14 * MIN)
        self.status(T0 + 14 * MIN + timedelta(seconds=1))
        self.ka({}, T0 + 20 * MIN)
        self.assertIsNone(self.ep(T0 + 20 * MIN + timedelta(seconds=1)))

    def test_liberar_da_orcamento_novo_auditado_sem_recuperar(self) -> None:
        agora = T0
        for _ in range(3):
            ex_id = self.iniciar(agora)
            self.falhar(ex_id, agora + MIN, "tela_desconhecida", evidencia=EV_NAO)
            agora += 20 * MIN
        ep = self.ep(agora)
        versao = renovacao.ler_estado()[0]["config"]["versao"]
        corpo = renovacao.liberar({"episodio_id": ep["id"], "versao": versao}, agora)
        orc = corpo["episodio"]["orcamento"]
        self.assertEqual(orc["execucoes"], 0)
        self.assertEqual(orc["liberacoes"][-1]["execucoes_antes"], 3)
        self.assertEqual(orc["liberacoes"][-1]["modulos"], ["financeiro"])
        self.assertFalse(corpo["episodio"]["modulos_estado"]["financeiro"]["resolvido"])
        self.assertIsNotNone(self.ep(agora))
        self.iniciar(agora + 5 * MIN)

    def test_reexpiracao_no_episodio_usa_saldo(self) -> None:
        ex1 = self.iniciar(T0, "academico", "financeiro")
        mods = _mods(["academico", "financeiro"], academico=_OK, financeiro=_C302)
        self.falhar(ex1, T0 + MIN, "coleta_falhou", login="ok", mods=mods)
        # Acadêmico (resolvido) expira de novo dentro do episódio aberto.
        self.expira("academico", "financeiro", em=T0 + 7 * MIN)
        r = self.sondar(T0 + 7 * MIN + timedelta(seconds=5))
        self.assertEqual(r["acao"], "renovar")
        self.assertEqual(r["modulos"], ["academico", "financeiro"])
        self.assertEqual(self.ep(T0 + 8 * MIN)["orcamento"]["execucoes"], 2)

    def test_sucesso_fecha_e_nova_expiracao_abre_outro_episodio(self) -> None:
        ex1 = self.iniciar(T0)
        corpo = renovacao.concluir(ex1, {"estado": "concluida", "login": "ok",
                                         "modulos": _mods(["financeiro"], financeiro=_OK),
                                         "credenciais_enviadas": True}, T0 + MIN)
        self.assertEqual(corpo["execucao"]["estado"], "concluida")
        self.assertIsNone(self.ep(T0 + MIN))
        self.expira("financeiro", em=T0 + 30 * MIN)
        ep = self.ep(T0 + 30 * MIN + timedelta(seconds=1))
        self.assertEqual(ep["orcamento"]["execucoes"], 0)


class _Resp:
    def __init__(self, status: int, texto: str = "") -> None:
        self.status_code = status
        self.headers = {}
        self.text = texto
        self.url = "https://siaa.teste/"


def _http(status: int):
    return lambda _url: _Resp(status)


def _rede(_url):
    import requests

    raise requests.ConnectionError("rede ficticia")


def _proibido(_url):
    raise AssertionError("não devia sondar o SIAA")


class IndisponibilidadeIsoladaTest(_Base):
    """503 de um módulo: espaçamento só dele; pausa global só com falha compartilhada ou rede."""

    def ms(self, delta: timedelta = timedelta(0)) -> int:
        return int((T0 + delta).timestamp() * 1000)

    def sonda(self, modulo: str, transporte, delta: timedelta = timedelta(0)) -> dict:
        return session_keepalive.keepalive_once(modulo, agora_ms=self.ms(delta), jitter_minutos=0,
                                                transport=transporte)

    def global_(self) -> str:
        return session_store.ler_disponibilidade()["estado"]

    def test_503_isolado_espaca_so_o_modulo_afetado(self) -> None:
        r = self.sonda("financeiro", _http(503))
        self.assertEqual(r["classe"], "indisponivel_siaa")
        self.assertEqual(self.global_(), "disponivel")
        self.assertTrue(session_store.modulo_espacado("financeiro", self.ms(4 * MIN)))
        self.assertFalse(session_store.modulo_espacado("academico", self.ms(4 * MIN)))
        # Dentro da espera o módulo afetado nem sonda; o saudável sonda normalmente.
        self.assertTrue(self.sonda("financeiro", _proibido, 2 * MIN).get("adiado"))
        self.assertEqual(self.sonda("academico", _http(200), 2 * MIN)["status"], 200)
        self.assertFalse(session_store.modulo_espacado("financeiro", self.ms(5 * MIN + timedelta(seconds=1))))

    def test_espacamento_cresce_e_sucesso_limpa(self) -> None:
        self.sonda("financeiro", _http(503))
        self.sonda("financeiro", _http(503), 6 * MIN)
        dados = session_store.ler_modulos_indisponiveis()["financeiro"]
        self.assertEqual(dados["degrau"], 1)
        self.assertEqual(dados["proxima_sonda"], self.ms(21 * MIN))
        self.sonda("financeiro", _http(200), 22 * MIN)
        self.assertNotIn("financeiro", session_store.ler_modulos_indisponiveis())

    def test_falha_compartilhada_abre_a_pausa_global(self) -> None:
        self.sonda("academico", _http(503))
        self.assertEqual(self.global_(), "disponivel")
        self.sonda("financeiro", _http(503), MIN)
        self.assertEqual(self.global_(), "pausa")
        self.assertEqual(session_store.ler_modulos_indisponiveis(), {})  # a pausa global assume

    def test_falha_de_rede_continua_pausando(self) -> None:
        self.sonda("financeiro", _rede)
        self.assertEqual(self.global_(), "pausa")

    def test_200_antigo_do_outro_nao_impede_espacamento_nem_prova_saude(self) -> None:
        self.ka({"financeiro": "indisponivel_siaa"}, T0 - timedelta(hours=3))  # 200 antigo do acadêmico
        self.sonda("financeiro", _http(503))
        self.assertTrue(session_store.modulo_espacado("financeiro", self.ms(MIN)))
        self.assertEqual(self.global_(), "disponivel")

    def test_indisponibilidade_nao_abre_episodio_nem_login(self) -> None:
        self.ativar()
        self.ka({"financeiro": "indisponivel_siaa"}, T0)
        self.assertIsNone(self.status(T0 + timedelta(seconds=5))["episodio"])
        self.assertEqual(self.sondar(T0 + timedelta(seconds=5))["acao"], "nenhuma")


class ParcialSoPendentesTest(_Repeticao):
    """Módulo confirmado como válido não sofre nova coleta nem login."""

    def setUp(self) -> None:
        super().setUp()
        self.ligar()
        self.ativar()

    def test_repeticao_parcial_so_pede_o_pendente(self) -> None:
        ex1 = self.iniciar(T0, "academico", "financeiro")
        self.falhar(ex1, T0 + MIN, "coleta_falhou", login="ok",
                    mods=_mods(["academico", "financeiro"], academico=_OK, financeiro=_C302))
        resolvido_em = self.ep(T0 + MIN)["modulos_estado"]["academico"]["resolvido_em"]
        # Pings seguintes: acadêmico 200 (válido), financeiro 302.
        for minutos in (3, 7):
            self.ka({"financeiro": "sessao_expirada"}, T0 + minutos * MIN)
            self.status(T0 + minutos * MIN + timedelta(seconds=1))
        r = self.sondar(T0 + 7 * MIN + timedelta(seconds=5))
        self.assertEqual((r["acao"], r["modulos"]), ("renovar", ["financeiro"]))
        me = self.ep(T0 + 7 * MIN + timedelta(seconds=6))["modulos_estado"]
        self.assertTrue(me["academico"]["resolvido"])
        self.assertEqual(me["academico"]["resolvido_em"], resolvido_em)
        self.assertEqual(me["academico"]["tentativas_automaticas"], 1)

    def test_resolvido_com_evidencia_anterior_a_resolucao_nao_volta(self) -> None:
        ex1 = self.iniciar(T0, "academico", "financeiro")
        self.falhar(ex1, T0 + MIN, "coleta_falhou", login="ok",
                    mods=_mods(["academico", "financeiro"], academico=_OK, financeiro=_C302))
        # Sonda do acadêmico com ciclo iniciado antes da resolução: não reabre.
        self.expira("academico", "financeiro", em=T0 + 7 * MIN, inicio=T0 + 30 * timedelta(seconds=1))
        r = self.sondar(T0 + 7 * MIN + timedelta(seconds=5))
        self.assertEqual(r["modulos"], ["financeiro"])


class DesligarDepoisDeLigarTest(_Repeticao):
    def test_desligar_impede_novas_repeticoes_e_estado_continua_legivel(self) -> None:
        self.ligar()
        self.ativar()
        ex1 = self.iniciar(T0)
        self.falhar(ex1, T0 + MIN, "tela_desconhecida", evidencia=EV_NAO)
        self.assertTrue(self.ep(T0 + MIN)["modulos_estado"]["financeiro"]["repetir"])
        os.environ.pop(renovacao.REPETICAO_ENV)
        self.expira("financeiro", em=T0 + 10 * MIN)
        self.assertEqual(self.sondar(T0 + 10 * MIN + timedelta(seconds=5))["acao"], "nenhuma")
        st = self.status(T0 + 10 * MIN + timedelta(seconds=6))
        self.assertEqual((st["motivo_estado"], st["proxima_acao"]), ("tentativa_consumida", "renovacao_manual"))
        rep = st["episodio"]["repeticao"]
        self.assertFalse(rep["politica_ativa"])
        self.assertIsNone(rep["proxima_tentativa_em"])
        self.assertFalse(renovacao.ler_estado()[1])


# Valores aceitos pela versão anterior (main f75da78), para conferir o rebaixamento.
_ERROS_F75 = {"prova_ja_ativa", "preparacao_recusada", "disponibilidade_bloqueia", "navegador_falhou",
              "canvas_indisponivel", "login_falhou", "mfa_herdado_ou_ambiguo", "conta_divergente",
              "autenticacao_recusada", "politica_inesperada", "coleta_falhou", "publicacao_incerta",
              "prazo_excedido", "saida_inesperada", "desconhecido", "nao_atribuida", "lease_expirado",
              "sem_heartbeat", "reinicio_executor", "pausa_manual"}
_BLOQUEIOS_F75 = {None, "falha_login", "falha_execucao", "resultado_incerto", "execucao_interrompida",
                  "cancelamentos_repetidos", "nao_executado"}


class RebaixamentoTest(_Repeticao):
    def _conferir_compativel(self) -> dict:
        estado = renovacao.ler_estado()[0]
        for chave in ("execucao_atual", "ultima_execucao"):
            ex = estado.get(chave)
            if ex:
                self.assertIn(ex["erro"], _ERROS_F75 | {None})
        ep = estado["episodio"]
        self.assertIn(ep["bloqueio_motivo"], _BLOQUEIOS_F75)
        for d in ep["modulos_estado"].values():
            self.assertIn(d["bloqueio_motivo"], _BLOQUEIOS_F75)
        return estado

    def _linhas(self) -> int:
        p = renovacao.execucoes_path()
        return len(p.read_text(encoding="utf-8").splitlines()) if p.is_file() else 0

    def test_classe_nova_rebaixada_sem_perder_bloqueio_nem_historico(self) -> None:
        self.ativar()
        ex_id = self.iniciar(T0)
        self.falhar(ex_id, T0 + MIN, "conta_bloqueada")
        linhas = self._linhas()
        simulado = renovacao.rebaixar_para_versao_anterior(aplicar=False, agora=T0 + 2 * MIN)
        self.assertFalse(simulado["aplicado"])
        self.assertEqual(renovacao.ler_estado()[0]["ultima_execucao"]["erro"], "conta_bloqueada")
        r = renovacao.rebaixar_para_versao_anterior(aplicar=True, agora=T0 + 2 * MIN)
        self.assertTrue(r["aplicado"])
        estado = self._conferir_compativel()
        ult = estado["ultima_execucao"]
        self.assertEqual((ult["erro"], ult["erro_detalhado"]), ("autenticacao_recusada", "conta_bloqueada"))
        self.assertTrue(estado["episodio"]["bloqueado"])
        self.assertEqual(self._linhas(), linhas)  # histórico intacto
        copias = list(renovacao.estado_path().parent.glob("renovacao_estado.json.antes-rebaixar-*"))
        self.assertEqual(len(copias), 1)
        self.assertEqual(renovacao.rebaixar_para_versao_anterior(aplicar=True)["mudancas"], [])  # idempotente

    def test_orcamento_esgotado_rebaixado_continua_bloqueado(self) -> None:
        self.ligar()
        self.ativar()
        agora = T0
        for _ in range(3):
            ex_id = self.iniciar(agora)
            self.falhar(ex_id, agora + MIN, "tela_desconhecida", evidencia=EV_NAO)
            agora += 20 * MIN
        self.assertEqual(self.ep(agora)["modulos_estado"]["financeiro"]["bloqueio_motivo"], "orcamento_esgotado")
        ok_antes = renovacao.ler_estado()[0]["ultima_renovacao_ok"]
        renovacao.rebaixar_para_versao_anterior(aplicar=True, agora=agora)
        estado = self._conferir_compativel()
        self.assertEqual(estado["episodio"]["modulos_estado"]["financeiro"]["bloqueio_motivo"], "falha_login")
        self.assertTrue(estado["episodio"]["bloqueado"])
        self.assertEqual(estado["ultima_renovacao_ok"], ok_antes)

    def test_recusa_com_execucao_ativa(self) -> None:
        self.ativar()
        self.iniciar(T0)
        with self.assertRaises(renovacao.Recusa) as ctx:
            renovacao.rebaixar_para_versao_anterior(aplicar=True, agora=T0 + timedelta(seconds=30))
        self.assertEqual(ctx.exception.http, 409)


class ResumoNoStatusTest(_Repeticao):
    def test_saldo_proxima_tentativa_e_intervencao(self) -> None:
        self.ligar()
        self.ativar()
        ex1 = self.iniciar(T0)
        self.falhar(ex1, T0 + MIN, "tela_desconhecida", evidencia=EV_NAO)
        rep = self.ep(T0 + 2 * MIN)["repeticao"]
        self.assertEqual((rep["politica_ativa"], rep["saldo"], rep["aguardando_repeticao"]), (True, 2, ["financeiro"]))
        self.assertEqual(conexao.parse_iso(rep["proxima_tentativa_em"]), T0 + 6 * MIN)
        self.assertFalse(rep["intervencao_necessaria"])
        self.assertEqual(rep["ultima_falha"], "tela_desconhecida")
        ex2 = self.iniciar(T0 + 7 * MIN)
        self.falhar(ex2, T0 + 8 * MIN, "credencial_rejeitada", evidencia={"credencial_na_etapa": "sim"})
        st = self.status(T0 + 9 * MIN)
        rep = st["episodio"]["repeticao"]
        self.assertTrue(rep["intervencao_necessaria"])
        self.assertIsNone(rep["proxima_tentativa_em"])
        self.assertEqual(st["proxima_acao"], "intervencao_humana")
