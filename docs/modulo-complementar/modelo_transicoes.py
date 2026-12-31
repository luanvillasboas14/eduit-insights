"""Modelo executável das transições do módulo complementar (contrato v3). NÃO é a API: não tem HTTP, não fala com o SIAA e não lê nada de produção.

Serve para conferir as regras em todas as ordens de eventos: ``python -m unittest test_modelo_transicoes``.
Cada operação lê o arquivo, decide e grava dentro de UMA trava. A ordem que vale é a da gravação, nunca a da chegada ou a do relógio.
"""
import copy, hashlib, json, os, time
from pathlib import Path

DIAS_GUARDADOS = 30
NEGATIVA, COMUM = "acesso_negado", "expirou"
NEUTROS, FALHAS, GRAVES = {"ok", "portal_nao_autenticado", "sessao_expirada", "indisponivel_siaa"}, {"falha_interface", "prazo", "interrompida"}, {"sem_permissao", "inicio_nao_confirmado"}

class Ilegivel(Exception): """Arquivo ausente, cortado, de outra conta ou de outro módulo. Vira 503 e nunca um estado novo."""
class Queda(Exception): """Só nos testes: o processo morreu neste ponto."""

def resumo(x): return hashlib.sha256(json.dumps(x, sort_keys=True).encode()).hexdigest()
def novo(conta, modulo):
    return {"conta": conta, "modulo": modulo, "revisao": 0, "revisao_liberacao": None, "revisao_suspensao": None, "motivo": None, "sequencia": 0, "falhas": 0,
            "geracao": None, "expirada": False, "geracoes": {}, "trabalhos": {}, "pedidos": {}, "ocorrencias": []}

# ------------------------------------------------------------------ regras, sem disco: recebem o estado, mudam a cópia e devolvem (código, resposta)
def nome_do_estado(e):
    if e["revisao_suspensao"] is not None: return "suspensa"
    if e["geracao"] is None: return "nunca_publicada"
    return "expirada" if e["expirada"] else "publicada"
def foto(e):
    """Tudo o que o painel vê. É função da ``revisao``: a mesma revisão nunca mostra duas fotos."""
    g = e["geracoes"].get(e["geracao"]); n = nome_do_estado(e)
    return {"conta": e["conta"], "modulo": e["modulo"], "estado": n, "pode_tentar": n == "publicada", "revisao": e["revisao"], "revisao_liberacao": e["revisao_liberacao"], "revisao_suspensao": e["revisao_suspensao"],
            "geracao": e["geracao"], "publicada_em": g["em"] if g else None, "motivo": e["motivo"]}
def _sobe(e): e["revisao"] += 1; return e["revisao"]
def _suspende(e, motivo, origem):
    """Toda ocorrência nova conta, esteja ou não suspenso: quem ia liberar vendo a revisão anterior recebe ``estado_mudou``."""
    antes = e["revisao_suspensao"] is not None; e["revisao_suspensao"] = _sobe(e); e["motivo"] = motivo; e["ocorrencias"].append({"revisao": e["revisao"], "motivo": motivo, "origem": origem})
    return "ja_suspenso" if antes else "suspensao_aplicada"
def _resposta(e, resultado, **k): return {"resultado": resultado, **foto(e), **k}
def _repetida(e, original, codigo=200): return codigo, {**copy.deepcopy(original), "repetida": True, "estado_atual": foto(e)}
def _pedido(e, ident, conteudo, faz, dia):
    """Mesmo id e mesmo conteúdo: a resposta original, sem efeito. Mesmo id e outro conteúdo: recusa, sem efeito."""
    c = resumo(conteudo)
    if p := e["pedidos"].get(ident):
        if p["conteudo"] != c: return 409, _resposta(e, "pedido_conflitante")
        return _repetida(e, p["resposta"], p["codigo"])
    codigo, r = faz(); e["pedidos"][ident] = {"conteudo": c, "codigo": codigo, "resposta": copy.deepcopy(r), "dia": dia}
    return codigo, r

def sondar(e, dia=0):
    if e["revisao_suspensao"] is not None: return 200, {"acao": "aguardar"}
    e["sequencia"] += 1; t = f"t{e['sequencia']}"; e["trabalhos"][t] = {"sequencia": e["sequencia"], "revisao_inicio": e["revisao"], "publicou": None, "fim": None, "dia": dia}
    return 200, {"acao": "coletar", "trabalho": t, "sequencia": e["sequencia"]}
def _antes_da_liberacao(e, revisao): return e["revisao_liberacao"] is not None and revisao < e["revisao_liberacao"]
def publicar(e, trabalho, publicacao_id, impressao, dia=0):
    def faz():
        t = e["trabalhos"].get(trabalho)
        if e["revisao_suspensao"] is not None: return 409, _resposta(e, "modulo_suspenso")
        if t is None or t["sequencia"] != e["sequencia"] or t["publicou"] or t["fim"] or _antes_da_liberacao(e, t["revisao_inicio"]): return 409, _resposta(e, "publicacao_atrasada")
        if e["geracao"]: e["geracoes"][e["geracao"]]["saiu"] = dia
        g = t["publicou"] = f"g{t['sequencia']}"; e["geracoes"][g] = {"revisao_publicacao": _sobe(e), "impressao": impressao, "em": f"dia {dia}", "dia": dia, "saiu": None, "avisos": {}}
        e["geracao"], e["expirada"], e["motivo"] = g, False, None; return 200, _resposta(e, "publicada")
    return _pedido(e, publicacao_id, ["publicar", trabalho, impressao], faz, dia)
def concluir(e, trabalho, resultado, dia=0):
    t = e["trabalhos"].get(trabalho)
    if t is None or resultado not in NEUTROS | FALHAS | GRAVES: return 400, _resposta(e, "pedido_invalido")
    if f := t["fim"]: return _repetida(e, f["resposta"]) if f["resultado"] == resultado else (409, _resposta(e, "pedido_conflitante"))
    r = "concluida"
    if resultado in GRAVES: r = _suspende(e, resultado, trabalho)      # sempre: fala do navegador do executor, que os essenciais também usam
    elif not _antes_da_liberacao(e, t["revisao_inicio"]) and t["sequencia"] == e["sequencia"]:
        if resultado in FALHAS:
            e["falhas"] += 1
            if e["falhas"] >= 2: r = _suspende(e, resultado, trabalho)
        elif resultado == "ok" and t["publicou"]: e["falhas"] = 0
    resp = _resposta(e, r); t["fim"] = {"resultado": resultado, "resposta": copy.deepcopy(resp)}; return 200, resp
def avisar(e, geracao, motivo, dia=0):
    """``POST …/expirada``. Chave da repetição: geração e motivo."""
    if motivo not in (NEGATIVA, COMUM): return 400, _resposta(e, "pedido_invalido")
    g = e["geracoes"].get(geracao)
    if g is None: return 200, _resposta(e, "geracao_desconhecida")      # não é guardada: não há onde, e avaliar de novo dá o mesmo
    if motivo in g["avisos"]: return _repetida(e, g["avisos"][motivo])
    if motivo == NEGATIVA: r = "sem_efeito_liberacao_posterior" if _antes_da_liberacao(e, g["revisao_publicacao"]) else _suspende(e, NEGATIVA, geracao)
    elif geracao == e["geracao"] and nome_do_estado(e) == "publicada": e["expirada"] = True; e["motivo"] = COMUM; _sobe(e); r = "expirada_aplicada"
    else: r = "sem_efeito_geracao_antiga"
    resp = _resposta(e, r); g["avisos"][motivo] = copy.deepcopy(resp); return 200, resp
def suspender(e, pedido_id, dia=0): return _pedido(e, pedido_id, ["suspender"], lambda: (200, _resposta(e, _suspende(e, "administrador", pedido_id))), dia)
def liberar(e, pedido_id, revisao_vista, dia=0):
    if type(revisao_vista) is not int: return 400, _resposta(e, "pedido_invalido")
    def faz():
        if revisao_vista != e["revisao"]: return 409, _resposta(e, "estado_mudou")
        e["revisao_liberacao"] = _sobe(e); e["revisao_suspensao"] = None; e["falhas"] = 0; e["expirada"] = e["geracao"] is not None; e["motivo"] = "liberada" if e["geracao"] else None
        return 200, _resposta(e, "liberada")
    return _pedido(e, pedido_id, ["liberar", revisao_vista], faz, dia)
def sessao(e, dia=0):
    f = foto(e); return (200, {**f, "impressao": e["geracoes"][e["geracao"]]["impressao"]}) if f["pode_tentar"] else (409, f)
def ver(e, dia=0): return 200, foto(e)
def limpar(e, dia=0):
    """Nunca apaga a geração atual. Conta de quando ela deixou de ser a atual, e não da publicação. Não muda a ``revisao``."""
    velho = lambda d: d is not None and dia - d > DIAS_GUARDADOS
    e["geracoes"] = {k: g for k, g in e["geracoes"].items() if k == e["geracao"] or not velho(g["saiu"])}
    e["pedidos"] = {k: p for k, p in e["pedidos"].items() if not velho(p["dia"])}
    e["trabalhos"] = {k: t for k, t in e["trabalhos"].items() if t["sequencia"] == e["sequencia"] or not velho(t["dia"])}
    return 200, foto(e)
OPERACOES = {f.__name__: f for f in (sondar, publicar, concluir, avisar, suspender, liberar, sessao, ver, limpar)}

# ------------------------------------------------------------------ arquivo: uma trava por conta e módulo, gravação inteira ou nenhuma
class Trava:
    def __init__(self, arquivo, prazo=10): self.f, self.prazo = arquivo, prazo
    def __enter__(self):
        self.h = open(self.f, "a+b"); fim = time.monotonic() + self.prazo
        while True:
            try:
                if os.name == "nt": import msvcrt; self.h.seek(0); msvcrt.locking(self.h.fileno(), msvcrt.LK_NBLCK, 1)
                else: import fcntl; fcntl.flock(self.h, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.monotonic() > fim: self.h.close(); raise TimeoutError from None
                time.sleep(.002)
    def __exit__(self, *_):
        if os.name == "nt": import msvcrt; self.h.seek(0); msvcrt.locking(self.h.fileno(), msvcrt.LK_UNLCK, 1)
        self.h.close()
class Servico:
    """``queda``: ponto em que o processo morre, para os testes. Nada fica em memória entre chamadas: reiniciar é criar outro objeto."""
    def __init__(self, pasta, conta="principal", modulo="complementar", queda=None): self.conta, self.modulo, self.queda = conta, modulo, queda; self.f = Path(pasta) / f"{conta}.{modulo}.json"
    def criar(self):
        """Passo da ativação, feito por uma pessoa. Arquivo que sumiu depois disso é defeito, não primeira vez."""
        if self.f.exists(): raise FileExistsError
        self._grava(novo(self.conta, self.modulo))
    def _cai(self, ponto):
        if self.queda == ponto: raise Queda(ponto)
    def _grava(self, e):
        b = json.dumps({"estado": e, "conferencia": resumo(e)}).encode(); tmp = self.f.with_suffix(".tmp"); self._cai("antes")
        with open(tmp, "wb") as h: h.write(b[:len(b) // 2]); self._cai("no_meio"); h.write(b[len(b) // 2:]); h.flush(); os.fsync(h.fileno())
        self._cai("antes_de_trocar"); os.replace(tmp, self.f); self._cai("depois_de_trocar")     # em Linux, a API também precisa de fsync na pasta
    def le(self):
        try: d = json.loads(self.f.read_bytes()); e = d["estado"]
        except (OSError, ValueError, KeyError, TypeError): raise Ilegivel from None
        if d.get("conferencia") != resumo(e) or (e["conta"], e["modulo"]) != (self.conta, self.modulo): raise Ilegivel
        return e
    def __call__(self, op, *a, dia=0):
        try:
            with Trava(self.f.with_suffix(".trava")):
                e = self.le(); antes = resumo(e); r = OPERACOES[op](e, *a, dia=dia)
                if resumo(e) != antes: self._grava(e)
                return r
        except Ilegivel: return 503, {"resultado": "estado_ilegivel"}
        except TimeoutError: return 503, {"resultado": "estado_ocupado"}

# ------------------------------------------------------------------ consumidor: na dúvida, não lê e não desbloqueia
def completa(r):
    """Uma foto que o consumidor pode usar. Campo a menos, tipo errado, estado desconhecido ou combinação impossível: não serve."""
    n = lambda x: type(x) is int and x >= 0
    if not isinstance(r, dict) or not {"conta", "modulo", "estado", "pode_tentar", "revisao", "revisao_liberacao", "revisao_suspensao", "geracao", "publicada_em", "motivo"} <= set(r): return False
    if not n(r["revisao"]) or not all(r[k] is None or n(r[k]) and r[k] <= r["revisao"] for k in ("revisao_liberacao", "revisao_suspensao")): return False
    if (r["geracao"] is None) != (r["publicada_em"] is None) or r["pode_tentar"] is not (r["estado"] == "publicada"): return False
    if (r["estado"] == "suspensa") != (r["revisao_suspensao"] is not None): return False
    return r["estado"] == "suspensa" or r["estado"] == "nunca_publicada" and r["geracao"] is None or r["estado"] in ("publicada", "expirada") and r["geracao"] is not None
class Consumidor:
    """``bloqueio``: revisão que uma liberação precisa superar. ``pendente``: negativa ainda sem prova de que a API a gravou. Os dois têm de sobreviver ao reinício."""
    def __init__(self, conta="principal", modulo="complementar"): self.dono, self.maior, self.foto, self.bloqueio, self.pendente = (conta, modulo), -1, None, None, None
    def recebe(self, codigo, r):
        """Devolve se a foto foi aceita. Sem foto aceita agora, não se lê."""
        if codigo not in (200, 409) or not completa(r) or (r["conta"], r["modulo"]) != self.dono: self.foto = None; return False
        f = {k: v for k, v in r.items() if k in foto(novo(*self.dono))}
        if f["revisao"] < self.maior or self.foto and f["revisao"] == self.foto["revisao"] and f != self.foto: return False
        self.maior, self.foto = f["revisao"], f
        if self.bloqueio is not None and (f["revisao_liberacao"] or -1) > self.bloqueio: self.bloqueio = self.pendente = None
        return True
    def pode_ler(self): return self.bloqueio is None and self.foto is not None and self.foto["pode_tentar"]
    def negado(self, geracao): self.bloqueio, self.pendente = max(self.maior, self.bloqueio or 0), geracao
    def resposta_do_aviso(self, codigo, r):
        """Só ``suspensao_aplicada`` ou ``ja_suspenso`` provam a suspensão. HTTP 200 sozinho não prova."""
        if codigo != 200 or not completa(r) or (r["conta"], r["modulo"]) != self.dono: self.foto = None; return
        if r.get("resultado") in ("suspensao_aplicada", "ja_suspenso"): self.bloqueio, self.pendente = max(self.bloqueio or 0, r["revisao_suspensao"]), None
        elif r.get("resultado") in ("sem_efeito_liberacao_posterior", "geracao_desconhecida"): self.pendente = None    # parar de reenviar; o bloqueio local continua
        self.recebe(200, r.get("estado_atual", r))
