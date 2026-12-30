"""SIAA e session-api simulados por HTTP em 127.0.0.1, com pessoas fictícias. Só para ensaiar prova_paralela.py.

Guarda estado como o SIAA: um aluno e uma empresa por JSESSIONID. ``defeito`` injeta um problema, quase sempre só enquanto os dois
módulos têm pedido em andamento, que é quando a prova real poderia encontrá-lo.
"""
import json, os, random, re, shutil, socket, sys, tempfile, threading, time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

DEFEITOS = ("comum", "aba", "aba_academico", "duplica", "some", "valor", "portador", "matricula", "nome", "login", "acesso_negado", "erro500", "renova_sessao_viva", "renova_sessao_morta",
            "renovando", "ping_limpa_tela", "ping_sem_efeito", "pings_repetidos", "lento", "instavel", "iguais", "sem_selecao", "seletor_fixo", "nao_restaura", "atrasado", "pingado", "sem_geracao", "mesma_sessao", "coluna", "total")
NOMES = "ALFA BETA GAMA DELTA".split()
def pessoas(n):
    """p1 tem duas matrículas em empresas diferentes, com uma parcela idêntica nas duas e outra duplicada. p4 é presencial (só na completa)."""
    o = []
    for i in range(1, n + 1):
        ms = [{"rgm": f"9{i}00001", "inst": "18", "empresa": "12" if i % 2 else "7"}]
        if i == 1: ms.append({"rgm": "9100002", "inst": "24", "empresa": "7"})
        if i == 4: ms[0].update(inst="1", empresa="1", presencial=True)
        o.append({"id": f"p{i}", "matriculas": ms})
    return o
def _titulos(rgm):
    i, k = int(rgm[1]), int(rgm[-1]); v = [("2-MENSALIDADE", f"{n}/6", f"1{n}/0{n}/2026", f"{i}{k}{n},00") for n in (1, 2, 3)]
    if i == 1: v += [("2-MENSALIDADE", "9/9", "09/09/2026", "77,00")] * (2 if k == 1 else 1)
    return {"vencidos": v, "a_vencer": [("2-MENSALIDADE", "5/6", "10/01/2027", f"{i}5,50")] if i % 2 else [], "pagos": [("1-MATRICULA", "1/1", "05/01/2026", f"{i}9,90")]}
def _portador(rgm, n): return "" if n == 2 else f"{40 + n} - COBRADORA {NOMES[int(rgm[1]) - 1]}"

class Mundo:
    def __init__(self, ps, defeito=None, depois=0, lat=.03, semente=1, original="12"):
        self.original = original
        assert defeito in (None, *DEFEITOS); self.ps, self.defeito, self.depois, self.lat, self.r = ps, defeito, depois, lat, random.Random(semente)
        self.M = {m["rgm"]: (p, m) for p in ps for m in p["matriculas"]}; self.t = threading.RLock(); self.sess, self.andando = {}, {"academico": [], "financeiro": []}; self.eu = threading.local()
        self.quando, self.gatilho = [], lambda n: None   # hora em que cada pedido chegou; chamado com o número do pedido
        self.cookie, self.geracao, self.quadro, self.conta, self.disparou, self.log = {}, {}, [], 0, 0, []
        for m in self.andando: self.publica(m)
        self.hist, self.ts = [], 0; self.ping()
    def publica(self, m, matar=True):
        if matar and m in self.cookie: self.sess.pop(self.cookie[m], None)
        self.cookie[m] = f"{m[:2]}{self.r.getrandbits(64):016x}"; self.geracao[m] = f"{self.r.getrandbits(128):032x}"; self.sess[self.cookie[m]] = {"m": m, "aluno": None, "empresa": self.original}
    def ping(self, limpa=False):
        self.ts += 1   # o keepalive atualiza cookies auxiliares; a sessão e a geração continuam as mesmas
        n = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"); self.hist += [{"ts": n, "module": m, "status": "200", "estado": "VIVO"} for m in self.andando]
        if limpa: [s.update(aluno=None) for s in self.sess.values()]
    def estado(self, m): return self.sess[self.cookie[m]]
    # ---- defeitos
    def vale(self, nome):
        """O defeito está ativo: é o escolhido, já passou o começo e este pedido coincidiu com um do outro módulo."""
        return self.defeito == nome and self.eu.p["junto"] and self.conta > self.depois
    def uma_vez(self, nome):
        if self.defeito != nome or self.conta <= self.depois or self.disparou: return False
        self.disparou = 1; return True
    acabou = staticmethod(lambda: False)   # o ensaio troca: True quando a prova já está só devolvendo a empresa
    # ---- páginas
    def aluno(self, s):
        """Quem a sessão mostra agora. Nos defeitos de estado comum, o outro módulo interfere."""
        if s["m"] == "financeiro" and self.vale("aba") and self.estado("academico")["aluno"]: return self.estado("academico")["aluno"]
        if s["m"] == "academico" and self.vale("aba_academico") and self.estado("financeiro")["aluno"]: return self.estado("financeiro")["aluno"]
        return s["aluno"]
    VS = '<input type="hidden" name="javax.faces.ViewState" value="vs"/>'
    def campos(self, **k): return "<table>" + "".join(f'<tr><td>{r}</td><td><input type="text" name="{r}" value="{v}"/></td></tr>' for r, v in k.items()) + "</table>"
    def instavel(self): return f"<p>{self.r.random()}</p>" if self.defeito == "instavel" else ""
    def get(self, s, u, q):
        rgm = self.aluno(s); nome = u.rsplit("/", 1)[-1]
        if nome == "consultaAcademico.jsf": s["aluno"] = None; return f"<html>{self.seletor(s, True)}{self.VS}</html>"
        if nome == "consultaTesouraria.jsf":
            alvo = q["rgm_alun"][0]; p, m = self.M.get(alvo, (None, None)); certo = m and (m["inst"], m["empresa"]) == (q["cod_inst"][0], q["cod_empr"][0])
            if certo and not (self.vale("matricula") and s["aluno"] and self.M[s["aluno"]][0] is p): s["aluno"] = alvo
            if not certo: s["aluno"] = None; return f"<html>{self.VS}</html>"
            return f'<html>{self.VS}<table><tr data-ri="0"><td>{m["inst"]} - INST</td><td>{alvo}</td><td>PESSOA {p["id"]}</td></tr></table></html>'
        if not rgm: return "<html></html>"
        p, m = self.M[rgm]; pid = p["id"]
        if nome == "dadosCadastrais.xhtml": return f"<table><tr><td>Nome</td><td>FICTICIA {pid}</td></tr><tr><td>Instituição</td><td>{m['inst']}</td></tr></table>{self.instavel()}"
        if nome == "dados.xhtml":
            if self.vale("nome"): pid = next(x["id"] for x in self.ps if x is not p)
            return self.campos(Nome=f"FICTICIA {pid}", RGM=rgm, Curso=f"CURSO {rgm[-1]}")
        if nome == "matricula.xhtml": return self.campos(Turma=f"T{rgm}") + f'<table><tr data-ri="0"><td>2026</td><td>{rgm}</td></tr></table>'
        if nome == "documentoPendente.xhtml": return self.campos(Obs=f"OBS {pid}")
        t = {"vencidos.xhtml": "vencidos", "aVencer.xhtml": "a_vencer", "pagos.xhtml": "pagos"}.get(nome)
        if not t: return "<html></html>"
        ls = list(_titulos(rgm if self.defeito != "iguais" else "9200001")[t])
        if t == "vencidos":
            if self.vale("duplica"): ls.append(ls[0])
            if self.vale("some"): ls.pop()
            if self.vale("valor"): a, b = ls[0], ls[1]; ls[0], ls[1] = (*a[:3], b[3]), (*b[:3], a[3])
        return self.tabela(t, ls)
    def tabela(self, t, ls):
        cab = ["Zoom", "Tipo Título", "Nr Título", "Data Pagamento" if t == "pagos" else "Vencimento", "Valor Pago" if t == "pagos" else "Total"]
        if self.defeito == "coluna": cab[2] = "Outra"
        ths = "".join(f'<th aria-label="{c}">{c}</th>' for c in cab); trs = "".join(f'<tr data-ri="{i}"><td><div class="ui-row-toggler"></div></td>' + "".join(f"<td>{c}</td>" for c in x) + "</tr>" for i, x in enumerate(ls))
        # o quadro de totais fica preso na sessão: mostra o do aluno anterior, como o SIAA real
        q, self.quadro = self.quadro, [x[3] for x in ls]; quadro = '<div id="f:dataTabletot"><table><tr><th aria-label="Total/Nominal">x</th></tr>' + "".join(f'<tr data-ri="{i}"><td>{x}</td></tr>' for i, x in enumerate(q)) + "</table></div>"
        n = len(ls) + (self.defeito == "total" and t == "vencidos"); fim = "" if t == "a_vencer" else f'<script>cw({{id:"x",scrollLimit:{n},f:1}})</script>'
        return f'<html>{self.VS}<div id="form:{"dtVencidos" if t == "vencidos" else "dt"}"><table><tr>{ths}</tr></table><table>{trs or "<tr><td>Nenhum registro encontrado</td></tr>"}</table></div>{fim}{quadro}</html>'
    def seletor(self, s, pagina=False):
        """"sem_selecao": a página não marca nenhuma. "seletor_fixo": a página mostra sempre 12, mude o que mudar."""
        s = {"empresa": "?"} if pagina and self.defeito == "sem_selecao" else {"empresa": "12"} if pagina and self.defeito == "seletor_fixo" else s
        return '<select name="formPrincipal:empresas_input">' + "".join(f'<option value="{e}"{" selected=" + chr(34) + "selected" + chr(34) if e == s["empresa"] else ""}>{e}</option>' for e in ("-1", "12", "7", "24")) + "</select>"
    def parcial(self, h): return f'<partial-response><changes><update id="formPrincipal"><![CDATA[{h}]]></update><update id="j:ViewState"><![CDATA[vs]]></update></changes></partial-response>'
    def post(self, s, d):
        o = d["javax.faces.source"][0]
        if "dtVencidos" in o:
            i = int(d[f"{o}_expandedRowIndex"][0]); rgm = self.aluno(s); x = _titulos(rgm if self.defeito != "iguais" else "9200001")["vencidos"][i]; por = "99 - OUTRA" if self.vale("portador") else _portador(rgm, i)
            return self.parcial(f"<tr><td><b>Número Título</b><span>{x[1]}</span><b>Data Vencimento</b><span>{x[2]}</span>" + (f"<b>Portador</b><span>{por}</span>" if por else "") + "</td></tr>")
        if self.defeito == "nao_restaura" and self.acabou(): return self.parcial(self.seletor(s))
        s["empresa"] = d["formPrincipal:empresas_input"][0]
        if o == "formPrincipal:empresas": return self.parcial(self.seletor(s))
        rgm = d["formPrincipal:filterAluno"][0]; achou = rgm in self.M and s["empresa"] in ("-1", self.M[rgm][1]["empresa"])
        if not achou: return self.parcial("<table></table>")
        p, m = self.M[rgm]
        if "alunoProva" in o:
            s["aluno"] = rgm
            if self.vale("comum"): self.estado("financeiro")["aluno"] = rgm
        return self.parcial(f'{self.seletor(s)}<table><tr data-ri="0"><td>{m["inst"]}</td><td>{rgm}</td><td>FICTICIA {p["id"]}</td></tr></table>')

def servir(mundo):
    w = mundo
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        def log_message(self, *a): pass
        def _r(self, st_, corpo, **cab):
            b = corpo.encode(); self.send_response(st_); [self.send_header(k, v) for k, v in {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(b)), **cab}.items()]; self.end_headers()
            if getattr(self, "pingar", False):   # um byte por vez: nenhuma leitura passa do limite, mas a resposta não acaba nunca
                for i in range(len(b)): self.wfile.write(b[i:i + 1]); time.sleep(.1)
            else: self.wfile.write(b)
        def do_GET(self): self.tudo(None)
        def do_POST(self): self.tudo(parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode(), keep_blank_values=True))
        def tudo(self, dados):
            u = urlsplit(self.path); p = u.path
            if not p.startswith("/siaa_"): return self.api(p)
            m = "academico" if "/siaa_academico/" in p else "financeiro"; ck = re.search(r"JSESSIONID=(\w+)", self.headers.get("Cookie", "")).group(1)
            with w.t:
                w.conta += 1; eu = w.eu.p = {"junto": False}; outro = w.andando["financeiro" if m == "academico" else "academico"]; w.andando[m].append(eu); [x.update(junto=True) for x in (eu, *outro) if outro]; w.log.append((m, self.command, p.rsplit("/", 1)[-1])); w.quando.append(time.monotonic()); n = len(w.log)
                if w.uma_vez("renova_sessao_viva"): w.publica("academico", matar=False)
                if w.uma_vez("renova_sessao_morta"): w.publica("academico")
                if w.uma_vez("ping_limpa_tela"): w.ping(limpa=True)
                if w.uma_vez("ping_sem_efeito"): w.ping()
                if w.defeito == "pings_repetidos" and w.conta % 40 == 0: w.ping()
                atrasar = w.uma_vez("atrasado"); self.pingar = w.uma_vez("pingado")
            try:
                w.gatilho(n); time.sleep(1.5 if atrasar else 0); time.sleep(w.lat * w.r.uniform(.8, 1.2) * (3 if "Tesouraria" in p else 1)); time.sleep(6 * w.lat if w.defeito == "lento" and eu["junto"] else 0)
                with w.t:
                    s = w.sess.get(ck)
                    if not s or s["m"] != m or w.vale("login"): return self._r(302, "", Location="/login")
                    if w.vale("acesso_negado"): return self._r(200, "<html>access_denied</html>")
                    if w.vale("erro500"): return self._r(500, "erro com nome de aluno FICTICIA")
                    corpo = w.get(s, p, parse_qs(u.query)) if dados is None else w.post(s, dados)
                self._r(200, corpo)
            finally:
                with w.t: w.andando[m].remove(eu)
        def api(self, p):
            with w.t:
                if p.startswith("/session/"):
                    m = p.rsplit("/", 1)[-1]; v = w.cookie["academico" if w.defeito == "mesma_sessao" else m]; ger = None if w.defeito == "sem_geracao" else w.geracao[m]
                    d = {"cookie": f"TS01={w.ts}; JSESSIONID={v}", "publicacao": {"publicacao_id": ger, "consistente": True}}
                elif p == "/history": d = {"rows": w.hist[-40:]}
                else: d = {"estado": "em_execucao" if w.defeito == "renovando" and w.conta > w.depois else "monitorando"}
            self._r(200, json.dumps(d), **{"Content-Type": "application/json"})
    class S(ThreadingHTTPServer): 
        daemon_threads = True
        def handle_error(self, *_): pass   # o outro lado cortou a conexão: é o que se espera de um prazo vencido
    s = S(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, kwargs={"poll_interval": .05}, daemon=True).start(); return s

SSH = """
import os, subprocess, sys, threading
p = subprocess.Popen([sys.executable, "-c", sys.argv[1]], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
def ida():
    while b := os.read(0, 4096): p.stdin.write(b)
    p.stdin.close()
threading.Thread(target=ida, daemon=True).start()
while b := p.stdout.read(4096): os.write(1, b)
os._exit(p.wait())
"""   # no lugar do ssh: se ele morrer, a ponta remota continua viva, sem entrada e sem saída
class Painel:
    """O outro lado da fila: uma trava de verdade (uma porta local, que o sistema solta se o dono morrer) e consultas que a disputam.

    ``trava``: o código que a ponta remota da pausa executa. ``sinal(nome)`` provoca uma falha nela: caiu (o banco solta a trava na hora) ou mudo.
    """
    def __init__(self, mundo=None):
        self.dir, self.mundo, self.usos, self.parar = tempfile.mkdtemp(), mundo, [], threading.Event()
        with socket.socket() as s: s.bind(("127.0.0.1", 0)); self.porta = s.getsockname()[1]
        self.trava = f"""
import os, socket, threading, time
class _T:
    def __init__(self, s): self.s, self.ok = s, True; threading.Thread(target=self.olha, daemon=True).start()
    def olha(self):
        while not os.path.exists(os.path.join({self.dir!a}, "caiu")): time.sleep(.01)
        self.ok = False; self.s.close()
    def viva(self):
        while os.path.exists(os.path.join({self.dir!a}, "mudo")): time.sleep(.05)
        return self.ok
    def soltar(self): self.s.close()
def TRAVA_DA_FILA():
    s = socket.socket()
    try: s.bind(("127.0.0.1", {self.porta}))
    except OSError: s.close(); return None
    return _T(s)
"""
    def pausa(self, minutos=15, **k):
        import pausa_fila as pf
        return pf.Pausa([sys.executable, "-c", SSH, pf.CARREGAR], self.trava, minutos, **k)
    def sinal(self, nome): open(os.path.join(self.dir, nome), "w").close()
    def passou(self, nome): os.remove(os.path.join(self.dir, nome))
    def pega(self):
        s = socket.socket()
        try: s.bind(("127.0.0.1", self.porta)); return s
        except OSError: s.close(); return None
    def livre(self):
        s = self.pega(); s and s.close(); return s is not None
    def consultar_sempre(self, dura=.3, vezes=1):
        """Uma pessoa pediu uma consulta: entra assim que a trava ficar livre e troca aluno e empresa. Anota (começo, fim)."""
        def f():
            while len(self.usos) < vezes and not self.parar.wait(.01):
                if s := self.pega():
                    i = time.monotonic(); w = self.mundo
                    with w.t: w.estado("academico").update(empresa="24", aluno=None); w.estado("financeiro").update(aluno=None)
                    self.parar.wait(dura); s.close(); self.usos.append((i, time.monotonic()))
        self.t = threading.Thread(target=f, daemon=True); self.t.start()
    def fechar(self): self.parar.set(); getattr(self, "t", threading.current_thread()) is threading.current_thread() or self.t.join(5); shutil.rmtree(self.dir, ignore_errors=True)

def ensaiar(plano="piloto", defeito=None, registro=None, depois=None, lat=.03, original="12", tempo=None, preparar=None, **k):
    import prova_paralela as pp
    ps = pessoas(4 if plano == "completa" else 2)
    if plano == "par": ps[0]["matriculas"].pop()   # um par só: uma matrícula por pessoa, em empresas diferentes
    m = Mundo(ps, defeito, 0, lat, original=original); s = servir(m); base = f"http://127.0.0.1:{s.server_port}"
    m.depois = (180 if defeito in ("renova_sessao_viva", "renova_sessao_morta", "renovando", "ping_limpa_tela", "ping_sem_efeito", "atrasado", "pingado") else 0) if depois is None else depois
    def cliente(mod, ck, parar):
        c = pp.Cliente(mod, ck, parar, base); c.tempo = tempo or ((10, .6) if defeito == "atrasado" else c.tempo); c.prazo = 1.5 if defeito == "pingado" else c.prazo; return c
    if preparar: k["pausa"] = preparar(m)
    if plano == "par": m.depois = min(m.depois, 34)
    k.setdefault("dormir", lambda s: time.sleep(min(s, 2)))
    try:
        pr = pp.Prova(ps, pp.Vigia(base, "ficticio"), cliente, registro or pp.Registro(tela=lambda _l: None), plano, esperar_ping=False, **k)
        devolver = pr.devolver_empresa
        def fim_da_prova(motivo): m.acabou = lambda: True; return devolver(motivo)
        pr.devolver_empresa = fim_da_prova
        fim = pr.rodar(); fim["_mundo"], fim["_prova"] = m, pr; return fim
    finally: s.shutdown(); s.server_close()
