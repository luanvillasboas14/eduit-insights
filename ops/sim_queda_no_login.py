"""Queda (executor some) na etapa X, todos os dias. API REAL. arg1=raiz arg2=cenario arg3=como: reinicio|lease"""
import sys, os
from datetime import timedelta
from unittest.mock import patch
root, sel, como = sys.argv[1:4]; sys.path.insert(0, root); os.chdir(root)
from src import renovacao as rn, session_store
from tests import test_autonomia_abertura as ab
E = {"Q1 antes do login": [rn.ETAPAS[0]],
     "Q2 no login local, sem aviso de credencial": [rn.ETAPAS[0], "login_local"],
     "Q3 credencial enviada e avisada": ["login_local", "credenciais_enviadas"],
     "Q4 no login remoto, TOTP saiu sem aviso": ["login_local", "login_remoto"],
     "Q5 durante a coleta": ["login_local", "credenciais_enviadas", "login_remoto", "autenticado", "coleta_academico"],
     "Q6 publicacao parcial (Academico publicado)": ["login_local", "credenciais_enviadas", "login_remoto", "autenticado", "coleta_academico", "PUB"]}
nome = next(n for n in E if n.startswith(sel)); et = E[nome]
class H(ab.AberturaTest):
    pedidos = []
    def runTest(self): pass
    def rodar(self, ex, t, dur, corpo):
        for i, e in enumerate(et):
            if e == "PUB":
                self.serie += 1; session_store.save_module_cookies("academico", f"JSESSIONID=f{self.serie}", publicacao_id=f"{self.serie:032x}"); self.vivo["academico"] = True
            else: rn.progresso(ex, {"etapa": e}, t + timedelta(seconds=5 * i))
        fim = t + timedelta(seconds=60)
        if como == "reinicio": rn.interrompida(ex, {"motivo": "reinicio_executor"}, fim)
        return fim if como == "reinicio" else t + timedelta(seconds=200)
    def sondar(self, t, *a, **k):
        r = super().sondar(t, *a, **k)
        if r.get("acao") == "renovar": H.pedidos.append("+".join(m[:4] for m in r["modulos"]))
        return r
h = H(); h.setUp(); dias = []
try:
    with patch.dict(ab.CENARIOS, {"x": (ab.AMBOS, None, [lambda sol: (60, dict(estado='falhou', login='falhou', erro='login_falhou', credenciais_enviadas=False, modulos=ab._mods(sol)))] * 9, None)}):
        for i, d in enumerate((17, 18, 19, 20, 21, 23, 24)):
            h.vivo = dict.fromkeys(ab.AMBOS, False); dias.append(h.manha("x", dict(ab.PROPOSTA), dia=d, ate=(9, 0), novo=i == 0)["execs"])
finally: h.tearDown()
print(f"{os.path.basename(root):9} {como:8} {nome:45} exec/dia={dias} {H.pedidos}")
