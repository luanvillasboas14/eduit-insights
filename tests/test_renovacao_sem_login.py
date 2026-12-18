"""Repetição da coleta sem login (R4): desligada por padrão, só com evidência visual explícita."""

from __future__ import annotations

import json
import os
from datetime import timedelta

from src import renovacao, renovacao_sem_login as sl
from tests.test_renovacao import EXECUTOR, T0
from tests.test_renovacao_repeticao import MIN, _C302, _mods, _OK, _Repeticao

CAP = [sl.CAPACIDADE]
SEG = timedelta(seconds=1)


def falha(modulo="academico", etapa="busca", classe="leitura_rede", motivo="nome_nao_exato", portal=True):
    return {"modulo": modulo, "etapa": etapa, "classe": classe, "motivo": motivo, "portal_autenticado": portal}


class _SemLogin(_Repeticao):
    def setUp(self) -> None:
        super().setUp()
        self.ativar()
        self._antes = os.environ.get(sl.ATIVA_ENV)

    def tearDown(self) -> None:
        os.environ.pop(sl.ATIVA_ENV, None)
        if self._antes is not None:
            os.environ[sl.ATIVA_ENV] = self._antes
        super().tearDown()

    def ligar_tudo(self) -> None:
        self.ligar()
        os.environ[sl.ATIVA_ENV] = "1"

    def pedir(self, agora, cap=CAP, executor=EXECUTOR):
        corpo = {"executor_id": executor, "trava_livre": True}
        if cap is not None:
            corpo["capacidades"] = cap
        return renovacao.sondar(corpo, agora)

    def parar_visual(self, inicio, f=None, *, mods=None, ex_id=None, **kw):
        ex_id = ex_id or self.iniciar(inicio, "academico", "financeiro")
        sol = ("academico", "financeiro")
        ev = {"credencial_na_etapa": "sim", "etapa": "desconhecida"}
        if f is not None:
            ev["falha_coleta"] = f
        mods = mods or _mods(sol, academico={"coleta": "falhou"})
        self.falhar(ex_id, inicio + MIN, "coleta_falhou", evidencia=ev, login="ok", mods=mods, **kw)
        return ex_id

    def depois(self, minutos, *mods, cap=CAP):
        agora = T0 + minutos * MIN
        self.expira(*(mods or ("academico", "financeiro")), em=agora - 2 * SEG)
        return self.pedir(agora, cap)


class DesligadaTest(_SemLogin):
    def test_evidencia_aceita_mas_nada_repete(self) -> None:
        for repeticao in (False, True):  # só a política antiga ligada também não basta
            self._novo_dir()
            self.ativar()
            if repeticao:
                self.ligar()
            self.parar_visual(T0, falha())
            self.assertEqual(self.depois(20)["acao"], "nenhuma")
            self.assertTrue(self.ep(T0 + 21 * MIN)["bloqueado"])
            self.assertNotIn("sem_login", self.ep(T0 + 21 * MIN))


class LigadaTest(_SemLogin):
    def setUp(self) -> None:
        super().setUp()
        self.ligar_tudo()

    def test_falha_visual_repete_sem_login_depois_da_espera(self) -> None:
        self.parar_visual(T0, falha())
        ep = self.ep(T0 + MIN)
        self.assertTrue(ep["bloqueado"])  # por fora continua o bloqueio atual
        self.assertEqual(self.depois(3)["acao"], "nenhuma")
        r = self.depois(7)
        self.assertEqual((r["acao"], r["modulos"], r["sem_autenticacao"]),
                         ("renovar", ["academico", "financeiro"], True))
        # Reentrega só para quem conhece o modo.
        self.assertEqual(self.pedir(T0 + 7 * MIN + SEG, None)["acao"], "nenhuma")
        self.assertTrue(self.pedir(T0 + 7 * MIN + SEG)["sem_autenticacao"])
        orc = renovacao.ler_estado()[0]["episodio"]["orcamento"]
        self.assertEqual((orc["execucoes"], orc["limite"]), (2, 3))

    def test_executor_antigo_nunca_recebe(self) -> None:
        self.parar_visual(T0, falha())
        for cap in (None, [], ["outra"]):
            self.assertEqual(self.depois(7, cap=cap)["acao"], "nenhuma")

    def test_coleta_falhou_generica_continua_bloqueada(self) -> None:
        self.parar_visual(T0, None)
        self.assertEqual(self.depois(30)["acao"], "nenhuma")

    def test_classes_que_nao_repetem(self) -> None:
        for f in [falha(classe=c, motivo="outro") for c in sl.CLASSES_OUTRAS] + [falha(portal=False)]:
            with self.subTest(f=f):
                self._novo_dir()
                self.ativar()
                self.parar_visual(T0, f)
                self.assertEqual(self.depois(30)["acao"], "nenhuma")

    def test_http_ou_publicacao_incerta_nao_repetem(self) -> None:
        casos = ({"coleta": "falhou", "http": 500}, {"coleta": "ok", "http": 200, "publicacao": "incerto"})
        for dados in casos:
            with self.subTest(dados=dados):
                self._novo_dir()
                self.ativar()
                self.parar_visual(T0, falha(), mods=_mods(("academico", "financeiro"), academico=dados))
                self.assertEqual(self.depois(30)["acao"], "nenhuma")

    def test_302_segue_a_regra_antiga_com_login(self) -> None:
        self.parar_visual(T0, None, mods=_mods(("academico", "financeiro"), academico=_C302))
        r = self.depois(7, "academico")
        self.assertEqual(r["acao"], "renovar")
        self.assertNotIn("sem_autenticacao", r)

    def test_falha_na_repeticao_sem_login_nunca_libera_execucao_com_login(self) -> None:
        """O módulo já estava bloqueado. Um 302 na repetição não pode abrir um login que hoje não existiria."""
        casos = (
            dict(erro="coleta_falhou", login="ok", mods=_mods(("academico", "financeiro"), academico=_C302)),
            dict(erro="canvas_indisponivel", login="nao_executado", mods=_mods(("academico", "financeiro"))),
        )
        for caso in casos:
            with self.subTest(erro=caso["erro"]):
                self._novo_dir()
                self.ativar()
                self.parar_visual(T0, falha())
                r = self.depois(7)
                self.assertTrue(r["sem_autenticacao"])
                ev = {"credencial_na_etapa": "nao", "etapa": "login_local"}
                self.falhar(r["execucao_id"], T0 + 8 * MIN, caso["erro"], evidencia=ev, login=caso["login"],
                            mods=caso["mods"], cred=False)
                for cap in (CAP, None):
                    self.assertEqual(self.depois(40, cap=cap)["acao"], "nenhuma")
                self.assertTrue(self.ep(T0 + 41 * MIN)["bloqueado"])

    def test_mesma_falha_de_novo_encerra(self) -> None:
        self.parar_visual(T0, falha())
        r = self.depois(7)
        self.parar_visual(T0 + 7 * MIN, falha(), ex_id=r["execucao_id"], cred=False)
        self.assertEqual(self.depois(40)["acao"], "nenhuma")

    def test_falha_diferente_usa_no_maximo_tres_execucoes(self) -> None:
        self.parar_visual(T0, falha())
        r = self.depois(7)
        self.parar_visual(T0 + 7 * MIN, falha(etapa="menu", classe="leitura_menu", motivo="item_ausente"),
                          ex_id=r["execucao_id"], cred=False)
        self.assertEqual(self.depois(15)["acao"], "nenhuma")  # 2ª espera: 15 min
        r = self.depois(24)
        self.assertTrue(r["sem_autenticacao"])
        self.parar_visual(T0 + 24 * MIN, falha(etapa="copia", motivo="lista_ilegivel"), ex_id=r["execucao_id"], cred=False)
        self.assertEqual(self.depois(60)["acao"], "nenhuma")

    def test_publicado_nao_entra_de_novo(self) -> None:
        mods = _mods(("academico", "financeiro"), academico=_OK, financeiro={"coleta": "falhou"})
        self.parar_visual(T0, falha("financeiro"), mods=mods)
        r = self.depois(7, "financeiro")
        self.assertEqual((r["modulos"], r["sem_autenticacao"]), (["financeiro"], True))

    def test_interrompida_e_reinicio_nao_repetem(self) -> None:
        self.parar_visual(T0, falha())
        r = self.depois(7)
        renovacao.interrompida(r["execucao_id"], {"motivo": "reinicio_executor"}, T0 + 8 * MIN)
        self.assertEqual(self.depois(40)["acao"], "nenhuma")

    def test_exige_login_encerra(self) -> None:
        self.parar_visual(T0, falha())
        r = self.depois(7)
        renovacao.concluir(r["execucao_id"], {
            "estado": "falhou", "login": "nao_executado", "modulos": _mods(("academico", "financeiro")),
            "erro": "preparacao_recusada", "credenciais_enviadas": False,
            "evidencia": {"falha_coleta": falha(etapa="inicio", classe="exige_login", motivo="outro", portal=False)},
        }, T0 + 8 * MIN)
        self.assertEqual(self.depois(40)["acao"], "nenhuma")
        self.assertTrue(self.ep(T0 + 41 * MIN)["bloqueado"])

    def test_credencial_relatada_no_modo_sem_login_vira_incerta(self) -> None:
        self.parar_visual(T0, falha())
        r = self.depois(7)
        c = self.falhar(r["execucao_id"], T0 + 8 * MIN, "coleta_falhou", login="ok", cred=True)
        self.assertEqual(c["execucao"]["estado"], "incerta")

    def test_sucesso_resolve_e_fecha_o_episodio(self) -> None:
        self.parar_visual(T0, falha())
        r = self.depois(7)
        c = self.concluir(r["execucao_id"], "concluida", T0 + 8 * MIN, cred=False)
        self.assertEqual(c["execucao"]["resultado"], "completo")
        self.assertIsNone(renovacao.ler_estado()[0]["episodio"])

    def test_liberar_cancela_a_permissao(self) -> None:
        self.parar_visual(T0, falha())
        ep, versao = self.ep(T0 + 2 * MIN), renovacao.ler_estado()[0]["config"]["versao"]
        renovacao.liberar({"episodio_id": ep["id"], "versao": versao}, T0 + 2 * MIN)
        r = self.depois(7)
        self.assertEqual(r["acao"], "renovar")
        self.assertNotIn("sem_autenticacao", r)

    def test_pausa_agenda_e_sessao_recuperada_seguram(self) -> None:
        self.parar_visual(T0, falha())
        self.pausa(True)
        self.assertEqual(self.depois(7)["acao"], "nenhuma")
        self.pausa(False)
        self.ka({}, T0 + 8 * MIN)  # sonda voltou a 200: nada a renovar
        self.assertEqual(self.pedir(T0 + 8 * MIN + SEG)["acao"], "nenhuma")

    def test_desligar_depois_volta_ao_bloqueio(self) -> None:
        self.parar_visual(T0, falha())
        os.environ.pop(sl.ATIVA_ENV)
        self.assertEqual(self.depois(7)["acao"], "nenhuma")

    def test_evidencia_fora_da_lista_recusada(self) -> None:
        ex_id = self.iniciar(T0, "academico")
        for ruim in ({**falha(), "texto": "x"}, falha(motivo="qualquer"), falha(classe="x"), falha(modulo="x"), "x"):
            with self.assertRaises(renovacao.Recusa):
                self.falhar(ex_id, T0 + MIN, "coleta_falhou", login="ok", evidencia={"falha_coleta": ruim})

    def test_estado_continua_legivel_para_a_versao_anterior(self) -> None:
        self.parar_visual(T0, falha())
        dados = json.loads(renovacao.estado_path().read_text(encoding="utf-8"))
        self.assertIn(dados["ultima_execucao"]["erro"], renovacao._ERROS_ANTERIORES)
        self.assertTrue(all(d["bloqueado"] for d in dados["episodio"]["modulos_estado"].values()))
        self.assertTrue(all(d["bloqueio_motivo"] in renovacao._BLOQUEIOS_ANTERIORES
                            for d in dados["episodio"]["modulos_estado"].values()))
