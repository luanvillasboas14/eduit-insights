"""Auditoria sob demanda da conexão SIAA (somente leitura, saída sanitizada).

Roda no host do EasyPanel (Python 3 + docker CLI). De qualquer máquina com acesso SSH:

    ssh 168.231.99.126 'HORAS=36 python3 -' < ops/auditoria_conexao_siaa.py

ou, no próprio host, `HORAS=36 python3 auditoria_conexao_siaa.py`.

O que faz:
- lê os registros já gravados (eventos do keepalive, agenda, status) e as rotas de leitura da session-api
  (`/conexao/status`, `/renovacao/status`, `/renovacao/execucoes`, `/session/<mod>` só o bloco `publicacao`),
  executando Python dentro do contêiner da session-api (o token fica no contêiner e nunca é impresso);
- lê o estado do contêiner do executor e as últimas linhas do `renovador.log` (já sanitizado).

O que NÃO faz: não consulta o SIAA, não publica, não renova, não altera agenda nem liberações, não reinicia nada.
Nunca imprime cookies, ViewState, tokens, cabeçalhos ou dados de aluno; ids aparecem truncados.
"""
from __future__ import annotations

import os
import subprocess
import sys

HORAS = int(os.environ.get("HORAS", "36"))
API = os.environ.get("API_CONTEINER", "banco_eduit_insights-session-api-1")
EXECUTOR = os.environ.get("EXECUTOR_CONTEINER", "banco_siaa-executor-linux-executor-1")

# Código executado dentro da session-api: só funções de leitura e rotas GET locais.
_DENTRO_DA_API = r'''
import json, os, sys, urllib.request as u
from datetime import datetime, timedelta, timezone
sys.path.insert(0, "/app")
from src import conexao

HORAS = int(sys.argv[1])
BRT = timezone(timedelta(hours=-3))
agora = datetime.now(timezone.utc)
desde = agora - timedelta(hours=HORAS)
tok = os.environ.get("SIAA_SESSION_TOKEN", "")

def get(p):
    req = u.Request("http://127.0.0.1:5056" + p, headers={"Authorization": "Bearer " + tok})
    with u.urlopen(req, timeout=10) as r:
        return json.loads(r.read())

def brt(iso):
    d = conexao.parse_iso(iso) if iso else None
    return d.astimezone(BRT).strftime("%a %d/%m %H:%M:%S") if d else "-"

print(f"== Auditoria Conexão SIAA  agora={agora.astimezone(BRT):%a %d/%m %H:%M} BRT  período={HORAS} h")

# 1) Configuração
ag = get("/conexao/agenda")["agenda"]
print("\n[1] Agenda persistida")
print(f"  ativa={ag.get('ativa')} dias={ag.get('dias')} {ag.get('inicio')}-{ag.get('fim')} fuso={ag.get('fuso')}"
      f" modo={ag.get('intervalo_modo')} {ag.get('intervalo_min_min')}-{ag.get('intervalo_max_min')} min"
      f" fixo_s={ag.get('intervalo_s')} versao={ag.get('versao')}")
st = get("/conexao/status")
w = st["worker"]; a = st["agenda"]
print(f"  janela aberta agora={a.get('aberta_agora')}  próxima mudança={brt(a.get('proxima_mudanca'))}")
print(f"  pausa manual={st['pausa_manual'].get('ativa')}  disponibilidade={st['disponibilidade'].get('estado')}"
      f" {st['disponibilidade'].get('motivo') or ''}")
print(f"  worker visto={brt(w.get('visto_em'))} iniciado={brt(w.get('iniciado_em'))} modo={w.get('modo')}"
      f" sorteado={w.get('intervalo_sorteado_s')} s próxima={brt(w.get('proxima_execucao'))}")

# 2) Ciclos periódicos e agenda
agenda_obj, _ = conexao.ler_agenda()
eventos = [e for e in conexao.ler_eventos() if conexao.parse_iso(e.get("em")) and conexao.parse_iso(e["em"]) >= desde]
ciclos = [e for e in eventos if e.get("classe") not in ("fora_da_agenda", "pausa_manual", "adiado")]
fora = [e for e in ciclos if not conexao.janela_aberta(agenda_obj, conexao.parse_iso(e["em"]))]
print(f"\n[2] Ciclos periódicos no período: {len(ciclos)} eventos de módulo")
print(f"  ciclos FORA da janela: {len(fora)}" + ("  <-- verificar" if fora else "  (ok)"))
for e in fora[:10]:
    print(f"    {brt(e['em'])} {e.get('modulo')} {e.get('classe')} {e.get('motivo')} origem={e.get('origem')}")
mudancas = [e for e in eventos if e.get("classe") in ("fora_da_agenda", "pausa_manual") or e.get("origem") in ("reabertura", "inicio")]
print("  fechamentos/reaberturas/início:")
vistos = set()
for e in mudancas:
    chave = (e.get("em"), e.get("classe"), e.get("origem"))
    if chave in vistos:
        continue
    vistos.add(chave)
    rotulo = e.get("classe") if e.get("classe") in ("fora_da_agenda", "pausa_manual") else f"verificação ({e.get('origem')})"
    print(f"    {brt(e['em'])} {rotulo} {e.get('modulo') if e.get('classe') not in ('fora_da_agenda','pausa_manual') else ''}"
          f" {e.get('classe') if e.get('origem') in ('reabertura','inicio') else ''} {e.get('motivo') or ''}")
# intervalos entre ciclos consecutivos do acadêmico (dentro da janela)
acad = [conexao.parse_iso(e["em"]) for e in ciclos if e.get("modulo") == "academico"]
acad.sort()
deltas = [int((b - a_).total_seconds()) for a_, b in zip(acad, acad[1:]) if (b - a_).total_seconds() < 3600]
if deltas:
    print(f"  intervalos entre ciclos (acadêmico, <1 h): n={len(deltas)} min={min(deltas)} s max={max(deltas)} s")
classes = {}
for e in ciclos:
    classes[(e.get("modulo"), e.get("classe"))] = classes.get((e.get("modulo"), e.get("classe")), 0) + 1
print("  resultados por módulo/classe:", ", ".join(f"{m}:{c}={n}" for (m, c), n in sorted(classes.items())))

# 3) Saúde dos módulos
print("\n[3] Módulos agora")
for m, d in st["modulos"].items():
    ur = d.get("ultimo_resultado") or {}
    print(f"  {m}: estado={d.get('estado')} última_confirmação={brt(d.get('ultima_confirmacao'))}"
          f" última_verificação={brt(d.get('ultima_verificacao'))} modo={d.get('modo_usado')}"
          f" precisa_renovação={d.get('precisa_renovacao')} último={ur.get('classe')}/{ur.get('motivo')} http={ur.get('status_http')}")

# 4) Renovação
rs = get("/renovacao/status")
cfg = rs.get("config") or {}
ep = rs.get("episodio") or {}
print("\n[4] Renovação")
print(f"  estado={rs.get('estado')} motivo={rs.get('motivo_estado')} ativa={cfg.get('ativa')} suspensa={cfg.get('suspensa')}"
      f" próxima_ação={rs.get('proxima_acao')} última_ok={brt(rs.get('ultima_renovacao_ok'))}")
ex = rs.get("executor") or {}
print(f"  executor visto={brt(ex.get('visto_em'))} ocupado={ex.get('ocupado')}")
if ep:
    print(f"  episódio desde={brt(ep.get('desde'))} módulos={ep.get('modulos')} motivo={ep.get('motivo')}"
          f" tentativas_auto={ep.get('tentativas_automaticas')} bloqueado={ep.get('bloqueado')} bloqueio={ep.get('bloqueio_motivo')}")
else:
    print("  sem episódio aberto")
execs = [x for x in get("/renovacao/execucoes?limite=50")["itens"]
         if conexao.parse_iso(x.get("criada_em")) and conexao.parse_iso(x["criada_em"]) >= desde]
print(f"  execuções no período: {len(execs)}")
for x in execs:
    mods = x.get("modulos") or {}
    res = "; ".join(f"{m}: coleta={v.get('coleta')} publicação={v.get('publicacao')} sessão_validada={v.get('sessao_validada')}"
                    for m, v in mods.items())
    g = x.get("gatilho") or {}
    print(f"    {brt(x.get('criada_em'))} {x.get('tipo')} {x.get('estado')} gatilho={g.get('modulos')}/{g.get('motivo')}"
          f" duração={x.get('duracao_ms')} ms login={x.get('login')} erro={x.get('erro')} janela_fechou={x.get('janela_fechou_durante')}")
    print(f"      {res}")

# 5) Vínculos de publicação (só metadados; o cookie nunca é impresso)
print("\n[5] Vínculos de publicação")
for m in ("academico", "financeiro"):
    p = (get("/session/" + m) or {}).get("publicacao") or {}
    pid = (p.get("publicacao_id") or "-")[:8]
    print(f"  {m}: publicacao={pid}… origem={p.get('origem')} consistente={p.get('consistente')}")
'''


def _rodar(cmd: list[str], entrada: str | None = None) -> str:
    r = subprocess.run(cmd, input=entrada, capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        return f"(falhou: código {r.returncode})"
    return r.stdout


def main() -> int:
    print(_rodar(["docker", "exec", "-i", API, "python", "-", str(HORAS)], _DENTRO_DA_API).rstrip())
    print("\n[6] Executor")
    print("  " + _rodar(["docker", "ps", "--filter", f"name={EXECUTOR}", "--format", "{{.Names}} {{.Status}}"]).strip())
    script = (
        "for p in /proc/[0-9]*; do case \"$(tr '\\0' ' ' < $p/cmdline 2>/dev/null)\" in "
        "python*renovador*) echo '  renovador: rodando';; python*prova_sessao*) echo '  prova em andamento';; esac; done; "
        "[ -f /estado/renovacao/atual.json ] && echo '  ATENCAO: execucao local aberta (atual.json)' || echo '  sem execucao local aberta'; "
        "echo \"  publicacao do servico=${SIAA_SESSION_PUBLISH:-?}  renovacao=${SIAA_RENOVACAO:-ausente}\"; "
        "echo '  ultimas linhas do renovador:'; tail -5 /estado/renovador.log 2>/dev/null | "
        "sed -E 's/(rn-[0-9a-f]{8})[0-9a-f]+/\\1…/g; s/(executor=[0-9a-f]{4})[0-9a-f]+/\\1…/g; s/^/    /'"
    )
    print(_rodar(["docker", "exec", EXECUTOR, "sh", "-c", script]).rstrip())
    print("\nFim (somente leitura; nenhuma requisição ao SIAA).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
