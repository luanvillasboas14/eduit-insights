"""Protótipo do administrador de sessões do SIAA: seleção, reserva exclusiva, liberação, renovação e geração. Em memória, sem rede.

Uma via é (sessão, módulo). Regras:
1. Uma via atende uma reserva por vez. Sem ``por_modulo``, a reserva ocupa a sessão inteira.
2. A reserva guarda a geração e o número de quedas de cada módulo. Se um deles mudar, a sessão cair, o servidor sair ou a
   confirmação vencer, ``pode_pedir`` e ``entregar`` recusam. Uma sessão que caiu e voltou não salva a leitura feita no meio.
3. A reserva tem prazo. Antes de cada pedido, ``pode_pedir`` confere se ele cabe no prazo: um pedido que termina depois do prazo
   trocaria o aluno de quem pegou a via em seguida, e nenhuma conferência do lado de cá impede isso.
4. Renovar: a sessão para de aceitar reservas, espera quem está lendo até ``DRENAGEM_S`` e só então começa.
5. Uma renovação por conta e uma por servidor de cada vez. O limite de execuções é da CONTA, não da sessão.
6. Credencial recusada bloqueia a conta inteira até uma pessoa liberar. Sessão viva continua atendendo.
7. Cada pedido tem número próprio. Uma confirmação repetida ou atrasada não encerra o pedido seguinte.
8. Pedido sem resposta: o SIAA pode terminá-lo depois. A via fica em quarentena, e nem uma renovação a encerra: a publicação
   nova pode ter o mesmo JSESSIONID.
9. Duas sessões na mesma conta são recusadas, a menos que o ensaio peça ``mesma_conta_experimental``.
"""
import itertools, threading
from dataclasses import dataclass, field

MODULOS = ("academico", "financeiro")
DRENAGEM_S, VALIDADE_S, PRAZO_RENOVACAO_S = 30, 960, 660   # 960 s = dois pings de até 8 min
QUARENTENA_S = 180                                         # SUPOSTO: não há medida de quanto o SIAA demora para largar um pedido
LIMITE_CONTA, JANELA_CONTA_S = 3, 3600                     # três execuções automáticas, como hoje por episódio

class Recusa(Exception):
    def __init__(self, motivo): super().__init__(motivo); self.motivo = motivo
@dataclass
class Modulo: valida: bool = True; geracao: int = 1; confirmado: float = 0.0; quedas: int = 0; caiu: float = float("-inf")
@dataclass
class Sessao: nome: str; conta: str; servidor: str = "s1"; modulos: dict = field(default_factory=dict); fora: bool = False
@dataclass(frozen=True)
class Reserva: id: int; sessao: str; modulos: tuple; geracoes: tuple; vence: float; dono: str; quedas: tuple = ()
@dataclass
class Renovacao: id: int; sessao: str; modulos: tuple; pedida: float; comecou: float = None

class Gestor:
    def __init__(self, sessoes, relogio, por_modulo=False, mesma_conta_experimental=False):
        contas = [s.conta for s in sessoes]
        if len({s.nome for s in sessoes}) != len(sessoes): raise ValueError("sessoes com o mesmo nome")
        if len(set(contas)) != len(contas) and not mesma_conta_experimental: raise ValueError("duas sessoes na mesma conta: so em ensaio")
        self.S = {s.nome: s for s in sessoes}; self.agora, self.por_modulo = relogio, por_modulo; self.t = threading.RLock(); self.n = itertools.count(1)
        self.reservas, self.renovacoes, self.execucoes, self.bloqueadas = {}, {}, {c: [] for c in contas}, set()
        self.pedidos, self.quarentena = {}, {}   # reserva -> (número do pedido, até quando ele pode estar em andamento); (sessão, módulo) -> (até, reserva)
        for s in sessoes: s.modulos = s.modulos or {m: Modulo(confirmado=relogio()) for m in MODULOS}
    # ---- reserva
    def _limpa(self):
        a = self.agora()
        for r in [r for r in self.reservas.values() if r.vence <= a]: self._solta(r)
        self.quarentena = {v: q for v, q in self.quarentena.items() if q[0] > a}
        for i, r in list(self.renovacoes.items()):
            if r.comecou is not None and a - r.comecou > PRAZO_RENOVACAO_S: del self.renovacoes[i]
    def _solta(self, r):
        """Tira a reserva. Com pedido sem resposta, as vias dela esperam: ninguém sabe quando o SIAA o termina."""
        del self.reservas[r.id]; p = self.pedidos.pop(r.id, None)
        if p is not None: self.quarentena.update({(r.sessao, m): (p[1] + QUARENTENA_S, r.id) for m in (r.modulos if self.por_modulo else MODULOS)})
    def _ocupa(self, r, nome, mods): return r.sessao == nome and (not self.por_modulo or set(r.modulos) & set(mods))
    def _serve(self, s, m):
        x = s.modulos[m]; return not s.fora and x.valida and self.agora() - x.confirmado <= VALIDADE_S and (s.nome, m) not in self.quarentena and not any(r.sessao == s.nome and m in r.modulos for r in self.renovacoes.values())
    def reservar(self, modulos, dono, segundos=90, preferida=None, evitar=()):
        """Reserva na sessão menos ocupada, ou None. ``preferida``: continuação de uma consulta, que não troca de sessão."""
        with self.t:
            self._limpa(); mods = tuple(modulos)
            carga = lambda s: sum(r.sessao == s.nome for r in self.reservas.values())
            for s in sorted((self.S.values() if preferida is None else [self.S[preferida]]), key=lambda s: (s.nome in evitar, carga(s))):
                if all(self._serve(s, m) for m in mods) and not any(self._ocupa(r, s.nome, mods) for r in self.reservas.values()):
                    r = Reserva(next(self.n), s.nome, mods, tuple(s.modulos[m].geracao for m in mods), self.agora() + segundos, dono, tuple(s.modulos[m].quedas for m in mods)); self.reservas[r.id] = r; return r
            return None
    def _vale(self, r):
        if self.reservas.get(r.id) != r or r.vence <= self.agora(): raise Recusa("reserva_vencida")
        s = self.S[r.sessao]; M = [s.modulos[m] for m in r.modulos]
        if s.fora: raise Recusa("sessao_fora")
        if tuple(x.geracao for x in M) != r.geracoes: raise Recusa("geracao_mudou")
        if not all(x.valida for x in M) or tuple(x.quedas for x in M) != r.quedas: raise Recusa("sessao_expirada")
        if any(self.agora() - x.confirmado > VALIDADE_S for x in M): raise Recusa("sem_confirmacao")
    def pode_pedir(self, r, limite_do_pedido):
        """Antes de CADA pedido ao SIAA. ``limite_do_pedido``: tempo máximo em que ele ainda pode estar em andamento."""
        with self.t:
            self._vale(r); fim = self.agora() + limite_do_pedido
            if r.id in self.pedidos: raise Recusa("pedido_em_aberto")
            if fim >= r.vence: raise Recusa("nao_cabe_no_prazo")
            if any(n.sessao == r.sessao and set(n.modulos) & set(r.modulos) and fim > n.pedida + DRENAGEM_S for n in self.renovacoes.values()): raise Recusa("em_manutencao")
            self.pedidos[r.id] = (next(self.n), fim); return self.pedidos[r.id][0]
    def respondeu(self, r, pedido, boa=True):
        """O SIAA respondeu ao ``pedido``, bem ou mal. Só vale uma vez, e só para o pedido em aberto. ``boa``: veio a tela esperada, o que também confirma a sessão. Tempo esgotado NÃO é resposta."""
        with self.t:
            if self.pedidos.get(r.id, (None,))[0] != pedido: return False   # repetida, atrasada, de outro pedido ou de reserva já solta: nada muda
            del self.pedidos[r.id]
            for m, g, q in zip(r.modulos, r.geracoes, r.quedas):
                x = self.S[r.sessao].modulos[m]
                if boa and (x.geracao, x.quedas) == (g, q): self.confirmar(r.sessao, m, g)
            return True
    def entregar(self, r):
        """Depois da leitura e antes de mostrar o resultado."""
        with self.t:
            self._vale(r)
            if r.id in self.pedidos: raise Recusa("pedido_em_aberto")
    def liberar(self, r):
        """Só quem tem a reserva a solta. Repetir não faz nada e não atinge a reserva seguinte."""
        with self.t:
            self._limpa()
            if self.reservas.get(r.id) != r: return False
            self._solta(r); return True
    # ---- estado, sempre preso à geração observada
    def _da_geracao(self, nome, m, geracao): x = self.S[nome].modulos[m]; return x if x.geracao == geracao else None
    def confirmar(self, nome, m, geracao, comecou=None):
        """``comecou``: quando a sonda saiu. Uma que saiu antes da queda não prova nada depois dela."""
        with self.t:
            x = self._da_geracao(nome, m, geracao)
            if x and not x.valida and (self.agora() if comecou is None else comecou) <= x.caiu: return False
            if x: x.valida, x.confirmado = True, self.agora()   # recusa passageira: a mesma sessão voltou a responder
            return bool(x)
    def expirou(self, nome, m, geracao):
        """Notícia velha não derruba sessão nova: só vale para a geração em que foi vista."""
        with self.t:
            x = self._da_geracao(nome, m, geracao)
            if x: x.valida = False; x.quedas += 1; x.caiu = self.agora()
            return bool(x)
    def servidor(self, nome, fora):
        """Servidor saiu ou voltou. Quem lia na saída não entrega, mesmo que ele volte logo."""
        with self.t:
            s = self.S[nome]
            if fora and not s.fora:
                for x in s.modulos.values(): x.quedas += 1
            s.fora = fora
    # ---- renovação
    def pedir_renovacao(self, nome, modulos=None):
        with self.t:
            self._limpa(); s = self.S[nome]; a = self.agora(); mods = tuple(modulos or [m for m in MODULOS if not s.modulos[m].valida])
            if not mods: raise Recusa("nada_a_renovar")
            if s.fora: raise Recusa("sessao_fora")
            if s.conta in self.bloqueadas: raise Recusa("conta_bloqueada")
            for r in self.renovacoes.values():
                o = self.S[r.sessao]
                if o.conta == s.conta: raise Recusa("conta_ja_renovando")
                if o.servidor == s.servidor: raise Recusa("servidor_ja_renovando")
            if sum(a - x < JANELA_CONTA_S for x in self.execucoes[s.conta]) >= LIMITE_CONTA: raise Recusa("limite_da_conta")
            r = Renovacao(next(self.n), nome, mods, a); self.renovacoes[r.id] = r; return r
    def comecar_renovacao(self, r):
        """False enquanto alguém lê e a drenagem não acabou. Quem passar da drenagem perde a leitura pela geração."""
        with self.t:
            self._limpa()
            if r.id not in self.renovacoes: raise Recusa("renovacao_encerrada")
            if r.comecou is not None: return True
            if any(self._ocupa(x, r.sessao, r.modulos) for x in self.reservas.values()) and self.agora() - r.pedida < DRENAGEM_S: return False
            for m in r.modulos: self.S[r.sessao].modulos[m].geracao += 1; self.S[r.sessao].modulos[m].valida = False   # o executor vai mexer: o que está sendo lido não vale
            r.comecou = self.agora(); self.execucoes[self.S[r.sessao].conta].append(r.comecou); return True
    def concluir_renovacao(self, r, publicados=(), credencial_recusada=False):
        with self.t:
            self._limpa()
            if self.renovacoes.pop(r.id, None) is None or r.comecou is None: raise Recusa("renovacao_encerrada")   # conclusão tardia não publica
            s = self.S[r.sessao]
            if credencial_recusada: self.bloqueadas.add(s.conta); return
            for m in r.modulos:
                if m in publicados: s.modulos[m] = Modulo(True, s.modulos[m].geracao + 1, self.agora(), s.modulos[m].quedas)
    def liberar_conta(self, conta): self.bloqueadas.discard(conta)
    # ---- para o consumidor
    def estado(self):
        with self.t:
            self._limpa(); return {n: {m: "bloqueada" if not x.valida and s.conta in self.bloqueadas else "pode_iniciar" if self._serve(s, m) else "indisponivel" for m, x in s.modulos.items()} for n, s in self.S.items()}
