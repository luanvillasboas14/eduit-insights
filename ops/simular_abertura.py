"""Simulação offline da abertura das 07:30 com a API real (copiar para tests/ e rodar)."""
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import patch
from src import conexao, renovacao
from tests.test_diagnostico_v2 import _V2

ABRE = datetime(2026, 12, 22, 10, 30, 20, tzinfo=timezone.utc)   # terça 07:30:20 local
ONTEM = datetime(2026, 12, 21, 20, 0, tzinfo=timezone.utc)       # segunda 17:00 local


class Abertura(_V2):
    def agenda_real(self):
        conexao.gravar_json_atomico(conexao.agenda_path(), {"ativa": True, "dias": [0, 1, 2, 3, 4, 5],
                                                            "inicio": "07:30", "fim": "23:51", "versao": 1})

    def ver(self, nome, agora, executor_vivo=True):
        st = renovacao.status(agora)
        r = self.sondar(agora) if executor_vivo else {"acao": "-"}
        ep = st.get("episodio") or {}
        orc = ep.get("orcamento") or {}
        print(f"{nome:36s} estado={st['estado']:20s} motivo={st['motivo_estado']:26s} proxima={st['proxima_acao']:20s} "
              f"sondar={r.get('acao'):8s} mods={(renovacao.ler_estado()[0].get('execucao_atual') or {}).get('modulos_solicitados')} "
              f"orc={orc.get('execucoes')}/{orc.get('limite')}")
        return r

    def preparar(self):
        self.agenda_real()
        self.ativar()

    def falha_ontem(self, erro, login):
        self.expira("academico", "financeiro", em=ONTEM)
        r = self.sondar(ONTEM + timedelta(seconds=5))
        renovacao.progresso(r["execucao_id"], {"etapa": "credenciais_enviadas"}, ONTEM + timedelta(seconds=20))
        self.concluir(r["execucao_id"], "falhou", ONTEM + timedelta(seconds=60), login=login, pub="nao_executada",
                      erro=erro)

    def test_cenarios(self):
        print()

        def normal():
            self.preparar()
            self.expira("academico", "financeiro", em=ABRE - timedelta(seconds=10))
            self.ver("S0 normal (as duas expiradas)", ABRE)

        def so_um():
            self.preparar()
            self.expira("academico", em=ABRE - timedelta(seconds=10))
            self.ver("S0b so o Academico expirado", ABRE)

        def orcamento():
            self.preparar()
            self.falha_ontem("coleta_falhou", "ok")
            est = renovacao.ler_estado()[0]
            est["episodio"]["orcamento"]["execucoes"] = 3
            for d in est["episodio"]["modulos_estado"].values():
                d.update(bloqueado=False, repetir=True)
            renovacao._gravar_estado(est)
            self.expira("academico", "financeiro", em=ABRE - timedelta(seconds=10))
            self.ver("S1 orcamento esgotado ontem", ABRE)

        def bloqueado():
            self.preparar()
            self.falha_ontem("conta_divergente", "falhou")
            self.expira("academico", "financeiro", em=ABRE - timedelta(seconds=10))
            self.ver("S2 episodio bloqueado ontem", ABRE)

        def executor():
            self.preparar()
            self.expira("academico", "financeiro", em=ABRE - timedelta(seconds=10))
            self.ver("S3 executor parado (+0)", ABRE, executor_vivo=False)
            self.expira("academico", "financeiro", em=ABRE + timedelta(minutes=15))
            self.ver("S3 executor parado (+15 min)", ABRE + timedelta(minutes=15, seconds=10), executor_vivo=False)
            self.expira("academico", "financeiro", em=ABRE + timedelta(minutes=30))
            self.ver("S3 executor volta (+30 min)", ABRE + timedelta(minutes=30, seconds=10))

        def suspensa():
            self.preparar()
            versao = renovacao.ler_estado()[0]["config"]["versao"]
            renovacao.salvar_suspensao({"suspensa": True, "versao": versao}, ONTEM)
            self.expira("academico", "financeiro", em=ABRE - timedelta(seconds=10))
            self.ver("S4 renovacao suspensa", ABRE)

        def institucional():
            self.preparar()
            self.ka({"academico": "indisponivel_siaa", "financeiro": "indisponivel_siaa"}, ABRE - timedelta(seconds=10))
            self.ver("S5 SIAA indisponivel (503/rede)", ABRE)
            self.expira("academico", "financeiro", em=ABRE + timedelta(minutes=20))
            self.ver("S5 SIAA volta expirado (+20 min)", ABRE + timedelta(minutes=20, seconds=10))

        def noite():
            self.preparar()
            self.expira("academico", "financeiro", em=ABRE - timedelta(hours=8))
            self.ver("S6 expira 23:30 local (aberta)", ABRE - timedelta(hours=8) + timedelta(seconds=10))
            self.ver("S6 ... 01:30 local (fechada)", ABRE - timedelta(hours=6))

        for f in (normal, so_um, orcamento, bloqueado, executor, suspensa, institucional, noite):
            self.setUp()
            try:
                with patch.dict(os.environ, {renovacao.REPETICAO_ENV: "1"}):
                    f()
            except Exception as exc:
                print(f.__name__, "ERRO", type(exc).__name__, exc)
            finally:
                self.tearDown()
