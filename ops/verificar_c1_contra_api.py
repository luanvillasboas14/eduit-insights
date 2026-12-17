"""Verificação offline do #94 contra a API (main 4b59f7c). Copiar para tests/ de um checkout da
API e rodar: python -m unittest tests.verificar_c1_contra_api. Não toca produção."""
import os, unittest
from datetime import timedelta
from unittest.mock import patch
from src import renovacao, session_store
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

# Situação 4 (Acadêmico publicado, falha no Financeiro) e incerta sem credencial (17/12).
def mods(acad_pub):
    return {"academico": {"coleta": "ok", "http": 200, "publicacao": acad_pub, "vinculo": "publicacao",
                          "sessao_validada": True},
            "financeiro": {"coleta": "falhou", "http": None, "publicacao": "nao_executada", "vinculo": "publicacao",
                           "sessao_validada": False}}


class Situacao4E_IncertaSemCredencial(_V2):
    def base(self, rep):
        self.ativar()
        self.expira("academico", "financeiro", em=T0 - timedelta(seconds=30))
        r = self.sondar(T0)
        ex = r["execucao_id"]
        renovacao.progresso(ex, {"etapa": "credenciais_enviadas"}, T0 + timedelta(seconds=20))
        renovacao.progresso(ex, {"etapa": "coleta_financeiro"}, T0 + timedelta(seconds=120))
        return ex

    def test_academico_preservado(self):
        for rep in (True, False):
            with self.subTest(rep=rep):
                self.setUp()
                with patch.dict(os.environ, {renovacao.REPETICAO_ENV: "1" if rep else ""}):
                    ex = self.base(rep)
                    # Simula a publicação real do Acadêmico: arquivo novo (hash novo) + keepalive 200.
                    session_store.save_module_cookies("academico", "JSESSIONID=novo-acad; TS01=x")
                    c = renovacao.concluir(ex, {"estado": "incerta", "login": "ok", "erro": "saida_inesperada",
                                                "credenciais_enviadas": True, "duracao_ms": 150000,
                                                "modulos": mods("ok")}, T0 + timedelta(seconds=150))
                    est = renovacao.ler_estado()[0]
                    ult = est.get("ultima_execucao") or {}
                    ep = est.get("episodio") or {}
                    me = ep.get("modulos_estado", {})
                    print("\nrep", rep, "final", ult.get("estado"), ult.get("resultado"),
                          "acad", {k: me.get("academico", {}).get(k) for k in ("resolvido", "bloqueado", "bloqueio_motivo", "tentativas_automaticas")},
                          "fin", {k: me.get("financeiro", {}).get(k) for k in ("resolvido", "bloqueado", "bloqueio_motivo", "tentativas_automaticas")})
                    novas = []
                    for k in range(1, 73):
                        agora = T0 + timedelta(minutes=5 * k)
                        self.ka({"academico": "disponivel", "financeiro": "sessao_expirada"}, agora - timedelta(seconds=20))
                        r2 = self.sondar(agora)
                        if r2.get("acao") == "renovar":
                            novas.append((k, renovacao.ler_estado()[0]["execucao_atual"]["modulos_solicitados"]))
                            renovacao.concluir(r2["execucao_id"], {"estado": "cancelada", "credenciais_enviadas": False},
                                               agora + timedelta(seconds=5))
                    st = renovacao.status(T0 + timedelta(hours=6, minutes=1))
                    print("   novas", novas, "estado", st.get("estado"), st.get("motivo_estado"))
                    self.assertFalse(any("academico" in m for _, m in novas))
                    self.assertEqual(novas, [])
                self.tearDown()

    def test_incerta_sem_credencial_aceita_e_nao_repete(self):
        with patch.dict(os.environ, {renovacao.REPETICAO_ENV: "1"}):
            self.ativar()
            self.expira("academico", "financeiro", em=T0 - timedelta(seconds=30))
            ex = self.sondar(T0)["execucao_id"]
            renovacao.progresso(ex, {"etapa": "login_local"}, T0 + timedelta(seconds=10))
            renovacao.concluir(ex, {"estado": "incerta", "login": "nao_executado", "erro": "saida_inesperada",
                                    "credenciais_enviadas": False, "duracao_ms": 1000}, T0 + timedelta(seconds=30))
            print("\nincerta sem cred:", renovacao.ler_estado()[0]["ultima_execucao"]["estado"])
            novas = 0
            for k in range(1, 73):
                agora = T0 + timedelta(minutes=5 * k)
                self.expira("academico", "financeiro", em=agora - timedelta(seconds=20))
                r2 = self.sondar(agora)
                if r2.get("acao") == "renovar":
                    novas += 1
                    renovacao.concluir(r2["execucao_id"], {"estado": "cancelada", "credenciais_enviadas": False},
                                       agora + timedelta(seconds=5))
            print("   novas", novas)
            self.assertEqual(novas, 0)


if __name__ == "__main__":
    unittest.main()
