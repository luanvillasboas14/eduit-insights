"""Exportação de diagnóstico (GET /conexao/diagnostico): período, auth, lista branca e limites.

Tudo offline: diretório temporário, relógio injetado, arquivos com valores
fictícios "sensíveis" plantados para provar que nada deles sai. Nenhuma
requisição ao SIAA (Session.get/post/request falham se chamados).
"""

from __future__ import annotations

import json
import os
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import requests

from src import conexao, diagnostico, renovacao, session_store
from tests.test_renovacao import EXECUTOR, PEDIDO, T0, _Base

iso = conexao.iso

CHAVES = {"formato", "versao_formato", "exportado_em", "periodo", "agenda", "intervalos", "worker",
          "pausa_manual", "disponibilidade", "modulos", "renovacao", "sondas", "renovacoes", "limites",
          "versoes", "publicacoes", "quedas"}
CHAVES_RENOVACAO = {"criada_em", "inicio", "fim", "tipo", "estado", "gatilho", "duracao_ms", "login", "modulos",
                    "erro", "janela_fechou_durante", "modulos_solicitados", "resultado"}
CHAVES_RENOVACAO_MOD = {"coleta", "http", "publicacao", "vinculo", "sessao_validada", "situacao", "motivo_situacao"}
CHAVES_MOD_ESTADO = {"tentativas_automaticas", "bloqueado", "bloqueio_motivo", "resolvido", "resolvido_em",
                     "liberado_em", "reexpirado_em"}

# Valores fictícios que nunca podem aparecer na exportação.
SEGREDOS = (
    "jsid-ficticio-renov", "ts-ficticio-renov", "COOKIE-SECRETO-XYZ", "VIEWSTATE-SECRETO", "token-secreto-abc",
    "RGM-998877", "Aluno Ficticio da Silva", "texto livre da pausa secreto", "linha de log bruta secreta",
    "Bearer zzz", EXECUTOR, PEDIDO, "e" * 32,
)


class _Diag(_Base):
    def setUp(self) -> None:
        super().setUp()
        self._p_agora = patch.object(conexao, "agora_utc", self.relogio)
        self._p_agora.start()

        def proibido(*a, **kw):
            raise AssertionError("o diagnóstico não pode tocar o SIAA")

        self._p_http = [patch.object(requests.Session, nome, proibido) for nome in ("get", "post", "request")]
        for p in self._p_http:
            p.start()

    def tearDown(self) -> None:
        for p in self._p_http:
            p.stop()
        self._p_agora.stop()
        super().tearDown()

    def get(self, query: str = "", headers: dict | None = None):
        return self.client.get("/conexao/diagnostico" + query, headers=self.h() if headers is None else headers)

    def eventos_brutos(self, linhas: list[dict]) -> None:
        with conexao.eventos_path().open("a", encoding="utf-8") as fh:
            for linha in linhas:
                fh.write(json.dumps(linha) + "\n")

    def evento(self, em, modulo="academico", **extra) -> dict:
        return {"em": iso(em, ms=True), "modulo": modulo, "classe": "disponivel", "motivo": "get_ok",
                "etapa": "get", "modo": "get", "status_http": 200, "duracao_ms": 10, "origem": "agendada", **extra}


class PeriodoTest(_Diag):
    def test_auth(self) -> None:
        self.assertEqual(self.get(headers={}).status_code, 401)
        self.assertEqual(self.get(headers={"Authorization": "Bearer outro"}).status_code, 401)
        self.assertEqual(self.get().status_code, 200)

    def test_padrao_24h_e_limites(self) -> None:
        corpo = self.get().get_json()
        self.assertEqual(corpo["periodo"], {"desde": iso(T0 - timedelta(hours=24)), "ate": iso(T0)})
        self.assertEqual((corpo["formato"], corpo["versao_formato"], corpo["exportado_em"]),
                         ("conexao-siaa-diagnostico", 2, iso(T0)))
        sete = self.get(f"?desde={iso(T0 - timedelta(days=7))}&ate={iso(T0)}")
        self.assertEqual(sete.status_code, 200)
        so_desde = self.get(f"?desde={iso(T0 - timedelta(hours=6))}").get_json()["periodo"]
        self.assertEqual(so_desde, {"desde": iso(T0 - timedelta(hours=6)), "ate": iso(T0)})

    def test_400(self) -> None:
        casos = {
            "desde_invalido": "?desde=ontem",
            "sem_fuso": "?desde=2026-11-16T10:00:00",
            "ate_invalido": "?ate=2026-13-40T00:00:00Z",
            "desde_igual_ate": f"?desde={iso(T0)}&ate={iso(T0)}",
            "desde_depois": f"?desde={iso(T0)}&ate={iso(T0 - timedelta(hours=1))}",
            "mais_de_7_dias": f"?desde={iso(T0 - timedelta(days=7, seconds=1))}&ate={iso(T0)}",
        }
        for nome, q in casos.items():
            with self.subTest(nome):
                r = self.get(q)
                self.assertEqual(r.status_code, 400)
                self.assertRegex(r.get_json()["error"], r"^[a-z_]+: ")

    def test_filtra_periodo_e_trunca(self) -> None:
        dentro = [T0 - timedelta(hours=h) for h in (5, 4, 3, 2, 1)]
        self.eventos_brutos([self.evento(T0 - timedelta(hours=30))] + [self.evento(t) for t in dentro])
        corpo = self.get().get_json()
        self.assertEqual([e["em"] for e in corpo["sondas"]], [iso(t, ms=True) for t in dentro])
        self.assertFalse(corpo["limites"]["truncado"])
        self.assertEqual((corpo["limites"]["max_sondas"], corpo["limites"]["max_renovacoes"]), (5000, 500))
        with patch.object(diagnostico, "MAX_SONDAS", 3):
            corpo = self.get().get_json()
        self.assertEqual([e["em"] for e in corpo["sondas"]], [iso(t, ms=True) for t in dentro[-3:]])
        self.assertTrue(corpo["limites"]["truncado"])

    def test_trunca_renovacoes(self) -> None:
        linhas = []
        for i in range(4):
            ex = renovacao._nova_execucao("manual", ["academico"], "manual", T0 - timedelta(hours=i + 1), None)
            linhas.append({**renovacao.execucao_publica(ex), "registrado_em": iso(T0, ms=True)})
        renovacao.execucoes_path().write_text("".join(json.dumps(x) + "\n" for x in linhas), encoding="utf-8")
        self.assertEqual(len(self.get().get_json()["renovacoes"]), 4)
        with patch.object(diagnostico, "MAX_RENOVACOES", 2):
            corpo = self.get().get_json()
        self.assertEqual([r["criada_em"] for r in corpo["renovacoes"]],
                         [iso(T0 - timedelta(hours=2), ms=True), iso(T0 - timedelta(hours=1), ms=True)])
        self.assertTrue(corpo["limites"]["truncado"])


class ListaBrancaTest(_Diag):
    def plantar(self) -> None:
        """Estado realista (renovação com executor e pedido) + lixo sensível em todos os arquivos."""
        self.ativar()
        self.expira("financeiro", em=T0 - timedelta(minutes=10))
        r = self.sondar(T0 - timedelta(minutes=9))
        renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, T0 - timedelta(minutes=8))
        self.concluir(r["execucao_id"], "falhou", T0 - timedelta(minutes=7), login="falhou", pub="nao_executada",
                      erro="conta_divergente")
        self.ids = [r["execucao_id"]]
        ep = renovacao.status(T0 - timedelta(minutes=6))["episodio"]
        self.ids.append(ep["id"])
        _http, corpo = renovacao.solicitar({"pedido_id": PEDIDO, "confirmacao": "substituir_sessoes"},
                                          T0 - timedelta(minutes=5))
        self.ids.append(corpo["execucao"]["id"])
        # Status interno com campos extras sensíveis (hash, publicação, cookie).
        bruto = conexao.ler_status()
        bruto["worker"]["cookie"] = "COOKIE-SECRETO-XYZ"
        bruto["worker"]["agendamento"] = {"proxima_execucao": iso(T0 + timedelta(minutes=3), ms=True),
                                          "intervalo_sorteado_s": 412, "modo": "aleatorio",
                                          "base": iso(T0 - timedelta(seconds=232), ms=True), "config_versao": 1}
        bruto["worker"].update({"intervalo_modo": "aleatorio", "intervalo_min_s": 300, "intervalo_max_s": 480,
                                "intervalo_fixo_s": 180})
        for m in session_store.VALID_MODULES:
            bruto["modulos"][m]["publicacao_id"] = "e" * 32
            bruto["modulos"][m]["ultimo_resultado"]["view_state"] = "VIEWSTATE-SECRETO"
            bruto["modulos"][m]["ultimo_resultado"]["rgm"] = "RGM-998877"
        bruto["log"] = "linha de log bruta secreta"
        conexao.gravar_status(bruto)
        self.hashes = [s["hash_versao"] for s in bruto["sondas"].values()]
        # Eventos com campos extras e motivo com texto livre.
        self.eventos_brutos([
            self.evento(T0 - timedelta(minutes=2), cookie="JSESSIONID=COOKIE-SECRETO-XYZ", rgm="RGM-998877",
                        aluno="Aluno Ficticio da Silva", token="token-secreto-abc"),
            self.evento(T0 - timedelta(minutes=1), modulo="financeiro", motivo="Aluno Ficticio da Silva",
                        etapa="Bearer zzz"),
        ])
        # Pausa com texto livre; agenda aleatória.
        conexao.salvar_pausa({"ativa": True, "motivo": "texto livre da pausa secreto", "versao": 0},
                             agora=T0 - timedelta(minutes=1))
        conexao.salvar_agenda({"ativa": False, "versao": 0, "intervalo_modo": "aleatorio",
                               "intervalo_min_min": 5, "intervalo_max_min": 8})
        # Execução registrada com campos internos e extras.
        with renovacao.execucoes_path().open("a", encoding="utf-8") as fh:
            ex = renovacao._nova_execucao("manual", ["academico"], "manual", T0 - timedelta(minutes=3), "ep-" + "a" * 16)
            ex = {**renovacao.execucao_publica(ex), "relato_tardio": "COOKIE-SECRETO-XYZ",
                  "registrado_em": iso(T0, ms=True)}
            fh.write(json.dumps(ex) + "\n")
        self.ids.append(ex["id"])
        # Arquivos de log/histórico do keepalive (nunca lidos pela exportação).
        (Path(session_store.COOKIES_DIR) / "keepalive_history.tsv").write_text(
            "ts\tmodule\n2026-11-16T14:00:00Z\tlinha de log bruta secreta\n", encoding="utf-8")
        (Path(session_store.COOKIES_DIR) / "keepalive_status.txt").write_text(
            "linha de log bruta secreta\n", encoding="utf-8")

    def test_sem_segredos_e_forma_estrita(self) -> None:
        self.plantar()
        antes = {p.name: p.read_bytes() for p in Path(session_store.COOKIES_DIR).iterdir() if p.is_file()}
        r = self.get(f"?desde={iso(T0 - timedelta(days=1))}")
        self.assertEqual(r.status_code, 200)
        texto = r.get_data(as_text=True)
        for valor in SEGREDOS + tuple(self.ids) + tuple(self.hashes):
            self.assertNotIn(valor, texto)
        for proibido in ("JSESSIONID", "hash", "sondas\":{", "publicacao_id", "executor", "pedido", "episodio_id",
                         "\"id\"", "relato_tardio", "view_state", "rgm", "cookie", "token", "\"base\"",
                         "config_versao", "rn-", "ep-", "_atribuida_em", "_heartbeat_em", "motivo\":\"texto"):
            self.assertNotIn(proibido, texto)
        corpo = r.get_json()
        self.assertEqual(set(corpo), CHAVES)
        self.assertEqual(set(corpo["worker"]), {"visto_em", "iniciado_em", "modo"})
        self.assertEqual(corpo["pausa_manual"], {"ativa": True, "desde": iso(T0 - timedelta(minutes=1), ms=True)})
        self.assertEqual(set(corpo["disponibilidade"]), {"estado", "motivo"})
        self.assertEqual(corpo["intervalos"], {"modo": "aleatorio", "fixo_s": 180, "min_s": 300, "max_s": 480,
                                               "sorteado_s": 412, "proxima_execucao": None})  # pausa: null
        self.assertEqual((corpo["agenda"]["intervalo_modo"], corpo["agenda"]["intervalo_max_min"]), ("aleatorio", 8))
        for m in session_store.VALID_MODULES:
            self.assertEqual(set(corpo["modulos"][m]), {"estado", "ultima_confirmacao", "ultima_verificacao",
                                                        "proxima_execucao", "modo_usado", "precisa_renovacao",
                                                        "ultimo_resultado"})
            self.assertEqual(set(corpo["modulos"][m]["ultimo_resultado"]),
                             set(conexao._CAMPOS_EVENTO) - {"modulo"})
        self.assertTrue(all(set(e) == set(conexao._CAMPOS_EVENTO) for e in corpo["sondas"]))
        self.assertEqual(corpo["sondas"][-1]["motivo"], "outro")  # texto livre não passa
        ren = corpo["renovacao"]
        self.assertEqual(set(ren), {"config", "estado", "motivo_estado", "ultima_renovacao_ok", "episodio",
                                    "episodio_anterior", "orcamento", "elegibilidade", "coletor_remoto"})
        self.assertEqual(set(ren["config"]), {"ativa", "suspensa", "versao", "atualizada_em"})
        self.assertEqual(set(ren["episodio"]), {"desde", "idade_s", "modulos", "motivo", "tentativas_automaticas",
                                                "bloqueado", "bloqueio_motivo", "modulos_estado"})
        self.assertEqual(set(ren["coletor_remoto"]), {"visto_em", "visto_ha_s", "trava_livre", "execucao_em_andamento"})
        self.assertTrue(ren["episodio"]["modulos_estado"])
        for d in ren["episodio"]["modulos_estado"].values():
            self.assertEqual(set(d), CHAVES_MOD_ESTADO)
        self.assertGreaterEqual(len(corpo["renovacoes"]), 3)
        for ex in corpo["renovacoes"]:
            self.assertEqual(set(ex), CHAVES_RENOVACAO)
            self.assertEqual(set(ex["gatilho"]), {"motivo", "modulos"})
            for d in ex["modulos"].values():
                self.assertEqual(set(d), CHAVES_RENOVACAO_MOD)
        estados = [ex["estado"] for ex in corpo["renovacoes"]]
        self.assertIn("falhou", estados)
        # Só leitura: nenhum arquivo criado ou alterado.
        depois = {p.name: p.read_bytes() for p in Path(session_store.COOKIES_DIR).iterdir() if p.is_file()}
        self.assertEqual(antes, depois)

    def test_sem_arquivos(self) -> None:
        for p in Path(session_store.COOKIES_DIR).iterdir():
            if p.is_file():
                os.unlink(p)
        corpo = self.get().get_json()
        self.assertEqual((corpo["sondas"], corpo["renovacoes"]), ([], []))
        self.assertEqual(corpo["intervalos"]["modo"], "fixo")
        self.assertEqual(corpo["renovacao"]["config"],
                         {"ativa": False, "suspensa": False, "versao": 0, "atualizada_em": None})
        self.assertEqual({m["estado"] for k, m in corpo["modulos"].items() if k != "inscricoes"}, {"sem_dados"})
        self.assertEqual(sorted(p.name for p in Path(session_store.COOKIES_DIR).iterdir()
                                if not p.name.startswith(".")), [])


if __name__ == "__main__":
    import unittest

    unittest.main()


class SeletivaTest(_Diag):
    def test_campos_da_seletiva_na_exportacao(self) -> None:
        self.ativar()
        ex = renovacao._nova_execucao("automatica", ["academico", "financeiro"], "sessao_expirada",
                                      T0 - timedelta(minutes=3), "ep-" + "b" * 16)
        ex.update({"estado": "falhou", "erro": "coleta_falhou", "fim": iso(T0 - timedelta(minutes=2), ms=True)})
        ex["modulos"]["academico"].update({"coleta": "falhou", "http": 302, "publicacao": "nao_executada"})
        with renovacao.execucoes_path().open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(renovacao.execucao_publica(ex)) + "\n")
        corpo = self.get(f"?desde={iso(T0 - timedelta(days=1))}").get_json()
        item = corpo["renovacoes"][-1]
        self.assertEqual(item["modulos_solicitados"], ["academico", "financeiro"])
        self.assertEqual(item["resultado"], "falha")
        self.assertEqual((item["modulos"]["academico"]["situacao"], item["modulos"]["academico"]["motivo_situacao"]),
                         ("falhou", None))
        self.assertEqual((item["modulos"]["financeiro"]["situacao"], item["modulos"]["financeiro"]["motivo_situacao"]),
                         ("nao_executado", "falha_anterior"))

    def test_execucao_antiga_sem_campos_novos(self) -> None:
        ex = renovacao._nova_execucao("manual", ["academico"], "manual", T0 - timedelta(minutes=3), None)
        for k in ("modulos_solicitados", "resultado"):
            ex.pop(k, None)
        with renovacao.execucoes_path().open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(ex) + "\n")
        item = self.get(f"?desde={iso(T0 - timedelta(days=1))}").get_json()["renovacoes"][-1]
        self.assertEqual(set(item), CHAVES_RENOVACAO)
        self.assertEqual(item["modulos_solicitados"], ["academico", "financeiro"])  # versão anterior: os dois
