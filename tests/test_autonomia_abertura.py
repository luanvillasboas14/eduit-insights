"""Doze situações da abertura (07:30 às 08:30) com a API real, keepalive e executor simulados. Offline.

O relógio anda de 30 em 30 s até 09:00 e de 6 em 6 min depois. O keepalive simulado sonda a cada 6 min e respeita o espaçamento real
(``espacamento_pings``). O executor simulado sonda a cada 30 s e devolve o resultado de cada cenário.
``python -m tests.test_autonomia_abertura`` imprime as linhas do tempo.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from src import conexao, espacamento_pings, renovacao, session_store
from tests.test_renovacao import EXECUTOR, _Base
from tests.test_renovacao_repeticao import _C302, _OK, _mods

iso = conexao.iso
AC, FI = "academico", "financeiro"
AMBOS = (AC, FI)
FALHOU = {"coleta": "falhou"}
INCERTA = {"coleta": "ok", "http": 200, "publicacao": "incerto"}
HOJE = {"SIAA_RENOVACAO_REPETICAO": "1", "SIAA_KEEPALIVE_ESPACAMENTO": "1"}
PROPOSTA = {**HOJE, "SIAA_RENOVACAO_ABERTURA": "1", "SIAA_RENOVACAO_REPETICAO_TECNICA": "1",
            "SIAA_RENOVACAO_PRIORIDADE_ACADEMICO": "1"}
NOMES = sorted(set(PROPOSTA))
EV_NAO = {"credencial_na_etapa": "nao", "etapa": "login_remoto"}
EV_SIM = {"credencial_na_etapa": "sim", "etapa": "login_remoto"}


def L(dia: int, h: int, m: int = 0) -> datetime:
    return datetime(2026, 11, dia, h, m, tzinfo=timezone.utc) + timedelta(hours=3)


def ok(dur=440, cred=True):
    return lambda sol: (dur, {"estado": "concluida", "login": "ok", "credenciais_enviadas": cred,
                              "modulos": _mods(sol, **{m: _OK for m in sol})})


def falha(dur, erro, login="ok", cred=True, ev=None, **mods):
    def montar(sol):
        corpo = {"estado": "falhou", "login": login, "erro": erro, "credenciais_enviadas": cred,
                 "modulos": _mods(sol, **{m: d for m, d in mods.items() if m in sol})}
        if ev:
            corpo["evidencia"] = ev
        return dur, corpo
    return montar


TECNICA = falha(239, "coleta_falhou", academico=FALHOU)
F302 = falha(120, "coleta_falhou", cred=False, academico=_C302)
# nome: (módulos expirados às 07:30, falha das 20:00 da véspera, resultados em ordem, executor volta às)
CENARIOS = {
    "01_dois_expirados": (AMBOS, None, [ok()], None),
    "02_so_academico": ((AC,), None, [ok(241)], None),
    "03_so_financeiro": ((FI,), None, [ok(241)], None),
    "04_bloqueio_da_vespera": (AMBOS, TECNICA, [ok()], None),
    "05_portal_autenticado_302": (AMBOS, None, [F302, F302, ok()], None),
    "06_ocr_depois_do_login": (AMBOS, None, [TECNICA, ok()], None),
    "06b_ocr_falha_duas_vezes": (AMBOS, None, [TECNICA, TECNICA, ok()], None),
    "07_financeiro_falha_depois": (AMBOS, None, [falha(333, "coleta_falhou", academico=_OK, financeiro=FALHOU),
                                                 ok(241)], None),
    "08_edge_em_branco": (AMBOS, None, [falha(44, "tela_desconhecida", "falhou", ev=EV_NAO), ok()], None),
    "09_executor_fora_ate_0750": (AMBOS, None, [ok()], (7, 50)),
    "10_siaa_indisponivel": (AMBOS, None, [falha(206, "coleta_falhou", cred=False, academico=FALHOU)] * 3, None),
    "11_credencial_rejeitada": (AMBOS, None, [falha(60, "credencial_rejeitada", "falhou", ev=EV_SIM), ok()], None),
    "12_resultado_incerto": (AMBOS, None, [falha(300, "publicacao_incerta", academico=INCERTA), ok()], None),
}


class AberturaTest(_Base):
    POLITICA = True

    def setUp(self) -> None:
        self._antes = {k: os.environ.get(k) for k in NOMES}
        super().setUp()

    def tearDown(self) -> None:
        super().tearDown()
        for k, v in self._antes.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def manha(self, nome: str, flags: dict, dia: int = 17, ate: tuple = (8, 31), novo: bool = True) -> dict:
        expirados, vespera, resultados, volta = CENARIOS[nome]
        for k in NOMES:
            os.environ.pop(k, None)
        os.environ.update(flags)
        if novo:
            self._novo_dir()
            conexao.salvar_agenda({"ativa": True, "dias": [0, 1, 2, 3, 4, 5], "inicio": "07:30", "fim": "23:51",
                                   "intervalo_s": 300, "versao": conexao.ler_agenda()[0]["versao"]}, L(16, 7))
            self.ativar()
            self.serie, self.st = 0, {}
            self.vivo = {m: m not in expirados for m in AMBOS}
            if vespera:
                t = L(16, 20)
                self.cursor = 0
                self.sondas(t, L(16, 7, 30))
                r = self.sondar(t + timedelta(seconds=5))
                dur, corpo = vespera(r["modulos"])
                self.rodar(r["execucao_id"], t + timedelta(seconds=5), dur, corpo)
        linha, fila, t, fim = [], list(resultados), L(dia, 7, 30), L(dia, *ate)
        inicio, prox, ocupado = t, t, None
        inicio_exec = L(dia, *volta) if volta else t
        pronto = {m: t if self.vivo[m] else None for m in AMBOS}
        while t < fim:
            if ocupado and t >= ocupado[0]:
                for m, d in ocupado[2]["modulos"].items():
                    if d["publicacao"] == "ok":
                        self.vivo[m], pronto[m] = True, t
                linha.append((t, "fim", ocupado[2].get("erro") or "concluida"))
                ocupado = None
            if t >= prox and not ocupado:
                self.sondas(t, inicio)
                prox = t + timedelta(minutes=6)
            if not ocupado and t >= inicio_exec:
                r = self.sondar(t + timedelta(seconds=5))
                if r["acao"] == "renovar":
                    dur, corpo = (fila.pop(0) if fila else ok())(r["modulos"])
                    linha.append((t, "inicio", "+".join(r["modulos"]) + (" credencial" if corpo["credenciais_enviadas"] else "")))
                    f = self.rodar(r["execucao_id"], t + timedelta(seconds=5), dur, corpo)
                    ocupado = (f, r["modulos"], corpo)
            t += timedelta(seconds=30) if t < L(dia, 9) else timedelta(minutes=6)
        estado = renovacao.ler_estado()[0]
        ep = estado["episodio"]
        return {"linha": linha, "execs": sum(x[1] == "inicio" for x in linha),
                "cred": sum("credencial" in x[2] for x in linha if x[1] == "inicio"), "pronto": pronto,
                "bloqueados": sorted(m for m, d in (ep or {}).get("modulos_estado", {}).items() if d["bloqueado"])}

    def rodar(self, ex_id, t, dur, corpo) -> datetime:
        for s in range(0, dur, 60):
            renovacao.progresso(ex_id, {"etapa": "coleta_academico" if corpo["login"] == "ok" else "login_local"},
                                 t + timedelta(seconds=s))
        fim = t + timedelta(seconds=dur)
        for m, d in corpo["modulos"].items():
            if d["publicacao"] in ("ok", "incerto"):
                self.serie += 1
                session_store.save_module_cookies(m, f"JSESSIONID=ficticio{self.serie}", publicacao_id=f"{self.serie:032x}")
        renovacao.concluir(ex_id, corpo, fim)
        return fim

    def sondas(self, t: datetime, ativo_desde: datetime) -> None:
        for m in AMBOS:
            if espacamento_pings.decidir(m, int(t.timestamp() * 1000)) is not None:
                continue
            h = session_store.read_module_state(m)[1]["hash"]
            self.st[m] = ("disponivel" if self.vivo[m] else "sessao_expirada", t, h)
        conexao.gravar_status({
            "worker": {"visto_em": iso(t), "iniciado_em": iso(ativo_desde), "modo": "get", "intervalo_s": 300, "avisos": []},
            "estado_worker": "ativo", "ativo_desde": iso(ativo_desde),
            "sondas": {m: {"hash_versao": h, "inicio_ciclo": iso(em - timedelta(seconds=1), ms=True), "em": iso(em, ms=True)}
                       for m, (_c, em, h) in self.st.items()},
            "modulos": {m: {"ultima_confirmacao": None, "ultima_verificacao": iso(em), "proxima_execucao": None,
                            "modo_usado": "get", "precisa_renovacao": c == "sessao_expirada",
                            "ultimo_resultado": {"em": iso(em, ms=True), "classe": c, "motivo": c, "etapa": "get", "modo": "get",
                                                 "status_http": 302 if c == "sessao_expirada" else 200, "duracao_ms": 12,
                                                 "origem": "agendada"}}
                        for m, (c, em, _h) in self.st.items()}})

    # ------------------------------------------------------------------ regras

    def test_limites_parte_1(self) -> None:
        self.limites(0)

    def test_limites_parte_2(self) -> None:
        self.limites(1)

    def test_limites_parte_3(self) -> None:
        self.limites(2)

    def limites(self, parte: int) -> None:
        """Nunca mais de três execuções no dia. Dividido em três só para rodar em paralelo."""
        for nome in list(CENARIOS)[parte::3]:
            with self.subTest(cenario=nome):
                r = self.manha(nome, PROPOSTA, ate=(23, 50))
                self.assertLessEqual(r["execs"], 3, r["linha"])

    def test_proposta_recupera_o_que_hoje_para(self) -> None:
        for nome in ("04_bloqueio_da_vespera", "06_ocr_depois_do_login", "07_financeiro_falha_depois"):
            with self.subTest(cenario=nome):
                h, p = self.manha(nome, HOJE), self.manha(nome, PROPOSTA)
                self.assertIsNone(h["pronto"][FI])
                self.assertTrue(all(p["pronto"].values()), p["linha"])
                self.assertLess(max(p["pronto"].values()), L(17, 8, 0))

    def test_sem_progresso_e_seguranca_param(self) -> None:
        for nome, execs in (("05_portal_autenticado_302", 2), ("06b_ocr_falha_duas_vezes", 2),
                            ("10_siaa_indisponivel", 2), ("11_credencial_rejeitada", 1), ("12_resultado_incerto", 1)):
            with self.subTest(cenario=nome):
                r = self.manha(nome, PROPOSTA, ate=(23, 50))
                self.assertEqual(r["execs"], execs, r["linha"])
                self.assertIn(AC, r["bloqueados"])

    def test_todo_dia_tem_as_proprias_tentativas_espacadas(self) -> None:
        """Véspera com repetição pendente e manhã que também falha: duas tentativas, com espera entre elas."""
        with_x = (AMBOS, TECNICA, [TECNICA, TECNICA, ok()], None)
        with patch.dict(CENARIOS, {"x": with_x}):
            r = self.manha("x", PROPOSTA, ate=(12, 0))
        inicios = [t for t, o, _ in r["linha"] if o == "inicio"]
        self.assertEqual(len(inicios), 2, r["linha"])
        self.assertGreaterEqual(inicios[1] - inicios[0], timedelta(minutes=9))

    def test_dia_seguinte(self) -> None:
        """Técnico, 302 e incerto tentam de novo no dia seguinte; credencial rejeitada não."""
        for nome, tenta in (("05_portal_autenticado_302", True), ("06b_ocr_falha_duas_vezes", True),
                            ("12_resultado_incerto", True), ("11_credencial_rejeitada", False)):
            with self.subTest(cenario=nome):
                self.manha(nome, PROPOSTA, ate=(23, 50))
                self.vivo = dict.fromkeys(AMBOS, False)
                r = self.manha(nome, PROPOSTA, dia=18, novo=False)
                self.assertEqual(r["execs"] > 0, tenta, r["linha"])


def _imprimir() -> None:
    br = lambda d: (d - timedelta(hours=3)).strftime("%H:%M") if d else "-"  # noqa: E731
    for nome in CENARIOS:
        for rot, flags in (("hoje", HOJE), ("proposta", PROPOSTA)):
            t = AberturaTest("test_dia_seguinte")
            t.setUp()
            try:
                r = t.manha(nome, flags)
            finally:
                t.tearDown()
            print(f"{nome:30} {rot:8} acad={br(r['pronto'][AC])} fin={br(r['pronto'][FI])} exec={r['execs']} "
                  f"cred={r['cred']} bloq={'+'.join(x[:4] for x in r['bloqueados']) or '-'} | "
                  + " > ".join(f"{br(a)} {b} {c}" for a, b, c in r["linha"]))


if __name__ == "__main__":
    _imprimir()
