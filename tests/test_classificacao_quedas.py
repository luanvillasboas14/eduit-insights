"""X1/X2: classificação passiva das quedas e dos retornos (16/12/2026).

Casos de estudo (horários reais do ``keepalive_history.tsv``, Acadêmico, sem publicação nem execução
no intervalo — o MESMO cookie voltou a dar 200):
- 01/12 14:06:43 → 14:13:56;
- 01/12 14:35:49 → 14:41:26;
- 01/12 18:17:46 → 18:44:02 (com outro 302 às 18:24:38 e pausas no meio);
- 09/12 18:13:20 → 18:18:44.
Controle: 14/12 16:24:54 → 16:32:11, com a execução ``rn-86c612c0`` no intervalo e sem publicação do
Acadêmico.
"""
from __future__ import annotations

import json
import unittest
import unittest.mock
from datetime import datetime, timedelta, timezone

from src import classificacao_quedas as cq
from src import conexao
from src import session_keepalive as ka
from tests.test_conexao_status import _Worker

_SEGREDO = "valorSecretoNaoPodeVazar123"


def T(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def ident(jsid="a" * 64, pub="p" * 32, origem="sonda"):
    return {"jsid": jsid, "publicacao_id": pub, "origem": origem}


class _Hdr(dict):
    def getlist(self, nome):
        return []


def s(status, location="", body="", module="academico", etapa="get"):
    return cq.sinais_resposta(status, _Hdr({"Location": location} if location else {}), body, module, etapa)


# --- X1 ------------------------------------------------------------------------------------------

class SinaisRespostaTest(unittest.TestCase):
    def test_marca_na_query_nao_no_caminho(self) -> None:
        r = s(302, "https://siaa.cruzeirodosul.edu.br/siaa_academico/index.jsf?erro=access_denied&t=" + _SEGREDO)
        self.assertEqual(r, {"marca": "query", "familia": "acesso_negado", "caminho": "mesmo_modulo"})

    def test_redirect_jsf_com_texto_de_sessao_na_query(self) -> None:
        corpo = ('<?xml version="1.0"?><partial-response><redirect url="/siaa_academico/inicio.jsf?msg=sessao '
                 'expirada"/></partial-response>')
        self.assertEqual(s(200, body=corpo, etapa="ping"),
                         {"marca": "query", "familia": "texto_sessao", "caminho": "mesmo_modulo"})

    def test_entra_e_apm_no_caminho(self) -> None:
        self.assertEqual(s(302, "https://login.microsoftonline.com/x/oauth2/authorize?c=" + _SEGREDO),
                         {"marca": "caminho", "familia": "entra", "caminho": "externo"})
        self.assertEqual(s(302, "https://siaa.cruzeirodosul.edu.br/my.policy"),
                         {"marca": "caminho", "familia": "apm", "caminho": "siaa_outro"})

    def test_login_no_ultimo_segmento(self) -> None:
        self.assertEqual(s(302, "/siaa_academico/login.jsf")["familia"], "login_siaa")

    def test_marca_no_corpo_e_destino_na_raiz(self) -> None:
        r = s(302, "/", body="<html><form><input name='j_username'></form></html>")
        self.assertEqual(r, {"marca": "corpo", "familia": "login_siaa", "caminho": "raiz"})

    def test_outro_modulo_e_sem_evidencia(self) -> None:
        self.assertEqual(s(302, "/siaa_financeiro/secure/x.jsf"),
                         {"marca": "nenhuma", "familia": "nenhuma", "caminho": "outro_modulo"})
        self.assertEqual(s(200, body="<html>ok</html>"), {"marca": "nenhuma", "familia": "nenhuma", "caminho": None})

    def test_formato_do_viewstate_so_no_ping(self) -> None:
        def pr(valor):
            return ('<partial-response><changes><update id="j_id1:javax.faces.ViewState:0"><![CDATA['
                    + valor + ']]></update></changes></partial-response>')
        self.assertEqual(s(200, body=pr("-123456:789012"), etapa="ping")["vs_formato"], "servidor")
        self.assertEqual(s(200, body=pr("H4sIAAAA" + _SEGREDO), etapa="ping")["vs_formato"], "cliente")
        self.assertEqual(s(200, body="<partial-response></partial-response>", etapa="ping")["vs_formato"], "ausente")
        self.assertNotIn("vs_formato", s(200, body=pr("-1:2"), etapa="get"))

    def test_nada_sensivel_sai(self) -> None:
        r = s(302, "https://siaa.cruzeirodosul.edu.br/siaa_academico/x.jsf?jsessionid=" + _SEGREDO,
              body="<html>" + _SEGREDO + "</html>")
        self.assertNotIn(_SEGREDO, json.dumps(r))

    def test_diagnostico_do_keepalive_leva_os_sinais_e_o_evento_saneia(self) -> None:
        d = ka.diagnostico_resposta(302, _Hdr({"Location": "/siaa_academico/i.jsf?e=access_denied"}), "",
                                    {"JSESSIONID": "x"}, module="academico", etapa="get")
        campos = ka.diagnostico_para_evento({"get": d})
        self.assertEqual((campos["get_marca"], campos["get_familia"], campos["get_caminho"], campos["get_destino"]),
                         ("query", "acesso_negado", "mesmo_modulo", "siaa_outro"))
        ev = conexao.evento(em="2026-12-16T00:00:00Z", modulo="academico", classe="sessao_expirada",
                            get_marca="url-inteira", ping_vs_formato="x", queda_sinal="causa", retorno="talvez",
                            queda_s="10", **{k: v for k, v in campos.items() if k != "get_marca"})
        self.assertEqual((ev["get_marca"], ev["ping_vs_formato"], ev["queda_sinal"], ev["retorno"], ev["queda_s"]),
                         (None, None, None, None, None))
        self.assertEqual(ev["get_familia"], "acesso_negado")

    def test_falha_dos_sinais_nao_apaga_o_diagnostico_do_85(self) -> None:
        from unittest.mock import patch

        with patch.object(cq, "sinais_resposta", side_effect=RuntimeError("x")):
            d = ka.diagnostico_resposta(302, _Hdr({"Location": "/siaa_academico/login.jsf"}), "", {})
        self.assertEqual((d["destino"], d.get("sinais_falha")), ("siaa_login", True))
        self.assertTrue(ka.diagnostico_para_evento({"get": d})["diag_falha"])


# --- X2 ------------------------------------------------------------------------------------------

class _Exec:
    """Execuções conhecidas (início, fim) — o mesmo critério da leitura do arquivo."""

    def __init__(self, *janelas) -> None:
        self.janelas = [(T(a), T(b)) for a, b in janelas]

    def __call__(self, inicio, fim):
        return sum(1 for a, b in self.janelas if inicio <= a <= fim or a <= inicio <= b)


def replay(seq, execucoes=None):
    """seq: (iso, classe, identidade, campos). Devolve os extras de cada observação."""
    r = cq.Rastreador(execucoes=execucoes or _Exec())
    return [r.observar("academico", classe, T(t), idt, campos or {}) for t, classe, idt, campos in seq]


_SIAA_OUTRO = {"ping_destino": "siaa_outro", "ping_familia": "nenhuma", "get_destino": "siaa_outro",
               "get_familia": "nenhuma"}


class RetornosHistoricosTest(unittest.TestCase):
    def _caso(self, seq, segundos, execucoes=None, esperado="mesma_sessao"):
        extras = replay(seq, execucoes)
        abertura = next(e for e in extras if "queda_sinal" in e)
        self.assertEqual(abertura, {"queda_sinal": "indeterminado"})  # 302 no SIAA sem marca: sem causa
        retorno = next(e for e in extras if "retorno" in e)
        self.assertEqual(retorno, {"retorno": esperado, "queda_s": segundos})

    def test_0112_1406(self) -> None:
        self._caso([("2026-12-01T14:00:24Z", "disponivel", ident(), None),
                    ("2026-12-01T14:06:43Z", "sessao_expirada", ident(), _SIAA_OUTRO),
                    ("2026-12-01T14:13:56Z", "disponivel", ident(), None)], 433)

    def test_0112_1435(self) -> None:
        self._caso([("2026-12-01T14:13:56Z", "disponivel", ident(), None),
                    ("2026-12-01T14:35:49Z", "sessao_expirada", ident(), _SIAA_OUTRO),
                    ("2026-12-01T14:41:26Z", "disponivel", ident(), None)], 337)

    def test_0112_1817_com_segundo_302_e_pausas(self) -> None:
        # As pausas (adiados) não chegam ao rastreador; o segundo 302 não reabre a falha.
        self._caso([("2026-12-01T18:12:20Z", "disponivel", ident(), None),
                    ("2026-12-01T18:17:46Z", "sessao_expirada", ident(), _SIAA_OUTRO),
                    ("2026-12-01T18:24:38Z", "sessao_expirada", ident(), _SIAA_OUTRO),
                    ("2026-12-01T18:44:02Z", "disponivel", ident(), None)], 1576)

    def test_0912_1813(self) -> None:
        self._caso([("2026-12-09T18:07:21Z", "disponivel", ident(), None),
                    ("2026-12-09T18:13:20Z", "sessao_expirada", ident(), _SIAA_OUTRO),
                    ("2026-12-09T18:18:44Z", "disponivel", ident(), None)], 324)

    def test_controle_1412_com_execucao_no_intervalo(self) -> None:
        self._caso([("2026-12-14T16:17:04Z", "disponivel", ident(), None),
                    ("2026-12-14T16:24:54Z", "sessao_expirada", ident(), _SIAA_OUTRO),
                    ("2026-12-14T16:32:11Z", "disponivel", ident(), None)], 437,
                   execucoes=_Exec(("2026-12-14T16:25:30Z", "2026-12-14T16:31:00Z")),
                   esperado="mesma_sessao_com_execucao")


class RetornoOutrosTest(unittest.TestCase):
    def _retorno(self, antes, depois, execucoes=None):
        extras = replay([("2026-12-16T18:35:51Z", "disponivel", antes, None),
                         ("2026-12-16T18:41:59Z", "sessao_expirada", antes, _SIAA_OUTRO),
                         ("2026-12-16T19:00:00Z", "disponivel", depois, None)], execucoes)
        return extras[-1]["retorno"]

    def test_publicacao_nova(self) -> None:
        self.assertEqual(self._retorno(ident(), ident(jsid="b" * 64, pub="q" * 32, origem="publicacao")),
                         "publicacao")

    def test_semeadura_manual_e_cookie_trocado_sem_publicacao(self) -> None:
        self.assertEqual(self._retorno(ident(), ident(jsid="b" * 64, pub=None, origem="manual")),
                         "intervencao_externa")
        self.assertEqual(self._retorno(ident(), ident(jsid="b" * 64)), "intervencao_externa")

    def test_sem_evidencia_suficiente_fica_indeterminado(self) -> None:
        self.assertEqual(self._retorno(None, ident()), "indeterminado")
        self.assertEqual(self._retorno(ident(), None), "indeterminado")
        self.assertEqual(self._retorno(ident(pub=None), ident(pub=None)), "indeterminado")
        self.assertEqual(self._retorno(ident(), ident(), execucoes=lambda a, b: None), "indeterminado")

    def test_reinicio_sem_falha_aberta_nao_atribui(self) -> None:
        extras = replay([("2026-12-16T18:41:59Z", "sessao_expirada", ident(), _SIAA_OUTRO),
                         ("2026-12-16T19:00:00Z", "disponivel", ident(), None)])
        self.assertEqual(extras, [{}, {}])

    def test_sinais_de_abertura(self) -> None:
        casos = [("indisponivel_siaa", {}, "aplicacao_indisponivel"),
                 ("sessao_expirada", {"get_destino": "entra"}, "autenticacao_externa"),
                 ("sessao_expirada", {"ping_familia": "apm"}, "autenticacao_externa"),
                 ("sessao_expirada", {"get_familia": "acesso_negado"}, "acesso_negado"),
                 ("sessao_expirada", {"get_destino": "siaa_login"}, "login_siaa"),
                 ("sessao_expirada", {"ping_familia": "texto_sessao"}, "login_siaa"),
                 ("sessao_expirada", _SIAA_OUTRO, "indeterminado"),
                 ("inconclusivo", {}, "indeterminado")]
        for classe, campos, esperado in casos:
            with self.subTest(classe=classe, campos=campos):
                extras = replay([("2026-12-16T18:35:51Z", "disponivel", ident(), None),
                                 ("2026-12-16T18:41:59Z", classe, ident(), campos)])
                self.assertEqual(extras[-1], {"queda_sinal": esperado})

    def test_execucoes_do_arquivo(self) -> None:
        import tempfile
        from pathlib import Path
        from unittest.mock import patch

        from src import renovacao

        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "renovacao_execucoes.jsonl"
            p.write_text("\n".join(json.dumps(x) for x in [
                {"id": "rn-1", "inicio": "2026-12-14T16:25:30Z"},
                {"id": "rn-1", "inicio": "2026-12-14T16:25:30Z", "fim": "2026-12-14T16:31:00Z"},
                {"id": "rn-2", "inicio": "2026-12-14T10:00:00Z", "fim": "2026-12-14T10:05:00Z"}]) + "\n")
            with patch.object(renovacao, "execucoes_path", return_value=p):
                self.assertEqual(cq.execucoes_entre(T("2026-12-14T16:24:54Z"), T("2026-12-14T16:32:11Z")), 1)
                self.assertEqual(cq.execucoes_entre(T("2026-12-14T11:00:00Z"), T("2026-12-14T12:00:00Z")), 0)
            with patch.object(renovacao, "execucoes_path", return_value=Path(d) / "nao-existe"):
                self.assertIsNone(cq.execucoes_entre(T("2026-12-14T11:00:00Z"), T("2026-12-14T12:00:00Z")))


# --- ponta a ponta pelo Agendador: só campos novos, nenhuma decisão muda --------------------------

class AgendadorTest(_Worker):
    def _ciclo(self, seq):
        fila = list(seq)

        def ciclo():
            classe, idt = fila.pop(0)
            ok = classe == "disponivel"
            return [{"module": "academico", "alive": ok, "status": 200 if ok else 302, "classe": classe,
                     "motivo": "ping_ok" if ok else "login_confirmado_get", "etapa": "ping" if ok else "get_inicial",
                     "modo": "jsf", "rotated": [], "identidade": idt,
                     "diagnostico": None if ok else {"ping": {"destino": "siaa_outro", "jsessionid": "alterado",
                                                              "afinidade": "nao_recebido", "marca": "query",
                                                              "familia": "acesso_negado", "caminho": "mesmo_modulo"}}}]
        return ciclo

    def test_retorno_espontaneo_gravado_sem_mudar_classe_nem_renovacao(self) -> None:
        self.publicar_os_dois()
        w = ka.Agendador(180, "jsf", relogio=self.relogio,
                         ciclo=self._ciclo([("disponivel", ident()), ("sessao_expirada", ident()),
                                            ("disponivel", ident())]))
        with unittest.mock.patch.object(cq, "execucoes_entre", return_value=0):
            w._rastreador = cq.Rastreador(execucoes=lambda a, b: 0)
            estados = []
            for _ in range(3):
                self.tick(w)
                estados.append(w.modulos["academico"]["precisa_renovacao"])
                self.relogio.avancar(minutes=8)
        evs = [e for e in self.eventos() if e["modulo"] == "academico"]
        self.assertEqual([e["classe"] for e in evs], ["disponivel", "sessao_expirada", "disponivel"])
        self.assertEqual(estados, [False, True, False])  # a evidência da renovação é a de sempre
        self.assertEqual((evs[1]["queda_sinal"], evs[1]["ping_marca"], evs[1]["ping_familia"]),
                         ("acesso_negado", "query", "acesso_negado"))
        self.assertEqual((evs[2]["retorno"], evs[2]["queda_s"]), ("mesma_sessao", 480))
        texto = json.dumps(evs)
        self.assertNotIn("a" * 64, texto)
        self.assertNotIn("p" * 32, texto)

    def test_rastreador_com_erro_nao_impede_o_evento(self) -> None:
        self.publicar_os_dois()
        w = ka.Agendador(180, "jsf", relogio=self.relogio, ciclo=self._ciclo([("sessao_expirada", ident())]))

        class _Quebrado:
            def observar(self, *a, **k):
                raise RuntimeError("x")

        w._rastreador = _Quebrado()
        self.tick(w)
        ev = [e for e in self.eventos() if e["modulo"] == "academico"][-1]
        self.assertEqual((ev["classe"], ev["motivo"], ev["queda_sinal"], ev["retorno"]),
                         ("sessao_expirada", "login_confirmado_get", None, None))


if __name__ == "__main__":
    unittest.main()
