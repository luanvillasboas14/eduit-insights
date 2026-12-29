"""Decide se uma leitura feita em paralelo trouxe dado de outra pessoa. Funções puras: sem rede, sem arquivo, sem SIAA.

Uma leitura é {"pessoa", "modulo", "campos": {nome: valor}, "titulos": [(numero, vencimento, valor)], "pedidos": [(inicio, fim, sucesso)]}.
Antes de comparar, ``impressao`` troca todo valor por HMAC com chave sorteada na hora e nunca gravada: o registro da prova
não tem dado de aluno e não pode ser revertido por dicionário.

Por que não basta conferir o nome antes e depois: na troca A -> B -> A as duas conferências veem A. Aqui o CONTEÚDO é comparado
com leituras feitas a sós, antes e depois do par.
"""
import hashlib, hmac, secrets

VEREDITOS = ("igual", "mistura", "divergente", "mudou_no_siaa", "incompleta", "sem_sobreposicao", "nao_discrimina")
def nova_chave(): return secrets.token_bytes(32)

def impressao(leitura, chave):
    """Conjunto de marcas. O módulo e o nome do campo entram na marca; a pessoa não, senão valor alheio nunca seria reconhecido."""
    h = lambda *p: hmac.new(chave, "\x1f".join([leitura["modulo"], *map(str, p)]).encode(), hashlib.sha256).hexdigest()
    return frozenset([h("campo", k, v) for k, v in leitura["campos"].items() if v not in (None, "")] + [h("titulo", *t) for t in leitura["titulos"]])

def sobrepostos(a, b):
    """Pares de pedidos realmente simultâneos, só entre os que tiveram resposta. Sem isso, a prova não testou nada."""
    return sum(1 for i, f, ok in a["pedidos"] for j, g, ok2 in b["pedidos"] if ok and ok2 and max(i, j) < min(f, g))

def julgar(leitura, antes, depois, outros, chave, simultaneos):
    """``antes``/``depois``: a mesma pessoa e módulo lidos a sós. ``outros``: leituras a sós das OUTRAS pessoas no mesmo módulo.

    A ordem importa: mistura vence qualquer outra explicação.
    """
    for r in (antes, depois):
        if (r["pessoa"], r["modulo"]) != (leitura["pessoa"], leitura["modulo"]): raise ValueError("referencia de outra pessoa ou modulo")
    eu, a, d = (impressao(x, chave) for x in (leitura, antes, depois)); meu = a | d
    alheio = frozenset().union(*(impressao(o, chave) for o in outros if o["pessoa"] != leitura["pessoa"] and o["modulo"] == leitura["modulo"])) if outros else frozenset()
    if (eu - meu) & alheio: return "mistura"
    if not (a - alheio) or not (alheio - a): return "nao_discrimina"  # pessoas parecidas demais: trocar uma pela outra não apareceria
    if eu - meu: return "divergente"      # valor que não é de ninguém conhecido: tratar como mistura até explicar
    if a != d: return "mudou_no_siaa"     # o dado mudou durante a prova: refazer o par
    if eu != a: return "incompleta"
    return "igual" if simultaneos else "sem_sobreposicao"

def resumo(vereditos):
    """Para com qualquer mistura ou divergência, ou na segunda leitura incompleta. Só ``igual`` conta a favor."""
    n = {v: vereditos.count(v) for v in VEREDITOS}; validos = n["igual"]
    ruim = n["mistura"] + n["divergente"]
    return {**n, "validos": validos, "parar": ruim > 0 or n["incompleta"] > 1, "teto_95": None if ruim or not validos else 1 - 0.05 ** (1 / validos)}
