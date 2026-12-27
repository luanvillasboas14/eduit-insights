"""Observador da abertura, só leitura: arquivos dos volumes, cgroups e /proc. Sem rede, sem Docker, sem API.
observar.py <inicio ISO UTC> <fim ISO UTC> <pasta do relatório> [intervalo s]
Fora da janela, sai. Reiniciado no meio, continua no mesmo relatório. Só grava campos de listas conhecidas."""
import glob, json, os, re, sys, time
from collections import Counter
from datetime import datetime, timedelta, timezone
INI, FIM = (datetime.fromisoformat(x.replace("Z", "+00:00")).timestamp() for x in sys.argv[1:3])
P = sys.argv[3]; DT = float(sys.argv[4]) if len(sys.argv) > 4 else 5.0
V = "/var/lib/docker/volumes/"; EST = V + "banco_siaa-executor-linux_executor_estado/_data/renovacao/"; API = V + "banco_eduit_insights_cookies/_data/"
NOMES = {"executor": "banco_siaa-executor-linux-executor-1", "session-api": "banco_eduit_insights-session-api-1",
         "keepalive": "banco_eduit_insights-keepalive-1", "alertas": "banco_eduit_insights-alertas-1"}
BR = timezone(timedelta(hours=-3)); hora = lambda t=None: datetime.fromtimestamp(t or time.time(), BR).strftime("%H:%M:%S")
if not INI - 300 <= time.time() <= FIM: sys.exit("fora da janela")
os.makedirs(P, mode=0o700, exist_ok=True)
ev = open(P + "/eventos.log", "a", encoding="utf-8", buffering=1); am = open(P + "/amostras.tsv", "a", encoding="utf-8", buffering=1)
if am.tell() == 0: am.write("hora\tcpu_executor\tmem_executor_mib\tcpu_api\tmem_api_mib\tcpu_servidor_pct\troubo_pct\tmem_livre_mib\tcarga1\n")
def evento(t): ev.write(f"{hora()} {t}\n")
def ler(c):
    try: return json.load(open(c, encoding="utf-8", errors="replace"))
    except (OSError, ValueError): return None
S = re.compile(r"[^a-z0-9_=.:/ -]"); LIMPO = lambda t, n=90: re.sub(r"\S*(@|https?:|\d{6,})\S*", "*", S.sub("", t.lower()))[:n]
# (regra, texto do evento). O que não casar com nada é ignorado.
R = [(r"^inicio_execucao ", lambda m, l: "prova iniciada"), (r"login nao reiniciado", lambda m, l: "sessão remota reaproveitada"),
     (r"intencao credencial (senha|totp|entrar) (local|recurso|remoto)", lambda m, l: f"clique em Entrar ({m[2]})" if m[1] == "entrar" else f"credencial enviada: {m[1]} {m[2]}"),
     (r"t=([\d.]+)s login concluido", lambda m, l: f"login concluído em {m[1]} s"),
     (r"(acao reconectar\w*|reconectar unica|retomada conexao|desconectado)", lambda m, l: "conexão: " + LIMPO(l.split("s ", 1)[-1])),
     (r"observado html=(\w+)", lambda m, l: f"conexão: tela {m[1]}"),
     (r"^etapa (\w+) ([\d.]+)s (\w+)", lambda m, l: f"etapa {m[1]} {m[2]} s {m[3]}"),
     (r"rede_limpa leitura fase=(\w+) n=(\d+) .*?dur=([\d.]+)s .*?estado=(\w+)", lambda m, l: f"rede {m[1]} leitura {m[2]} {m[3]} s {m[4]}"),
     (r"^(academico|financeiro) coleta ([\d.]+)s .*?http=(\d+|-)", lambda m, l: f"coleta {m[1]} {m[2]} s http {m[3]}"),
     (r"^publicacao (academico|financeiro) (\w+) http=(\w+)", lambda m, l: f"publicação {m[1]} {m[2]} http {m[3]}"),
     (r"\bparado (.+)", lambda m, l: "parada: " + LIMPO(m[1])), (r"^(?:[\w.]+\.)?(\w+(?:Error|Exception))\b", lambda m, l: f"exceção {m[1]}"),
     (r"t=([\d.]+)s coleta concluida", lambda m, l: f"coleta concluída em {m[1]} s"),
     (r"^renovador rc=(-?\d+) prazo_excedido=(\w+)", lambda m, l: f"prova encerrada rc={m[1]} prazo_excedido={m[2]}")]
R = [(re.compile(a), f) for a, f in R]
conhecidos = {} if os.environ.get("OBS_REPLAY") else {f: os.path.getsize(f) for f in glob.glob(EST + "rn-*.log")}
mk = P + "/.posicoes"
if os.path.exists(mk): conhecidos = json.load(open(mk))
resto, vistos = {}, set()
def logs():
    for f in sorted(glob.glob(os.environ.get("OBS_REPLAY") or EST + "rn-*.log"), key=os.path.getmtime):
        pos = conhecidos.get(f, 0)
        if os.path.getsize(f) <= pos: continue
        with open(f, "rb") as h: h.seek(pos); b = h.read()
        conhecidos[f] = pos + len(b); linhas = (resto.get(f, "") + b.decode("utf-8", "replace")).split("\n"); resto[f] = linhas.pop(); fim_diag = f + "#"
        for l in linhas:
            if l.strip() == "diagnostico": vistos.add(fim_diag)  # daí em diante o log repete o que já saiu
            if fim_diag in vistos and not re.search(r"\bparado |^renovador rc=|coleta concluida", l): continue
            for a, fn in R:
                m = a.search(l)
                if m: evento(f"[{os.path.basename(f)[3:11]}] {fn(m, l)}"); break
    json.dump(conhecidos, open(mk, "w"))
antes = {}
def mudou(k, v):
    if antes.get(k) != v: antes[k] = v; evento(f"{k}: {v}")
def api():
    e = ler(API + "renovacao_estado.json")
    if e:
        c = e.get("config") or {}; mudou("renovação", f"ativa={c.get('ativa')} suspensa={c.get('suspensa')}")
        for ex in (e.get("ultima_execucao"), e.get("execucao_atual")):
            if ex:
                v = ex.get("evidencia") or {}
                mudou(f"API execução {ex['id'][3:11]}", f"{ex['tipo']} {ex['estado']} etapa={(ex.get('ultimo_progresso') or {}).get('etapa')} login={ex.get('login')} erro={ex.get('erro')} "
                      f"credencial={ex.get('credenciais_enviadas')} falha_tecnica={v.get('falha_tecnica')} publicação=" + ",".join(f"{m}:{d.get('publicacao')}" for m, d in ex["modulos"].items() if m != "inscricoes"))
        ep = e.get("episodio")
        mudou("episódio", "nenhum" if not ep else " ".join(f"{m}:bloqueado={d.get('bloqueado')},repetir={d.get('repetir')},tentativas={d.get('tentativas_automaticas')}" for m, d in ep["modulos_estado"].items() if m != "inscricoes") + f" orçamento={ep['orcamento'].get('execucoes')}/{ep['orcamento'].get('limite')}")
        visto = (e.get("executor") or {}).get("visto_em")
        if visto:
            s = time.time() - datetime.fromisoformat(visto.replace("Z", "+00:00")).timestamp(); mudou("renovador", "em contato com a API" if s < 150 else "SEM CONTATO há mais de 150 s")
    d = ler(API + "disponibilidade.json")
    if d: mudou("disponibilidade", f"{d.get('estado')} {d.get('motivo') or ''}".strip())
    c = ler(API + "conexao_status.json")
    for m in ("academico", "financeiro"):
        u = (((c or {}).get("modulos") or {}).get(m) or {}).get("ultimo_resultado") or {}
        if u: mudou(f"sonda {m}", f"{u.get('classe')} http={u.get('status_http')}")
ids = {}
def conteineres():
    for f in glob.glob("/var/lib/docker/containers/*/config.v2.json"):
        c = ler(f) or {}; n = (c.get("Name") or "").lstrip("/")
        for k, nome in NOMES.items():
            if n == nome:
                ids[k] = c["ID"]; s = c.get("State") or {}; mudou(f"contêiner {k}", f"{'no ar' if s.get('Running') else 'PARADO'} reinícios={c.get('RestartCount')} oom={s.get('OOMKilled')}")
def cg(k, a):
    try: return open(f"/sys/fs/cgroup/system.slice/docker-{ids[k]}.scope/{a}").read()
    except (OSError, KeyError): return ""
def uso(k): m = re.search(r"usage_usec (\d+)", cg(k, "cpu.stat")); return int(m[1]) if m else None
def cpu(): return [int(x) for x in open("/proc/stat").readline().split()[1:9]]
def frac(a, b, dt): return f"{(b - a) / 1e6 / dt:.2f}" if a is not None and b is not None and b >= a else "-"
def relatorio():
    E = open(P + "/eventos.log", encoding="utf-8").read().splitlines(); T = [l.split("\t") for l in open(P + "/amostras.tsv").read().splitlines()[1:]]
    ex = {}
    for l in E:
        m = re.match(r"(\S+) \[(\w+)\] (.*)", l)
        if m: ex.setdefault(m[2], []).append((m[1], m[3]))
    o = ["# Abertura observada: " + datetime.fromtimestamp(INI, BR).strftime("%d/%m/%Y"), "", f"Janela {hora(INI)} a {hora(FIM)}; relatório de {hora()}. Só leitura.", "", f"**Execuções: {len(ex)}**", ""]
    for i, v in ex.items():
        cr = Counter(t.split(": ")[1] for _, t in v if t.startswith("credencial")); o += [f"## {i}", f"- {v[0][0]} a {v[-1][0]}", f"- Credenciais enviadas: {sum(cr.values())} {dict(cr)}"]
        o += [f"- {t}" for _, t in v if not t.startswith(("credencial", "etapa", "rede"))] + ["- Etapas: " + "; ".join(t[6:] for _, t in v if t.startswith("etapa")), ""]
    num = lambda i: [float(t[i]) for t in T if len(t) > i and t[i] not in ("-", "")]
    o += ["## Consumo", "", "| Medida | Média | Máximo |", "|---|---|---|"]
    for i, n in ((1, "CPU do executor"), (2, "Memória do executor, MiB"), (3, "CPU da API"), (4, "Memória da API, MiB"), (5, "CPU do servidor, %"), (6, "Roubo de CPU, %"), (8, "Carga")):
        x = num(i)
        if x: o.append(f"| {n} | {sum(x)/len(x):.2f} | {max(x):.2f} |")
    if num(7): o.append(f"\nMemória livre mínima: {min(num(7)):.0f} MiB")
    o += ["", "## Estado, disponibilidade e bloqueios", ""] + ["- " + l for l in E if "] " not in l.split(" ", 1)[1][:12]]
    open(P + "/relatorio.md.tmp", "w", encoding="utf-8").write("\n".join(o) + "\n"); os.replace(P + "/relatorio.md.tmp", P + "/relatorio.md")
while time.time() < INI: time.sleep(min(5, max(0.1, INI - time.time())))
evento("observador iniciado"); conteineres(); u0 = (uso("executor"), uso("session-api")); c0 = cpu(); t0 = time.time(); n = 0
while time.time() < FIM:
    time.sleep(DT); n += 1
    try:
        logs(); api()
        if n % 6 == 0: conteineres()
        t = time.time(); u, c = (uso("executor"), uso("session-api")), cpu(); d = [b - a for a, b in zip(c0, c)]; tot = sum(d) or 1
        mb = lambda k: str(int(cg(k, "memory.current") or 0) >> 20); livre = int(re.search(r"MemAvailable:\s+(\d+)", open("/proc/meminfo").read())[1]) // 1024
        am.write("\t".join([hora(), frac(u0[0], u[0], t - t0), mb("executor"), frac(u0[1], u[1], t - t0), mb("session-api"), f"{100*(tot-d[3]-d[4])/tot:.0f}", f"{100*d[7]/tot:.1f}", str(livre), open("/proc/loadavg").read().split()[0]]) + "\n")
        u0, c0, t0 = u, c, t
        if n % 12 == 0: relatorio()
    except Exception as x: evento(f"falha do observador: {type(x).__name__}")
evento("observador encerrado"); relatorio(); open(P + "/fim", "w").write(hora() + "\n")
