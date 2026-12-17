"""Verificação offline do #94 contra a API (main 4b59f7c). Copiar para tests/ de um checkout da
API e rodar: python -m unittest tests.verificar_c1_contra_api. Não toca produção."""
import os, unittest
from datetime import timedelta
from unittest.mock import patch
from src import renovacao
from tests.test_renovacao import T0
from tests.test_diagnostico_v2 import _V2

def cenarios():
    # nome -> função(self, ex_id, t) que encerra a execução como o #94 encerraria
    def conc(estado, erro, **kw):
        return lambda s, ex, t: s.concluir(ex, estado, t, cred=True, erro=erro, **kw)
    def interrompida(motivo):
        return lambda s, ex, t: renovacao.interrompida(ex, {"motivo": motivo}, t)
    def nada(s, ex, t):  # relato perdido: nada chega; a API encerra por prazo/lease
        return None
    return {
        "falha_supervisao_incerta": conc("incerta", "saida_inesperada", login="falhou", pub="nao_executada"),
        "prazo_excedido_incerta": conc("incerta", "prazo_excedido", login="falhou", pub="nao_executada"),
        "cancelada_com_credencial": conc("cancelada", None, login="falhou", pub="nao_executada"),
        "falhou_login_falhou": conc("falhou", "login_falhou", login="falhou", pub="nao_executada"),
        "falhou_mfa_ambiguo": conc("falhou", "mfa_herdado_ou_ambiguo", login="falhou", pub="nao_executada"),
        "reinicio_executor": interrompida("reinicio_executor"),
        "prazo_local_interrompida": interrompida("prazo_excedido"),
        "relato_perdido": nada,
        # Referência (não é desfecho do #94): política aprovada de 1 repetição de coleta 302 com login ok.
        "coleta_302_login_ok": lambda s, ex, t: renovacao.concluir(ex, {"estado": "falhou", "login": "ok",
            "erro": "coleta_falhou", "credenciais_enviadas": True, "duracao_ms": 1000,
            "modulos": {m: {"coleta": "falhou", "http": 302, "publicacao": "nao_executada", "vinculo": "publicacao",
                            "sessao_validada": False} for m in ("academico", "financeiro")}}, t),
    }

class SemSegundaAutenticacao(_V2):
    def rodar(self, nome, fim, repeticao):
        with patch.dict(os.environ, {renovacao.REPETICAO_ENV: "1" if repeticao else ""}):
            self.ativar()
            t = T0
            self.expira("academico", "financeiro", em=t - timedelta(seconds=30))
            r = self.sondar(t)
            self.assertEqual(r.get("acao"), "renovar", r)
            ex = r["execucao_id"]
            renovacao.progresso(ex, {"etapa": "credenciais_enviadas"}, t + timedelta(seconds=20))
            fim(self, ex, t + timedelta(seconds=60))
            # Relato tardio depois do encerramento pela API (quando houver) não reabre nada.
            renovacao_extra = []
            novas = []
            for k in range(1, 73):  # 6 h em passos de 5 min, queda persistente e fresca
                agora = t + timedelta(minutes=5 * k)
                self.expira("academico", "financeiro", em=agora - timedelta(seconds=20))
                r2 = self.sondar(agora)
                if r2.get("acao") == "renovar":
                    novas.append((k, r2["execucao_id"]))
                    renovacao.concluir(r2["execucao_id"], {"estado": "cancelada", "credenciais_enviadas": False},
                                       agora + timedelta(seconds=5))
            return novas

    def test_matriz(self):
        resultados = {}
        for rep in (True, False):
            for nome, fim in cenarios().items():
                with self.subTest(nome=nome, repeticao=rep):
                    self.setUp()
                    try:
                        novas = self.rodar(nome, fim, rep)
                    finally:
                        self.tearDown()
                    resultados[(nome, rep)] = novas
                    if nome != "coleta_302_login_ok":
                        self.assertEqual(novas, [], f"{nome} rep={rep}: nova atribuição {novas}")
        print()
        for (n, rep), v in sorted(resultados.items()):
            print(f"{n:28s} repeticao={'sim' if rep else 'nao'} novas_atribuicoes={len(v)}")

if __name__ == "__main__":
    unittest.main()
