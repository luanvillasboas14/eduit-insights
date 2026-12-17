"""F5 — Revisão adversarial do #92 (recuperação seletiva) e do contorno renovador/API. Só simulação.

uso: python adversarial_92.py <checkout_do_92> <checkout_do_renovador> [sementes=5000]

Parte A — propriedades da máquina de estados (recuperacao_seletiva.py, sem alteração) sob sequências
aleatórias reprodutíveis (semente = índice): resultados de coleta contraditórios, tempo restante
aleatório, limites da API, cancelamento em qualquer ponto, falhas de encerramento/login, módulos
saudáveis/expirados, pedidos contraditórios (alvo também saudável).
Parte B — sistema: API (uma execução por vez, reentrega, interrupção por reinício) + renovador
(atual.json/executadas) + máquina, com reinício no meio, perda de comunicação, persistência que falha
e dois pedidos concorrentes. Verifica as propriedades pedidas e imprime contraexemplos com semente.
Parte C — renovador real (canvas_remote/renovador.py) com os falsos do test_renovador: falha de gravação
de atual.json depois do filho iniciado.
"""
from __future__ import annotations

import io
import os
import random
import sys
import tempfile
import threading
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path

C92, CREN = sys.argv[1], sys.argv[2]
N = int(sys.argv[3]) if len(sys.argv) > 3 else 5000
sys.path.insert(0, os.path.join(C92, "mfa_totp_test"))
from canvas_remote import recuperacao_seletiva as rs  # noqa: E402

MODS = ("academico", "financeiro")
CLASSES = (rs.PROBE_200, rs.PROBE_302, rs.AVISO_EXPIRADA, rs.AVISO_INDISPONIVEL, rs.INTERFACE_COM_SESSAO_VIVA,
           rs.INDETERMINADA, "classe_desconhecida")
TERMINAIS = (rs.CONCLUIDO, rs.PARADO, rs.LOGIN_NORMAL)
violacoes: Counter = Counter()
exemplos: dict = {}


def viola(nome, semente, detalhe=""):
    violacoes[nome] += 1
    exemplos.setdefault(nome, (semente, detalhe))


# ---------------------------------------------------------------------------------- Parte A
def rodar_maquina(r: random.Random, semente, pedido=None, cancel_em=None):
    """Uma execução da máquina; devolve (ctx, credenciais_enviadas, publicados_sem_200, passos)."""
    if pedido is None:
        alvos = {m: r.choice(("sessao_expirada", "reexpirado", "manual")) for m in MODS if r.random() < 0.7} or {"academico": "sessao_expirada"}
        saud = frozenset(m for m in MODS if m not in alvos and r.random() < 0.6)
        if r.random() < 0.05:  # pedido contraditório: alvo também listado como saudável
            saud = saud | {next(iter(alvos))}
        pedido = rs.Pedido(alvos=alvos, evidencia={m: f"{r.getrandbits(16):04x}" for m in alvos}, saudaveis=saud,
                           credencial_permitida=r.random() < 0.8, agenda_aberta=r.random() < 0.85,
                           tipo=r.choice(("automatica", "automatica", "assistida")))
    ctx = rs.Contexto(pedido)
    creds = 0
    publicados_validos = set()
    passos = 0
    estado = rs.iniciar(ctx, portal_autenticado=r.random() < 0.8)
    while estado not in TERMINAIS:
        passos += 1
        if passos > 20:
            viola("P5_laco_infinito", semente, ctx.historico)
            break
        if cancel_em is not None and passos == cancel_em:
            estado = rs.cancelar(ctx)
            if estado in TERMINAIS:
                break
        if estado in (rs.N0, rs.N1_COLETA):
            res = {m: r.choice(CLASSES) for m in MODS if r.random() < 0.9}
            for m, c in res.items():
                if c == rs.PROBE_200:
                    publicados_validos.add(m)
            estado = rs.apos_coleta(ctx, res, restante_s=r.uniform(0, 480))
        elif estado in (rs.N1_ENCERRAR, rs.N1_LOGOFF_SIAA):
            if estado == rs.N1_LOGOFF_SIAA and ctx.pedido.saudaveis:
                viola("P4_logoff_com_saudavel", semente)
            estado = rs.apos_encerrar(ctx, ok=r.random() < 0.9)
        elif estado == rs.N1_LOGIN:
            if ctx.credencial_enviada:
                viola("P1_segunda_credencial_na_execucao", semente)
            if not ctx.pedido.credencial_permitida:
                viola("P7_credencial_sem_permissao", semente)
            enviada = r.random() < 0.95
            creds += int(enviada)
            estado = rs.apos_login(ctx, credencial_enviada=enviada, ok=r.random() < 0.85)
        else:
            viola("P5_estado_sem_saida", semente, estado)
            break
    # propriedades no fim
    for m, v in ctx.resultado.items():
        if v == "publicado" and m not in publicados_validos:
            viola("P3_publicacao_sem_validacao", semente, m)
    if rs.modulos_tocados(ctx) & set(ctx.pedido.saudaveis):
        viola("P4_tocou_saudavel", semente, sorted(rs.modulos_tocados(ctx) & set(ctx.pedido.saudaveis)))
    if estado in (rs.CONCLUIDO, rs.PARADO):
        if ctx.pendentes:
            viola("P6_pendente_sem_resultado", semente, ctx.pendentes)
        if ctx.motivo_parada not in ("agenda_fechada", "sem_alvo"):
            perdidos = [m for m in ctx.pedido.alvos if m not in ctx.resultado]
            if perdidos:
                viola("P6_alvo_sem_registro (pedido contraditorio)", semente, perdidos)
    if creds > 1:
        viola("P1_mais_de_uma_credencial", semente, creds)
    return ctx, creds, passos


for s in range(N):
    r = random.Random(s)
    rodar_maquina(r, s, cancel_em=r.choice((None, None, 1, 2, 3, 4, 5)))


# ---------------------------------------------------------------------------------- Parte B
class SistemaSim:
    """API + renovador + máquina, com falhas injetadas. Modelo do contrato (CONTRATO-RENOVACAO-SIAA.md)."""

    def __init__(self, r: random.Random, semente):
        self.r, self.s = r, semente
        self.execucoes = {}          # id -> estado na API
        self.atual = None            # atual.json
        self.executadas = set()      # executadas (persistido)
        self.creds_por_evidencia = Counter()
        self.execucoes_rodadas = Counter()
        self.prox = 0
        self.evidencia = {m: f"e{r.getrandbits(12):03x}" for m in MODS}  # evidência da queda em aberto
        self.origem_repeticao = Counter()  # por que a mesma evidência voltou a ter N1

    def nova_execucao(self):
        self.prox += 1
        eid = f"rn-{self.prox:04d}"
        self.execucoes[eid] = "atribuida"
        return eid

    def passo(self):
        r = self.r
        evento = r.choices(("sondar", "reentrega", "reinicio", "concorrente"), (6, 2, 1, 1))[0]
        if evento == "reinicio":
            # renovador reinicia: atual.json aberto -> interrompida (sem reexecutar)
            if self.atual is not None:
                if r.random() < 0.8:
                    self.execucoes[self.atual] = "interrompida"
                    self.atual = None
            return
        if self.atual is not None:  # pendência local: não pede trabalho
            return
        aberta = [e for e, st in self.execucoes.items() if st in ("atribuida", "em_execucao")]
        if evento == "reentrega" and self.execucoes:
            eid = r.choice(list(self.execucoes))
        elif evento == "concorrente" and aberta:
            # segundo pedido chega com uma execução aberta: a API não atribui outra (uma por vez)
            return
        else:
            if aberta:
                return
            eid = self.nova_execucao()
        if eid in self.executadas:
            return  # reentrega ignorada (ja_executada)
        # persistência: gravar_atual e registrar_executada; falha antes do filho -> não roda
        if r.random() < 0.03:
            return
        self.atual = eid
        self.executadas.add(eid)
        self.execucoes[eid] = "em_execucao"
        self.execucoes_rodadas[eid] += 1
        if self.execucoes_rodadas[eid] > 1:
            viola("P2_execucao_duplicada", self.s, eid)
        pedido = rs.Pedido(alvos={"academico": "sessao_expirada"}, evidencia={"academico": self.evidencia["academico"]},
                           saudaveis=frozenset({"financeiro"}), credencial_permitida=True, agenda_aberta=True)
        interromper_em = r.choice((None, None, None, 1, 2, 3))
        ctx = rs.Contexto(pedido)
        estado = rs.iniciar(ctx, portal_autenticado=True)
        passos = 0
        while estado not in TERMINAIS:
            passos += 1
            if interromper_em == passos:
                self.ultima = "interrompida"
                return  # reinício no meio: atual.json fica aberto; o reinício relata interrompida
            if estado in (rs.N0, rs.N1_COLETA):
                estado = rs.apos_coleta(ctx, {"academico": r.choice((rs.PROBE_302, rs.PROBE_302, rs.PROBE_200))},
                                        restante_s=r.uniform(200, 480))
            elif estado in (rs.N1_ENCERRAR, rs.N1_LOGOFF_SIAA):
                estado = rs.apos_encerrar(ctx, ok=True)
            elif estado == rs.N1_LOGIN:
                ev = self.evidencia["academico"]
                self.creds_por_evidencia[ev] += 1
                if self.creds_por_evidencia[ev] > 1:
                    self.origem_repeticao[getattr(self, "ultima", "?")] += 1
                estado = rs.apos_login(ctx, credencial_enviada=True, ok=True)
        if ctx.resultado.get("academico") == "publicado":
            self.evidencia["academico"] = f"e{r.getrandbits(12):03x}"  # publicou: próxima queda é outra
            self.ultima = "publicado"
        else:
            self.ultima = ctx.resultado.get("academico", "?")
        # concluir: perda de comunicação -> fica em atual.json e reenvia (nunca a prova)
        if r.random() < 0.1:
            return
        self.execucoes[eid] = "concluida"
        self.atual = None


reexec_mesma_evidencia = 0
origens = Counter()
for s in range(N):
    r = random.Random(10_000_000 + s)
    sim = SistemaSim(r, s)
    for _ in range(25):
        sim.passo()
    origens.update(sim.origem_repeticao)
    if max(sim.creds_por_evidencia.values(), default=0) > 1:
        reexec_mesma_evidencia += 1
        viola("P1_N1_repetido_para_a_mesma_evidencia_entre_execucoes", s, dict(sim.creds_por_evidencia))


# ---------------------------------------------------------------------------------- Parte C
def parte_c():
    sys.path.insert(0, os.path.join(CREN, "mfa_totp_test"))
    import importlib
    rv = importlib.import_module("canvas_remote.renovador")
    tr = importlib.import_module("test_renovador")
    with tempfile.TemporaryDirectory() as pasta:
        d = Path(pasta) / "renovacao"
        d.mkdir()
        api = tr.ApiFalsa(sondar={"acao": "renovar", "execucao_id": "rn-" + "a" * 32, "modulos": ["academico"]})
        proc = tr.ProcessoFalso(["t=1.0s login concluido"], travar=True)
        dep = rv.Dependencias(api=api, diretorio=d, executor_id="e" * 32, trava_livre=lambda: True,
                              iniciar=lambda argv, env: proc, env_base={"PATH": "/usr/bin"})
        ren = rv.Renovador(dep)
        original = ren.gravar_atual
        chamadas = {"n": 0}

        def gravar_falha(dados):
            chamadas["n"] += 1
            if chamadas["n"] == 2:  # depois do filho iniciado (fase em_execucao)
                raise OSError(28, "No space left on device")
            return original(dados)
        ren.gravar_atual = gravar_falha
        saida = io.StringIO()
        erro = None
        with redirect_stdout(saida):
            try:
                ren.ciclo()
            except OSError as exc:
                erro = exc
        vivo = proc.poll() is None
        concl = [c for c in api.chamadas if c[0] in ("concluir", "interrompida")]
        # Próximo ciclo: atual.json (fase iniciando) aberto; trava ocupada pela prova viva -> espera
        dep.trava_livre = lambda: not vivo
        with redirect_stdout(saida):
            pend = ren.resolver_pendente()
        proc._morrer("fim_do_teste", 0)
        return {"excecao_escapou": type(erro).__name__ if erro else None, "filho_vivo_sem_leitor": vivo,
                "sinais_no_filho": list(proc.sinais[:-1]), "concluir_ou_interrompida": len(concl),
                "proximo_ciclo_livre": pend}


try:
    C = parte_c()
except Exception as exc:  # noqa: BLE001
    C = {"erro": f"{type(exc).__name__}: {exc}"}

print(f"## F5 — resultado ({N} sequências por parte, sementes 0..{N-1})\n")
print("| propriedade | violações | primeira semente | detalhe |\n|---|---|---|---|")
todas = ["P1_segunda_credencial_na_execucao", "P1_mais_de_uma_credencial", "P1_N1_repetido_para_a_mesma_evidencia_entre_execucoes",
         "P2_execucao_duplicada", "P3_publicacao_sem_validacao", "P4_logoff_com_saudavel", "P4_tocou_saudavel",
         "P5_laco_infinito", "P5_estado_sem_saida", "P6_pendente_sem_resultado", "P6_alvo_sem_registro (pedido contraditorio)",
         "P7_credencial_sem_permissao"]
for p in todas + [k for k in violacoes if k not in todas]:
    s, d = exemplos.get(p, ("-", ""))
    print(f"| {p} | {violacoes.get(p, 0)} | {s} | {str(d)[:70]} |")
print(f"\nParte B — N1 repetido para a mesma evidência, pelo resultado da execução anterior: {dict(origens)}")
print(f"\nParte C (renovador real, falha de gravação de atual.json com o filho iniciado): {C}")
