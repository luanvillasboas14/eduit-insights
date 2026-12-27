"""Replay cruzado: renovador REAL (este ramo) + API REAL (ramo da correção) nos incidentes de 22, 23 e 25/12.

Para cada incidente, as linhas reais da prova (``fixtures/renovador_logs``) viram o corpo de ``concluir`` pelo
``resultado_da_prova`` real, com a oferta que a API real devolveu na atribuição. A API corre dois dias no harness
de abertura dela (``tests.test_autonomia_abertura``): o dia do incidente e a abertura seguinte.

Variantes do executor:
- ``prod``: linhas reais (a captura estoura; Traceback);
- ``#125``: as mesmas linhas até o recurso, seguidas da reconexão que falha (``parado desconectado
  persistente apos reconectar``), com a classificação desligada ou ligada.

Uso (na raiz deste ramo): REPLAY_API=<raiz do ramo da API> python ops/replay_classificacao_tecnica.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
API = Path(os.environ["REPLAY_API"]).resolve()
sys.path[:0] = [str(RAIZ / "mfa_totp_test"), str(API)]

from canvas_remote import renovador as rv  # noqa: E402
from src import renovacao  # noqa: E402
from tests import test_autonomia_abertura as ab  # noqa: E402

LOGS = RAIZ / "mfa_totp_test" / "canvas_remote" / "fixtures" / "renovador_logs"
INCIDENTES = {"22/12": "rn-466e5649.txt", "23/12": "rn-db5c5aef.txt", "25/12": "rn-97450b26.txt"}
RECONEXAO_FALHA = ["t=48.0s observado desconectado canvas=existente", "t=49.0s acao reconectar unica",
                   "t=60.0s parado desconectado persistente apos reconectar", "termino_execucao x"]
_OFERTA: list[bool] = []


def linhas(arquivo: str, variante: str) -> list[str]:
    todas = (LOGS / arquivo).read_text(encoding="utf-8").splitlines()
    if variante == "prod":
        return todas
    base = []
    for l in todas:
        if l.startswith(("termino_execucao", "Traceback")):
            break
        base.append(l)
    return base + RECONEXAO_FALHA


def executor(arquivo: str, variante: str, classificacao: bool):
    def montar(sol):
        if classificacao:
            os.environ[rv.CLASSIFICACAO_TECNICA_ENV] = "1"
        else:
            os.environ.pop(rv.CLASSIFICACAO_TECNICA_ENV, None)
        oferta = bool(_OFERTA and _OFERTA[-1]) and classificacao
        r = rv.resultado_da_prova(linhas(arquivo, variante), 1, oferta_tecnica=oferta)
        corpo = r.corpo()
        corpo["modulos"] = ab._mods(sol)
        return 60, corpo
    return montar


class Replay(ab.AberturaTest):
    def runTest(self):  # pragma: no cover - só para instanciar
        pass

    def sondar(self, agora, *a, **k):
        r = super().sondar(agora, *a, **k)
        if r.get("acao") == "renovar":
            _OFERTA.append(r.get("classificacao_tecnica") is True)
        return r


def rodar(arquivo, variante, exec_classif, api_classif):
    flags = dict(ab.PROPOSTA)
    if api_classif:
        flags[renovacao.CLASSIFICACAO_TECNICA_ENV] = "1"
    ab.NOMES = sorted(set(ab.NOMES) | {renovacao.CLASSIFICACAO_TECNICA_ENV})
    ab.CENARIOS["x"] = (ab.AMBOS, None, [executor(arquivo, variante, exec_classif), ab.ok()], None)
    t = Replay()
    t.setUp()
    try:
        _OFERTA.clear()
        d1 = t.manha("x", flags, ate=(23, 50))
        erro = next((c for _a, o, c in d1["linha"] if o == "fim"), "-")
        t.vivo = dict.fromkeys(ab.AMBOS, False)
        d2 = t.manha("x", flags, dia=18, novo=False, ate=(12, 0))
        br = lambda d: (d - __import__("datetime").timedelta(hours=3)).strftime("%H:%M") if d else "nunca"  # noqa: E731
        return (erro, d1["execs"], br(d1["pronto"]["academico"]), d2["execs"], br(d2["pronto"]["academico"]),
                any(_OFERTA))
    finally:
        t.tearDown()
        os.environ.pop(rv.CLASSIFICACAO_TECNICA_ENV, None)


COMBINACOES = (
    ("prod", False, False, "produção hoje (API e executor implantados)"),
    ("#125", False, False, "#125, API implantada"),
    ("#125", False, True, "#125 sem classificação, API com a opção"),
    ("#125", True, False, "#125 + classificação, API implantada"),
    ("#125", True, True, "#125 + classificação, API com a opção"),
)


def main() -> None:
    print("| Incidente | Configuração | Erro relatado | Exec. dia 1 | Acadêmico dia 1 | Exec. abertura seguinte"
          " | Acadêmico dia 2 | Oferta |")
    print("|---|---|---|---|---|---|---|---|")
    for dia, arquivo in INCIDENTES.items():
        for variante, ec, ac, nome in COMBINACOES:
            e, x1, p1, x2, p2, of = rodar(arquivo, variante, ec, ac)
            print(f"| {dia} | {nome} | {e} | {x1} | {p1} | {x2} | {p2} | {'sim' if of else 'não'} |")


if __name__ == "__main__":
    main()
