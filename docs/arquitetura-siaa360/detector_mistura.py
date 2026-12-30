"""Decide se uma leitura feita em paralelo trouxe dado de outra pessoa. Funções puras: sem rede, sem arquivo, sem SIAA.

Leitura: {"pessoa", "modulo", "campos": [(nome, valor)], "titulos": [título], "pedidos": [pedido]}
Título:  {"rgm", "inst", "empresa", "portador", "tela", "numero", "vencimento", "valor"}
Pedido:  {"op", "inicio", "fim", "ok"}; op é "selecao" (muda o que está aberto no SIAA), "leitura" (lê dado do aluno) ou "acessorio".

Antes de comparar, ``impressao`` troca todo valor por HMAC com chave sorteada na hora e nunca gravada: o registro da prova
não tem dado de aluno e não pode ser revertido por dicionário. A contagem é preservada: dois títulos idênticos são dois.

Por que não basta conferir o nome antes e depois: na troca A -> B -> A as duas conferências veem A. Aqui o CONTEÚDO é comparado
com leituras feitas a sós, antes e depois do par.
"""
import hashlib, hmac, secrets
from collections import Counter

VEREDITOS = ("igual", "mistura", "associacao", "divergente", "incompleta", "mudou_no_siaa", "sem_sobreposicao", "nao_discrimina")
CONTINUAM = ("igual", "sem_sobreposicao")   # qualquer outro veredito interrompe a prova
CRITICAS = ("selecao", "leitura")
DO_TITULO = ("tela", "numero", "vencimento", "valor")          # o que identifica o título em si
DO_VINCULO = ("rgm", "inst", "empresa", "portador")            # a quem ele pertence e quem cobra
FRACAO_MINIMA, MINIMO_S = .5, .02          # o mais curto dos dois pedidos tem de ficar ao menos metade dentro do outro

def nova_chave(): return secrets.token_bytes(32)

def _marca(chave, modulo, *partes):
    # repr separa os campos sem ambiguidade: ("a", "bc") nunca vira ("ab", "c")
    return hmac.new(chave, repr((modulo, *map(str, partes))).encode(), hashlib.sha256).hexdigest()
def _titulo(t):
    falta = [k for k in DO_TITULO + DO_VINCULO if k not in t]
    if falta: raise ValueError("titulo sem " + ", ".join(falta))
    return t
def _campos(leitura): return leitura["campos"].items() if isinstance(leitura["campos"], dict) else leitura["campos"]

def conteudo(leitura, chave):
    """Contagem de marcas do que foi lido, sem dizer a quem pertence. É onde um dado alheio é reconhecido."""
    m = lambda *p: _marca(chave, leitura["modulo"], *p)
    return Counter([m("campo", k, v) for k, v in _campos(leitura) if v not in (None, "")] + [m("titulo", *(_titulo(t)[k] for k in DO_TITULO)) for t in leitura["titulos"]])
def vinculos(leitura, chave):
    """Contagem de marcas do título COM matrícula, instituição, empresa e portador."""
    return Counter(_marca(chave, leitura["modulo"], "vinculo", *(_titulo(t)[k] for k in DO_TITULO + DO_VINCULO)) for t in leitura["titulos"])
def impressao(leitura, chave): return conteudo(leitura, chave) + vinculos(leitura, chave)

def simultaneidade(a, b):
    """{(op de a, op de b): pares de pedidos críticos realmente simultâneos}. Encostar as pontas não conta.

    Mede o relógio do cliente. Que o SIAA também atendeu junto é indício, não prova: por isso a exigência de fração e a medida de lentidão.
    """
    n = Counter()
    for x in a["pedidos"]:
        for y in b["pedidos"]:
            if not (x["ok"] and y["ok"] and x["op"] in CRITICAS and y["op"] in CRITICAS): continue
            junto = min(x["fim"], y["fim"]) - max(x["inicio"], y["inicio"]); curto = min(x["fim"] - x["inicio"], y["fim"] - y["inicio"])
            if junto >= MINIMO_S and junto >= FRACAO_MINIMA * curto: n[x["op"], y["op"]] += 1
    return n
def falta_evidencia(a, b, exigidas):
    """Combinações exigidas pela prova que não aconteceram. Lista vazia = o par testou o que devia."""
    if not exigidas or any(set(e) - set(CRITICAS) for e in exigidas): raise ValueError("a prova precisa exigir operacoes criticas")
    n = simultaneidade(a, b); return [e for e in exigidas if not n[tuple(e)]]

def discrimina(x, y, chave):
    """Trocar x por y seria visível? No Financeiro só os títulos contam: a tela de títulos não diz de quem eles são."""
    corta = (lambda l: {**l, "campos": []}) if x["modulo"] == "financeiro" else (lambda l: l)
    p, q = conteudo(corta(x), chave), conteudo(corta(y), chave)
    return bool(p - q) and bool(q - p)
def telas_cegas(x, y, chave):
    """Telas de títulos em que as duas pessoas são iguais (as duas vazias, por exemplo). Uma troca só ali não apareceria."""
    t = lambda l, tela: conteudo({**l, "campos": [], "titulos": [k for k in l["titulos"] if k["tela"] == tela]}, chave)
    return [n for n in ("vencidos", "a_vencer", "pagos") if t(x, n) == t(y, n)]

def julgar(leitura, antes, depois, outros, chave, faltam=()):
    """``antes``/``depois``: a mesma pessoa e módulo lidos a sós. ``outros``: leituras a sós das OUTRAS pessoas no mesmo módulo.
    ``faltam``: saída de ``falta_evidencia``. A ordem importa: mistura vence qualquer outra explicação."""
    for r in (antes, depois):
        if (r["pessoa"], r["modulo"]) != (leitura["pessoa"], leitura["modulo"]): raise ValueError("referencia de outra pessoa ou modulo")
    outros = [o for o in outros if o["pessoa"] != leitura["pessoa"] and o["modulo"] == leitura["modulo"]]
    if not outros: raise ValueError("sem referencia de outra pessoa nao ha como ver mistura")
    eu, a, d = (conteudo(x, chave) for x in (leitura, antes, depois)); sobra = eu - (a | d)
    if any(k in conteudo(o, chave) for o in outros for k in sobra): return "mistura"
    if sobra: return "divergente"                       # inclui cópia a mais de um título da própria pessoa
    if not all(discrimina(antes, o, chave) for o in outros): return "nao_discrimina"
    if (a & d) - eu: return "incompleta"                # inclui cópia a menos
    ve, va, vd = (vinculos(x, chave) for x in (leitura, antes, depois))
    if ve - (va | vd): return "associacao"              # os títulos são os certos, mas em outra matrícula, empresa ou portador
    if a != d or va != vd: return "mudou_no_siaa"
    return "sem_sobreposicao" if faltam else "igual"

def resumo(vereditos):
    """Só ``igual`` conta a favor. Qualquer divergência para a prova na hora."""
    estranhos = set(vereditos) - set(VEREDITOS)
    if estranhos: raise ValueError(f"veredito desconhecido: {sorted(estranhos)}")
    n = {v: vereditos.count(v) for v in VEREDITOS}; parar = any(v not in CONTINUAM for v in vereditos)
    return {**n, "validos": n["igual"], "parar": parar, "teto_95": None if parar or not n["igual"] else 1 - 0.05 ** (1 / n["igual"])}
