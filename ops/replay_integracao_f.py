"""Replay de integração dos prazos C e da extensão F com o código REAL da API e do renovador.

Reaproveita ``replay_prazos_abertura`` (relógio único, rede simulada, prova fictícia que imprime as
linhas no formato real). A diferença: aqui NÃO há protótipo. Os prazos C e a extensão F são os do
código dos PRs (``src.renovacao`` com ``_prazo_s``/``_extensao_s``; ``canvas_remote.renovador`` com
``Perfil``/``progresso_extensao``/arquivo de confirmação). A prova fictícia só imprime
``observado extensao vm total=Ns`` (formato real) e respeita o próprio prazo como a prova real:
login 300 s com ``SIAA_PROVA_LOGIN_S=300``, argumento do renovador e extensão EFETIVA (com
confirmação: a comprovada; sem confirmação: zero).

Versões misturadas: cada lado tem a própria opção (API: funções ``prazos_c_ativos`` e
``extensao_vm_ativa`` substituídas por constantes; executor: variáveis de ambiente que só o
renovador lê). Opção desligada = versão anterior (comprovado nos testes de cada PR: mesma resposta,
mesmo estado gravado, mesmos envios).

Uso: REPLAY_API=<src da API com F> REPLAY_EXEC=<mfa_totp_test do executor com F> python replay_integracao_f.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import replay_prazos_abertura as rp  # noqa: E402
from replay_prazos_abertura import R, VIVOS, Cenario, Mundo, renovacao, rv, ultima  # noqa: E402

_EXEC_ENVS = (rv.PRAZOS_C_ENV, rv.EXTENSAO_VM_ENV)


class ProvaReal(rp.ProvaFicticia):
    """Prova fictícia com a regra REAL da F: linhas ``observado extensao vm total=``; o prazo cresce
    só pelo efetivo (``sem_confirmacao``: a API não confirmou, então zero)."""

    def __init__(self, argv, cen, login_s, extensao, ganchos, sem_confirmacao=False) -> None:
        self._sem_confirmacao = sem_confirmacao
        super().__init__(argv, cen, login_s, extensao, ganchos)

    def _roteiro(self, c, prazo, login_s, extensao):
        if not extensao:
            return super()._roteiro(c, prazo, login_s, False)
        if not self._sem_confirmacao:
            linhas = super()._roteiro(c, prazo, login_s, True)
            return [(t, x.replace("observado extensao prazo total=", "observado extensao vm total=")
                     .replace("s motivo=inicializando_vm", "s")) for t, x in linhas]
        # Sem confirmação: os tempos são os de sem extensão; as linhas de comprovação saem do mesmo jeito.
        linhas = super()._roteiro(c, prazo, login_s, False)
        extra, total = [], 0
        for t, x in linhas:
            if "observado inicializando_vm" in x and total < rp.EXTENSAO_MAX_S:
                total += 10
                extra.append((t, f"t={t:.1f}s observado extensao vm total={total}s"))
        return sorted(linhas + extra, key=lambda par: par[0])


class MundoReal(Mundo):
    def __init__(self, api_c=True, api_f=True, exec_c=True, exec_f=True, sem_confirmacao=False) -> None:
        super().__init__("A")  # base A: os perfis C/F vêm do código real, não do harness
        self.flags = dict(api_c=api_c, api_f=api_f, exec_c=exec_c, exec_f=exec_f)
        self.sem_confirmacao = sem_confirmacao
        renovacao.prazos_c_ativos = lambda: self.flags["api_c"]
        renovacao.extensao_vm_ativa = lambda: self.flags["api_f"]
        self._aplicar_exec()
        self.envs: list[dict] = []

    def _aplicar_exec(self) -> None:
        for chave, ligado in ((rv.PRAZOS_C_ENV, self.flags["exec_c"]), (rv.EXTENSAO_VM_ENV, self.flags["exec_f"])):
            if ligado:
                os.environ[chave] = "1"
            else:
                os.environ.pop(chave, None)

    def ciclo(self) -> str:
        self._aplicar_exec()
        return super().ciclo()

    def _iniciar(self, argv, env):
        self.fila.i, self.fila.fim_entregue = 0, False
        self.dep.prazo_total_s = self.base_renov
        self.envs.append({k: v for k, v in env.items() if k.startswith("SIAA_PROVA_")})
        login = 300.0 if env.get("SIAA_PROVA_LOGIN_S") == "300" else 180.0
        extensao = "SIAA_PROVA_EXTENSAO_VM_MAX" in env
        p = ProvaReal(argv, self.cenario, login, extensao, self.ganchos, self.sem_confirmacao)
        p.cen_responde = self.cenario.responde_sigint
        self.fila.proc = p
        self.ganchos.setdefault("provas", []).append(round(R.t, 1))
        return p

    def fechar(self) -> None:
        for chave in _EXEC_ENVS:
            os.environ.pop(chave, None)
        super().fechar()


def _ex_api(m: MundoReal) -> dict:
    est = m.estado()
    return est.get("execucao_atual") or est.get("ultima_execucao") or {}


def rodar(cen: Cenario, *, rede=None, parar_em=None, **flags):
    m = MundoReal(**flags)
    m.cenario = cen
    if rede:
        rede(m.rede)
    if parar_em is not None:
        original = m.dep.agora
        m.dep.agora = lambda: (m.ren.parar.set() if R.t >= parar_em else None) or original()
    ciclo = m.ciclo()
    ex = _ex_api(m)
    res = ultima(m)
    envios = [c for c in m.rede.chamadas if c[1] == "progresso"]
    res.update(
        ciclo=ciclo, duracao=round(R.t, 1), sinais=m.ganchos.get("sinais", []),
        provas=len(m.ganchos.get("provas", [])), argv_prazo=None,
        prazo_api=ex.get("_prazo_s", renovacao.PRAZO_S), ext_api=ex.get("_extensao_s"),
        oferta=ex.get("_extensao_max_s"), env=m.envs[-1] if m.envs else {}, progresso=len(envios),
        log=[l for l in m.log() if "extensao_vm" in l or "prazos=" in l],
    )
    return m, res


def fmt(res: dict) -> str:
    mods = " ".join(f"{k[:3]}={c}/{p}" for k, (c, p) in res["mods"].items())
    sinais = ",".join(f"{s}@{t:.0f}" for s, t in res["sinais"]) or "-"
    env = ",".join(f"{k.replace('SIAA_PROVA_', '')}={v if 'ARQUIVO' not in k else '<arq>'}" for k, v in sorted(res["env"].items())) or "-"
    return (f"{res['estado']}/{res['erro'] or '-'} {mods} fim={res['duracao']:.0f}s sinais={sinais} "
            f"api: prazo={res['prazo_api']} oferta={res['oferta']} ext={res['ext_api']} | filho: {env} "
            f"tardio={res.get('relato_tardio')} provas={res['provas']}")


def sincronizacao() -> list[str]:
    out = ["## I. Sincronização API ↔ renovador ↔ prova (C + F ligados nos dois lados)"]
    casos = [
        ("VM 200 s + reconexão, rede normal", Cenario("vm200", vm=200, reconexao=10), {}),
        ("VM 300 s (acima do teto)", Cenario("vm300", vm=300, reconexao=10), {}),
        ("sem VM (extensão não se aplica)", Cenario("normal"), {}),
        ("tela desconhecida aos 55 s (extensão não se aplica)", Cenario("td", local=False, tela_desconhecida_em=55), {}),
        ("VM 200 s, rede de progresso fora 30–260 s (sem confirmação)",
         Cenario("vm200", vm=200, reconexao=10), dict(rede=lambda r: r.cair.append((30, 260, "progresso")), sem_confirmacao=True)),
        ("VM 200 s, resposta de um progresso perdida", Cenario("vm200", vm=200, reconexao=10),
         dict(rede=lambda r: r.perder_resposta.add("progresso"))),
        ("VM 200 s + coleta longa sem linhas (heartbeat)", Cenario("hb", vm=200, coleta=357, acad=167, silencio=(400, 700)), {}),
        ("VM 240 s + coleta lenta (publicação parcial)", Cenario("parcial", vm=240, reconexao=10, coleta=560, acad=167), {}),
        ("VM 240 s + prova travada (não sai no prazo)", Cenario("presa", vm=240, reconexao=10, coleta=900, presa=True), {}),
        ("VM 240 s + prova travada que ignora SIGINT", Cenario("presa2", vm=240, reconexao=10, coleta=900, presa=True,
                                                             responde_sigint=None), {}),
        ("execução fantasma: rede de progresso fora 1–200 s, VM 240, sem login local",
         Cenario("fantasma", local=False, vm=240), dict(rede=lambda r: r.cair.append((1, 200, "progresso")), sem_confirmacao=True)),
    ]
    for titulo, cen, kw in casos:
        m, res = rodar(cen, **kw)
        out.append(f"- {titulo}: {fmt(res)}")
        ext = [c for c in m.rede.chamadas if c[1] == "progresso" and c[2] != 200]
        if ext:
            out.append(f"  - progresso recusado/perdido: {ext[:6]}")
        if res["log"]:
            out.append(f"  - renovador: {res['log'][:4]}")
        _verificar(out, m, res)
        m.fechar()
    return out


def _verificar(out: list[str], m: MundoReal, res: dict) -> None:
    """Invariantes: a API nunca encerra antes do renovador; extensão só com oferta; nunca acima do
    teto; o arquivo da execução foi removido; uma prova por execução."""
    problemas = []
    if res["erro"] in ("prazo_excedido",) and res.get("relato_tardio"):
        problemas.append("API encerrou por prazo antes do relato do renovador")
    if res["ext_api"] and not res["oferta"]:
        problemas.append("extensão sem oferta")
    if (res["ext_api"] or 0) > rp.EXTENSAO_MAX_S:
        problemas.append("extensão acima do teto")
    if list(m.dep.diretorio.glob("*.extensao")) and m.ren.ler_atual() is None:
        problemas.append("arquivo de extensão esquecido")
    if res["provas"] != 1:
        problemas.append(f"provas={res['provas']}")
    out.append(f"  - invariantes: {'ok' if not problemas else 'FALHA ' + '; '.join(problemas)}")


def versoes() -> list[str]:
    out = ["## II. Versões misturadas e rollback (VM 200 s + reconexão)"]
    cen = Cenario("vm200", vm=200, reconexao=10)
    combinacoes = [
        ("API C+F, executor sem nada (executor anterior)", dict(api_c=True, api_f=True, exec_c=False, exec_f=False)),
        ("API sem nada (API anterior), executor C+F", dict(api_c=False, api_f=False, exec_c=True, exec_f=True)),
        ("API só C, executor C+F", dict(api_c=True, api_f=False, exec_c=True, exec_f=True)),
        ("API C+F, executor só C", dict(api_c=True, api_f=True, exec_c=True, exec_f=False)),
        ("API só F, executor só F (sem C)", dict(api_c=False, api_f=True, exec_c=False, exec_f=True)),
        ("API C+F, executor C+F", dict()),
        ("tudo desligado (produção hoje)", dict(api_c=False, api_f=False, exec_c=False, exec_f=False)),
    ]
    for titulo, flags in combinacoes:
        m, res = rodar(cen, **flags)
        out.append(f"- {titulo}: {fmt(res)}")
        _verificar(out, m, res)
        m.fechar()

    # Rollback no meio de uma execução F: desligar as opções não muda a execução em andamento.
    for titulo, lado in (("rollback da API aos 60 s", "api"), ("rollback do executor aos 60 s", "exec")):
        m = MundoReal()
        m.cenario = cen
        original = m.dep.agora

        def agora(m=m, lado=lado, original=original):
            if R.t >= 60:
                if lado == "api":
                    m.flags.update(api_c=False, api_f=False)
                else:
                    m.flags.update(exec_c=False, exec_f=False)
                    for chave in _EXEC_ENVS:
                        os.environ.pop(chave, None)
            return original()

        m.dep.agora = agora
        m.ciclo()
        res = ultima(m)
        ex = _ex_api(m)
        primeira = (res["estado"], res["erro"], ex.get("_prazo_s"), ex.get("_extensao_s"))
        # Próxima execução depois do rollback: perfil anterior.
        VIVOS.clear()
        R.t += 1800
        m.dep.agora = original
        m.cenario = Cenario("normal")
        m.ciclo()
        ex2 = _ex_api(m)
        out.append(f"- {titulo}: execução em andamento → {primeira[0]}/{primeira[1] or '-'} prazo={primeira[2]} "
                   f"ext={primeira[3]}; próxima → {ex2.get('estado')} prazo={ex2.get('_prazo_s', renovacao.PRAZO_S)} "
                   f"oferta={ex2.get('_extensao_max_s')} filho={m.envs[-1] if m.envs else {}}")
        m.fechar()
    return out


def mecanismos() -> list[str]:
    out = ["## III. Reinício, cancelamento e reentrega com a F ligada"]
    # Reinício do executor no meio da VM: interrompida/reinicio_executor; nada é reexecutado.
    m = MundoReal()
    m.cenario = Cenario("reinicio", vm=200, reconexao=10)
    original = m.dep.agora
    m.dep.agora = lambda: (m.ren.parar.set() if R.t >= 120 else None) or original()
    r1 = m.ciclo()
    ex = _ex_api(m)
    ext_antes = ex.get("_extensao_s")
    arquivos = sorted(p.name for p in m.dep.diretorio.glob("*.extensao"))
    novo = rv.Renovador(rp.replace(m.dep, agora=lambda: R.t))
    R.t += 20
    with rp.redirect_stdout(m.saida):
        r2 = novo.ciclo()
    u = ultima(m)
    out.append(f"- reinício aos 120 s durante a VM: ciclo={r1} ext_api_antes={ext_antes} arquivos_restantes={arquivos} "
               f"→ reinício: ciclo={r2} API={u['estado']}/{u['erro']} provas={len(m.ganchos.get('provas', []))}")
    m.fechar()

    # Reentrega do renovar (resposta do sondar perdida): mesma oferta, uma prova.
    m = MundoReal()
    m.cenario = Cenario("reentrega", vm=100)
    m.rede.perder_resposta.add("sondar")
    r1 = m.ciclo()
    R.t += 30
    r2 = m.ciclo()
    m.rede.repetir_renovar = True
    R.t += 30
    r3 = m.ciclo()
    ex = _ex_api(m)
    out.append(f"- resposta do sondar perdida + renovar repetido: ciclos={r1},{r2},{r3} provas={len(m.ganchos.get('provas', []))} "
               f"API={ex.get('estado')} ext={ex.get('_extensao_s')}")
    m.fechar()

    # Mensagens atrasadas/duplicadas direto na API: total absoluto, sem soma.
    m = MundoReal()
    r = renovacao.sondar({"executor_id": rp.EXECUTOR, "trava_livre": True}, R.dt())
    ex_id = r["execucao_id"]
    seq = [(5, 30), (6, 30), (7, 10), (8, 120), (9, 60), (10, 120)]
    vistos = [renovacao.progresso(ex_id, {"etapa": "login_local", "extensao_s": v}, R.dt())["extensao_s"]
              for _t, v in seq]
    out.append(f"- progresso fora de ordem/duplicado {[v for _t, v in seq]} → API guarda {vistos}")
    m.fechar()
    return out


def main() -> int:
    partes = []
    for bloco in (sincronizacao, versoes, mecanismos):
        partes += bloco() + [""]
    print("\n".join(partes))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
