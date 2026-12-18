"""Recuperação técnica e coleta sem login: desligadas por padrão, limitadas e sem repetição cega."""

from __future__ import annotations

import io
import os
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np

from canvas_remote import collect_flow as cf
from canvas_remote import prova_sessao, renovador, sem_login
from canvas_remote import recuperacao as rec
from canvas_remote.canvas_actions import RunLog

EID = "a" * 32
RN = "rn-" + "b" * 32


def env(**kw):
    base = {"SIAA_RECUPERACAO": "", "SIAA_COLETA_SEM_LOGIN": "", "SIAA_PROIBIR_LOGIN": ""}
    return patch.dict(os.environ, {**base, **kw})


def vista(tom=0):
    bgr = np.full((80, 90, 3), 255, np.uint8)
    bgr[:, : 10 + tom] = 0
    return SimpleNamespace(bgr=bgr, shot_w=90, shot_h=80)


class ClassificarTest(unittest.TestCase):
    def test_lista_fechada(self):
        for texto, classe, motivo in (
            ("RuntimeError rede limpa nome nao exato", "leitura_rede", "nome_nao_exato"),
            ("RuntimeError rede limpa copia lista ilegivel", "leitura_rede", "lista_ilegivel"),
            ("RuntimeError item de consulta ausente", "leitura_menu", "item_ausente"),
            ("RuntimeError arvore incerta (linhas coladas)", "leitura_menu", "arvore_incerta"),
            ("RuntimeError buscar ausente", "carregamento", "outro"),
            ("modulo_indisponivel", "modulo_indisponivel", "outro"),
            ("sessao expirada", "sessao_expirada", "outro"),
            ("indisponivel_siaa", "indisponivel_siaa", "outro"),
            # fatos da tela, ambiguidade e o que não está na lista nunca viram falha de leitura
            ("RuntimeError rede limpa redirecionado", "desconhecida", "outro"),
            ("RuntimeError rede limpa sem 200", "desconhecida", "outro"),
            ("RuntimeError rede limpa leitura contraditoria", "desconhecida", "outro"),
            ("RuntimeError rede limpa quantidade 1", "desconhecida", "outro"),
            ("RuntimeError rede limpa trafego concorrente", "desconhecida", "outro"),
            ("RuntimeError item de consulta ambiguo", "desconhecida", "outro"),
            ("RuntimeError acesso negado", "desconhecida", "outro"),
            ("RuntimeError x item de consulta ausente", "desconhecida", "outro"),
            ("", "desconhecida", "outro"),
        ):
            self.assertEqual(rec.classificar(texto), (classe, motivo), texto)

    def test_valores_da_linha_sao_os_do_contrato(self):
        linha = rec.linha_da_falha("academico", "academico_busca", "RuntimeError rede limpa nome nao exato", True)
        self.assertEqual(rec.ler_linha_da_falha(["x", linha]), {
            "modulo": "academico", "etapa": "busca", "classe": "leitura_rede", "motivo": "nome_nao_exato",
            "portal_autenticado": True})


class MaquinaTest(unittest.TestCase):
    def passo(self, m, **kw):
        base = dict(modulo="academico", etapa="busca", classe="leitura_rede", motivo="nome_nao_exato",
                    assinatura="a", restante_s=300.0)
        return m.proximo(**{**base, **kw})

    def test_um_r3_por_modulo_e_depois_r5(self):
        m = rec.Maquina()
        self.assertEqual(self.passo(m).nivel, "R3")
        self.assertEqual(self.passo(m), rec.Passo("R5", "sem_progresso"))
        self.assertEqual(self.passo(m, assinatura="b"), rec.Passo("R5", "limite_r3"))
        self.assertEqual(self.passo(m, modulo="financeiro").nivel, "R3")

    def test_sem_tempo_e_classes_proibidas(self):
        self.assertEqual(self.passo(rec.Maquina(), restante_s=149.9), rec.Passo("R5", "sem_tempo"))
        for c in ("sessao_expirada", "modulo_indisponivel", "indisponivel_siaa", "desconhecida"):
            self.assertEqual(self.passo(rec.Maquina(), classe=c), rec.Passo("R5", f"classe_{c}"))


class SeguirTest(unittest.TestCase):
    def test_so_com_tudo_confirmado(self):
        ok = dict(classe="leitura_rede", restante_s=200.0, estado_conhecido=True, autenticado=True, seletiva=True)
        self.assertEqual(rec.pode_seguir(**ok), (True, "ok"))
        self.assertTrue(rec.pode_seguir(**{**ok, "classe": "modulo_indisponivel"})[0])
        for muda, motivo in (({"seletiva": False}, "publicacao_conjunta"), ({"autenticado": False}, "sessao_nao_confirmada"),
                             ({"estado_conhecido": False}, "estado_desconhecido"), ({"restante_s": 189}, "sem_tempo"),
                             ({"classe": "sessao_expirada"}, "classe_sessao_expirada"),
                             ({"classe": "desconhecida"}, "classe_desconhecida"),
                             ({"classe": "indisponivel_siaa"}, "classe_indisponivel_siaa")):
            self.assertEqual(rec.pode_seguir(**{**ok, **muda}), (False, motivo))


class PortalTest(unittest.TestCase):
    def arv(self, *raizes, incerta=None):
        itens = [SimpleNamespace(texto=t) for t in raizes]
        return SimpleNamespace(incerta=incerta, itens=itens, raizes=lambda: list(range(len(itens))))

    def test_exige_tres_raizes_diferentes_lidas(self):
        self.assertTrue(rec.portal_confirmado(self.arv("academico", "administrativo", "financeiro")))
        self.assertFalse(rec.portal_confirmado(self.arv("academico", "financeiro")))
        self.assertFalse(rec.portal_confirmado(self.arv("academico", "academico", "academico")))
        self.assertFalse(rec.portal_confirmado(self.arv("academico", "administrativo", "financeiro", incerta="x")))
        self.assertFalse(rec.portal_confirmado(self.arv("entrar", None, "senha", "x")))


class RunTest(unittest.TestCase):
    """``collect_flow.run`` com a tela trocada por respostas prontas."""

    def rodar(self, coletas, estados=(), modulos=("academico", "financeiro"), publica="ok"):
        """coletas: {modulo: [exceção ou "ok", ...]}; estados: Estado devolvido por reconstruir/observar."""
        feitas, publicados, est = [], [], list(estados)

        def coletar(page, spec, log, deadline, ate=None):
            m = spec["modulo"]
            feitas.append(m)
            r = coletas[m].pop(0)
            with log.stage(f"{m}_busca"):
                if isinstance(r, Exception):
                    raise r
            return {"modulo": m, "cookie": "sim", "http": "200", "classe": "provavel_vivo_200_jsf", "autenticado": "sim"}, "h"

        def publicar(lote, config=None):
            publicados.extend(lote)
            return [SimpleNamespace(module=m, status=publica) for m in lote]

        pw = SimpleNamespace(stop=lambda: None)
        config = SimpleNamespace(erro="", enabled=True)
        tons = iter(range(1, 60))
        saida = io.StringIO()
        with patch.object(cf, "connect_avd", return_value=(pw, None)), patch.object(cf, "prepare_start"), \
                patch.object(cf, "_coletar_modulo", coletar), patch.object(cf, "clear_clipboard"), \
                patch.object(cf, "refresh", lambda _p: vista(next(tons))), \
                patch.object(cf, "_consulta_funcional", return_value="consulta ok"), \
                patch.object(cf, "cookie_para_publicar", return_value="c"), \
                patch.object(cf, "publish_validated", publicar), \
                patch.object(cf, "linha_publicacao", lambda r: f"publicacao {r.module} {r.status} http=200"), \
                patch.object(rec, "reconstruir", lambda *a: est.pop(0)), \
                patch.object(rec, "observar_estado", lambda *a: est.pop(0)), redirect_stdout(saida):
            rc = cf.run("x", timeout_sec=480, publish_config=config, modulos=modulos)
        return rc, feitas, publicados, saida.getvalue()

    visual = staticmethod(lambda: RuntimeError("rede limpa nome nao exato"))
    bom = rec.Estado(True, True, "ok", "z")
    ruim = rec.Estado(False, True, "aba_aberta", "z")

    def test_desligada_para_na_primeira_falha_como_hoje(self):
        with env():
            rc, feitas, pub, s = self.rodar({"academico": [self.visual()], "financeiro": ["ok"]})
        self.assertEqual((rc, feitas, pub), (1, ["academico"], []))
        self.assertIn("etapa_interrompida academico_busca RuntimeError rede limpa nome nao exato", s)
        for termo in ("falha_coleta modulo=", "recuperacao modulo=", "independencia"):
            self.assertNotIn(termo, s)

    def test_r3_recupera_o_academico(self):
        with env(SIAA_RECUPERACAO="1"):
            rc, feitas, pub, s = self.rodar({"academico": [self.visual(), "ok"], "financeiro": ["ok"]}, [self.bom])
        self.assertEqual((rc, feitas, pub), (0, ["academico", "academico", "financeiro"], ["academico", "financeiro"]))
        self.assertIn("nivel=R3 estado=conhecido", s)

    def test_r3_falha_e_financeiro_segue_sem_esconder_a_falha(self):
        with env(SIAA_RECUPERACAO="1"):
            rc, feitas, pub, s = self.rodar({"academico": [self.visual(), self.visual()], "financeiro": ["ok"]},
                                            [self.bom, self.bom])
        self.assertEqual((rc, feitas, pub), (1, ["academico", "academico", "financeiro"], ["financeiro"]))
        self.assertIn("etapa_interrompida academico_busca", s)
        self.assertIn("independencia depois_de=academico proximo=financeiro seguir=sim", s)

    def test_estado_desconhecido_impede_r3_e_financeiro(self):
        with env(SIAA_RECUPERACAO="1"):
            rc, feitas, pub, s = self.rodar({"academico": [self.visual()], "financeiro": ["ok"]}, [self.ruim, self.ruim])
        self.assertEqual((rc, feitas, pub), (1, ["academico"], []))
        self.assertIn("seguir=nao motivo=estado_aba_aberta", s)
        # A etapa relatada é a da falha, não "reabertura": a API compara falhas iguais por ela.
        self.assertIn("etapa_interrompida academico_busca", s)
        self.assertIn("falha_coleta modulo=academico etapa=busca", s)

    def test_falha_do_financeiro_nao_invalida_o_academico_publicado(self):
        with env(SIAA_RECUPERACAO="1"):
            rc, feitas, pub, s = self.rodar({"academico": ["ok"], "financeiro": [self.visual(), self.visual()]},
                                            [self.bom, self.bom])
        self.assertEqual((rc, pub), (1, ["academico"]))
        self.assertEqual(feitas.count("academico"), 1)

    def test_sessao_expirada_e_desconhecida_nunca_recuperam(self):
        for exc in (cf.SessionExpired("sessao expirada"), RuntimeError("acesso negado"),
                    RuntimeError("rede limpa redirecionado")):
            with env(SIAA_RECUPERACAO="1"):
                _rc, feitas, pub, _s = self.rodar({"academico": [exc], "financeiro": ["ok"]}, [self.bom] * 3)
            self.assertEqual((feitas, pub), (["academico"], []))

    def test_sem_modulos_pedidos_nao_ha_independencia(self):
        with env(SIAA_RECUPERACAO="1"):
            _rc, feitas, pub, _s = self.rodar({"academico": [self.visual(), self.visual()], "financeiro": ["ok"]},
                                              [self.bom, self.bom], modulos=None)
        self.assertEqual((feitas, pub), (["academico", "academico"], []))

    def test_so_sem_login_ligado_registra_mas_nao_segue(self):
        with env(SIAA_COLETA_SEM_LOGIN="1"):
            _rc, feitas, _pub, s = self.rodar({"academico": [self.visual()], "financeiro": ["ok"]}, [self.bom])
        self.assertEqual(feitas, ["academico"])
        self.assertIn("falha_coleta modulo=academico etapa=busca classe=leitura_rede motivo=nome_nao_exato "
                      "portal_autenticado=sim", s)


class SemLoginTest(unittest.TestCase):
    def confirmar(self, portais, erro=None):
        pw = SimpleNamespace(stop=lambda: None)
        fila = iter(portais)
        conectar = (lambda _u: (_ for _ in ()).throw(RuntimeError("aba AVD"))) if erro else (lambda _u: (pw, None))
        with patch.object(cf, "_raise_if_expired"), patch.object(cf, "_arvore_do_menu", lambda _v: None), \
                patch.object(rec, "portal_confirmado", lambda _a: next(fila)):
            return sem_login.confirmar_portal("x", lambda _m: None, 1e12, conectar=conectar, capturar=lambda _p: None,
                                              dormir=lambda _s: None)

    def test_duas_leituras_seguidas(self):
        self.assertTrue(self.confirmar([True, True]))
        self.assertTrue(self.confirmar([False, True, True]))
        self.assertFalse(self.confirmar([True, False, True, False, True]))
        self.assertFalse(self.confirmar([], erro=True))

    def test_cofres_recusam_com_a_trava(self):
        import login_password_store
        import protected_store

        with env(SIAA_PROIBIR_LOGIN="1"):
            for ler in (login_password_store.load_password_utf8, protected_store.load_secret_bytes):
                with self.assertRaises(PermissionError):
                    ler()

    def test_envio_proibido_mesmo_com_a_senha_ja_preenchida(self):
        """O navegador pode trazer a senha preenchida: os cofres não bastam, o envio também para."""
        import re
        from pathlib import Path

        with env(SIAA_PROIBIR_LOGIN="1"):
            with self.assertRaises(RuntimeError):
                sem_login.exigir_envio_permitido()
        with env():
            sem_login.exigir_envio_permitido()
        pontos = 0
        for nome in ("local_microsoft", "login_actions", "resource_connect"):
            linhas = Path(sem_login.__file__).with_name(nome + ".py").read_text(encoding="utf-8").splitlines()
            for i, linha in enumerate(linhas):
                if re.search(r'mark\(f?"intencao credencial', linha):
                    pontos += 1
                    self.assertIn("exigir_envio_permitido()", "\n".join(linhas[max(0, i - 8):i]), f"{nome}:{i + 1}")
        self.assertEqual(pontos, 4)

    def test_coleta_nao_alcanca_o_login(self):
        """Nenhum módulo da coleta importa funções de login (só a ocultação de captura)."""
        import re
        from pathlib import Path

        pasta = Path(sem_login.__file__).parent
        for nome in ("collect_flow", "rede_limpa", "menu_arvore", "recuperacao", "sem_login", "screen_nav"):
            texto = (pasta / f"{nome}.py").read_text(encoding="utf-8")
            for modulo, nomes in re.findall(
                    r"from canvas_remote\.(login_actions|local_microsoft|resource_connect|password_fill|login_gate) "
                    r"import ([^\n]+)", texto):
                self.assertLessEqual(set(re.split(r"[,\s]+", nomes.strip())), {"_ocultar_captura", "CapturaInsegura"},
                                     f"{nome} importa {modulo}")

    def conduzir(self, portal, proibir="1", modulos=("academico",)):
        chamadas, marcas = [], []
        config = SimpleNamespace(erro="", url="", token="")
        with env(SIAA_PROIBIR_LOGIN=proibir), patch.object(prova_sessao, "_preparacao_recusada", return_value=""), \
                patch.object(prova_sessao, "cdp_available", return_value=True), \
                patch.object(sem_login, "confirmar_portal", return_value=portal), \
                patch.object(cf, "run", lambda *a, **k: chamadas.append(k["modulos"]) or 0), \
                patch("canvas_remote.login_actions.execute", side_effect=AssertionError("login chamado")):
            rc = prova_sessao._conduzir_sem_login(config, 480, marcas.append, modulos)
        return rc, chamadas, marcas

    def test_portal_confirmado_coleta_e_nao_chama_login(self):
        self.assertEqual(self.conduzir(True)[:2], (0, [("academico",)]))

    def test_sem_portal_sem_trava_ou_sem_modulos_nao_coleta(self):
        for kw in (dict(portal=False), dict(portal=True, proibir=""), dict(portal=True, modulos=None)):
            rc, chamadas, _m = self.conduzir(**kw)
            self.assertEqual((rc, chamadas), (1, []))


class ContratoTest(unittest.TestCase):
    class Resp:
        def __init__(self, codigo, corpo):
            self.status_code, self._corpo = codigo, corpo

        def json(self):
            return self._corpo

    def api(self, *respostas):
        enviados, fila = [], list(respostas)

        def post(url, json=None, **_k):
            enviados.append(json)
            return self.Resp(*fila.pop(0))
        return renovador.ApiRenovacao("https://x", "t", post), enviados

    def test_sondagem_antiga_nao_muda(self):
        api, enviados = self.api((200, {"acao": "nenhuma"}))
        api.sondar(EID, True)
        self.assertEqual(enviados, [{"executor_id": EID, "trava_livre": True}])

    def test_api_anterior_recusa_o_campo_e_a_sondagem_continua(self):
        api, enviados = self.api((400, {"error": "campo nao permitido"}), (200, {"acao": "nenhuma"}), (200, {"acao": "nenhuma"}))
        self.assertEqual(api.sondar(EID, True, (sem_login.CAPACIDADE,)), {"acao": "nenhuma"})
        api.sondar(EID, True, (sem_login.CAPACIDADE,))
        self.assertEqual(["capacidades" in e for e in enviados], [True, False, False])

    def test_pedido_sem_login_invalido_nunca_vira_execucao_com_login(self):
        ok = {"acao": "renovar", "execucao_id": RN, "modulos": ["academico"]}
        for corpo, cap in (({**ok, "sem_autenticacao": True}, ()), ({**ok, "sem_autenticacao": "sim"}, ("c",)),
                           ({"acao": "renovar", "execucao_id": RN, "sem_autenticacao": True}, ("c",))):
            api, _ = self.api((200, corpo))
            self.assertIsNone(api.sondar(EID, True, cap))

    def resultado(self, *linhas, rc=1):
        return renovador.resultado_da_prova(linhas, rc, modulos=("academico", "financeiro"))

    falha = "falha_coleta modulo=academico etapa=busca classe=leitura_rede motivo=nome_nao_exato portal_autenticado=sim"

    def test_evidencia_so_com_a_opcao_ligada(self):
        linhas = ("login remoto", "login concluido", self.falha)
        with env():
            self.assertNotIn("falha_coleta", self.resultado(*linhas).evidencia)
        with env(SIAA_COLETA_SEM_LOGIN="1"):
            r = self.resultado(*linhas)
        self.assertEqual((r.estado, r.erro, r.evidencia["falha_coleta"]["motivo"]), ("falhou", "coleta_falhou", "nome_nao_exato"))

    def test_exige_login(self):
        with env(SIAA_COLETA_SEM_LOGIN="1"):
            r = self.resultado("t=3.0s parado exige login")
        self.assertEqual((r.estado, r.erro, r.login, r.credenciais_enviadas), ("falhou", "preparacao_recusada", "nao_executado", False))
        self.assertEqual(r.evidencia["falha_coleta"]["classe"], "exige_login")

    def test_api_anterior_recebe_o_relato_sem_o_campo_novo(self):
        api, enviados = self.api((400, {"error": "evidencia: campo nao permitido"}), (200, {}))
        ev = {"credencial_na_etapa": "nao", "etapa": "desconhecida", "falha_coleta": {"x": 1}}
        self.assertEqual(api.concluir(RN, {"estado": "falhou", "evidencia": ev}), "ok")
        self.assertEqual(enviados[1]["evidencia"], {"credencial_na_etapa": "nao", "etapa": "desconhecida"})

    def test_comando(self):
        self.assertNotIn("--sem-login", renovador.comando_prova(("academico",)))
        argv = renovador.comando_prova(("academico",), True)[3:]
        self.assertEqual(prova_sessao.argumentos_prova(argv)[0], 480)
        self.assertEqual(prova_sessao.modulos_da_prova(argv), ("academico",))


if __name__ == "__main__":
    unittest.main()
