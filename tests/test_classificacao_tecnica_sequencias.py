"""Sequências de incidentes com a classificação técnica (complemento de 26/12/2026). API real, offline.

Regra central verificada em todas: uma falha técnica posterior NUNCA apaga uma autenticação recusada ou
incerta anterior. Só uma execução com ``login=ok`` (confirmação válida) desfaz o pendente. Nenhum limite
de autenticação ou de tentativa é alterado: os testes só observam os limites existentes (3 por episódio,
2 no episódio reavaliado, 1 repetição técnica do recurso, 5 aberturas seguidas sem sucesso).

1. falha de autenticação seguida de falha técnica;
2. falha técnica seguida de reinício do executor (antes e depois de credencial);
3. falha técnica na sexta, no sábado e na segunda (domingo fora da agenda);
4. falhas técnicas em três aberturas seguidas;
5. Acadêmico recuperado e Financeiro bloqueado;
6. falha técnica com evidência incompleta;
7. mudança de versão ou rollback com episódio aberto (inclusive o estado lido pela API implantada,
   com ``REPLAY_API_ANTERIOR=<raiz da API anterior>``).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from src import renovacao, renovacao_abertura
from src.renovacao import Recusa
from tests import test_autonomia_abertura as ab
from tests import test_classificacao_tecnica as tc
from tests.test_autonomia_abertura import AC, AMBOS, FALHOU, FI, L, PROPOSTA, falha, ok
from tests.test_classificacao_tecnica import C125, EV_LOCAL, FLAG, NOVA, RECUSA

em_aberto = renovacao_abertura.autenticacao_em_aberto


def _ex(n: int, erro=None, estado="falhou", login="falhou", cred=True, ev=None) -> dict:
    return {"criada_em": f"2026-11-17T10:{n:02d}:00.000Z", "estado": estado, "erro": erro, "login": login,
            "credenciais_enviadas": cred, "evidencia": ev}


TEC = dict(EV_LOCAL, autenticacao_local="concluida", falha_tecnica="desconectado")
EX_TECNICA = _ex(9, "canvas_indisponivel", ev=TEC)
EX_RECUSA = _ex(1, "credencial_rejeitada", ev={"credencial_na_etapa": "sim", "etapa": "login_remoto"})
EX_INCERTA = _ex(1, "prazo_excedido", estado="incerta", ev=dict(EV_LOCAL))
EX_INTERROMPIDA = _ex(1, "reinicio_executor", estado="interrompida")
EX_LOGIN_FALHOU = _ex(1, "login_falhou", ev=dict(EV_LOCAL))
EX_TELA = _ex(1, "tela_desconhecida", ev=dict(EV_LOCAL))
EX_OK = _ex(5, None, estado="concluida", login="ok")


class RegraCentralTest(unittest.TestCase):
    """Nível da função: a ordem importa e só login ok desfaz."""

    def test_achados_do_codex_reproduzidos(self):
        self.assertFalse(em_aberto([_ex(1, "saida_inesperada", ev=dict(EV_LOCAL))]))
        self.assertFalse(em_aberto([_ex(1, "canvas_indisponivel", ev=dict(EV_LOCAL))]))
        self.assertTrue(em_aberto([EX_LOGIN_FALHOU]))
        self.assertTrue(em_aberto([EX_TELA]))

    def test_tecnica_posterior_nao_apaga_recusa_nem_incerteza(self):
        for anterior in (EX_RECUSA, EX_INCERTA, EX_INTERROMPIDA, EX_LOGIN_FALHOU, EX_TELA):
            with self.subTest(anterior=anterior["erro"]):
                self.assertTrue(em_aberto([anterior]))
                self.assertTrue(em_aberto([anterior, EX_TECNICA]))
                self.assertTrue(em_aberto([anterior, EX_TECNICA, dict(EX_TECNICA, criada_em="2026-11-17T10:30:00.000Z")]))
                # Mesmo uma evidência técnica "perfeita" (todos os campos novos) não é confirmação.
                self.assertTrue(em_aberto([anterior, _ex(20, "prazo_excedido", ev=dict(TEC, falha_tecnica="vm_inicializando"))]))

    def test_so_login_ok_desfaz(self):
        # Login ok depois da recusa só acontece depois de uma pessoa liberar: é a confirmação válida.
        self.assertFalse(em_aberto([EX_RECUSA, EX_OK]))
        self.assertFalse(em_aberto([EX_LOGIN_FALHOU, EX_OK]))
        self.assertFalse(em_aberto([EX_INCERTA, EX_OK]))
        # A ordem é a de criação (criada_em), não a da lista.
        self.assertTrue(em_aberto([EX_OK, dict(EX_LOGIN_FALHOU, criada_em="2026-11-17T10:07:00.000Z"), EX_TECNICA]))
        self.assertFalse(em_aberto([EX_TECNICA, dict(EX_LOGIN_FALHOU, criada_em="2026-11-17T09:00:00.000Z"), EX_OK]))

    def test_tecnica_isolada_nao_pende(self):
        self.assertFalse(em_aberto([EX_TECNICA]))
        self.assertFalse(em_aberto([EX_TECNICA, EX_TECNICA]))


def reinicio(cred: bool):
    """Execução interrompida por reinício do executor (``interrompida``), com ou sem credencial antes."""
    def montar(sol):
        return 90, {"_reinicio": True, "_cred": cred, "credenciais_enviadas": cred, "erro": "reinicio_executor",
                    "modulos": ab._mods(sol)}
    return montar


PARCIAL = falha(330, "coleta_falhou", academico=ab._OK, financeiro=FALHOU)
SEM_AUTENTICACAO_LOCAL = falha(60, "canvas_indisponivel", "falhou",
                               ev={"credencial_na_etapa": "sim", "etapa": "login_remoto"})


class SequenciasTest(tc.ClassificacaoTecnicaTest):
    def rodar(self, ex_id, t, dur, corpo):
        if not corpo.get("_reinicio"):
            return super().rodar(ex_id, t, dur, corpo)
        # Sem credencial: a queda foi antes do login. Já no login, sem o aviso, não dá para saber
        # (test_queda_durante_login).
        renovacao.progresso(ex_id, {"etapa": "login_local" if corpo["_cred"] else "navegador"}, t + timedelta(seconds=5))
        if corpo["_cred"]:
            renovacao.progresso(ex_id, {"etapa": "credenciais_enviadas"}, t + timedelta(seconds=20))
        fim = t + timedelta(seconds=dur)
        renovacao.interrompida(ex_id, {"motivo": "reinicio_executor"}, fim)
        return fim

    def dia_com(self, resultados, flags=NOVA, dia=17, novo=False, ate=(23, 50)):
        with patch.dict(ab.CENARIOS, {"seq": (AMBOS, None, resultados, None)}):
            if not novo:
                self.vivo = dict.fromkeys(AMBOS, False)
            return self.manha("seq", flags, dia=dia, ate=ate, novo=novo)

    def execucoes(self):
        estado = renovacao.ler_estado()[0]
        return renovacao_abertura._execucoes_do_episodio(estado, estado["episodio"]) if estado["episodio"] else []

    # 1 -------------------------------------------------------------------------------------------
    def test_1_recusa_seguida_de_tecnica_continua_bloqueada(self):
        d1 = self.dia_com([RECUSA], novo=True)
        self.assertEqual(d1["execs"], 1)
        # Uma pessoa libera (Liberar) e a nova tentativa cai numa falha técnica: o pendente fica.
        estado = renovacao.ler_estado()[0]
        ep = estado["episodio"]
        self.assertIn(AC, d1["bloqueados"])
        execs = self.execucoes() + [dict(EX_TECNICA, episodio_id=ep["id"], criada_em="2099-01-01T00:00:00.000Z")]
        self.assertTrue(em_aberto(execs))
        for dia in (18, 19):
            d = self.dia_com([C125, ok()], dia=dia, ate=(12, 0))
            self.assertEqual(d["execs"], 0, d["linha"])

    def test_1b_incerta_seguida_de_tecnica_continua_bloqueada(self):
        d1 = self.dia_com([tc.INCERTA_PRAZO], novo=True)
        self.assertEqual(d1["execs"], 1)
        d2 = self.dia_com([C125, ok()], dia=18, ate=(12, 0))
        self.assertEqual(d2["execs"], 0, d2["linha"])

    # 2 -------------------------------------------------------------------------------------------
    def test_2_tecnica_seguida_de_reinicio_sem_credencial(self):
        d1 = self.dia_com([C125, reinicio(cred=False)], novo=True)
        self.assertLessEqual(d1["execs"], 3, d1["linha"])
        self.assertFalse(em_aberto(self.execucoes()))
        d2 = self.dia_com([ok()], dia=18, ate=(12, 0))
        self.assertGreater(d2["execs"], 0, d2["linha"])
        self.assertTrue(all(d2["pronto"].values()))

    def test_2b_reinicio_depois_de_credencial_bloqueia(self):
        d1 = self.dia_com([C125, reinicio(cred=True)], novo=True)
        self.assertEqual(d1["execs"], 2, d1["linha"])
        self.assertTrue(em_aberto(self.execucoes()))
        d2 = self.dia_com([ok()], dia=18, ate=(12, 0))
        self.assertEqual(d2["execs"], 0, d2["linha"])

    # 3 -------------------------------------------------------------------------------------------
    def test_3_sexta_sabado_domingo_segunda(self):
        sexta, sabado, domingo, segunda = 20, 21, 22, 23
        self.assertEqual([datetime(2026, 11, d).weekday() for d in (sexta, sabado, domingo, segunda)], [4, 5, 6, 0])
        r = {sexta: self.dia_com([C125, C125], novo=True, dia=sexta)}
        for d in (sabado, domingo, segunda):
            r[d] = self.dia_com([C125, C125], dia=d)
        self.assertEqual(r[domingo]["execs"], 0, r[domingo]["linha"])
        for d in (sexta, sabado, segunda):
            self.assertGreater(r[d]["execs"], 0, (d, r[d]["linha"]))
            self.assertLessEqual(r[d]["execs"], 3 if d == sexta else renovacao_abertura.LIMITE_HERDADO, r[d]["linha"])
            self.assertLessEqual(r[d]["cred"], r[d]["execs"])

    # 4 -------------------------------------------------------------------------------------------
    def test_4_tres_aberturas_seguidas_e_teto_de_sem_sucesso(self):
        dias = [17, 18, 19, 20, 21, 23, 24]   # 22 é domingo
        execs = []
        for i, d in enumerate(dias):
            r = self.dia_com([C125, C125], novo=(i == 0), dia=d)
            execs.append(r["execs"])
            ep = renovacao.ler_estado()[0]["episodio"]
            self.assertLessEqual(ep["orcamento"].get("tecnica_recurso", 0), renovacao.LIMITE_TECNICA_RECURSO)
            self.assertLessEqual(ep["orcamento"]["execucoes"], ep["orcamento"]["limite"])
        self.assertEqual(execs[:3], [2, 2, 2], execs)          # três aberturas seguidas: todas tentam
        # Depois de MAX_SEM_SUCESSO reavaliações seguidas sem recuperar, só uma pessoa (limite existente).
        self.assertEqual(execs[1 + renovacao_abertura.MAX_SEM_SUCESSO:], [0] * (len(dias) - 1 - renovacao_abertura.MAX_SEM_SUCESSO), execs)

    # 5 -------------------------------------------------------------------------------------------
    def test_5_academico_recuperado_financeiro_bloqueado(self):
        d1 = self.dia_com([C125, PARCIAL, falha(200, "coleta_falhou", financeiro=FALHOU)], novo=True)
        self.assertIsNotNone(d1["pronto"][AC], d1["linha"])
        self.assertIsNone(d1["pronto"][FI], d1["linha"])
        self.assertLessEqual(d1["execs"], 3)
        self.assertNotIn(AC, d1["bloqueados"])
        # Abertura seguinte: só o Financeiro expirou; o Acadêmico publicado não é pedido de novo.
        self.vivo = {AC: True, FI: False}
        with patch.dict(ab.CENARIOS, {"seq": ((FI,), None, [ok(241)], None)}):
            d2 = self.manha("seq", NOVA, dia=18, novo=False, ate=(12, 0))
        self.assertGreater(d2["execs"], 0, d2["linha"])
        self.assertTrue(all("academico" not in c for _t, o, c in d2["linha"] if o == "inicio"), d2["linha"])

    # 6 -------------------------------------------------------------------------------------------
    def test_6_evidencia_incompleta(self):
        # a) etapa remota: sem classe técnica, nenhuma repetição no dia; dia seguinte como a API atual.
        d1 = self.dia_com([SEM_AUTENTICACAO_LOCAL, ok()], novo=True)
        self.assertEqual(d1["execs"], 1, d1["linha"])
        # b) campos novos pela metade: recusados (400), a execução não é concluída com eles.
        for ev in ({"falha_tecnica": "desconectado"}, {"autenticacao_local": "concluida"},
                   {"autenticacao_local": "parcial", "falha_tecnica": "desconectado"}):
            with self.subTest(ev=ev), self.assertRaises(Recusa):
                renovacao._validar_evidencia({**EV_LOCAL, **ev})

    # 7 -------------------------------------------------------------------------------------------
    def test_7a_rollback_da_api_durante_a_execucao(self):
        def com_rollback(sol):
            os.environ.pop(FLAG, None)   # a opção sai antes do concluir: a oferta gravada continua aceita
            return C125(sol)
        d1 = self.dia_com([com_rollback, ok()], novo=True)
        self.assertEqual(d1["execs"], 1, d1["linha"])          # sem a opção na decisão: sem repetição técnica
        d2 = self.dia_com([ok()], flags=PROPOSTA, dia=18, ate=(12, 0))
        self.assertGreater(d2["execs"], 0, d2["linha"])

    def test_7b_rollback_depois_do_concluir(self):
        def repeticao_sem_opcao(sol):
            os.environ.pop(FLAG, None)
            return C125(sol)
        d1 = self.dia_com([C125, repeticao_sem_opcao, ok()], novo=True)
        self.assertEqual(d1["execs"], 2, d1["linha"])
        # A repetição foi criada (com a oferta gravada) antes da opção sair: continua oferecida, e o
        # concluir dela é aceito sem abrir outra repetição (limite 1 e opção desligada na decisão).
        self.assertEqual(tc._OFERTAS, [True, True])
        ep = renovacao.ler_estado()[0]["episodio"]
        self.assertEqual(ep["orcamento"].get("tecnica_recurso", 0), 1)

    @unittest.skipUnless(os.environ.get("REPLAY_API_ANTERIOR"), "REPLAY_API_ANTERIOR ausente")
    def test_7c_estado_gravado_lido_pela_api_anterior(self):
        """Episódio aberto com oferta e campos novos; a API implantada lê o estado e decide igual."""
        self.dia_com([C125, C125], novo=True, ate=(7, 33))   # repetição ainda pendente: episódio aberto
        self.assertIsNotNone(renovacao.ler_estado()[0]["episodio"])
        raiz = Path(renovacao.session_store.COOKIES_DIR)
        codigo = (
            "import json,sys\nfrom pathlib import Path\nfrom src import renovacao as r, renovacao_abertura as a, session_store as s\n"
            "root=Path(sys.argv[1]); s.COOKIES_DIR=root\n"
            "s.COOKIE_FILES={'academico':root/'academico.txt','financeiro':root/'financeiro.txt'}\n"
            "e,ileg=r.ler_estado(); ep=e['episodio']; ex=a._execucoes_do_episodio(e,ep)\n"
            "print(json.dumps({'ilegivel':ileg,'em_aberto':a.autenticacao_em_aberto(ex),'erros':[x.get('erro') for x in ex],"
            "'tem_oferta':any(x.get('_classificacao_tecnica') for x in ex)}))\n")
        saida = subprocess.run([sys.executable, "-c", codigo, str(raiz)], cwd=os.environ["REPLAY_API_ANTERIOR"],
                               capture_output=True, text=True, timeout=120)
        self.assertEqual(saida.returncode, 0, saida.stderr[-2000:])
        r = json.loads(saida.stdout.strip().splitlines()[-1])
        self.assertFalse(r["em_aberto"], r)
        self.assertEqual(r["erros"], ["canvas_indisponivel"], r)
        self.assertTrue(r["tem_oferta"], r)
        self.assertFalse(r["ilegivel"], r)


# Os testes herdados do harness não se repetem aqui.
for _nome in dir(tc.ClassificacaoTecnicaTest):
    if _nome.startswith("test_") and _nome not in vars(SequenciasTest):
        setattr(SequenciasTest, _nome, None)


if __name__ == "__main__":
    unittest.main()
