"""A pausa da fila do painel, segurada pela própria prova. NÃO RODAR contra produção sem autorização do dia.

A ponta remota pega a mesma trava que cada consulta do painel pega antes de falar com o SIAA e responde a cada sinal só depois de conferir que ainda
a tem. A ponta local só vale enquanto essas respostas chegam. Perdeu uma vez, está perdida: para voltar, é preciso pegar a trava de novo.
O comando e a trava vêm de um arquivo privado, ``{"comando": [...], "trava": "código que define TRAVA_DA_FILA()"}``.
No comando, a palavra CARREGAR vira o carregador abaixo. A função devolve None se
a fila estiver ocupada, ou um objeto com ``viva()`` e ``soltar()``.
"""
import os, subprocess, threading, time

VALIDADE_S = 5     # espera máxima pela confirmação; sem ela, a pausa conta como perdida
GRACA_S = 40       # sem sinal, a ponta remota ainda segura a trava por este tempo: cobre a confirmação (5) e o último pedido (27)
ABRIR_S = 20       # prazo para conectar e pegar a trava
relogio = (lambda: time.clock_gettime(time.CLOCK_BOOTTIME)) if hasattr(time, "CLOCK_BOOTTIME") else time.monotonic   # conta o tempo suspenso

CARREGAR = "import sys;n=int(sys.stdin.readline());exec(sys.stdin.read(n))"
REMOTO = r'''
import os, sys, threading, time
def diz(x):
    try: print(x, flush=True)
    except (OSError, ValueError): pass      # a conexao caiu: continua segurando ate o fim da graca
try: t = TRAVA_DA_FILA()
except Exception: diz("FALHOU"); os._exit(1)
if t is None: diz("OCUPADA"); os._exit(1)
agora = time.monotonic; fim = agora() + SEGUNDOS; sinal = [agora()]; fila = []; cv = threading.Condition()
def ouvir():
    try:
        while ln := sys.stdin.readline():
            with cv: sinal[0] = agora(); fila.append(ln.strip()); cv.notify()
    except (OSError, ValueError): pass
threading.Thread(target=ouvir, daemon=True).start()
o = "FALHOU"
try:
    diz("PAUSADA")
    while True:
        with cv:
            if not fila: cv.wait(1)
            x = fila.pop(0) if fila else ""
        if x == "SOLTAR": o = "SOLTA"; break
        if agora() >= fim: o = "EXPIRADA"; break
        if agora() >= sinal[0] + GRACA: o = "SEM_SINAL"; break
        if not t.viva(): o = "PERDIDA"; break
        if x: diz(x)
finally:
    if o != "SOLTA": diz(o)
    t.soltar()
    if o == "SOLTA": diz(o)
    os._exit(0)
'''
AVISOS = {"PERDIDA": "banco_perdido", "EXPIRADA": "expirada", "SEM_SINAL": "sem_sinal", "FALHOU": "falha_remota"}

class _Ligacao:
    """Uma conexão e uma trava. ``causa``: por que acabou, ou None enquanto vale."""
    def __init__(self, comando, codigo, segundos):
        self.cv, self.causa, self.aberta, self.conf, self.enviados, self.n, self.acorda, self.fim = threading.Condition(), None, False, float("-inf"), {}, 0, False, relogio() + segundos
        # fora do grupo do terminal: o Ctrl+C que pede para parar a prova não pode derrubar a pausa
        q = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {"start_new_session": True}
        self.p = subprocess.Popen(comando, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0, **q)
        for f in (self._fala, self._ouve): threading.Thread(target=f, args=(codigo,) if f == self._fala else (), daemon=True).start()
    def _manda(self, x):
        b = memoryview(x.encode("ascii"))
        while b: b = b[self.p.stdin.write(b):]
    def _fala(self, codigo):
        try:
            self._manda(f"{len(codigo)}\n{codigo}")
            with self.cv: self.cv.wait_for(lambda: self.aberta or self.causa)
            while True:
                with self.cv:
                    self.cv.wait_for(lambda: self.acorda or self.causa, 1)
                    if self.causa: return
                    self.acorda = False; self.n += 1; n = self.n; self.enviados[n] = relogio()
                self._manda(f"{n}\n")
        except (OSError, ValueError): self.perde("envio_falhou")   # BrokenPipeError e parentes
    def _ouve(self):
        try:
            while b := self.p.stdout.readline():
                x = b.decode("ascii", "replace").strip()
                with self.cv:
                    if x == "PAUSADA" and not self.aberta: self.aberta = True; self.conf = relogio()
                    elif x.isdigit(): self.conf = max(self.conf, self.enviados.pop(int(x), self.conf))
                    elif x == "OCUPADA": self.causa = self.causa or "fila_ocupada"
                    elif x in AVISOS: self.causa = self.causa or AVISOS[x]
                    self.cv.notify_all()
        except (OSError, ValueError): pass
        self.perde("conexao_encerrada")
    def perde(self, causa):
        with self.cv: self.causa = self.causa or causa; self.cv.notify_all()
        try: self.p.kill()
        except OSError: pass
    def espera(self, condicao, prazo, causa):
        with self.cv: self.cv.wait_for(lambda: self.causa or condicao(), prazo); ok = not self.causa and condicao()
        if not ok: self.perde(causa)
        return ok
    def confirma(self):
        """Pergunta agora: só serve resposta a um sinal enviado depois desta chamada."""
        t = relogio()
        with self.cv: self.acorda = True; self.cv.notify_all()
        return self.espera(lambda: self.conf >= t, VALIDADE_S, "sem_confirmacao")
    def solta(self):
        with self.cv: valia = not self.causa; self.causa = self.causa or "solta"; self.cv.notify_all()
        if valia:
            try: self._manda("SOLTAR\n"); self.p.wait(10)
            except (OSError, ValueError, subprocess.TimeoutExpired): pass
        self.perde("solta"); self.p.wait(10)

class Pausa:
    """``abrir`` pega a trava; ``confirmar`` diz se ainda é nossa; ``soltar`` libera a fila."""
    def __init__(self, comando, trava, minutos, graca=GRACA_S):
        self.comando, self.segundos, self.lig, self.limite = list(comando), 60 * minutos, None, None   # limite: hora em que tudo acaba, contada da primeira abertura
        self.codigo = trava + "\n" + REMOTO.replace("GRACA", str(graca))
        self.codigo.encode("ascii")
    def sobra(self):
        """Segundos que uma pausa aberta agora teria. Retomar não renova o prazo. Os ABRIR_S saem porque a ponta remota só começa a contar ao conectar."""
        return (self.segundos if self.limite is None else self.limite - relogio()) - ABRIR_S
    def abrir(self):
        """None se a fila ficou pausada, ou o motivo: fila_ocupada, pausa_falhou, pausa_no_fim."""
        if self.lig: self.soltar()
        if self.limite is None: self.limite = relogio() + self.segundos
        if (s := self.sobra()) <= 0: return "pausa_no_fim"
        try: self.lig = _Ligacao(self.comando, self.codigo.replace("SEGUNDOS", str(s)), s)   # o prazo local começa antes do remoto: acaba antes dele
        except OSError: return "pausa_falhou"
        if self.lig.espera(lambda: self.lig.aberta, ABRIR_S, "pausa_falhou") and self.lig.confirma(): return None
        return "fila_ocupada" if self.lig.causa == "fila_ocupada" else "pausa_falhou"
    def confirmar(self): return bool(self.lig) and not self.lig.causa and self.lig.confirma()
    causa = property(lambda s: s.lig.causa if s.lig else "nao_aberta")
    def restante(self): return self.lig.fim - relogio() if self.lig and not self.lig.causa else 0
    def soltar(self):
        if self.lig: self.lig.solta(); self.lig = None
