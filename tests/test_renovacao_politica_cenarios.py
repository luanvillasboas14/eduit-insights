"""Todos os cenários antigos da renovação, de novo com a política de repetição LIGADA.

Cada classe herda a do comportamento antigo com ``POLITICA = True``. Os cenários em que a política
muda o resultado de propósito são substituídos aqui por versões com a expectativa nova; os que só
passam por causa da espera de 5 min ganham uma continuação que vai além da espera. Os demais
precisam passar iguais nos dois modos. Ver ``docs/RENOVACAO-REPETICAO.md``.
"""

from __future__ import annotations

from datetime import timedelta

from src import renovacao
from tests import test_reexpiracao as _rx
from tests import test_renovacao as _tr
from tests import test_renovacao_integracao_painel as _tp
from tests import test_renovacao_seletiva as _ts
from tests.test_renovacao import T0
from tests.test_renovacao_seletiva import FALHOU, INCERTO, OK

_SUBSTITUIDOS: dict = {}


def _substitui(base):
    """Registra a versão com política ligada de ``base.<nome>`` (expectativa nova)."""
    def deco(fn):
        _SUBSTITUIDOS.setdefault(base, {})[fn.__name__] = fn
        return fn
    return deco


# --- Divergências intencionais (expectativa nova) ------------------------------------------------

@_substitui(_tr.DecisaoTest)
def test_episodio_termina_com_os_dois_disponiveis(self) -> None:
    """Um único 200 não fecha: suspende e confirma com uma segunda sonda de ciclo posterior."""
    self.ativar(False)
    self.expira()
    ep = self.status(T0)["episodio"]
    self.ka({"academico": "disponivel", "financeiro": "disponivel"}, T0 + timedelta(seconds=180))
    st = self.status(T0 + timedelta(seconds=181))
    self.assertIsNotNone(st["episodio"])
    self.assertEqual(st["episodio"]["repeticao"]["confirmando_recuperacao"], ["financeiro"])
    self.ka({"academico": "disponivel", "financeiro": "disponivel"}, T0 + timedelta(seconds=360))
    self.assertIsNone(self.status(T0 + timedelta(seconds=361))["episodio"])
    self.expira(em=T0 + timedelta(seconds=540))
    novo = self.status(T0 + timedelta(seconds=541))["episodio"]
    self.assertNotEqual(novo["id"], ep["id"])
    self.assertEqual(novo["orcamento"]["execucoes"], 0)


@_substitui(_rx.EvidenciaTest)
def test_reinicio_mantem_o_estado_reaberto(self) -> None:
    """Reexpiração usa o saldo; o estado (orçamento e tentativas) sobrevive à releitura do disco."""
    self.montar()
    self.reexpirar()
    r = self.sondar(self.t)
    self.assertEqual((r["acao"], r["modulos"]), ("renovar", ["academico"]))
    bruto = renovacao.ler_estado()[0]  # releitura do disco (= processo novo)
    me = bruto["episodio"]["modulos_estado"]
    self.assertFalse(me["academico"]["resolvido"])
    self.assertEqual(me["academico"]["tentativas_automaticas"], 2)
    self.assertFalse(me["academico"]["repetir"])
    self.assertTrue(me["financeiro"]["bloqueado"])
    self.assertEqual(bruto["episodio"]["orcamento"]["execucoes"], 2)


@_substitui(_ts.LiberarTest)
def test_libera_so_o_pendente_e_nova_tentativa_so_dele(self) -> None:
    """Liberar dá orçamento novo ao pendente; o acadêmico só entra porque expirou de novo."""
    r = self.atribuir("academico", "financeiro")
    self.concluir_mods(r["execucao_id"], "falhou", {"academico": OK, "financeiro": FALHOU}, erro="coleta_falhou")
    ep = self.ep()
    versao = self.status(self.t)["config"]["versao"]
    corpo = renovacao.liberar({"episodio_id": ep["id"], "versao": versao}, self.t)
    self.assertEqual(corpo["modulos_liberados"], ["financeiro"])
    self.assertEqual(corpo["episodio"]["orcamento"]["execucoes"], 0)
    self.assertTrue(corpo["episodio"]["modulos_estado"]["academico"]["resolvido"])
    self.avancar(minutes=3)
    self.expira("academico", "financeiro", em=self.t)
    r2 = self.sondar(self.t)
    self.assertEqual((r2["acao"], r2["modulos"]), ("renovar", ["academico", "financeiro"]))


@_substitui(_ts.LiberarTest)
def test_resolvido_reexpirado_volta_a_pendente_sem_tentativa_automatica(self) -> None:
    """Reexpirado depois de resolvido usa o saldo, depois da espera; o bloqueado continua fora."""
    r = self.atribuir("academico", "financeiro")
    self.concluir_mods(r["execucao_id"], "falhou", {"academico": OK, "financeiro": FALHOU}, erro="coleta_falhou")
    self.avancar(minutes=2)
    self.ka({"financeiro": "sessao_expirada"}, self.t)  # acadêmico disponível: não entra
    self.assertEqual(self.status(self.t)["alvos"]["automatica"], [])
    self.avancar(minutes=5)
    self.expira("academico", "financeiro", em=self.t)  # acadêmico expira de novo
    st = self.status(self.t)
    self.assertEqual(st["alvos"]["automatica"], ["academico"])
    self.assertEqual(st["alvos"]["liberar"], ["academico", "financeiro"])
    r2 = self.sondar(self.t)
    self.assertEqual((r2["acao"], r2["modulos"]), ("renovar", ["academico"]))


@_substitui(_rx.RegressaoEstadoAtualTest)
def test_estado_de_24_11_volta_a_atingir_os_dois_modulos(self) -> None:
    self.montar()
    self.assertEqual(self.status(self.t)["alvos"]["renovar_agora"], ["financeiro"])
    self.reexpirar()
    me = self.me()
    self.assertFalse(me["academico"]["resolvido"])
    self.assertIsNotNone(me["academico"]["reexpirado_em"])
    self.assertTrue(me["academico"]["repetir"])
    self.assertTrue(me["financeiro"]["bloqueado"])  # bloqueio preservado
    st = self.status(self.t)
    self.assertEqual(st["alvos"]["renovar_agora"], ["academico", "financeiro"])
    self.assertEqual(st["alvos"]["automatica"], ["academico"])
    self.assertEqual(st["episodio"]["repeticao"]["saldo"], 2)
    r = self.sondar(self.t)
    self.assertEqual((r["acao"], r["modulos"]), ("renovar", ["academico"]))


@_substitui(_rx.ResolvidoPorManualTest)
def test_resolvido_sem_tentativa_automatica_nao_ganha_tentativa_ao_reexpirar(self) -> None:
    """Manual não consome o orçamento automático; a reexpiração do resolvido usa o saldo."""
    self.expira("academico", "financeiro", em=self.t)
    self.status(self.t)
    renovacao.solicitar({"pedido_id": _rx.PEDIDO, "confirmacao": "substituir_sessoes"}, self.t)
    r = self.sondar(self.t)
    renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, self.t)
    self.concluir_mods(r["execucao_id"], "falhou", {"academico": OK, "financeiro": FALHOU}, erro="coleta_falhou")
    self.assertEqual(self.ep()["orcamento"]["execucoes"], 0)
    self.avancar(minutes=10)
    self.expira("academico", "financeiro", em=self.t)
    me = self.ep()["modulos_estado"]
    self.assertFalse(me["academico"]["resolvido"])
    self.assertTrue(me["academico"]["repetir"])
    r2 = self.sondar(self.t)
    self.assertEqual((r2["acao"], r2["modulos"]), ("renovar", ["academico"]))
    self.assertEqual(self.ep()["orcamento"]["execucoes"], 1)


# --- Passam pela espera: continuação além dela --------------------------------------------------

@_substitui(_ts.ParcialTest)
def test_primeiro_passa_segundo_falha_depois_da_espera(self) -> None:
    r = self.atribuir("academico", "financeiro")
    self.concluir_mods(r["execucao_id"], "falhou", {"academico": OK, "financeiro": FALHOU}, erro="coleta_falhou")
    self.avancar(minutes=3)
    self.expira("academico", "financeiro", em=self.t)
    self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")  # espera de 5 min
    self.assertEqual(self.status(self.t)["motivo_estado"], "aguardando_repeticao")
    self.avancar(minutes=3)
    self.expira("academico", "financeiro", em=self.t)
    r2 = self.sondar(self.t)
    # Só o acadêmico (reexpirado); o financeiro (coleta sem 302) segue bloqueado.
    self.assertEqual((r2["acao"], r2["modulos"]), ("renovar", ["academico"]))
    self.assertEqual(self.ep()["modulos_estado"]["financeiro"]["bloqueio_motivo"], "falha_execucao")


@_substitui(_ts.RevisaoTest)
def test_renovar_agora_atinge_so_os_nao_resolvidos_depois_da_espera(self) -> None:
    r = self.atribuir("academico", "financeiro")
    self.concluir_mods(r["execucao_id"], "falhou", {"academico": OK, "financeiro": FALHOU}, erro="coleta_falhou")
    self.avancar(minutes=3)
    self.expira("academico", "financeiro", em=self.t)
    st = self.status(self.t)
    self.assertEqual(st["alvos"]["renovar_agora"], ["academico", "financeiro"])
    self.assertEqual(st["alvos"]["automatica"], [])
    self.avancar(minutes=3)
    self.expira("academico", "financeiro", em=self.t)
    self.assertEqual(self.status(self.t)["alvos"]["automatica"], ["academico"])


@_substitui(_ts.ParcialTest)
def test_publicacao_incerta_nao_repete_e_o_outro_so_com_nova_expiracao(self) -> None:
    """Cenário do painel: incerta bloqueia o financeiro sem repetir; o acadêmico publicado só volta
    a ser tentado se expirar de novo, depois da espera."""
    r = self.atribuir("academico", "financeiro")
    self.concluir_mods(r["execucao_id"], "concluida", {"academico": OK, "financeiro": INCERTO})
    self.avancar(minutes=3)
    self.expira("academico", "financeiro", em=self.t)
    self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")
    self.avancar(minutes=3)
    self.ka({"financeiro": "sessao_expirada"}, self.t)  # acadêmico válido: ninguém é tentado
    self.assertEqual(self.sondar(self.t)["acao"], "nenhuma")
    self.avancar(minutes=3)
    self.expira("academico", "financeiro", em=self.t)
    r2 = self.sondar(self.t)
    self.assertEqual((r2["acao"], r2["modulos"]), ("renovar", ["academico"]))
    self.assertEqual(self.ep()["modulos_estado"]["financeiro"]["bloqueio_motivo"], "resultado_incerto")


# --- Montagem das classes -------------------------------------------------------------------------

_BASES = (
    _tr.DecisaoTest, _tr.ExecucaoTest, _tr.ManualTest, _tr.ConcorrenciaTest, _tr.PersistenciaTest,
    _tr.RotasTest, _tr.RevisaoTest, _tr.ErroCanvasTest,
    _ts.AlvoTest, _ts.ParcialTest, _ts.NaoExecutadoTest, _ts.RevisaoFinalTest, _ts.LiberarTest,
    _ts.ManualSeletivoTest, _ts.NaoSolicitadoTest, _ts.RevisaoTest, _ts.ReinicioEvidenciaTest,
    _rx.RegressaoEstadoAtualTest, _rx.EvidenciaTest, _rx.LiberarTest, _rx.RevisaoTest, _rx.RenovarAgoraTest,
    _rx.ResolvidoPorManualTest,
    _tp.PainelComApiRealTest,
)
for _base in _BASES:
    _sufixo = _base.__module__.split(".")[-1].replace("test_", "")
    _nome = f"{_base.__name__}Politica_{_sufixo}"
    _attrs = {"POLITICA": True, "__module__": __name__, **_SUBSTITUIDOS.get(_base, {})}
    globals()[_nome] = type(_nome, (_base,), _attrs)
del _base, _sufixo, _nome, _attrs
