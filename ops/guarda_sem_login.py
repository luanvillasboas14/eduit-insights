"""Interrompe a prova ao primeiro sinal de login local ou do SIAA, antes do envio. Senha do recurso é permitida.
Uso: guarda.py <segundos> | guarda.py --testar <log>"""
import glob, os, re, signal, sys, time
PROIBIDO = re.compile(r"camada=Microsoft local|acao nova transacao local|autenticacao microsoft|observado local=|"
    r"intencao credencial \S+ (local|remoto)|acao clicar entrar com office365|login herdado|"
    r"observado remoto estado=(?!siaa_autenticado|desconhecida|canvas_ausente|carregando)|"
    r"espera estado=(?!siaa_autenticado|desconhecida|canvas_ausente|carregando)")
if sys.argv[1] == "--testar":
    for i, l in enumerate(open(sys.argv[2], encoding="utf-8", errors="replace")):
        if PROIBIDO.search(l): print("PARARIA na linha", i, l.strip()[:120]); break
    else: print("nao pararia")
    sys.exit()
def provas():
    r = []
    for p in glob.glob("/proc/[0-9]*/cmdline"):
        try: a = open(p, "rb").read().split(b"\0")
        except OSError: continue
        if b"canvas_remote.prova_sessao" in a: r.append(int(p.split("/")[2]))
    return r
antes = set(glob.glob("/estado/renovacao/rn-*.log")); fim = time.time() + float(sys.argv[1]); f = None; visto = 0; resto = ""
print("guarda ativa", flush=True)
while time.time() < fim:
    if f is None:
        novos = set(glob.glob("/estado/renovacao/rn-*.log")) - antes
        if novos: f = open(novos.pop(), encoding="utf-8", errors="replace"); print("acompanhando", f.name, flush=True)
    else:
        resto += f.read(); linhas = resto.split("\n"); resto = linhas.pop()
        for l in linhas:
            if PROIBIDO.search(l):
                for p in provas(): os.kill(p, signal.SIGINT)
                time.sleep(0.4)
                for p in provas(): os.kill(p, signal.SIGKILL)
                print("INTERROMPIDA:", l.strip()[:140], "| restantes", provas(), flush=True); sys.exit(3)
            if l.startswith("renovador rc="): print("fim", l, flush=True); sys.exit(0)
    time.sleep(0.04)
print("guarda expirou", flush=True)
