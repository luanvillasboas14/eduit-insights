"""Um pedido HTTP com prazo ABSOLUTO. O ``timeout`` do requests não serve: ele recomeça a cada pedaço recebido.

Cada conexão vive em um processo próprio. No prazo, o sistema mata o processo: conexão, DNS, cabeçalhos ou corpo pingados acabam juntos, e
nada continua rodando deste lado. Dois relógios fazem isso, um aqui e outro dentro do próprio processo; se este programa morrer, o processo
percebe e também sai. O que NÃO se controla: o servidor pode terminar sozinho um pedido que já recebeu.
"""
import multiprocessing as mp, os, signal, threading, time, weakref

ENCERRAR_S = 2      # espera pela confirmação de que o processo morreu
_ctx, _livres, _trava = mp.get_context("spawn"), [], threading.Lock()

class NaoEncerrou(Exception): """O processo do pedido não morreu. Nada mais pode ser feito com segurança."""

def _trabalhar(tubo):
    signal.signal(signal.SIGINT, signal.SIG_IGN)   # Ctrl+C é decidido por quem pediu
    threading.Thread(target=lambda: (mp.parent_process().join(), os._exit(7)), daemon=True).start()
    import logging, requests
    logging.disable(logging.CRITICAL); s = None; tubo.send("pronto")
    while True:
        try: tipo, *x = tubo.recv()
        except (EOFError, OSError): os._exit(0)
        if tipo == "abrir": s = requests.Session(); s.trust_env = False; s.headers.update(x[0]); continue
        metodo, url, cab, dados, tempo, prazo = x; fim = threading.Timer(prazo, os._exit, (9,)); fim.daemon = True; fim.start()
        try: r = s.request(metodo, url, headers=cab, data=dados, timeout=tempo, allow_redirects=False); o = ("ok", r.status_code, r.text)
        except requests.exceptions.ConnectTimeout: o = ("nao_enviado", 0, "")
        except Exception: o = ("erro", 0, "")          # nunca a mensagem: ela traz o endereço
        fim.cancel(); tubo.send(o)

class _Processo:
    def __init__(self):
        self.tubo, dele = _ctx.Pipe(); self.p = _ctx.Process(target=_trabalhar, args=(dele,), daemon=True); self.p.start(); dele.close(); self.pronto = False
    def matar(self):
        self.p.kill(); self.p.join(ENCERRAR_S)
        if self.p.is_alive(): raise NaoEncerrou
        self.tubo.close()

def aquecer(n=4):
    """Deixa processos prontos antes de o tempo da prova começar."""
    ps = [_Processo() for _ in range(n)]
    for p in ps: p.pronto = p.tubo.recv() == "pronto"
    with _trava: _livres.extend(ps)

def _devolve(caixa):
    if caixa:
        with _trava: _livres.append(caixa.pop())

class Mensageiro:
    """Uma conexão. ``pedir`` devolve (tipo, status, texto); tipo: ok, nao_enviado, erro ou cortado. Nunca passa de ``prazo`` + ENCERRAR_S."""
    def __init__(self, cabecalhos): self.cab, self.caixa = dict(cabecalhos), []; weakref.finalize(self, _devolve, self.caixa)
    def pedir(self, metodo, url, cab=None, dados=None, tempo=(10, 25), prazo=25):
        ini = time.monotonic(); vez, estado = threading.Lock(), {}
        def cortar():
            with vez:
                if "fim" not in estado:
                    estado["cortado"] = True
                    if self.caixa: self.caixa[0].p.kill()   # recv, abaixo, acorda com EOFError
        t = threading.Timer(prazo, cortar); t.daemon = True; t.start(); r = None
        try:
            novo = not self.caixa
            if novo:
                with _trava: p = _livres.pop() if _livres else None
                p = p or _Processo()
                with vez: self.caixa.append(p); cortado = "cortado" in estado
                if cortado: raise EOFError
            p = self.caixa[0]
            if not p.pronto: p.pronto = p.tubo.recv() == "pronto"
            if novo: p.tubo.send(("abrir", self.cab))
            p.tubo.send(("pedir", metodo, url, cab, dados, tempo, max(.01, prazo - (time.monotonic() - ini)))); r = p.tubo.recv()
            with vez:
                if "cortado" in estado: r = None
                else: estado["fim"] = True
        except (EOFError, OSError): pass
        finally:   # também em Ctrl+C: sem resposta inteira, o processo não sobrevive
            with vez: estado["fim"] = True
            t.cancel()
            if r is None and self.caixa: self.caixa.pop().matar()
        return r or ("cortado", 0, "")
