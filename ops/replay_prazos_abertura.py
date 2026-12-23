"""Replay determinístico dos prazos da abertura com o código REAL da API e do renovador.

Nada aqui toca produção: sem rede, sem navegador, sem segredos. Roda num diretório temporário.

O que é real (importado sem alteração):
- API: ``src.renovacao`` (sondar, progresso, concluir, interrompida, expiração por lease,
  heartbeat e prazo, episódio, política de repetição, prioridade do Acadêmico).
- Executor: ``canvas_remote.renovador`` (laço, heartbeat, prazo duro, SIGINT/SIGTERM/SIGKILL,
  leitura das linhas da prova, ``resultado_da_prova``, evidência, ``atual.json``, reentrega).

O que é simulado:
- Relógio: um único relógio para os dois lados. A API recebe ``agora``; o renovador recebe
  ``dep.agora``; a fila de linhas da prova avança o relógio a cada espera de 0,5 s.
- Rede: cada POST do renovador chama direto a função da API (com perdas injetáveis).
- Prova: um processo fictício que emite, nos tempos do cenário, as MESMAS linhas que a prova
  real imprime (formato tirado de logs reais sanitizados) e responde a SIGINT/SIGTERM/SIGKILL.
- Keepalive: o arquivo de status que a API lê, sempre dizendo "sessão expirada" nos dois módulos.

Extensão condicional (protótipo, NÃO existe no código): ligada só na configuração ``E``. A prova
estende o próprio prazo enquanto o DOM mostra a fase de inicialização da VM (linha
``observado extensao ...``), no máximo 240 s, e só antes de qualquer credencial do recurso. O
renovador e a API recebem a mesma extensão por um gancho do harness (no código real seria um
campo novo do ``progresso``). Limites de tela desconhecida, autenticação e ausência de progresso
não mudam.

Uso: REPLAY_API=<dir com src/> REPLAY_EXEC=<dir com mfa_totp_test/> python replay_prazos_abertura.py
(REPLAY_SECOES=1,5 roda só as seções escolhidas; a 5 é o episódio reavaliado na abertura.)
"""

from __future__ import annotations

import io
import json
import os
import queue as _q  # noqa: F401
import secrets
import queue as _queue
import signal
import subprocess
import sys
import tempfile
import types
from contextlib import redirect_stdout
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path[:0] = [os.environ["REPLAY_API"], os.path.join(os.environ["REPLAY_EXEC"], "mfa_totp_test")]
for _k, _v in {"SIAA_RENOVACAO_REPETICAO": "1", "SIAA_RENOVACAO_PRIORIDADE_ACADEMICO": "1",
               "SIAA_RENOVACAO_ABERTURA": "1", "SIAA_RENOVACAO_REPETICAO_TECNICA": "1",
               "SIAA_RENOVACAO_INSCRICOES": "0"}.items():
    os.environ[_k] = _v  # mesmas opções da API de produção (lidas do contêiner em 23/12)

from src import conexao, renovacao, session_store  # noqa: E402
from canvas_remote import renovador as rv  # noqa: E402

T0 = datetime(2026, 11, 16, 15, 0, tzinfo=timezone.utc)  # segunda 12:00 BRT (agenda aberta)
EXECUTOR = "ab" * 16
_COOKIE = "JSESSIONID=replay; TS01=replay"

# (login, prova, renovador, API)
CONFIGS = {
    "A": (180, 480, 510, 600),
    "C": (300, 660, 720, 780),
    "D": (420, 840, 900, 960),
    "E": (180, 480, 510, 600),  # A + extensão condicional (protótipo)
    "F": (300, 660, 720, 780),  # C + extensão condicional (protótipo)
}
COM_EXTENSAO = ("E", "F")
EXTENSAO_MAX_S = 240
FOLGA_API = {k: v[3] - v[1] for k, v in CONFIGS.items()}


# ---------------------------------------------------------------------------------------
# Relógio

class Relogio:
    def __init__(self) -> None:
        self.t = 0.0

    def dt(self) -> datetime:
        return T0 + timedelta(seconds=self.t)

    def __call__(self) -> datetime:
        return self.dt()


R = Relogio()


# ---------------------------------------------------------------------------------------
# Prova fictícia

@dataclass
class Cenario:
    nome: str
    local: bool = True          # login Microsoft local (com credenciais) antes do Windows App
    reconexao: float = 0.0      # 0, 10 (típica) ou 25 (pior)
    vm: float = 0.0             # inicialização da VM (fase comprovada no DOM)
    recurso: float = 112.0      # recurso -> login concluído (medido em 23/12)
    acad: float = 160.0         # Acadêmico publicado depois do início da coleta
    coleta: float = 302.0       # os dois publicados depois do início da coleta (357 = lenta)
    tela_desconhecida_em: float | None = None  # para com tela desconhecida neste instante
    presa: bool = False         # a prova não respeita o próprio prazo
    responde_sigint: float | None = 3.0  # segundos até sair depois do SIGINT (None = ignora)
    silencio: tuple = ()        # (de, ate): a prova não imprime nada nesse intervalo


class ProvaFicticia:
    """Processo tipo Popen. As linhas saem pela fila do renovador (``FilaSimulada``)."""

    def __init__(self, argv: list[str], cen: Cenario, login_s: float, extensao: bool, ganchos: dict) -> None:
        self.argv = argv
        self.pid = 4242
        self.stdout: list[str] = []  # o leitor do renovador termina logo; a fila simulada entrega
        self.inicio = R.t
        self.rc: int | None = None
        self.saida_em: float | None = None
        self.ganchos = ganchos
        prazo = float(argv[3])
        self.linhas = self._roteiro(cen, prazo, login_s, extensao)

    # Linhas (tempo relativo, texto) no formato real da prova.
    def _roteiro(self, c: Cenario, prazo: float, login_s: float, extensao: bool) -> list[tuple[float, str]]:
        L: list[tuple[float, str]] = []

        def add(t: float, texto: str) -> None:
            L.append((t, texto))

        add(0.4, "t=0.4s chrome ja_ativo")
        add(0.4, "t=0.4s login remoto")
        add(0.5, "inicio_execucao 2026-11-16T12:00:00")
        add(0.5, "instrumentacao credencial ativa")
        b = 3.0
        if c.local:
            add(2.0, "t=2.0s autenticacao microsoft local")
            add(12.4, "t=12.4s intencao credencial senha local")
            add(12.5, "t=12.5s acao senha senha do cofre")
            add(17.4, "t=17.4s intencao credencial totp local")
            add(21.6, "t=21.6s acao totp codigo do cofre")
            add(24.6, "t=24.6s observado retorno ao windows app")
            b = 29.0
        if c.reconexao:
            add(b + 1, f"t={b + 1:.1f}s observado desconectado reconectar=1")
            add(b + 3, f"t={b + 3:.1f}s acao reconectar unica")
            b += c.reconexao
        ext = 0.0
        if c.vm:
            t = b
            while t < b + c.vm:
                add(t, f"t={t:.1f}s observado inicializando_vm decorrido={t - b:.0f}s")
                if extensao and ext < EXTENSAO_MAX_S:
                    passo = min(10.0, EXTENSAO_MAX_S - ext)
                    ext += passo
                    add(t, f"t={t:.1f}s observado extensao prazo total={ext:.0f}s motivo=inicializando_vm")
                t += 10.0
            b += c.vm
        # A extensão só conta o tempo de VM já comprovado até cada instante.
        exts = [(t, float(x.split("total=")[1].split("s")[0])) for t, x in L if "observado extensao" in x]

        def ext_ate(t: float) -> float:
            return max([v for tt, v in exts if tt <= t], default=0.0)

        add(b + 1, f"t={b + 1:.1f}s observado recurso=senha_vazia conta=confirmada")
        if c.tela_desconhecida_em is not None:
            fim = c.tela_desconhecida_em
            for t, x in [(b + 8, f"t={b + 8:.1f}s intencao credencial senha recurso"),
                         (b + 8.1, f"t={b + 8.1:.1f}s acao preencher senha senha do cofre"),
                         (b + 40, f"t={b + 40:.1f}s observado remoto estado=entrar_office365"),
                         (b + 40, f"t={b + 40:.1f}s canvas remoto ja visivel")]:
                if t <= fim:
                    add(t, x)
            add(fim, f"t={fim:.1f}s parado estado nao suportado acoes 3")
            add(fim, "termino_execucao 2026-11-16T12:05:00")
            add(fim + 0.1, f"t={fim + 0.1:.1f}s parado login nao concluido")
            self.saida_em, self.rc = fim + 0.2, 1
            return L
        add(b + 8, f"t={b + 8:.1f}s intencao credencial senha recurso")
        add(b + 8.1, f"t={b + 8.1:.1f}s acao preencher senha senha do cofre")
        add(b + 9, f"t={b + 9:.1f}s acao clicar entrar no recurso")
        add(b + 40, f"t={b + 40:.1f}s observado remoto estado=entrar_office365")
        add(b + 40, f"t={b + 40:.1f}s canvas remoto ja visivel")
        add(b + 60, f"t={b + 60:.1f}s intencao credencial totp remoto")
        add(b + 61, f"t={b + 61:.1f}s acao totp codigo do cofre")
        fim_login = b + c.recurso
        limite_login = min(login_s + ext_ate(fim_login), prazo + ext_ate(fim_login))
        if fim_login > limite_login:
            corte = limite_login
            L = [(t, x) for t, x in L if t <= corte]
            add(corte, f"t={corte:.1f}s parado tempo esgotado decorrido={corte:.0f}s")
            add(corte, "termino_execucao 2026-11-16T12:05:00")
            add(corte + 0.1, f"t={corte + 0.1:.1f}s parado login nao concluido")
            self.saida_em, self.rc = corte + 0.2, 1
            return self._prender(L, c, prazo + ext_ate(corte))
        c0 = fim_login
        add(c0, f"t={c0:.1f}s login concluido")
        add(c0, f"t={c0:.1f}s coleta e consultas")
        add(c0, "modulos solicitados academico,financeiro")
        add(c0 + 1, "confirmacao modulo=academico")
        prazo_total = prazo + ext_ate(c0)
        if c0 + c.acad <= prazo_total:
            add(c0 + c.acad, "academico coleta 64.9s | cookie=sim | http=200 | provavel_vivo_200_jsf | autenticado=sim")
            add(c0 + c.acad, "academico consulta buscar_aluno found=sim loaded=sim http=200 login=nao iframes=4")
            add(c0 + c.acad, "publicacao academico ok http=200 vinculo=sonda_da_publicacao")
            add(c0 + c.acad + 1, "confirmacao modulo=financeiro")
        if c0 + c.coleta <= prazo_total:
            t = c0 + c.coleta
            add(t, "financeiro coleta 51.0s | cookie=sim | http=200 | provavel_vivo_200_jsf | autenticado=sim")
            add(t, "financeiro consulta buscar_financeiro_aluno http=200 login=nao vencidos=0 a_vencer=0 pagos=30")
            add(t, "publicacao financeiro ok http=200 vinculo=sonda_da_publicacao")
            add(t + 0.5, "validacao")
            add(t + 1, f"t={t + 1:.1f}s coleta concluida")
            add(t + 1, "termino_execucao 2026-11-16T12:10:00")
            self.saida_em, self.rc = t + 1.5, 0
            return L
        corte = prazo_total
        add(corte, "etapa_interrompida financeiro_copia tempo esgotado")
        add(corte, "validacao")
        add(corte, f"t={corte:.1f}s parado coleta nao concluida")
        add(corte, "termino_execucao 2026-11-16T12:10:00")
        self.saida_em, self.rc = corte + 0.5, 1
        return self._prender(L, c, corte)

    def _prender(self, L, c: Cenario, corte: float):
        if c.presa:  # não sai no próprio prazo: as últimas linhas não aparecem
            L[:] = [(t, x) for t, x in L if t < corte]
            self.saida_em, self.rc = None, None
        return L

    # --- interface Popen usada pelo renovador ---
    def _abs(self, rel: float | None) -> float | None:
        return None if rel is None else self.inicio + rel

    def poll(self):
        fim = self._abs(self.saida_em)
        return self.rc if fim is not None and R.t >= fim else None

    def wait(self, timeout=None):
        fim = self._abs(self.saida_em)
        if fim is not None and fim <= R.t + (timeout or 0):
            R.t = max(R.t, fim)
            return self.rc
        R.t += timeout or 0
        raise subprocess.TimeoutExpired(self.argv, timeout)

    def _sair(self, em_s: float, rc: int) -> None:
        rel = R.t - self.inicio + em_s
        if self.saida_em is None or rel < self.saida_em:
            self.saida_em, self.rc = rel, rc
            self.linhas = [(t, x) for t, x in self.linhas if t <= rel]

    def send_signal(self, sig) -> None:
        self.ganchos.setdefault("sinais", []).append(("SIGINT", round(R.t, 1)))
        if self.cen_responde is not None:
            self._sair(self.cen_responde, -2)

    def terminate(self) -> None:
        self.ganchos.setdefault("sinais", []).append(("SIGTERM", round(R.t, 1)))
        self._sair(0.5, -15)

    def kill(self) -> None:
        self.ganchos.setdefault("sinais", []).append(("SIGKILL", round(R.t, 1)))
        self._sair(0.0, -9)


class FilaSimulada:
    """Substitui ``queue.Queue`` do renovador: entrega as linhas no tempo simulado."""

    def __init__(self) -> None:
        self.proc: ProvaFicticia | None = None
        self.i = 0
        self.fim_entregue = False

    def put(self, _item) -> None:  # o leitor real não tem o que ler (stdout vazio)
        pass

    ao_publicar = None

    def _devida(self):
        p = self.proc
        if p is not None and self.i < len(p.linhas) and p.inicio + p.linhas[self.i][0] <= R.t:
            self.i += 1
            texto = p.linhas[self.i - 1][1]
            if texto.startswith("publicacao ") and " ok " in texto and self.ao_publicar:
                self.ao_publicar(texto.split()[1])
            return texto + "\n"
        return None

    def get(self, timeout=None):
        linha = self._devida()
        if linha is not None:
            return linha
        p = self.proc
        if p is not None and p.poll() is not None and self.i >= len(p.linhas) and not self.fim_entregue:
            self.fim_entregue = True
            return None
        R.t += timeout or 0.5
        raise _queue.Empty

    def get_nowait(self):
        linha = self._devida()
        if linha is None:
            raise _queue.Empty
        return linha


# ---------------------------------------------------------------------------------------
# Rede simulada

class _Resp:
    def __init__(self, codigo: int, corpo: dict) -> None:
        self.status_code, self._corpo = codigo, corpo

    def json(self):
        return self._corpo


class Rede:
    def __init__(self) -> None:
        self.chamadas: list[tuple[float, str, int]] = []
        self.cair: list[tuple[float, float, str]] = []  # (de, ate, prefixo da rota)
        self.perder_resposta: set[str] = set()  # a API processa, a resposta se perde (uma vez)
        self.repetir_renovar = False
        self._ultimo_renovar = None

    def post(self, url, json=None, headers=None, timeout=None, allow_redirects=None):
        rota = url.split("/renovacao/executor/", 1)[1]
        acao = rota.rsplit("/", 1)[-1]
        for de, ate, pref in self.cair:
            if de <= R.t < ate and acao.startswith(pref):
                self.chamadas.append((round(R.t, 1), acao, 0))
                raise ConnectionError("rede simulada fora")
        if acao == "sondar" and self.repetir_renovar and self._ultimo_renovar is not None:
            self.repetir_renovar = False
            self.chamadas.append((round(R.t, 1), "sondar(repetido)", 200))
            return _Resp(200, self._ultimo_renovar)
        try:
            if acao == "sondar":
                corpo = renovacao.sondar(json, R.dt())
                if corpo.get("acao") == "renovar":
                    self._ultimo_renovar = corpo
            else:
                ex_id = rota.split("/", 1)[0]
                corpo = getattr(renovacao, acao)(ex_id, json, R.dt())
            codigo = 200
        except renovacao.Recusa as exc:
            codigo, corpo = exc.http, exc.corpo
        self.chamadas.append((round(R.t, 1), acao, codigo))
        if acao in self.perder_resposta:
            self.perder_resposta.discard(acao)
            raise TimeoutError("resposta perdida")
        return _Resp(codigo, corpo)


# ---------------------------------------------------------------------------------------
# Ambiente

VIVOS: set = set()


def keepalive_expirado() -> None:
    """Status do keepalive (mesma forma do Agendador): expirado, exceto o módulo já publicado."""
    em = R.dt()
    modulos, sondas = {}, {}
    for m in session_store.VALID_MODULES:
        atual = session_store.read_module_state(m)[1]["hash"]
        sondas[m] = {"hash_versao": atual, "inicio_ciclo": conexao.iso(em - timedelta(seconds=1), ms=True),
                     "em": conexao.iso(em, ms=True)}
        modulos[m] = {
            "ultima_confirmacao": None, "ultima_verificacao": conexao.iso(em), "proxima_execucao": None,
            "modo_usado": "get", "precisa_renovacao": m not in VIVOS,
            "ultimo_resultado": {"em": conexao.iso(em, ms=True),
                                 "classe": "disponivel" if m in VIVOS else "sessao_expirada",
                                 "motivo": "disponivel" if m in VIVOS else "sessao_expirada", "etapa": "get",
                                 "modo": "get", "status_http": 200 if m in VIVOS else 302,
                                 "duracao_ms": 12, "origem": "agendada"},
        }
    conexao.gravar_status({
        "worker": {"visto_em": conexao.iso(em), "iniciado_em": conexao.iso(T0 - timedelta(hours=1)), "modo": "get",
                   "intervalo_s": 180, "avisos": []},
        "estado_worker": "ativo", "ativo_desde": conexao.iso(T0 - timedelta(hours=1)),
        "modulos": modulos, "sondas": sondas,
    })


class Mundo:
    """Diretório temporário, API com os prazos da configuração da API e renovador com os do executor."""

    def __init__(self, cfg_exec: str, cfg_api: str | None = None) -> None:
        cfg_api = cfg_api or cfg_exec
        R.t = 0.0
        VIVOS.clear()
        self.tmp = tempfile.TemporaryDirectory()
        raiz = Path(self.tmp.name)
        session_store.COOKIES_DIR = raiz / "api"
        session_store.COOKIES_DIR.mkdir()
        session_store.COOKIE_FILES = {"academico": raiz / "api/academico.txt", "financeiro": raiz / "api/financeiro.txt"}
        for m in session_store.VALID_MODULES:
            session_store.save_module_cookies(m, _COOKIE, publicacao_id="e" * 32)
        renovacao.agora_utc = R
        conexao.agora_utc = R
        renovacao.PRAZO_S = CONFIGS[cfg_api][1]
        renovacao.FOLGA_PRAZO_S = FOLGA_API[cfg_api]
        versao = renovacao.ler_estado()[0]["config"]["versao"]
        renovacao.salvar_config({"ativa": True, "versao": versao}, R.dt())
        keepalive_expirado()
        self.cfg_exec, self.cfg_api = cfg_exec, cfg_api
        login, prova, renov, _api = CONFIGS[cfg_exec]
        self.login_s = login
        rv.PRAZO_PROVA_S = prova
        self.extensao = cfg_exec in COM_EXTENSAO
        self.rede = Rede()
        self.fila = FilaSimulada()
        self.fila.ao_publicar = self._publicou
        rv.queue = types.SimpleNamespace(Queue=lambda: self.fila, Empty=_queue.Empty)
        self.ganchos: dict = {}
        self.cenario = Cenario("vazio")
        self.base_renov = float(renov)
        self.dep = rv.Dependencias(
            api=rv.ApiRenovacao("http://api-simulada", "x", post=self.rede.post),
            diretorio=raiz / "renovacao", executor_id=EXECUTOR, trava_livre=lambda: True,
            iniciar=self._iniciar, env_base={}, agora=lambda: R.t, prazo_total_s=float(renov),
        )
        self.ren = rv.Renovador(self.dep)
        self.saida = io.StringIO()
        self._gancho_extensao()

    def _publicou(self, modulo: str) -> None:
        session_store.save_module_cookies(modulo, f"JSESSIONID={secrets.token_hex(4)}",
                                          publicacao_id=secrets.token_hex(16))
        VIVOS.add(modulo)

    def _iniciar(self, argv, env):
        self.fila.i, self.fila.fim_entregue = 0, False
        self.dep.prazo_total_s = self.base_renov
        p = ProvaFicticia(argv, self.cenario, self.login_s, self.extensao, self.ganchos)
        p.cen_responde = self.cenario.responde_sigint
        self.fila.proc = p
        self.ganchos.setdefault("provas", []).append(round(R.t, 1))
        return p

    def _gancho_extensao(self) -> None:
        _MUNDO[0] = self

    def ciclo(self) -> str:
        keepalive_expirado()
        with redirect_stdout(self.saida):
            return self.ren.ciclo()

    def fechar(self) -> None:
        renovacao.PRAZO_S = CONFIGS[self.cfg_api][1]
        self.tmp.cleanup()

    # --- leitura do resultado ---
    def execucoes(self) -> list[dict]:
        return renovacao.execucoes(limite=50, agora=R.dt())["execucoes"] if hasattr(renovacao, "execucoes") else []

    def estado(self) -> dict:
        return renovacao.ler_estado()[0]

    def log(self) -> list[str]:
        return [l.split(" ", 1)[-1] for l in self.saida.getvalue().splitlines()]


_MUNDO: list = [None]
_ORIGINAL_CREDENCIAIS = rv.credenciais_na_linha


def _credenciais_com_extensao(linha: str) -> bool:
    """Protótipo: a linha de extensão estende o prazo do renovador e o da API (mesmo total)."""
    mundo = _MUNDO[0]
    if mundo is not None and mundo.extensao and "observado extensao prazo total=" in linha:
        total = float(linha.split("total=")[1].split("s")[0])
        mundo.dep.prazo_total_s = mundo.base_renov + total
        if mundo.cfg_api in COM_EXTENSAO:  # API antiga não conhece a extensão
            renovacao.PRAZO_S = CONFIGS[mundo.cfg_api][1] + total
        mundo.ganchos["extensao_s"] = total
    return _ORIGINAL_CREDENCIAIS(linha)


rv.credenciais_na_linha = _credenciais_com_extensao


def ultima(m: Mundo) -> dict:
    est = m.estado()
    ex = est.get("execucao_atual") or est.get("ultima_execucao") or {}
    mods = {k: (v.get("coleta"), v.get("publicacao")) for k, v in (ex.get("modulos") or {}).items()}
    return {"estado": ex.get("estado"), "erro": ex.get("erro"), "mods": mods,
            "relato_tardio": ex.get("relato_tardio"), "proxima": ex.get("proxima_acao"),
            "evid": ex.get("evidencia"), "fim": ex.get("fim")}


def uma_execucao(cfg: str, cen: Cenario, cfg_api: str | None = None, rede=None, parar_em: float | None = None):
    m = Mundo(cfg, cfg_api)
    m.cenario = cen
    if rede:
        rede(m.rede)
    if parar_em is not None:
        alvo = parar_em
        original = m.dep.agora

        def agora():
            if R.t >= alvo:
                m.ren.parar.set()
            return original()

        m.dep.agora = agora
    r = m.ciclo()
    res = ultima(m)
    res.update(ciclo=r, duracao=round(R.t, 1), sinais=m.ganchos.get("sinais", []),
               extensao=m.ganchos.get("extensao_s", 0), provas=len(m.ganchos.get("provas", [])))
    return m, res


# ---------------------------------------------------------------------------------------
# Cenários

def linha(res: dict) -> str:
    mods = " ".join(f"{k[:3]}={c}/{p}" for k, (c, p) in res["mods"].items())
    sinais = ",".join(f"{s}@{t:.0f}" for s, t in res["sinais"]) or "-"
    ext = f" ext={res['extensao']:.0f}" if res.get("extensao") else ""
    return (f"{res['estado']}/{res['erro'] or '-'} {mods} fim={res['duracao']:.0f}s sinais={sinais}{ext} "
            f"evid={(res['evid'] or {}).get('credencial_na_etapa', '-')}@{(res['evid'] or {}).get('etapa', '-')} "
            f"tardio={res.get('relato_tardio')}")


def abertura() -> list[str]:
    out = ["## 1. Abertura: um Renovar automático por cenário (código real, relógio simulado)"]
    cenarios = [
        Cenario("normal"),
        Cenario("coleta lenta", coleta=357, acad=167),
        Cenario("reconexao + lenta", reconexao=10, coleta=357, acad=167),
    ] + [Cenario(f"vm {v} + reconexao + lenta", vm=v, reconexao=10, coleta=357, acad=167)
         for v in (30, 60, 120, 180, 240)] + [
        Cenario("sem login local, vm 120 + lenta", local=False, vm=120, coleta=357, acad=167),
        Cenario("tela desconhecida no login remoto aos 55 s", tela_desconhecida_em=55, local=False),
        Cenario("VM que nunca termina, prova responde ao SIGINT", vm=3000, presa=True),
        Cenario("VM que nunca termina, prova presa ignora SIGINT", vm=3000, presa=True, responde_sigint=None),
    ]
    for cen in cenarios:
        out.append(f"### {cen.nome}")
        for cfg in ("A", "C", "D", "E", "F"):
            m, res = uma_execucao(cfg, cen)
            out.append(f"- {cfg}: {linha(res)}")
            m.fechar()
    return out


def mecanismos() -> list[str]:
    out = ["## 2. Mecanismos (código real)"]

    def caso(titulo, cfg, cen, **kw):
        m, res = uma_execucao(cfg, cen, **kw)
        chamadas = [c for c in m.rede.chamadas if c[1] != "progresso" or c[2] != 200]
        out.append(f"- {titulo} [{cfg}{'/api ' + kw['cfg_api'] if kw.get('cfg_api') else ''}]: {linha(res)}")
        out.append(f"  - chamadas relevantes: {chamadas[:8]}")
        hb = [t for t, a, c in m.rede.chamadas if a == "progresso" and c == 200]
        if hb:
            maior = max(b - a for a, b in zip([0.0] + hb, hb + [res["duracao"]]))
            out.append(f"  - progresso aceitos={len(hb)} maior intervalo sem progresso aceito={maior:.0f}s")
        m.fechar()
        return m, res

    silencio = Cenario("silencio", vm=0, coleta=357, acad=167)
    caso("heartbeat: coleta longa sem linhas (o renovador mantém a API viva)", "C", silencio)
    caso("rede cai 60-260 s (depois das credenciais locais): API encerra por falta de heartbeat; prova segue",
         "A", Cenario("rede"), rede=lambda r: r.cair.append((60, 260, "progresso")))
    caso("rede cai 1-150 s sem credencial ainda (VM 240, sem login local): execução fantasma",
         "A", Cenario("fantasma", local=False, vm=240), rede=lambda r: r.cair.append((1, 150, "progresso")))
    # concluir perdido: a API processou, a resposta não voltou; o próximo ciclo reenvia (nunca a prova).
    m = Mundo("A")
    m.cenario = Cenario("perda")
    m.rede.perder_resposta.add("concluir")
    r1 = m.ciclo()
    fase = (m.ren.ler_atual() or {}).get("fase")
    R.t += 30
    r2 = m.ciclo()
    concl = [(t, c) for t, a, c in m.rede.chamadas if a == "concluir"]
    out.append(f"- concluir com resposta perdida: ciclo1={r1} atual.json fase={fase} → ciclo2={r2} "
               f"concluir={concl} atual.json={'sim' if m.ren.ler_atual() else 'nao'} provas={len(m.ganchos.get('provas', []))} "
               f"API={ultima(m)['estado']}")
    m.fechar()

    # Lease: a API atribui e o executor nunca manda progresso.
    m = Mundo("A")
    r1 = renovacao.sondar({"executor_id": EXECUTOR, "trava_livre": True}, R.dt())
    for passo in (60, 89, 91):
        R.t = passo
        renovacao.status(R.dt())
    out.append(f"- lease: atribuída sem progresso → {ultima(m)['estado']}/{ultima(m)['erro']} (91 s; LEASE_S={renovacao.LEASE_S})")
    m.fechar()

    # Reentrega da resposta do sondar (perdida): mesma execução, prova roda uma vez.
    m = Mundo("A")
    m.cenario = Cenario("reentrega")
    m.rede.perder_resposta.add("sondar")
    r1 = m.ciclo()
    R.t += 30
    r2 = m.ciclo()
    out.append(f"- resposta do sondar perdida: ciclo1={r1} ciclo2={r2} provas={len(m.ganchos.get('provas', []))} "
               f"→ {ultima(m)['estado']}")
    # Renovar repetido de uma execução já iniciada: ignorado.
    m.rede.repetir_renovar = True
    R.t += 30
    r3 = m.ciclo()
    out.append(f"- renovar repetido de execução já iniciada: ciclo={r3} provas={len(m.ganchos.get('provas', []))}")
    m.fechar()

    # Encerramento do supervisor no meio e reinício.
    m = Mundo("A")
    m.cenario = Cenario("reinicio")
    alvo = 100.0
    original = m.dep.agora
    m.dep.agora = lambda: (m.ren.parar.set() if R.t >= alvo else None) or original()
    r1 = m.ciclo()
    atual = m.ren.ler_atual()
    novo = rv.Renovador(replace(m.dep, agora=lambda: R.t))
    R.t += 20
    with redirect_stdout(m.saida):
        r2 = novo.ciclo()
    out.append(f"- encerramento aos 100 s: ciclo={r1} atual.json={'sim' if atual else 'nao'} sinais={m.ganchos.get('sinais')} "
               f"→ reinício: ciclo={r2} provas={len(m.ganchos.get('provas', []))} API={ultima(m)['estado']}/{ultima(m)['erro']}")
    m.fechar()
    return out


def compatibilidade() -> list[str]:
    out = ["## 3. Compatibilidade entre versões (executor x API)"]
    cen = Cenario("vm 120 + reconexao + lenta", vm=120, reconexao=10, coleta=357, acad=167)
    for ex, api in (("C", "A"), ("D", "A"), ("D", "C"), ("A", "C"), ("A", "D"), ("E", "A"), ("F", "C")):
        m, res = uma_execucao(ex, cen, cfg_api=api)
        out.append(f"- executor {ex} com API {api}: {linha(res)}")
        m.fechar()
    return out


def tentativas() -> list[str]:
    out = ["## 4. Tentativas automáticas em 60 min a partir da primeira sondagem"]
    casos = [
        ("falha repetível persistente (tela desconhecida no login remoto aos 55 s, sem credencial na etapa)",
         Cenario("td", local=False, tela_desconhecida_em=55)),
        ("coleta lenta: Acadêmico publicado, Financeiro cortado pelo prazo",
         Cenario("lenta", reconexao=10, coleta=357, acad=167)),
        ("VM 240 + reconexão (login estoura com credencial local)", Cenario("vm", vm=240, reconexao=10)),
        ("VM 240 sem login local (login estoura sem credencial)", Cenario("vm2", vm=240, local=False)),
    ]
    for titulo, cen in casos:
        out.append(f"### {titulo}")
        for cfg in ("A", "C", "D", "E", "F"):
            m = Mundo(cfg)
            m.cenario = cen
            inicios = []
            while R.t < 3600 and VIVOS != set(rv.MODULOS_SEMPRE):
                antes = len(m.ganchos.get("provas", []))
                m.ciclo()
                if len(m.ganchos.get("provas", [])) > antes:
                    inicios.append(m.ganchos["provas"][-1])
                R.t += rv.INTERVALO_SONDAGEM_S
            est = renovacao.status(R.dt())
            ep = est.get("episodio") or {}
            u = ultima(m)
            hhmm = ", ".join(f"+{t / 60:.1f}min" for t in inicios)
            out.append(f"- {cfg}: {len(inicios)} tentativa(s) [{hhmm}] vivos={sorted(VIVOS)} última={u['estado']}/{u['erro']} "
                       f"evid={(u['evid'] or {}).get('credencial_na_etapa')} bloqueado={ep.get('bloqueado')} "
                       f"próxima={est.get('proxima_acao')}")
            m.fechar()
    return out


VESPERA_S = 8 * 3600  # T0 (segunda 12:00) + 8 h = 20:00, última hora útil da véspera
ABERTURA_S = 19 * 3600 + 30 * 60  # terça 07:30 BRT


def _rodar_ate(m: Mundo, ate_s: float, inicios: list) -> None:
    while R.t < ate_s and VIVOS != set(rv.MODULOS_SEMPRE):
        antes = len(m.ganchos.get("provas", []))
        m.ciclo()
        if len(m.ganchos.get("provas", [])) > antes:
            inicios.append(m.ganchos["provas"][-1])
        R.t += rv.INTERVALO_SONDAGEM_S


def abertura_reavaliada() -> list[str]:
    """Véspera que termina bloqueada; na abertura seguinte, a reavaliação REAL da API
    (``renovacao_abertura``, ligada como em produção) troca o episódio por um herdado com limite 2."""
    from src import renovacao_abertura

    out = ["## 5. Episódio reavaliado na abertura (limite herdado de "
           f"{renovacao_abertura.LIMITE_HERDADO} tentativas, código real)"]
    original = renovacao_abertura.reavaliar
    visto: dict = {}

    def espiar(estado, obs, agora):  # a função real decide; aqui só se anota o que ela fez
        trocou = original(estado, obs, agora)
        if trocou:
            visto.update(limite=estado["episodio"]["orcamento"]["limite"], vezes=estado["episodio"]["reavaliado"]["vezes"],
                         em=round(R.t - ABERTURA_S))
        return trocou

    renovacao_abertura.reavaliar = espiar
    vesperas = [
        ("véspera: coleta lenta (Acadêmico publicado, Financeiro cortado) às 20:00",
         Cenario("lenta", reconexao=10, coleta=357, acad=167)),
        ("véspera: tela desconhecida persistente às 20:00 (3 tentativas gastas)",
         Cenario("td", local=False, tela_desconhecida_em=55)),
    ]
    dias = [
        ("abertura com a mesma falha repetível (tela desconhecida)", Cenario("td", local=False, tela_desconhecida_em=55)),
        ("abertura com coleta lenta outra vez", Cenario("lenta", reconexao=10, coleta=357, acad=167)),
        ("abertura com VM 200 s + reconexão", Cenario("vm", vm=200, reconexao=10)),
        ("abertura normal", Cenario("normal")),
    ]
    for t_v, cen_v in vesperas:
        out.append(f"### {t_v}")
        for t_d, cen_d in dias:
            out.append(f"- {t_d}:")
            for cfg in ("A", "C", "F"):
                m = Mundo(cfg)
                conexao.salvar_agenda({"ativa": True, "dias": [0, 1, 2, 3, 4, 5], "inicio": "07:30", "fim": "23:51",
                                       "intervalo_s": 300, "versao": conexao.ler_agenda()[0]["versao"]}, R.dt())
                R.t = VESPERA_S
                m.cenario = cen_v
                v_inicios: list = []
                _rodar_ate(m, VESPERA_S + 3600, v_inicios)
                ep_v = (m.estado().get("episodio") or {})
                bloq_v = (ep_v.get("bloqueado"), (ep_v.get("orcamento") or {}).get("execucoes"))
                # Noite: o teto de ~8 h derruba as duas sessões; a agenda fecha às 23:51.
                VIVOS.clear()
                R.t = ABERTURA_S + 5
                m.cenario = cen_d
                inicios: list = []
                visto.clear()
                _rodar_ate(m, ABERTURA_S + 3600, inicios)
                est = renovacao.status(R.dt())
                ep = m.estado().get("episodio") or {}
                u = ultima(m)
                hhmm = ", ".join(f"+{(t - ABERTURA_S) / 60:.1f}min" for t in inicios)
                out.append(
                    f"  - {cfg}: véspera {len(v_inicios)} tent. bloq={bloq_v[0]} | abertura {len(inicios)} tent. [{hhmm}] "
                    f"reavaliado={'sim (limite ' + str(visto['limite']) + ')' if visto else 'nao'} "
                    f"vivos={sorted(VIVOS)} última={u['estado']}/{u['erro']} "
                    f"bloqueado={ep.get('bloqueado')} próxima={est.get('proxima_acao')}")
                if len(inicios) > (visto.get("limite") or renovacao.LIMITE_EXECUCOES_AUTOMATICAS):
                    out.append("    - ERRO: mais tentativas que o limite do episódio")
                m.fechar()
    renovacao_abertura.reavaliar = original
    return out


def main() -> int:
    partes = []
    blocos = (abertura, mecanismos, compatibilidade, tentativas, abertura_reavaliada)
    escolhidas = os.environ.get("REPLAY_SECOES", "").split(",")  # ex.: REPLAY_SECOES=5
    for i, bloco in enumerate(blocos, 1):
        if escolhidas != [""] and str(i) not in escolhidas:
            continue
        partes += bloco() + [""]
    print("\n".join(partes))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
