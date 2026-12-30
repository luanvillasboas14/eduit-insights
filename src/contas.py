"""Uma ou mais contas do SIAA: estado de cada sessão, reserva exclusiva e quarentena.

Cada conta é uma instância completa desta API (keepalive, renovação, cookies e token próprios). Este módulo tem duas partes:

1. ``estado_local``: o que ESTA instância informa em ``GET /sessao/estado``. Só lê; não consulta o SIAA.
2. ``Gestor``: na instância principal, com ``SIAA_GESTOR_CONTAS=1``, escolhe a sessão e garante que só uma consulta a use por vez.

Sem o arquivo ``cookies/contas.json`` existe só a conta principal: nenhuma chamada de rede, aviso ou erro. Conta desativada, expirada,
bloqueada ou fora do ar fica de lado e a principal atende. O arquivo é relido quando muda; ativar e desativar não exige reinício.

    python -m src.contas listar | cadastrar ID URL (token pela entrada padrão) | ativar ID | desativar ID | remover ID | conferir ID
    python -m src.contas rodar src.alertas   (só no Compose da conta adicional: dormente até SIAA_CONTA_ATIVA=1)
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from src import conexao, session_store

PRINCIPAL = "principal"
MODULOS = session_store.MODULOS_AUTOMATICOS
VALIDADE_S = 960          # dois pings de até 8 min
QUARENTENA_S = 180        # SUPOSTO: ninguém mediu quanto o SIAA leva para largar um pedido
RESERVA_MAX_S = 300
PEDIDO_MAX_S = 120
FRESCOR_S = 5             # idade máxima do estado remoto para escolher; pedir e entregar sempre consultam de novo
ESPERA_FORA_S = 30        # instância sem resposta: não insistir
TEMPO_HTTP = (1.0, 2.0)
RELOGIO_S = 60            # diferença de relógio tolerada entre servidores
_ID = re.compile(r"[a-z][a-z0-9-]{1,30}")
_GRUPO = re.compile(r"[A-Za-z0-9_-]{1,64}")
_RESERVA = re.compile(r"[0-9a-f]{32}")


def gestor_ativo() -> bool:
    return os.environ.get("SIAA_GESTOR_CONTAS", "").strip() == "1"


def conta_local() -> str:
    v = os.environ.get("SIAA_CONTA_ID", "").strip()
    return v if _ID.fullmatch(v) else PRINCIPAL


# ---------------------------------------------------------------- o que esta instância informa
def _ultima_queda(eventos: list[dict], modulo: str) -> str | None:
    return next((e["em"] for e in reversed(eventos) if e.get("modulo") == modulo and e.get("classe") == "sessao_expirada"), None)


def estado_local(agora: datetime | None = None) -> dict:
    """Contrato ``GET /sessao/estado`` versão 1. Na dúvida, ``pode_iniciar`` é falso."""
    from src import renovacao

    antes = {m: session_store.read_module_state(m)[1] for m in MODULOS}
    agora = (agora or conexao.agora_utc()).astimezone(timezone.utc)
    pub, eventos = conexao.status_publico(agora), conexao.ler_eventos()
    ren = renovacao.status(agora)
    atual = ren.get("execucao_atual") or {}
    ocupa = atual.get("estado") in ("atribuida", "em_execucao")
    em_uso = [m for m in (atual.get("modulos_solicitados") or MODULOS) if m in MODULOS] if ocupa else []
    mods = {}
    for m in MODULOS:
        _cookie, vinculo = session_store.read_module_state(m)
        x = pub["modulos"][m]
        visto = conexao.parse_iso(x.get("ultima_confirmacao"))
        idade = (agora - visto).total_seconds() if visto else None
        geracao = vinculo["publicacao_id"] if vinculo["consistente"] else None
        if antes[m]["publicacao_id"] != geracao:
            geracao = None   # publicada durante esta leitura: o estado lido é da sessão anterior
        mods[m] = {
            "estado": x["estado"], "geracao": geracao, "ultima_confirmacao": x.get("ultima_confirmacao"), "ultima_queda": _ultima_queda(eventos, m),
            "pode_iniciar": bool(x["estado"] == "valida" and geracao and idade is not None and -60 <= idade <= VALIDADE_S and m not in em_uso),
        }
    grupo = os.environ.get("SIAA_GRUPO_CONTA", "").strip()
    return {
        "versao": 1, "sessao": conta_local(), "grupo_conta": grupo if _GRUPO.fullmatch(grupo) else conta_local(),
        "gerado_em": conexao.iso(agora), "valido_ate": conexao.iso(agora + timedelta(seconds=30)), "modulos": mods,
        "manutencao": {"fase": "em_curso" if ocupa else "nenhuma", "modulos": em_uso, "inicio_previsto": None, "fim_maximo": atual.get("prazo_ate") if ocupa else None},
        "conta": {"bloqueada": ren.get("estado") == "bloqueada"},
        "limites": {"por_modulo": 1, "modulos_em_paralelo": False, "operacoes_por_minuto": None},
    }


# ---------------------------------------------------------------- cadastro
class CadastroInvalido(ValueError):
    pass


def _pasta() -> Path:
    return session_store.COOKIES_DIR


def cadastro_path() -> Path:
    return _pasta() / "contas.json"


def token_path(conta: str) -> Path:
    return _pasta() / "contas" / f"{conta}.token"


def url_aceita(url) -> bool:
    """HTTPS, ou HTTP só para um nome da rede interna do Docker (sem ponto). Sem caminho, usuário ou parâmetro."""
    if not isinstance(url, str):
        return False
    try:
        p = urlsplit(url)
        porta = p.port
    except ValueError:
        return False
    if p.username or p.password or p.query or p.fragment or p.path not in ("", "/") or not p.hostname:
        return False
    if p.scheme == "https":
        return True
    return p.scheme == "http" and porta is not None and re.fullmatch(r"[a-z][a-z0-9_-]*", p.hostname) is not None and p.hostname != "localhost"


def _validar_cadastro(d) -> list[dict]:
    if not isinstance(d, dict) or d.get("versao") != 1 or not isinstance(d.get("contas"), list):
        raise CadastroInvalido("formato")
    vistos, urls = set(), set()
    for c in d["contas"]:
        if not isinstance(c, dict) or set(c) != {"id", "url", "ativa"} or not isinstance(c["ativa"], bool):
            raise CadastroInvalido("conta fora do formato")
        if not isinstance(c["id"], str) or not _ID.fullmatch(c["id"]) or c["id"] == PRINCIPAL or c["id"] in vistos:
            raise CadastroInvalido("id invalido ou repetido")
        if not url_aceita(c["url"]) or c["url"].rstrip("/").lower() in urls:
            raise CadastroInvalido("url invalida ou repetida")
        vistos.add(c["id"])
        urls.add(c["url"].rstrip("/").lower())
    return d["contas"]


def ler_cadastro() -> tuple[list[dict], str | None]:
    """(contas adicionais, aviso). Arquivo ausente = nenhuma conta e nenhum aviso."""
    dados, ilegivel = conexao._ler_json(cadastro_path())
    if ilegivel:
        return [], "cadastro ilegivel"
    if dados is None:
        return [], None
    try:
        return _validar_cadastro(dados), None
    except CadastroInvalido as exc:
        return [], f"cadastro invalido: {exc}"


def _gravar_cadastro(contas: list[dict]) -> None:
    dados = {"versao": 1, "contas": contas}
    _validar_cadastro(dados)
    conexao.gravar_json_atomico(cadastro_path(), dados)


# ---------------------------------------------------------------- acesso às instâncias
class Fora(Exception):
    """A instância não respondeu como deveria. O texto é um código, nunca a resposta."""


class Local:
    id, ativa = PRINCIPAL, True

    def estado(self) -> dict:
        return estado_local()

    def cookie(self, modulo: str) -> tuple[str, str | None]:
        cookie, v = session_store.read_module_state(modulo)
        return cookie, v["publicacao_id"] if v["consistente"] else None


class Remota:
    def __init__(self, conta: dict, get=None):
        self.id, self.ativa, self.url, self._get = conta["id"], conta["ativa"], conta["url"].rstrip("/"), get

    def _le(self, caminho: str) -> dict:
        try:
            token = token_path(self.id).read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            raise Fora("sem_token") from None
        if not token:
            raise Fora("sem_token")
        if self._get is None:
            import requests

            s = requests.Session()
            s.trust_env = False
            self._get = s.get
        try:
            r = self._get(self.url + caminho, headers={"Authorization": f"Bearer {token}"}, timeout=TEMPO_HTTP, allow_redirects=False)
        except Exception:
            raise Fora("sem_resposta") from None
        if r.status_code != 200:
            raise Fora("token_recusado" if r.status_code == 401 else "resposta_invalida")
        try:
            d = r.json()
        except ValueError:
            raise Fora("resposta_invalida") from None
        if not isinstance(d, dict):
            raise Fora("resposta_invalida")
        return d

    def estado(self) -> dict:
        return self._le("/sessao/estado")

    def cookie(self, modulo: str) -> tuple[str, str | None]:
        d = self._le(f"/session/{modulo}")
        p = d.get("publicacao") if isinstance(d.get("publicacao"), dict) else {}
        return d.get("cookie") or "", p.get("publicacao_id") if p.get("consistente") else None


def _conferir_estado(d, conta: str, agora: datetime) -> dict:
    """Só o que o contrato permite. Versão, campo ou relógio estranhos = fora."""
    try:
        if d["versao"] != 1 or d["sessao"] != conta or not _GRUPO.fullmatch(d["grupo_conta"]):
            raise Fora("estado_de_outra_conta" if d["versao"] == 1 else "versao_desconhecida")
        if not agora - timedelta(seconds=RELOGIO_S) <= conexao.parse_iso(d["valido_ate"]) <= agora + timedelta(seconds=120):
            raise Fora("relogio_diferente")
        mods = {}
        for m in MODULOS:
            x = d["modulos"][m]
            g = x["geracao"]
            if not isinstance(x["pode_iniciar"], bool) or not (g is None or session_store.publicacao_id_valido(g)):
                raise Fora("resposta_invalida")
            mods[m] = {"pode_iniciar": x["pode_iniciar"] and g is not None, "estado": str(x["estado"])[:40], "geracao": g,
                       "queda": x.get("ultima_queda"), "confirmado": conexao.parse_iso(x.get("ultima_confirmacao"))}
        return {"grupo": d["grupo_conta"], "modulos": mods, "bloqueada": bool((d.get("conta") or {}).get("bloqueada"))}
    except (KeyError, TypeError, AttributeError):
        raise Fora("resposta_invalida") from None


# ---------------------------------------------------------------- gestor
class Recusa(Exception):
    def __init__(self, motivo: str, http: int = 409):
        super().__init__(motivo)
        self.motivo, self.http = motivo, http


class Gestor:
    """Reservas da sessão inteira: uma consulta por conta. O arquivo guarda as reservas, para um reinício não esquecer quem está lendo.

    Uso: ``reservar`` -> ``cookie`` -> (``pedido`` -> pedido ao SIAA -> ``resposta``)* -> ``entregar`` -> ``liberar``.
    Cada ``pedido`` recebe um número próprio, e a ``resposta`` diz a qual se refere. Repetir uma resposta não tem efeito.
    """

    def __init__(self, instancias=None, relogio=None):
        # ``parede`` compara com horários da API; ``agora`` mede prazos e não salta quando o servidor acerta a hora.
        inicio, zero = time.time(), time.monotonic()
        self.parede = relogio or time.time
        self.agora = relogio or (lambda: inicio + time.monotonic() - zero)
        self._inst, self.t = instancias, threading.RLock()
        self._cad, self._cad_em, self._cache, self._dono = None, None, {}, None
        self.d = self._carregar()

    # -- um processo só
    def _assumir(self) -> None:
        """Dois processos com a mesma pasta (troca de versão, por exemplo) dariam a mesma conta a duas consultas. O segundo recusa até o
        primeiro sair, e então relê as reservas dele."""
        with self.t:
            if self._dono is not None:
                return
            _pasta().mkdir(parents=True, exist_ok=True)
            f = open(_pasta() / ".contas.lock", "a+b")
            try:
                if sys.platform == "win32":
                    import msvcrt

                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                f.close()
                raise Recusa("outro_gestor_ativo", 503) from None
            self._dono, self.d = f, self._carregar()

    def fechar(self) -> None:
        with self.t:
            if self._dono is not None:
                self._dono.close()
                self._dono = None

    # -- persistência
    def _arquivo(self) -> Path:
        return _pasta() / "contas_reservas.json"

    def _carregar(self) -> dict:
        vazio = {"reservas": {}, "quarentena": {}, "quedas": {}}
        d, ilegivel = conexao._ler_json(self._arquivo())
        if d is None and not ilegivel:
            return vazio
        try:
            for r in d["reservas"].values():
                float(r["vence"]), r["conta"], r["modulos"], r["geracoes"], r["quedas"], r["morta"], dict(r["respondidos"])
                if r["pedido"] is not None:
                    str(r["pedido"]["id"]), float(r["pedido"]["ate"])
            [float(v) for v in d["quarentena"].values()], [(float(q["em"]), q["geracao"]) for c in d["quedas"].values() for q in c.values()]
            return {k: d[k] for k in vazio}
        except (KeyError, TypeError, ValueError, AttributeError):
            # Não sabemos quem estava lendo: todas as contas esperam uma reserva inteira mais a quarentena.
            return {**vazio, "quarentena": {"*": self.agora() + RESERVA_MAX_S + QUARENTENA_S}}

    def _gravar(self) -> None:
        conexao.gravar_json_atomico(self._arquivo(), self.d)

    # -- contas
    def instancias(self) -> tuple[list, str | None]:
        if self._inst is not None:
            return list(self._inst), None
        try:
            st = cadastro_path().stat()
            marca = (st.st_mtime_ns, st.st_size, st.st_ino)
        except OSError:
            marca = None
        with self.t:
            if self._cad is None or marca != self._cad_em:
                contas, aviso = ler_cadastro()
                self._cad, self._cad_em = ([Local()] + [Remota(c) for c in contas], aviso), marca
            return self._cad

    def _instancia(self, conta: str):
        i = next((i for i in self.instancias()[0] if i.id == conta), None)
        if i is None:
            raise Recusa("conta_removida")
        return i

    def _estado(self, inst, frescor: float = FRESCOR_S) -> dict:
        """Fora da trava: uma instância lenta não segura as outras."""
        with self.t:
            c = self._cache.get(inst.id)
        a = self.agora()
        if c:
            if isinstance(c[1], Fora) and 0 <= a - c[0] < ESPERA_FORA_S:
                raise c[1]
            if not isinstance(c[1], Fora) and 0 <= a - c[0] < frescor:
                return c[1]
        inicio = a
        try:
            e = _conferir_estado(inst.estado(), inst.id if inst.id != PRINCIPAL else conta_local(), datetime.fromtimestamp(self.parede(), timezone.utc))
        except Fora as exc:
            e = exc
        except Exception as exc:  # a leitura local também não pode derrubar as outras
            e = Fora("falha_" + type(exc).__name__)
        with self.t:
            if self._cache.get(inst.id, (inicio,))[0] <= inicio:   # uma leitura lenta não apaga a mais nova
                self._cache[inst.id] = (inicio, e)
        if isinstance(e, Fora):
            raise e
        return e

    def _limpar(self) -> None:
        a = self.agora()
        for i in [i for i, r in self.d["reservas"].items() if r["vence"] <= a]:
            self._soltar(i)
        self.d["quarentena"] = {c: t for c, t in self.d["quarentena"].items() if t > a}

    def _soltar(self, i: str) -> None:
        r = self.d["reservas"].pop(i)
        if r["pedido"] is not None:
            c = r["conta"]
            self.d["quarentena"][c] = max(self.d["quarentena"].get(c, 0), r["pedido"]["ate"] + QUARENTENA_S)

    def _em_quarentena(self, conta: str) -> bool:
        return conta in self.d["quarentena"] or "*" in self.d["quarentena"]

    def _serve(self, inst, e: dict, modulos) -> str | None:
        """Motivo para não usar, ou None."""
        for m in modulos:
            x = e["modulos"][m]
            if not x["pode_iniciar"]:
                return "indisponivel"
            q = self.d["quedas"].get(inst.id, {}).get(m)
            folga = 0 if inst.id == PRINCIPAL else RELOGIO_S   # o relógio do outro servidor pode estar adiantado
            # Queda vista em uma sessão já trocada não diz nada sobre a nova.
            if q is not None and q["geracao"] == x["geracao"] and (x["confirmado"] is None or x["confirmado"].timestamp() <= q["em"] + folga):
                return "indisponivel"   # alguém viu a tela de login e nada confirmou a sessão depois
        return None

    # -- uso
    def reservar(self, modulos, segundos: float = 90, conta: str | None = None) -> dict:
        mods = list(dict.fromkeys(modulos)) if isinstance(modulos, list) and all(isinstance(m, str) for m in modulos) else []
        if not mods or set(mods) - set(MODULOS):
            raise Recusa("modulos_invalidos", 400)
        if isinstance(segundos, bool) or not isinstance(segundos, (int, float)) or not 1 <= segundos <= RESERVA_MAX_S:
            raise Recusa("segundos_invalidos", 400)
        insts = [i for i in self.instancias()[0] if i.ativa and conta in (None, i.id)]
        if not insts:
            raise Recusa("conta_indisponivel")
        self._assumir()
        ocupada = False
        for i in insts:
            with self.t:
                self._limpar()
                if any(r["conta"] == i.id for r in self.d["reservas"].values()) or self._em_quarentena(i.id):
                    ocupada = True
                    continue   # nem pergunta: a principal ocupada não gera chamada a mais
            if self._grupo_repetido(i):
                continue
            try:
                e = self._estado(i, 0 if i.id == PRINCIPAL else FRESCOR_S)
            except Fora:
                continue
            with self.t:
                self._limpar()
                if self._serve(i, e, mods):
                    continue
                if any(r["conta"] == i.id for r in self.d["reservas"].values()) or self._em_quarentena(i.id):
                    ocupada = True
                    continue
                rid = secrets.token_hex(16)
                r = {"conta": i.id, "modulos": mods, "vence": self.agora() + segundos, "geracoes": {m: e["modulos"][m]["geracao"] for m in mods},
                     "quedas": {m: e["modulos"][m]["queda"] for m in mods}, "pedido": None, "respondidos": {}, "morta": None}
                self.d["reservas"][rid] = r
                try:
                    self._gravar()
                except OSError:
                    del self.d["reservas"][rid]   # quem pediu não vai receber o número: não prender a conta
                    raise
                return {"id": rid, "conta": i.id, "modulos": mods, "geracoes": r["geracoes"], "vence_em_s": segundos}
        raise Recusa("ocupado" if ocupada else "indisponivel")

    def _grupo_repetido(self, inst) -> bool:
        """Duas instâncias da MESMA conta: só a principal vale."""
        if inst.id == PRINCIPAL:
            return False
        try:
            meu = self._estado(inst)["grupo"]
            anteriores = []
            for o in self.instancias()[0]:
                if o.id == inst.id:
                    break
                if o.ativa:
                    try:
                        anteriores.append(self._estado(o)["grupo"])
                    except Fora:
                        pass
            return meu in anteriores
        except Fora:
            return False   # sem estado ela já não serve

    def _achar(self, rid) -> dict:
        self._assumir()
        r = self.d["reservas"].get(rid) if isinstance(rid, str) and _RESERVA.fullmatch(rid) else None
        if r is None or r["vence"] <= self.agora():
            raise Recusa("reserva_vencida")
        return r

    def _valer(self, rid) -> dict:
        """Consulta a instância de novo e recusa se qualquer coisa mudou desde a reserva."""
        with self.t:
            r = dict(self._achar(rid))
        if r["morta"]:
            raise Recusa(r["morta"])
        try:
            e, motivo = self._estado(self._instancia(r["conta"]), 0), None
        except Fora:
            e, motivo = None, "sessao_fora"
        if e:
            M = {m: e["modulos"][m] for m in r["modulos"]}
            if any(M[m]["geracao"] != r["geracoes"][m] for m in M):
                motivo = "geracao_mudou"
            elif any(M[m]["queda"] != r["quedas"][m] for m in M) or any(M[m]["estado"] == "expirada" for m in M):
                motivo = "sessao_expirada"
            elif not all(M[m]["pode_iniciar"] for m in M):
                motivo = "sessao_sem_permissao"   # manutenção, pausa, confirmação vencida
        with self.t:
            atual = self._achar(rid)
            if atual["morta"]:
                raise Recusa(atual["morta"])
            if motivo:
                atual["morta"] = motivo   # não ressuscita, mesmo que a sessão volte
                self._gravar()
                raise Recusa(motivo)
            return atual

    def cookie(self, rid, modulo) -> dict:
        r = self._valer(rid)
        if modulo not in r["modulos"]:
            raise Recusa("modulo_fora_da_reserva", 400)
        try:
            cookie, geracao = self._instancia(r["conta"]).cookie(modulo)
        except Fora:
            raise Recusa("sessao_fora") from None
        if not cookie or geracao != r["geracoes"][modulo]:
            raise Recusa("geracao_mudou")
        return {"modulo": modulo, "cookie": cookie, "geracao": geracao}

    def pedido(self, rid, limite_s) -> dict:
        """Antes de CADA pedido ao SIAA. ``limite_s``: tempo máximo em que ele pode ficar em andamento, contado de quando esta chamada saiu.

        Devolve o número do pedido, que a ``resposta`` precisa repetir. Se esta devolução se perder, não faça o pedido: libere a
        reserva. A conta entra em quarentena, porque daqui não dá para saber se ele foi feito.
        """
        if isinstance(limite_s, bool) or not isinstance(limite_s, (int, float)) or not 0 < limite_s <= PEDIDO_MAX_S:
            raise Recusa("limite_invalido", 400)
        self._valer(rid)
        with self.t:
            r = self._achar(rid)
            if r["morta"]:
                raise Recusa(r["morta"])
            if r["pedido"] is not None:
                raise Recusa("pedido_em_aberto")
            if self.agora() + limite_s >= r["vence"]:
                raise Recusa("nao_cabe_no_prazo")
            r["pedido"] = {"id": secrets.token_hex(16), "ate": self.agora() + limite_s}
            self._gravar()
            return {"ok": True, "pedido": r["pedido"]["id"]}

    def resposta(self, rid, pedido, resultado) -> dict:
        """``ok`` ou ``erro``: o SIAA respondeu. ``login``: respondeu com a tela de login. Tempo esgotado NÃO é resposta: não chamar.

        Só encerra o pedido que ela identifica. Repetida ou atrasada, com o mesmo resultado, não muda nada. Com outro resultado, um dos
        dois está errado: a reserva deixa de valer.
        """
        if not isinstance(pedido, str) or not _RESERVA.fullmatch(pedido):
            raise Recusa("pedido_invalido", 400)
        if resultado not in ("ok", "erro", "login"):
            raise Recusa("resultado_invalido", 400)
        with self.t:
            r = self._achar(rid)
            anterior = r["respondidos"].get(pedido)
            if anterior == resultado:
                self._gravar()   # a primeira vez pode ter falhado ao gravar
                return {"ok": True, "repetida": True}
            if anterior is None and (r["pedido"] is None or r["pedido"]["id"] != pedido):
                raise Recusa("pedido_desconhecido")
            if anterior is None:
                r["pedido"] = None
                r["respondidos"][pedido] = resultado
            else:
                r["morta"] = r["morta"] or "respostas_diferentes"
            if resultado == "login":
                r["morta"] = r["morta"] or "sessao_expirada"
                self.d["quedas"].setdefault(r["conta"], {}).update({m: {"em": self.parede(), "geracao": r["geracoes"][m]} for m in r["modulos"]})
            self._gravar()
            return {"ok": True, "repetida": anterior is not None}

    def entregar(self, rid) -> dict:
        self._valer(rid)
        with self.t:
            r = self._achar(rid)
            if r["morta"]:
                raise Recusa(r["morta"])
            if r["pedido"] is not None:
                raise Recusa("pedido_em_aberto")
            return {"ok": True}

    def liberar(self, rid) -> dict:
        """Repetir não faz nada. Com pedido sem resposta, a conta entra em quarentena."""
        self._assumir()
        with self.t:
            self._limpar()
            achou = isinstance(rid, str) and rid in self.d["reservas"]
            if achou:
                self._soltar(rid)
            self._gravar()
            return {"ok": True, "liberada": achou}

    def resumo(self) -> dict:
        self._assumir()
        insts, aviso = self.instancias()
        o = []
        for i in insts:
            if not i.ativa:
                o.append({"conta": i.id, "ativa": False})
                continue
            try:
                e = self._estado(i)
                corpo = {"situacao": "bloqueada" if e["bloqueada"] else "ok", "modulos": {m: ("pode_iniciar" if not self._serve(i, e, [m]) else "indisponivel") for m in MODULOS}}
                if self._grupo_repetido(i):
                    corpo["situacao"] = "conta_repetida"
            except Fora as exc:
                corpo = {"situacao": str(exc), "modulos": dict.fromkeys(MODULOS, "indisponivel")}
            with self.t:
                self._limpar()
                ocupacao = "ocupada" if any(r["conta"] == i.id for r in self.d["reservas"].values()) else "quarentena" if self._em_quarentena(i.id) else "livre"
            o.append({"conta": i.id, "ativa": True, "ocupacao": ocupacao, **corpo})
        return {"versao": 1, "contas": o, **({"aviso": aviso} if aviso else {})}


_GESTOR: Gestor | None = None
_CRIAR = threading.Lock()


def gestor() -> Gestor:
    global _GESTOR
    with _CRIAR:
        if _GESTOR is None:
            _GESTOR = Gestor()
        return _GESTOR


# ---------------------------------------------------------------- linha de comando
SERVICOS = ("src.alertas", "src.session_keepalive")


def rodar(modulo: str, *args: str, trocar=os.execvp) -> None:
    """Conta desativada: nenhum ping, alerta ou aviso. O processo só dorme, sem reinício em série."""
    if os.environ.get("SIAA_CONTA_ATIVA", "").strip() == "1":
        trocar(sys.executable, [sys.executable, "-m", modulo, *args])
    else:
        print(f"conta desativada: {modulo} dormente", flush=True)
        trocar("sleep", ["sleep", "infinity"])


def main(argv: list[str] | None = None) -> int:
    a = list(sys.argv[1:] if argv is None else argv)
    if len(a) >= 2 and a[0] == "rodar" and a[1] in SERVICOS:
        rodar(*a[1:])
        return 0
    contas, aviso = ler_cadastro()
    if aviso:
        print(aviso)
        return 2
    acha = lambda i: next((c for c in contas if c["id"] == i), None)
    try:
        if a == ["listar"]:
            print("principal: ativa")
            for c in contas:
                print(f"{c['id']}: {'ativa' if c['ativa'] else 'desativada'}")
            return 0
        if len(a) == 3 and a[0] == "cadastrar":
            if acha(a[1]):
                print("ja cadastrada: desative e remova antes de substituir")
                return 2
            novas = contas + [{"id": a[1], "url": a[2], "ativa": False}]
            _validar_cadastro({"versao": 1, "contas": novas})
            token = sys.stdin.read().strip()
            if not token or re.search(r"\s", token):
                print("token ausente ou invalido na entrada")
                return 2
            p = token_path(a[1])
            p.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(p), os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(token)
            _gravar_cadastro(novas)
            print(f"{a[1]}: cadastrada e desativada")
            return 0
        c = acha(a[1]) if len(a) == 2 and a[0] in ("ativar", "desativar", "remover", "conferir") else None
        if c is None:
            print("comando ou conta desconhecida")
            return 2
        if a[0] in ("ativar", "conferir"):
            try:
                e = _conferir_estado(Remota(c).estado(), c["id"], datetime.now(timezone.utc))
                if e["grupo"] == estado_local()["grupo_conta"]:
                    raise Fora("conta_repetida")
            except Fora as exc:
                print(f"{c['id']}: {exc}")
                return 1
            print(f"{c['id']}: responde; " + ", ".join(f"{m}={x['estado']}" for m, x in e["modulos"].items()))
            if a[0] == "conferir":
                return 0
        if a[0] == "remover":
            if c["ativa"]:
                print("desative antes de remover")
                return 2
            contas.remove(c)
            _gravar_cadastro(contas)
            token_path(c["id"]).unlink(missing_ok=True)
        else:
            c["ativa"] = a[0] == "ativar"
            _gravar_cadastro(contas)
        print(f"{c['id']}: {a[0]} feito")
        return 0
    except CadastroInvalido as exc:
        print(f"recusado: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
