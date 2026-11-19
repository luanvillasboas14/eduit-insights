"""Renovação seletiva no executor: coleta só os módulos pedidos, publica cada um ao validar e segue
depois de falha restrita a um módulo (contrato: "Renovação seletiva por módulo").

Sem navegador, sem rede e sem SIAA: coleta, consulta funcional e publicação simuladas.
"""
from __future__ import annotations

import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from canvas_remote import collect_flow as cf
from canvas_remote import prova_sessao as ps
from canvas_remote import renovador as rv
from canvas_remote.session_publish import PublishConfig, PublishResult
from test_renovador import ApiFalsa, Base, ProcessoFalso
from test_session_publish import _NOVO, _TOKEN, _Pw, _item


class _Fluxo(unittest.TestCase):
    def rodar(self, modulos=None, *, falha_coleta=None, falha_consulta=None, status_pub=None,
              recuperacao_falha=False):
        """Roda collect_flow.run com fakes. Devolve (rc, eventos, saída)."""
        self.eventos: list[tuple] = []
        falha_coleta = falha_coleta or {}
        falha_consulta = falha_consulta or {}
        status_pub = status_pub or {}
        inicios = {"n": 0}

        def preparar(_page, _log, _deadline=None):
            inicios["n"] += 1
            self.eventos.append(("inicio", inicios["n"]))
            if recuperacao_falha and inicios["n"] > 1:
                raise RuntimeError("menu ausente")

        def coletar(_page, spec, _log, _deadline, ate=None):
            m = spec["modulo"]
            self.eventos.append(("coleta", m))
            if m in falha_coleta:
                raise falha_coleta[m]
            return _item(m), _NOVO

        def consultar(modulo, _header):
            self.eventos.append(("consulta", modulo))
            if modulo in falha_consulta:
                raise falha_consulta[modulo]
            return f"consulta {modulo} http=200 login=nao"

        def publicar(cookies, **_kw):
            self.eventos.append(("publicacao", tuple(cookies)))
            return [PublishResult(m, status_pub.get(m, "ok")) for m in cookies]

        config = PublishConfig(enabled=True, url="https://session.test", token=_TOKEN)
        saida = io.StringIO()
        with redirect_stdout(saida), \
                patch("canvas_remote.collect_flow.connect_avd", return_value=(_Pw(), object())), \
                patch("canvas_remote.collect_flow.prepare_start", side_effect=preparar), \
                patch("canvas_remote.collect_flow.clear_clipboard"), \
                patch("canvas_remote.collect_flow._coletar_modulo", coletar), \
                patch("canvas_remote.collect_flow._consulta_funcional", consultar), \
                patch("canvas_remote.collect_flow.publish_validated", publicar):
            rc = cf.run("http://127.0.0.1:9", publish_config=config, modulos=modulos)
        self.saida = saida.getvalue()
        return rc

    def coletados(self):
        return [e[1] for e in self.eventos if e[0] == "coleta"]

    def publicados(self):
        return [e[1] for e in self.eventos if e[0] == "publicacao"]


class SelecaoTest(_Fluxo):
    def test_so_academico(self) -> None:
        self.assertEqual(self.rodar(("academico",)), 0)
        self.assertEqual(self.coletados(), ["academico"])
        self.assertEqual(self.publicados(), [("academico",)])
        self.assertIn("modulos solicitados academico", self.saida)

    def test_so_financeiro_nao_toca_o_academico(self) -> None:
        self.assertEqual(self.rodar(("financeiro",)), 0)
        self.assertEqual(self.coletados(), ["financeiro"])
        self.assertEqual(self.publicados(), [("financeiro",)])
        self.assertNotIn(("consulta", "academico"), self.eventos)

    def test_ambos_publica_cada_um_ao_validar(self) -> None:
        self.assertEqual(self.rodar(("academico", "financeiro")), 0)
        # o acadêmico é publicado antes de começar o financeiro
        self.assertLess(self.eventos.index(("publicacao", ("academico",))), self.eventos.index(("coleta", "financeiro")))

    def test_sem_modulos_e_a_prova_manual_de_sempre(self) -> None:
        self.assertEqual(self.rodar(None), 0)
        self.assertEqual(self.coletados(), ["academico", "financeiro"])

    def test_modulos_invalidos_param(self) -> None:
        self.assertEqual(self.rodar(("inscricoes",)), 1)
        self.assertEqual(self.coletados(), [])
        self.assertIn("parado modulos invalidos", self.saida)


class FalhaPorModuloTest(_Fluxo):
    def test_primeiro_falha_segundo_passa(self) -> None:
        rc = self.rodar(("academico", "financeiro"),
                        falha_coleta={"academico": RuntimeError("filtro da rede nao recebeu o texto")})
        self.assertEqual(rc, 1)
        self.assertEqual(self.coletados(), ["academico", "financeiro"])
        self.assertEqual(self.publicados(), [("financeiro",)])
        self.assertIn(("inicio", 2), self.eventos)  # voltou ao início antes do financeiro
        self.assertIn("falha_modulo academico", self.saida)

    def test_primeiro_passa_segundo_falha_sem_desfazer(self) -> None:
        rc = self.rodar(("academico", "financeiro"),
                        falha_coleta={"financeiro": RuntimeError("clipboard nao mudou")})
        self.assertEqual(rc, 1)
        self.assertEqual(self.publicados(), [("academico",)])  # publicado uma vez, não repetido

    def test_recuperacao_insegura_encerra(self) -> None:
        rc = self.rodar(("academico", "financeiro"),
                        falha_coleta={"academico": RuntimeError("clipboard nao mudou")}, recuperacao_falha=True)
        self.assertEqual(rc, 1)
        self.assertEqual(self.coletados(), ["academico"])
        self.assertEqual(self.publicados(), [])

    def test_falhas_compartilhadas_encerram(self) -> None:
        for nome, exc in {
            "sessao": cf.SessionExpired("sessao expirada"),
            "tela": cf.FlowStopped("menu de contexto nao fechou"),
            "prazo": RuntimeError("tempo esgotado"),
            "siaa": RuntimeError("HTTP 503 do SIAA"),
        }.items():
            with self.subTest(nome):
                rc = self.rodar(("academico", "financeiro"), falha_coleta={"academico": exc})
                self.assertEqual(rc, 1)
                self.assertEqual(self.coletados(), ["academico"])
                self.assertEqual(self.publicados(), [])
                self.assertIn("encerramento compartilhado", self.saida)

    def test_login_ou_acesso_negado_na_consulta_encerram(self) -> None:
        for msg in ("pagina de login", "acesso negado"):
            with self.subTest(msg):
                rc = self.rodar(("academico", "financeiro"), falha_consulta={"academico": RuntimeError(msg)})
                self.assertEqual(rc, 1)
                self.assertEqual(self.coletados(), ["academico"])
                self.assertEqual(self.publicados(), [])

    def test_publicacao_incerta_nao_e_reenviada(self) -> None:
        rc = self.rodar(("academico", "financeiro"), status_pub={"academico": "incerto"})
        self.assertEqual(rc, 1)
        self.assertEqual(self.publicados(), [("academico",), ("financeiro",)])  # uma vez cada


class ManualInalteradaTest(_Fluxo):
    def test_sem_modulos_para_na_primeira_falha_e_publica_no_fim(self) -> None:
        rc = self.rodar(None, falha_coleta={"financeiro": RuntimeError("clipboard nao mudou")})
        self.assertEqual(rc, 1)
        self.assertEqual(self.coletados(), ["academico", "financeiro"])
        # publicado só no fim (depois da coleta do financeiro), como antes
        self.assertGreater(self.eventos.index(("publicacao", ("academico",))), self.eventos.index(("coleta", "financeiro")))
        self.assertNotIn("encerramento compartilhado", self.saida)

    def test_sem_modulos_falha_no_primeiro_nao_segue(self) -> None:
        rc = self.rodar(None, falha_coleta={"academico": RuntimeError("clipboard nao mudou")})
        self.assertEqual(rc, 1)
        self.assertEqual(self.coletados(), ["academico"])


class SondaNaoAutenticadaTest(_Fluxo):
    def test_sonda_nao_autenticada_nao_segue_para_o_proximo(self) -> None:
        original = _item

        def item_nao_aut(m):
            d = original(m)
            if m == "academico":
                d.update(autenticado="nao", classe="indisponivel_siaa")
            return d

        with patch(f"{__name__}._item", item_nao_aut):
            rc = self.rodar(("academico", "financeiro"))
        self.assertEqual(rc, 1)
        self.assertEqual(self.coletados(), ["academico"])
        self.assertEqual(self.publicados(), [])


class ResultadoSeletivoTest(unittest.TestCase):
    LOGIN = ["t=1.0s login remoto", "t=90.0s login concluido", "t=90.1s coleta e consultas"]

    def test_so_academico_concluida(self) -> None:
        linhas = self.LOGIN + [
            "modulos solicitados academico",
            "academico coleta 50.0s | cookie=sim | http=200 | provavel_vivo_200_jsf | autenticado=sim",
            "academico consulta buscar_aluno found=sim loaded=sim http=200 login=nao iframes=4",
            "publicacao academico ok http=200",
            "validacao",
        ]
        r = rv.resultado_da_prova(linhas, 0, modulos=("academico",))
        self.assertEqual((r.estado, r.erro), ("concluida", None))
        self.assertEqual(r.modulos["financeiro"]["publicacao"], "nao_executada")
        self.assertIsNone(r.modulos["financeiro"]["sessao_validada"])

    def test_parcial(self) -> None:
        linhas = self.LOGIN + [
            "academico coleta 50.0s | cookie=sim | http=200 | provavel_vivo_200_jsf | autenticado=sim",
            "academico consulta buscar_aluno found=sim loaded=sim http=200 login=nao iframes=4",
            "publicacao academico ok http=200",
            "falha_modulo financeiro RuntimeError filtro da rede nao recebeu o texto",
            "validacao",
            "t=229.5s parado coleta nao concluida",
        ]
        r = rv.resultado_da_prova(linhas, 1, modulos=("academico", "financeiro"))
        self.assertEqual((r.estado, r.erro), ("falhou", "coleta_falhou"))
        self.assertEqual(r.modulos["academico"]["publicacao"], "ok")
        self.assertEqual(r.modulos["financeiro"]["coleta"], "nao_executada")

    def test_publicacao_de_modulo_nao_pedido_e_incerta(self) -> None:
        linhas = self.LOGIN + ["publicacao financeiro ok http=200", "validacao"]
        r = rv.resultado_da_prova(linhas, 0, modulos=("academico",))
        self.assertEqual((r.estado, r.erro), ("incerta", "publicacao_incerta"))

    def test_etapa_do_primeiro_modulo_pedido(self) -> None:
        self.assertEqual(rv.etapa_da_linha("modulos solicitados financeiro"), "coleta_financeiro")
        self.assertEqual(rv.etapa_da_linha("modulos solicitados academico,financeiro"), "coleta_academico")
        self.assertIsNone(rv.etapa_da_linha("publicacao academico ok http=200"))
        self.assertEqual(rv.etapa_da_linha("validacao"), "publicacao")


class ProvaArgumentosTest(unittest.TestCase):
    def test_modulos_da_prova(self) -> None:
        self.assertIsNone(ps.modulos_da_prova(["480"]))
        self.assertEqual(ps.modulos_da_prova(["480", "--modulos", "financeiro"]), ("financeiro",))
        self.assertEqual(ps.modulos_da_prova(["480", "--modulos", "financeiro,academico"]),
                         ("academico", "financeiro"))
        with self.assertRaises(RuntimeError):
            ps.modulos_da_prova(["480", "--modulos", "inscricoes"])
        self.assertEqual(ps.argumentos_prova(["480", "--modulos", "academico"]), (480.0, None))

    def test_comando_prova(self) -> None:
        self.assertNotIn("--modulos", rv.comando_prova())
        self.assertEqual(rv.comando_prova(("financeiro",))[-2:], ["--modulos", "financeiro"])


class RenovadorSeletivoTest(Base):
    EX = "rn-" + "a" * 32

    def test_repassa_os_modulos_da_atribuicao(self) -> None:
        api = ApiFalsa(sondar={"acao": "renovar", "execucao_id": self.EX, "prazo_s": 480, "modulos": ["financeiro"]})
        proc = ProcessoFalso(["t=1.0s login remoto", "t=90.0s login concluido"], rc=1)
        self.renovador(api, proc).ciclo()
        argv = self.iniciados[0][0]
        self.assertEqual(argv[-2:], ["--modulos", "financeiro"])
        corpo = api.conclusao()
        self.assertEqual(corpo["modulos"]["academico"]["coleta"], "nao_executada")

    def test_sem_modulos_coleta_os_dois_como_antes(self) -> None:
        api = ApiFalsa(sondar={"acao": "renovar", "execucao_id": self.EX, "prazo_s": 480})
        self.renovador(api, ProcessoFalso([], rc=1)).ciclo()
        self.assertNotIn("--modulos", self.iniciados[0][0])

    def test_modulos_invalidos_nao_rodam(self) -> None:
        self.assertIsNone(rv.modulos_validos(["inscricoes"]))
        self.assertIsNone(rv.modulos_validos([]))
        self.assertIsNone(rv.modulos_validos(["academico", "academico"]))
        self.assertEqual(rv.modulos_validos(["financeiro", "academico"]), ("academico", "financeiro"))


if __name__ == "__main__":
    unittest.main()
