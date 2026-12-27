"""Classificação técnica do recurso: incidentes de 22, 23 e 25/12/2026 no mesmo dia e na abertura seguinte.

API real (``src.renovacao`` e ``src.renovacao_abertura``), keepalive e executor simulados pelo harness de
``test_autonomia_abertura`` (relógio de 30 s, sondas com o espaçamento real). Os corpos de ``concluir`` são
os que o renovador relata em cada versão, com a evidência de etapa que ele calcula das linhas reais da prova
(login local enviado e aceito, parada na etapa do recurso: ``credencial_na_etapa=sim``, ``login_local``).

- produção hoje: a captura do canvas oculto estoura (``saida_inesperada``);
- #125 com a reconexão falhando: ``parado desconectado …`` vira ``login_falhou``;
- #125 com a classificação técnica do executor: ``canvas_indisponivel`` (classe que já existe);
- os dois lados ligados: a atribuição oferece ``classificacao_tecnica`` e o executor acrescenta
  ``autenticacao_local=concluida`` e ``falha_tecnica``.
"""

from __future__ import annotations

import os
import re
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from src import renovacao
from src.renovacao import Recusa
from tests import test_autonomia_abertura as ab
from tests.test_autonomia_abertura import AC, AMBOS, FI, L, PROPOSTA, falha, ok

FLAG = renovacao.CLASSIFICACAO_TECNICA_ENV
NOVA = {**PROPOSTA, FLAG: "1"}
EV_LOCAL = {"credencial_na_etapa": "sim", "etapa": "login_local"}
_OFERTAS: list[bool] = []


def tecnica(dur: int, erro: str, tipo: str):
    """Corpo do executor com a classificação ligada: campos novos só se a atribuição ofereceu."""
    def montar(sol):
        corpo = falha(dur, erro, "falhou", ev=dict(EV_LOCAL))(sol)[1]
        if _OFERTAS and _OFERTAS[-1]:
            corpo["evidencia"].update(autenticacao_local="concluida", falha_tecnica=tipo)
        return dur, corpo
    return montar


PROD = falha(49, "saida_inesperada", "falhou", ev=dict(EV_LOCAL))       # 22, 23 e 25/12 hoje
R125 = falha(60, "login_falhou", "falhou", ev=dict(EV_LOCAL))            # #125, reconexão falhou
C125 = tecnica(60, "canvas_indisponivel", "desconectado")                # #125 + classificação
VM = tecnica(320, "prazo_excedido", "vm_inicializando")
RECUSA = falha(60, "credencial_rejeitada", "falhou", ev={"credencial_na_etapa": "sim", "etapa": "login_remoto"})
INCERTA_PRAZO = lambda sol: (510, {"estado": "incerta", "login": "falhou", "erro": "prazo_excedido",  # noqa: E731
                                   "credenciais_enviadas": True, "evidencia": dict(EV_LOCAL),
                                   "modulos": ab._mods(sol)})

CENARIOS = {
    "prod_desconexao": (AMBOS, None, [PROD, ok()], None),
    "r125_reconexao_falha": (AMBOS, None, [R125, ok()], None),
    "c125_reconexao_falha": (AMBOS, None, [C125, ok()], None),
    "c125_falha_duas_vezes": (AMBOS, None, [C125, C125, ok()], None),
    "vm_inicializando": (AMBOS, None, [VM, ok()], None),
    "recusa": (AMBOS, None, [RECUSA, ok()], None),
    "incerta_prazo": (AMBOS, None, [INCERTA_PRAZO, ok()], None),
}


class ClassificacaoTecnicaTest(ab.AberturaTest):
    def setUp(self) -> None:
        self._flag = os.environ.get(FLAG)
        super().setUp()
        _OFERTAS.clear()
        self._cen = patch.dict(ab.CENARIOS, CENARIOS)
        self._cen.start()
        self._nomes = patch.object(ab, "NOMES", sorted(set(ab.NOMES) | {FLAG}))
        self._nomes.start()

    def tearDown(self) -> None:
        self._nomes.stop()
        self._cen.stop()
        super().tearDown()
        os.environ.pop(FLAG, None) if self._flag is None else os.environ.__setitem__(FLAG, self._flag)

    def sondar(self, agora, *a, **k):
        r = super().sondar(agora, *a, **k)
        if r.get("acao") == "renovar":
            _OFERTAS.append(r.get("classificacao_tecnica") is True)
        return r

    def dois_dias(self, nome: str, flags: dict):
        d1 = self.manha(nome, flags, ate=(23, 50))
        self.vivo = dict.fromkeys(AMBOS, False)
        d2 = self.manha(nome, flags, dia=18, novo=False, ate=(12, 0))
        return d1, d2

    # -------------------------------------------------------------- defeito reproduzido

    def test_producao_hoje_reavalia_no_dia_seguinte(self):
        d1, d2 = self.dois_dias("prod_desconexao", PROPOSTA)
        self.assertEqual(d1["execs"], 1, d1["linha"])
        self.assertGreater(d2["execs"], 0, d2["linha"])

    def test_defeito_r125_bloqueia_tambem_o_dia_seguinte(self):
        """Reconexão que falha no #125: login_falhou com credencial local -> autenticação em aberto."""
        d1, d2 = self.dois_dias("r125_reconexao_falha", PROPOSTA)
        self.assertEqual(d1["execs"], 1, d1["linha"])
        self.assertEqual(d2["execs"], 0, d2["linha"])
        self.assertIn(AC, d2["bloqueados"])
        # A opção nova da API sozinha não muda isso: o executor sem a classificação relata login_falhou.
        d1, d2 = self.dois_dias("r125_reconexao_falha", NOVA)
        self.assertEqual((d1["execs"], d2["execs"]), (1, 0))

    # -------------------------------------------------------------- correção

    def test_executor_classificado_com_api_atual_reavalia_no_dia_seguinte(self):
        d1, d2 = self.dois_dias("c125_reconexao_falha", PROPOSTA)
        self.assertEqual(d1["execs"], 1, d1["linha"])         # sem repetição no dia (credencial na etapa)
        self.assertGreater(d2["execs"], 0, d2["linha"])  # o harness repete a mesma falha no dia 2
        self.assertEqual(_OFERTAS, [False] * len(_OFERTAS))  # API sem a opção: nunca oferece

    def test_os_dois_lados_repetem_no_mesmo_dia_uma_vez(self):
        r = self.manha("c125_reconexao_falha", NOVA, ate=(12, 0))
        inicios = [t for t, o, _ in r["linha"] if o == "inicio"]
        self.assertEqual(len(inicios), 2, r["linha"])
        self.assertGreaterEqual(inicios[1] - inicios[0], timedelta(minutes=5))
        self.assertTrue(all(r["pronto"].values()), r["linha"])
        self.assertLess(max(r["pronto"].values()), L(17, 8, 0))
        self.assertTrue(all(_OFERTAS))

    def test_falha_tecnica_repetida_para_e_nao_passa_do_limite(self):
        r = self.manha("c125_falha_duas_vezes", NOVA, ate=(23, 50))
        self.assertEqual(r["execs"], 2, r["linha"])           # limite próprio de 1 repetição
        self.assertIn(AC, r["bloqueados"])
        ep = renovacao.ler_estado()[0]["episodio"]
        self.assertEqual(ep["orcamento"]["tecnica_recurso"], 1)
        self.assertLessEqual(ep["orcamento"]["execucoes"], ep["orcamento"]["limite"])
        # E a abertura seguinte é reavaliada (não é autenticação em aberto).
        self.vivo = dict.fromkeys(AMBOS, False)
        d2 = self.manha("c125_falha_duas_vezes", NOVA, dia=18, novo=False, ate=(12, 0))
        self.assertGreater(d2["execs"], 0, d2["linha"])

    def test_vm_inicializando_repete_no_mesmo_dia(self):
        r = self.manha("vm_inicializando", NOVA, ate=(12, 0))
        self.assertEqual(r["execs"], 2, r["linha"])
        self.assertTrue(all(r["pronto"].values()))

    # -------------------------------------------------------------- proteções preservadas

    def test_recusa_e_incerta_continuam_esperando_uma_pessoa(self):
        for nome in ("recusa", "incerta_prazo"):
            with self.subTest(cenario=nome):
                d1, d2 = self.dois_dias(nome, NOVA)
                self.assertEqual(d1["execs"], 1, d1["linha"])
                self.assertEqual(d2["execs"], 0, d2["linha"])

    def test_limite_total_de_execucoes_nao_muda(self):
        for nome in CENARIOS:
            with self.subTest(cenario=nome):
                r = self.manha(nome, NOVA, ate=(23, 50))
                self.assertLessEqual(r["execs"], 3, r["linha"])

    def test_campos_novos_sem_oferta_sao_recusados(self):
        """Executor que mandasse os campos sem oferta recebe o mesmo 400 da API anterior."""
        def forcado(sol):
            dur, corpo = falha(60, "canvas_indisponivel", "falhou", ev=dict(EV_LOCAL))(sol)
            corpo["evidencia"].update(autenticacao_local="concluida", falha_tecnica="desconectado")
            return dur, corpo
        with patch.dict(ab.CENARIOS, {"forcado": (AMBOS, None, [forcado], None)}):
            with self.assertRaises(Recusa) as cm:
                self.manha("forcado", PROPOSTA, ate=(8, 0))
        self.assertEqual(cm.exception.corpo.get("error"), "evidencia: campo nao permitido")
        self.assertEqual(_OFERTAS, [False])

    def test_valores_fora_da_lista(self):
        for ev in ({"autenticacao_local": "talvez", "falha_tecnica": "desconectado"},
                   {"autenticacao_local": "concluida", "falha_tecnica": "outra"},
                   {"autenticacao_local": "concluida"}):
            with self.subTest(ev=ev), self.assertRaises(Recusa):
                renovacao._validar_evidencia({**EV_LOCAL, **ev})


class ComposeTest(unittest.TestCase):
    """A opção chega aos serviços que importam ``src.renovacao`` (desligada por padrão) e não ao painel."""

    def test_opcao_encaminhada_desligada(self):
        texto = (Path(__file__).resolve().parents[1] / "docker-compose.yml").read_text(encoding="utf-8")
        servicos = re.split(r"^  ([a-z][a-z0-9-]*):\n", texto.replace("\r\n", "\n").split("\nvolumes:\n")[0], flags=re.M)
        blocos = {servicos[i]: servicos[i + 1] for i in range(1, len(servicos), 2)}
        linha = f"      - {FLAG}=${{{FLAG}:-0}}\n"
        for nome in ("keepalive", "session-api", "alertas"):
            self.assertIn(linha, blocos[nome], nome)
        self.assertNotIn(FLAG, blocos["insights-api"])
