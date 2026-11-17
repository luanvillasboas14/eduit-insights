"""Agenda e pausa manual da conexão SIAA: janelas, validação, versão e rotas.

Tudo offline, em diretório temporário, com dados fictícios.
"""

from __future__ import annotations

import os
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src import conexao, session_store
from src.session_service import app

_TOKEN = "segredo-teste-agenda"


def sp(ano, mes, dia, hora, minuto=0) -> datetime:
    """Horário de São Paulo (UTC-3, sem horário de verão) -> UTC."""
    return datetime(ano, mes, dia, hora, minuto, tzinfo=timezone(timedelta(hours=-3))).astimezone(timezone.utc)


# 2026-11-16 é segunda-feira; 2026-11-15, domingo.
SEG, TER, SEX, SAB, DOM = 16, 17, 20, 21, 15


def agenda(dias, inicio, fim, ativa=True, intervalo_s=None) -> dict:
    a = conexao.agenda_padrao()
    a.update({"ativa": ativa, "dias": dias, "inicio": inicio, "fim": fim, "intervalo_s": intervalo_s})
    return a


class _Dir(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self._old_dir = session_store.COOKIES_DIR
        self._old_files = dict(session_store.COOKIE_FILES)
        session_store.COOKIES_DIR = root
        session_store.COOKIE_FILES = {"academico": root / "academico.txt", "financeiro": root / "financeiro.txt"}
        self._env = {k: os.environ.get(k) for k in ("SIAA_SESSION_TOKEN", "SIAA_SESSION_ALLOW_UNAUTHENTICATED")}
        os.environ["SIAA_SESSION_TOKEN"] = _TOKEN
        os.environ.pop("SIAA_SESSION_ALLOW_UNAUTHENTICATED", None)
        self.client = app.test_client()

    def tearDown(self) -> None:
        session_store.COOKIES_DIR = self._old_dir
        session_store.COOKIE_FILES = self._old_files
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def auth(self) -> dict:
        return {"Authorization": f"Bearer {_TOKEN}"}


class JanelaTest(unittest.TestCase):
    def test_datas_de_referencia(self) -> None:
        self.assertEqual(sp(2026, 11, SEG, 12).astimezone(conexao.FUSO).weekday(), 0)
        self.assertEqual(sp(2026, 11, DOM, 12).astimezone(conexao.FUSO).weekday(), 6)

    def test_inativa_sempre_aberta_sem_mudanca(self) -> None:
        a = conexao.agenda_padrao()
        self.assertTrue(conexao.janela_aberta(a, sp(2026, 11, SEG, 3)))
        self.assertIsNone(conexao.proxima_mudanca(a, sp(2026, 11, SEG, 3)))

    def test_dias_e_limites(self) -> None:
        a = agenda([0, 1, 2, 3, 4], "07:00", "22:00")
        casos = [
            (sp(2026, 11, SEG, 6, 59), False),
            (sp(2026, 11, SEG, 7, 0), True),   # início inclusivo
            (sp(2026, 11, SEG, 21, 59), True),
            (sp(2026, 11, SEG, 22, 0), False),  # fim exclusivo (virada do dia)
            (sp(2026, 11, SAB, 12, 0), False),  # sábado fora dos dias
            (sp(2026, 11, DOM, 12, 0), False),
        ]
        for momento, esperado in casos:
            with self.subTest(momento=momento):
                self.assertEqual(conexao.janela_aberta(a, momento), esperado)

    def test_janela_que_atravessa_meia_noite_vale_o_dia_do_inicio(self) -> None:
        a = agenda([0], "22:00", "06:00")  # segunda 22:00 até terça 06:00
        casos = [
            (sp(2026, 11, SEG, 1, 0), False),   # madrugada de segunda é do domingo (fora)
            (sp(2026, 11, SEG, 21, 59), False),
            (sp(2026, 11, SEG, 22, 0), True),
            (sp(2026, 11, SEG, 23, 59), True),
            (sp(2026, 11, TER, 0, 0), True),
            (sp(2026, 11, TER, 5, 59), True),
            (sp(2026, 11, TER, 6, 0), False),
            (sp(2026, 11, TER, 22, 30), False),  # terça não está nos dias
        ]
        for momento, esperado in casos:
            with self.subTest(momento=momento):
                self.assertEqual(conexao.janela_aberta(a, momento), esperado)

    def test_domingo_para_segunda(self) -> None:
        a = agenda([6], "22:00", "06:00")
        self.assertTrue(conexao.janela_aberta(a, sp(2026, 11, DOM, 23, 0)))
        self.assertTrue(conexao.janela_aberta(a, sp(2026, 11, SEG, 5, 0)))
        self.assertFalse(conexao.janela_aberta(a, sp(2026, 11, SEG, 6, 0)))
        self.assertEqual(conexao.proxima_mudanca(a, sp(2026, 11, DOM, 23, 0)), sp(2026, 11, SEG, 6, 0))
        # Depois de segunda 06:00, a próxima abertura é o domingo seguinte.
        self.assertEqual(conexao.proxima_mudanca(a, sp(2026, 11, SEG, 7, 0)), sp(2026, 11, 22, 22, 0))

    def test_proxima_mudanca(self) -> None:
        a = agenda([0, 1, 2, 3, 4], "07:00", "22:00")
        self.assertEqual(conexao.proxima_mudanca(a, sp(2026, 11, SEG, 6, 0)), sp(2026, 11, SEG, 7, 0))
        self.assertEqual(conexao.proxima_mudanca(a, sp(2026, 11, SEG, 12, 0)), sp(2026, 11, SEG, 22, 0))
        # Sexta 22:00 fecha; próxima abertura na segunda.
        self.assertEqual(conexao.proxima_mudanca(a, sp(2026, 11, SEX, 22, 0)), sp(2026, 11, 23, 7, 0))
        # Um único dia, logo após a janela: acha a de 7 dias depois.
        b = agenda([0], "07:00", "08:00")
        self.assertEqual(conexao.proxima_mudanca(b, sp(2026, 11, SEG, 8, 0)), sp(2026, 11, 23, 7, 0))


class AgendaArquivoTest(_Dir):
    def test_padrao_sem_arquivo(self) -> None:
        a, ilegivel = conexao.ler_agenda()
        self.assertFalse(ilegivel)
        self.assertEqual(
            (a["ativa"], a["dias"], a["inicio"], a["fim"], a["intervalo_s"], a["versao"]),
            (False, [], None, None, None, 0),
        )

    def test_validacao(self) -> None:
        base = {"ativa": True, "dias": [0], "inicio": "07:00", "fim": "22:00", "intervalo_s": None, "versao": 0}
        invalidos = {
            "ativa": {**base, "ativa": "sim"},
            "dias_fora": {**base, "dias": [7]},
            "dias_negativo": {**base, "dias": [-1]},
            "dias_repetidos": {**base, "dias": [1, 1]},
            "dias_bool": {**base, "dias": [True]},
            "dias_vazio_ativa": {**base, "dias": []},
            "hhmm": {**base, "inicio": "24:00"},
            "hhmm_formato": {**base, "fim": "7:00"},
            "iguais": {**base, "fim": "07:00"},
            "sem_inicio": {**base, "inicio": None},
            "intervalo_baixo": {**base, "intervalo_s": 59},
            "intervalo_alto": {**base, "intervalo_s": 1801},
            "intervalo_texto": {**base, "intervalo_s": "180"},
            "sem_versao": {k: v for k, v in base.items() if k != "versao"},
        }
        for nome, corpo in invalidos.items():
            with self.subTest(nome):
                with self.assertRaises(conexao.EntradaInvalida) as ctx:
                    conexao.salvar_agenda(corpo)
                self.assertRegex(str(ctx.exception), r"^[a-z_]+: .+")
        # Limites válidos e inativa sem dias.
        conexao.salvar_agenda({**base, "intervalo_s": 60, "inicio": "00:00", "fim": "23:59"})
        conexao.salvar_agenda({"ativa": False, "dias": [], "inicio": None, "fim": None, "intervalo_s": 1800, "versao": 1})
        self.assertEqual(conexao.ler_agenda()[0]["versao"], 2)

    def test_versao_e_conflito(self) -> None:
        corpo = {"ativa": True, "dias": [2, 0], "inicio": "07:00", "fim": "22:00", "intervalo_s": 120, "versao": 0}
        nova = conexao.salvar_agenda(corpo, agora=sp(2026, 11, SEG, 9))
        self.assertEqual((nova["versao"], nova["dias"], nova["atualizada_em"]), (1, [0, 2], "2026-11-16T12:00:00Z"))
        with self.assertRaises(conexao.ConflitoVersao) as ctx:
            conexao.salvar_agenda(corpo)
        self.assertEqual(ctx.exception.atual, 1)
        self.assertEqual(conexao.ler_agenda()[0]["versao"], 1)

    def test_arquivo_corrompido(self) -> None:
        for conteudo in ("{nao json", '{"ativa": "x", "versao": 1}', "[]", '{"ativa": true, "dias": [0], "versao": 3}'):
            with self.subTest(conteudo=conteudo):
                conexao.agenda_path().write_text(conteudo, encoding="utf-8")
                a, ilegivel = conexao.ler_agenda()
                self.assertTrue(ilegivel)
                self.assertFalse(a["ativa"])
                self.assertTrue(conexao.janela_aberta(a, sp(2026, 11, SEG, 3)))
        # Gravar repara o arquivo (qualquer versão é aceita quando ilegível).
        nova = conexao.salvar_agenda({"ativa": False, "versao": 7})
        self.assertEqual(nova["versao"], 8)
        self.assertEqual(conexao.ler_agenda(), (nova, False))

    def test_escrita_concorrente_com_threads(self) -> None:
        sucessos, conflitos = [], []

        def gravar(i):
            try:
                sucessos.append(conexao.salvar_agenda(
                    {"ativa": True, "dias": [i % 7], "inicio": "07:00", "fim": "08:00", "versao": 0}
                ))
            except conexao.ConflitoVersao:
                conflitos.append(i)

        threads = [threading.Thread(target=gravar, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual((len(sucessos), len(conflitos)), (1, 7))
        self.assertEqual(conexao.ler_agenda()[0], sucessos[0])
        self.assertEqual([p.name for p in Path(session_store.COOKIES_DIR).glob("*.tmp")], [])


class PausaArquivoTest(_Dir):
    def test_pausa_versao_desde_e_motivo(self) -> None:
        p = conexao.salvar_pausa({"ativa": True, "motivo": "manutencao\x00 do SIAA", "versao": 0}, agora=sp(2026, 11, SEG, 9))
        self.assertEqual(p, {"ativa": True, "desde": "2026-11-16T12:00:00Z", "motivo": "manutencao do SIAA", "versao": 1})
        p2 = conexao.salvar_pausa({"ativa": True, "versao": 1}, agora=sp(2026, 11, SEG, 10))
        self.assertEqual(p2["desde"], "2026-11-16T12:00:00Z")  # continua pausada desde o início
        with self.assertRaises(conexao.ConflitoVersao):
            conexao.salvar_pausa({"ativa": False, "versao": 1})
        p3 = conexao.salvar_pausa({"ativa": False, "versao": 2})
        self.assertEqual(p3, {"ativa": False, "desde": None, "motivo": None, "versao": 3})
        for corpo in ({"ativa": 1, "versao": 3}, {"ativa": True, "motivo": "x" * 201, "versao": 3}, {"ativa": True}):
            with self.assertRaises(conexao.EntradaInvalida):
                conexao.salvar_pausa(corpo)

    def test_pausa_corrompida_nao_pausa(self) -> None:
        conexao.pausa_path().write_text("{", encoding="utf-8")
        p, ilegivel = conexao.ler_pausa()
        self.assertTrue(ilegivel)
        self.assertFalse(p["ativa"])


class RotasAgendaTest(_Dir):
    def test_token_obrigatorio(self) -> None:
        for metodo, rota in (("get", "/conexao/status"), ("get", "/conexao/historico"), ("get", "/conexao/agenda"),
                             ("put", "/conexao/agenda"), ("post", "/conexao/pausa-manual")):
            with self.subTest(rota=rota, metodo=metodo):
                self.assertEqual(getattr(self.client, metodo)(rota, json={}).status_code, 401)
                errado = getattr(self.client, metodo)(rota, json={}, headers={"Authorization": "Bearer outro"})
                self.assertEqual(errado.status_code, 401)

    def test_get_put_e_409(self) -> None:
        r = self.client.get("/conexao/agenda", headers=self.auth())
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json(), {"agenda": {
            "ativa": False, "dias": [], "inicio": None, "fim": None, "fuso": "America/Sao_Paulo",
            "intervalo_s": None, "intervalo_modo": "fixo", "intervalo_min_min": None, "intervalo_max_min": None,
            "versao": 0, "atualizada_em": None,
        }})
        corpo = {"ativa": True, "dias": [0, 1, 2, 3, 4], "inicio": "07:00", "fim": "22:00", "intervalo_s": None, "versao": 0}
        ok = self.client.put("/conexao/agenda", json=corpo, headers=self.auth())
        self.assertEqual(ok.status_code, 200)
        agenda_nova = ok.get_json()["agenda"]
        self.assertEqual(agenda_nova["versao"], 1)
        self.assertIn("aberta_agora", agenda_nova)
        self.assertIn("proxima_mudanca", agenda_nova)
        conflito = self.client.put("/conexao/agenda", json=corpo, headers=self.auth())
        self.assertEqual((conflito.status_code, conflito.get_json()), (409, {"error": "versao", "atual": 1}))
        ruim = self.client.put("/conexao/agenda", json={**corpo, "versao": 1, "dias": [9]}, headers=self.auth())
        self.assertEqual(ruim.status_code, 400)
        self.assertTrue(ruim.get_json()["error"].startswith("dias: "))
        nao_json = self.client.put("/conexao/agenda", data="x", headers=self.auth())
        self.assertEqual(nao_json.status_code, 400)

    def test_dois_put_com_a_mesma_versao_em_threads(self) -> None:
        corpo = {"ativa": True, "dias": [1], "inicio": "07:00", "fim": "22:00", "versao": 0}
        codigos = []

        def put():
            codigos.append(app.test_client().put("/conexao/agenda", json=corpo, headers=self.auth()).status_code)

        threads = [threading.Thread(target=put) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(codigos), [200, 409])

    def test_pausa_manual_rota(self) -> None:
        r = self.client.post("/conexao/pausa-manual", json={"ativa": True, "motivo": "teste", "versao": 0}, headers=self.auth())
        self.assertEqual(r.status_code, 200)
        corpo = r.get_json()["pausa_manual"]
        self.assertEqual((corpo["ativa"], corpo["motivo"], corpo["versao"]), (True, "teste", 1))
        conflito = self.client.post("/conexao/pausa-manual", json={"ativa": False, "versao": 0}, headers=self.auth())
        self.assertEqual((conflito.status_code, conflito.get_json()), (409, {"error": "versao", "atual": 1}))
        ruim = self.client.post("/conexao/pausa-manual", json={"ativa": False}, headers=self.auth())
        self.assertEqual(ruim.status_code, 400)
        # Pausa manual não muda /availability.
        self.assertEqual(self.client.get("/availability", headers=self.auth()).get_json()["estado"], "disponivel")


if __name__ == "__main__":
    unittest.main()
