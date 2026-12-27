"""Ponta a ponta offline: ``Renovador.executar`` e ``ApiRenovacao`` REAIS falando com a API REAL.

O que é simulado: o processo da prova (linhas prontas), o relógio, o keepalive e o transporte HTTP, que chama as
funções da API direto e pode perder, atrasar ou inverter mensagens. O renovador manda todo o progresso que manda em
produção, inclusive o ``finalizando`` que antecede qualquer conclusão, com ou sem login.

Uso: PP_API=<raiz da API> [PP_EXEC=<raiz do executor>] [PP_FLAGS=TD] python ops/ponta_a_ponta.py [cenário ...]
``T`` liga a classificação técnica nas duas pontas; ``D`` liga SIAA_RENOVACAO_TECNICA_UMA_POR_DIA.
Saída: execuções por dia, em sete dias úteis de falha repetida; ``R`` = a falha acontece só na primeira execução.
"""

from __future__ import annotations

import contextlib
import inspect
import io
import os
import sys
import tempfile
import threading
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

AQUI = Path(__file__).resolve().parents[1]
RAIZ = Path(os.environ.get("PP_EXEC") or AQUI).resolve()
API = Path(os.environ["PP_API"]).resolve()
FLAGS = os.environ.get("PP_FLAGS", "")
sys.path[:0] = [str(RAIZ / "mfa_totp_test"), str(API)]

from canvas_remote import renovador as rv  # noqa: E402
from src import renovacao  # noqa: E402
from tests import test_autonomia_abertura as ab  # noqa: E402

LOGS = AQUI / "mfa_totp_test" / "canvas_remote" / "fixtures" / "renovador_logs"
FIM_DESCONECTADO = ["t=48.0s observado desconectado canvas=existente", "t=49.0s acao reconectar unica",
                    "t=60.0s parado desconectado persistente apos reconectar", "termino_execucao x"]
CAPTURA = "t=47.0s inicio captura canvas"
REMOTO = [CAPTURA, "t=48.0s observado remoto estado=senha ambiguo=nao canvas=sim"]
SENHA_R = ["t=50.0s intencao credencial senha remoto", "t=51.0s acao senha senha do cofre"]
TOTP_R = ["t=55.0s intencao credencial totp remoto", "t=56.0s acao totp codigo do cofre"]
TRACE = ["Traceback (most recent call last)", "RuntimeError: x"]


def base(arquivo: str) -> list[str]:
    """Linhas reais até o recurso, sem o fim da execução."""
    saida = []
    for linha in (LOGS / arquivo).read_text(encoding="utf-8").splitlines():
        if linha.startswith(("termino_execucao", "Traceback")):
            break
        saida.append(linha)
    return saida


L23 = base("rn-db5c5aef.txt")
FIM = ["termino_execucao x"]
# nome: (linhas da prova, trava até o prazo, defeito do transporte)
CENARIOS = {
    "L22 desconexão real de 22/12": (base("rn-466e5649.txt") + FIM_DESCONECTADO, False, None),
    "L23 desconexão real de 23/12": (L23 + FIM_DESCONECTADO, False, None),
    "L25 desconexão real de 25/12": (base("rn-97450b26.txt") + FIM_DESCONECTADO, False, None),
    "C1 progresso remoto, evidência técnica local": (L23 + [CAPTURA] + FIM_DESCONECTADO, False, None),
    "C2 idem, credencial reenviada depois do remoto": (L23 + [CAPTURA] + FIM_DESCONECTADO, False, "perde_1a_credencial"),
    "C3 idem, remoto chega antes da credencial": (L23 + [CAPTURA] + FIM_DESCONECTADO, False, "inverte"),
    "C4 idem, aviso do remoto perdido": (L23 + [CAPTURA] + FIM_DESCONECTADO, False, "perde_remoto"),
    "S1 senha e TOTP remotos, exceção": (L23 + REMOTO + SENHA_R + TOTP_R + TRACE, False, None),
    "S2 senha e TOTP remotos, prazo do renovador": (L23 + REMOTO + SENHA_R + TOTP_R, True, None),
    "S3 senha e TOTP remotos, tempo esgotado": (L23 + REMOTO + SENHA_R + TOTP_R + ["t=300s parado tempo esgotado"] + FIM, False, None),
    "S4 TOTP remoto, prazo, aviso remoto perdido": (L23 + REMOTO + SENHA_R + TOTP_R, True, "perde_remoto"),
    "S5 senha local, prazo do renovador": (L23, True, None),
}


class Resposta:
    def __init__(self, codigo, corpo):
        self.status_code, self._corpo = codigo, corpo

    def json(self):
        return self._corpo


class Processo:
    pid = 1

    def __init__(self, linhas, travar):
        self._linhas, self._fim = linhas, threading.Event()
        self.returncode = None
        if not travar:
            self._fim.set()

    @property
    def stdout(self):
        yield from (linha + "\n" for linha in self._linhas)
        self._fim.wait()

    def poll(self):
        return 1 if self._fim.is_set() else None

    def wait(self, timeout=None):
        self._fim.wait(timeout)
        return self.poll()

    def _sair(self, *_a):
        self._fim.set()

    send_signal = terminate = kill = _sair


class Transporte:
    """HTTP trocado por chamada direta. ``defeito`` mexe só em ``progresso``; o relato final chega sempre."""

    def __init__(self, t, defeito):
        self.t, self.defeito, self.vistos, self.guardado, self.corpo = t, defeito, [], None, None
        self.perdeu = False

    def _api(self, funcao, *args):
        self.t += timedelta(seconds=5)
        try:
            return Resposta(200, funcao(*args, self.t))
        except renovacao.Recusa as exc:
            return Resposta(getattr(exc, "status", 409), {"erro": str(exc)})

    def __call__(self, url, json=None, **_k):
        ex, rota = url.rstrip("/").split("/")[-2:]
        if rota == "progresso":
            etapa = json["etapa"]
            if self.defeito == "perde_1a_credencial" and etapa == "credenciais_enviadas" and "login_remoto" not in self.vistos:
                return Resposta(503, {})
            if self.defeito == "perde_remoto" and etapa == "login_remoto":
                return Resposta(503, {})
            if self.defeito == "inverte" and etapa == "credenciais_enviadas" and self.guardado is None:
                self.guardado = json  # fica retida no servidor e só é processada depois do remoto
                return Resposta(200, {"ok": True})
            self.vistos.append(etapa)
            r = self._api(renovacao.progresso, ex, json)
            if etapa == "login_remoto" and self.guardado:
                self.vistos.append("credenciais_enviadas")
                self._api(renovacao.progresso, ex, self.guardado)
            return r
        self.corpo = json
        return self._api(renovacao.concluir if rota == "concluir" else renovacao.interrompida, ex, json)


class PontaAPonta(ab.AberturaTest):
    cenario = None

    def runTest(self):
        pass

    def sondar(self, agora, *a, **k):
        r = super().sondar(agora, *a, **k)
        if r.get("acao") == "renovar":
            self.oferta = r
        return r

    def rodar(self, ex_id, t, dur, corpo):
        if corpo.get("estado") == "concluida":
            return super().rodar(ex_id, t, dur, corpo)
        linhas, travar, defeito = CENARIOS[self.cenario]
        tr = Transporte(t, defeito)
        with tempfile.TemporaryDirectory() as pasta, contextlib.redirect_stdout(io.StringIO()):
            dep = rv.Dependencias(api=rv.ApiRenovacao("http://api", "t", post=tr), diretorio=Path(pasta),
                                  executor_id="e", iniciar=lambda argv, env: Processo(linhas, travar), env_base={},
                                  prazo_total_s=1.0 if travar else 60.0, espera_sigint_s=0.2)
            r = rv.Renovador(dep)
            extra = {}
            if "oferta_tecnica" in inspect.signature(r.executar).parameters:
                extra["oferta_tecnica"] = self.oferta.get("classificacao_tecnica") is True and "T" in FLAGS
            r.executar(ex_id, tuple(self.oferta["modulos"]), **extra)
        ev = (tr.corpo or {}).get("evidencia") or {}
        self.relato = (tr.corpo["estado"], tr.corpo["erro"], ev.get("etapa"), ev.get("falha_tecnica"), tr.vistos)
        return max(tr.t, t + timedelta(seconds=dur))


def simular(nome: str, so_primeira: bool):
    novas = {"T": "SIAA_RENOVACAO_CLASSIFICACAO_TECNICA", "D": "SIAA_RENOVACAO_TECNICA_UMA_POR_DIA"}
    ab.NOMES = sorted(set(ab.NOMES) | set(novas.values()))
    flags = {**ab.PROPOSTA, **{v: "1" for k, v in novas.items() if k in FLAGS}}
    h = PontaAPonta()
    h.cenario = nome
    h.setUp()
    try:
        # Corpo fictício só para o relógio do harness; o que vale é o que o renovador real manda.
        vazio = lambda sol: (60, {"erro": "x", "login": "falhou", "credenciais_enviadas": False,  # noqa: E731
                                  "modulos": ab._mods(sol)})
        with patch.dict(ab.CENARIOS, {"x": (ab.AMBOS, None, [vazio] * (1 if so_primeira else 30), None)}), \
                patch.dict(os.environ, {"SIAA_RENOVACAO_CLASSIFICACAO_TECNICA": "1" if "T" in FLAGS else ""}):
            dias = []
            for i, d in enumerate((17, 18, 19, 20, 21, 23, 24)[: 2 if so_primeira else 7]):
                h.vivo = dict.fromkeys(ab.AMBOS, False)
                dias.append(h.manha("x", flags, dia=d, ate=(10, 0), novo=i == 0)["execs"])
        return dias, h.relato
    finally:
        h.tearDown()


def main() -> None:
    for nome in [n for n in CENARIOS if len(sys.argv) < 2 or n.split()[0] in sys.argv[1:]]:
        dias, rel = simular(nome, False)
        r, _ = simular(nome, True)
        print(f"{nome:48} {sum(dias)} {dias} R={r} | {rel[0]} {rel[1]} etapa={rel[2]} tec={rel[3]} | {'>'.join(rel[4])}")


if __name__ == "__main__":
    main()
