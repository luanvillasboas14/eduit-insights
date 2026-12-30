"""Duas session-api completas lado a lado, cada uma com pasta, token e porta próprios. Offline.

python ensaio_duas_sessoes.py PASTA_COM_src
Copia o código para duas pastas temporárias, grava cookies FALSOS e bloqueia toda conexão que não seja local.
Mostra se cookie, token, pedido de renovação e queda de uma instância alcançam a outra.
"""
import json, os, shutil, socket, subprocess, sys, tempfile, time, urllib.error, urllib.request, uuid
from pathlib import Path

SOBE = r'''
import os, socket, sys
real = socket.socket.connect
def so_local(s, alvo):
    if isinstance(alvo, tuple) and alvo[0] not in ("127.0.0.1", "localhost", "::1"): raise OSError("rede externa bloqueada no ensaio")
    return real(s, alvo)
socket.socket.connect = so_local
socket.getaddrinfo = lambda h, *a, _r=socket.getaddrinfo, **k: _r(h, *a, **k) if h in ("127.0.0.1", "localhost", None) else (_ for _ in ()).throw(OSError("rede externa bloqueada no ensaio"))
sys.path.insert(0, os.getcwd())
from src import session_store, session_service
for m in ("academico", "financeiro"): session_store.save_module_cookies(m, f"JSESSIONID=FALSO-{os.environ['NOME']}-{m}")
session_service.main()
'''

def porta():
    with socket.socket() as s: s.bind(("127.0.0.1", 0)); return s.getsockname()[1]

class Instancia:
    def __init__(self, base, codigo, nome):
        self.nome, self.token, self.porta = nome, uuid.uuid4().hex, porta(); self.pasta = base / nome
        shutil.copytree(codigo / "src", self.pasta / "src", ignore=shutil.ignore_patterns("__pycache__")); (self.pasta / "sobe.py").write_text(SOBE, encoding="utf-8")
        limpo = {k: v for k, v in os.environ.items() if not k.startswith(("SIAA_", "SUPABASE", "EDUIT"))}
        self.p = subprocess.Popen([sys.executable, "sobe.py"], cwd=self.pasta, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  env={**limpo, "NOME": nome, "SIAA_SESSION_TOKEN": self.token, "HOST": "127.0.0.1", "PORT": str(self.porta), "PYTHONDONTWRITEBYTECODE": "1"})
    def pede(self, caminho, corpo=None, token=None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.porta}{caminho}", data=None if corpo is None else json.dumps(corpo).encode(),
                                   headers={"Authorization": f"Bearer {token or self.token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(r, timeout=5) as x: return x.status, json.loads(x.read())
        except urllib.error.HTTPError as e: return e.code, None
        except OSError: return None, None
    def pronta(self):
        for _ in range(100):
            if self.pede("/health")[0] == 200: return
            time.sleep(.1)
        raise SystemExit(f"{self.nome} não subiu")

def main():
    codigo = Path(sys.argv[1]); base = Path(tempfile.mkdtemp(prefix="duas-sessoes-")); a = b = None; ok = True
    def confere(o_que, valor):
        nonlocal ok; ok &= bool(valor); print(("certo " if valor else "FALHOU") + " | " + o_que)
    try:
        a, b = Instancia(base, codigo, "a"), Instancia(base, codigo, "b"); a.pronta(); b.pronta()
        ck = {x.nome: x.pede("/session/academico")[1]["cookie"] for x in (a, b)}
        confere("cada instância entrega só o próprio cookie", ck == {"a": "JSESSIONID=FALSO-a-academico", "b": "JSESSIONID=FALSO-b-academico"})
        confere("o token de uma é recusado pela outra", a.pede("/session/academico", token=b.token)[0] == 401 and b.pede("/session/academico", token=a.token)[0] == 401)
        antes = b.pede("/renovacao/status")[1]
        s, r = a.pede("/renovacao/solicitar", {"pedido_id": uuid.uuid4().hex, "confirmacao": "substituir_sessoes"})
        confere(f"pedido de renovação aceito em a (HTTP {s})", s == 201)
        eb = b.pede("/renovacao/executor/sondar", {"executor_id": "b" * 32, "trava_livre": True})[1]; ea = a.pede("/renovacao/executor/sondar", {"executor_id": "a" * 32, "trava_livre": True})[1]
        confere(f"só o executor de a recebe trabalho (a: {ea and ea.get('acao')}, b: {eb and eb.get('acao')})", ea and ea.get("acao") == "renovar" and eb and eb.get("acao") != "renovar")
        depois = b.pede("/renovacao/status")[1]
        confere("o estado de renovação de b não mudou", antes and depois and antes["estado"] == depois["estado"])
        a.p.kill(); a.p.wait(10)
        confere("com a fora do ar, b continua entregando a sessão", a.pede("/health")[0] is None and b.pede("/session/financeiro")[0] == 200)
        confere("nenhum arquivo de a aponta para b", not any("FALSO-b" in f.read_text(errors="ignore") for f in (a.pasta / "cookies").rglob("*") if f.is_file()))
    finally:
        for x in (a, b):
            if x and x.p.poll() is None: x.p.kill(); x.p.wait(10)
        shutil.rmtree(base, ignore_errors=True)
    return 0 if ok else 1
if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8"); raise SystemExit(main())
