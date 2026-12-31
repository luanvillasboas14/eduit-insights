"""Prova: Acadêmico e Financeiro ao mesmo tempo, na mesma sessão. Só leitura. Protocolo em PROVA-PARALELISMO.md.

python prova_paralela.py simulado [par|piloto|completa] [--defeito NOME]     ensaio contra o SIAA simulado, em 127.0.0.1
python prova_paralela.py conferir --autorizacao A.json --alunos P.json --pausa F.json     só confere a autorização; não toca em nada
python prova_paralela.py real --autorizacao A.json --alunos P.json --pausa F.json --registro R.jsonl     PROVA REAL; exige pessoa no terminal
python prova_paralela.py devolver --autorizacao A.json --pausa F.json --registro R.jsonl     só se a prova acabou sem devolver a empresa; uma vez, na janela de recuperação; exige pessoa no terminal

A própria prova pausa a fila do painel e confirma a pausa antes de cada pedido ao SIAA (pausa_fila.py).

Não faz login, não renova, não grava cookie e não escreve no SIAA. O cookie vem da session-api e fica na memória.
A tela e o arquivo de registro só recebem apelidos (p1, p2), vereditos, contagens e tempos. Erros mostram o tipo, nunca a mensagem.
"""
import argparse, hashlib, json, logging, os, re, signal, statistics as st, subprocess, sys, threading, time
from collections import Counter, defaultdict, deque
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin
import detector_mistura as dm
import pausa_fila as pf
import pedido_isolado as pi

RAIZ = Path(__file__).resolve().parents[2]
MODULOS = ("academico", "financeiro")
PORTADORES = 3                 # detalhes de título abertos por matrícula
QUARENTENA_S = 180             # SUPOSTO: espera depois de um pedido sem resposta, que o SIAA ainda pode terminar
PEDIDO_S, LEITURA_S = 25, 12   # prazo absoluto de um pedido ao SIAA e de uma leitura inteira da session-api (4 pedidos): no fim, o processo é morto
UM_PEDIDO_S, FOTO_S = PEDIDO_S + pi.ENCERRAR_S, LEITURA_S + pi.ENCERRAR_S   # com a confirmação de que ele morreu
PAUSA_MIN, RETOMAR_S = 15, 10   # duração da pausa: 10 min de prova, 3 de espera final e folga; intervalo entre tentativas de retomar uma pausa perdida
DEVOLVER, TENTATIVAS = 3, 2    # pedidos para devolver a empresa; vezes que tenta
RESERVA_FIM_S = UM_PEDIDO_S + QUARENTENA_S + TENTATIVAS * (FOTO_S + DEVOLVER * UM_PEDIDO_S)   # 397 s: último pedido, espera e as DUAS tentativas inteiras
RECUPERA_S = 2 * pf.ABRIR_S + pf.VALIDADE_S + UM_PEDIDO_S + QUARENTENA_S + FOTO_S + DEVOLVER * (UM_PEDIDO_S + pf.VALIDADE_S) + pf.VALIDADE_S + QUARENTENA_S + 10   # 557 s: o ``devolver`` inteiro, no pior caso, até soltar a fila
RECUPERA_DEPOIS_MIN = (30, 60)   # a janela de recuperação acaba de 30 a 60 min depois da janela da prova
PING_FRESCO_S, PING_MINIMO_S, PING_FOLGA_S = 90, 300, 90   # o keepalive sonda a cada 5 a 8 min; o bloco começa logo depois de um ping
SL, LS, SS = ("selecao", "leitura"), ("leitura", "selecao"), ("selecao", "selecao")   # (op no Acadêmico, op no Financeiro)

class Parar(Exception):
    """Interrompe a prova. ``motivo`` é um código fixo, sem dado."""
    def __init__(self, motivo): super().__init__(motivo); self.motivo = motivo
class Descartar(Exception): pass

# ---------------------------------------------------------------- leitura das telas
class Tela(HTMLParser):
    """Tudo o que a tela mostra: textos, valores de campo, opções marcadas e linhas de tabela.

    Fora: script, estilo, ViewState e o quadro "Total de Pendências" (id terminado em dataTabletot), que o SIAA guarda na sessão e
    repete na tela do aluno seguinte mesmo em uso sequencial.
    """
    VAZIAS = {"input", "br", "img", "hr", "meta", "link", "col", "area", "base", "source", "wbr"}
    def __init__(self, html):
        super().__init__(convert_charrefs=True); self.itens, self.linhas, self.cabecalho, self.campos, self.selecoes, self._sel = [], [], [], {}, {}, ""
        self._pilha, self._fora, self._linha, self._cel, self._th = [], 0, None, None, None
        self.feed(html); self.close()
    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag in self.VAZIAS:
            if tag == "input" and not self._fora and "ViewState" not in a.get("name", "") + a.get("id", "") and a.get("type") not in ("submit", "button"):
                self.itens.append(("campo", a.get("name") or a.get("id", ""), a.get("value", ""))); self.campos[a.get("id") or a.get("name", "")] = a.get("value", "")
            return
        fora = tag in ("script", "style") or a.get("id", "").endswith("dataTabletot"); self._pilha.append((tag, fora)); self._fora += fora
        if self._fora: return
        if tag == "select": self._sel = a.get("name", "")
        if tag == "option" and "selected" in a: self.selecoes[self._sel] = a.get("value", ""); self.itens.append(("opcao", a.get("value", ""), ""))
        if tag == "tr" and "data-ri" in a: self._linha = []
        elif tag == "td" and self._linha is not None: self._cel = []
        elif tag == "th": self._th = [a["aria-label"]] if a.get("aria-label") else []
    def handle_endtag(self, tag):
        if tag in self.VAZIAS or tag not in [t for t, _ in self._pilha]: return
        while self._pilha:
            t, fora = self._pilha.pop(); self._fora -= fora
            if not (self._fora or fora): self._fim(t)
            if t == tag: break
    def _fim(self, tag):
        if tag == "td" and self._cel is not None: self._linha.append(" ".join(self._cel)); self._cel = None
        elif tag == "tr" and self._linha is not None: self.linhas.append(self._linha); self.itens.append(("linha", *self._linha)); self._linha = None
        elif tag == "th" and self._th is not None: self.cabecalho.append(self._th[0] if self._th else ""); self._th = None
    def handle_data(self, x):
        x = " ".join(x.split())
        if not x or self._fora: return
        if self._cel is not None: self._cel.append(x)
        elif self._th is not None: self._th.append(x)
        else: self.itens.append(("texto", x))
    def textos(self): return [v for i in self.itens for v in i[1:] if v]

def _chave(x): return re.sub(r"[^a-z]", "", x.lower().translate(str.maketrans("áàãâéêíóôõúçº", "aaaaeeiooouco")))
COLUNAS = {"numero": ("nrtitulo", "numerotitulo"), "vencimento": ("vencimento", "datapagamento"), "valor": ("total", "valorpago")}
def titulos_da_tela(tela, html, nome, vinculo):
    """Cada linha vira um título com a matrícula PEDIDA. Coluna que falta ou total que não bate para a prova: nunca vira lista vazia."""
    cab = [_chave(c) for c in tela.cabecalho]; o = []
    if not cab: raise Parar("tela_nao_reconhecida")
    col = {k: next((cab.index(x) for x in v if x in cab), None) for k, v in COLUNAS.items()}
    if None in col.values(): raise Parar("tela_nao_reconhecida")
    for ln in tela.linhas:
        ajuste = len(cab) - len(ln)
        if ajuste not in (0, 1) or (ajuste and cab[0] not in ("zoom", "")): raise Parar("tela_nao_reconhecida")
        o.append({**vinculo, "tela": nome, "portador": "nao_lido", **{k: ln[i - ajuste] for k, i in col.items()}})
    m = re.search(r"scrollLimit:(\d+)", html)
    if m and int(m.group(1)) != len(o): raise Parar("tela_incompleta")
    return o

# ---------------------------------------------------------------- pedidos
class Cliente:
    """Um lado da prova: um módulo, uma conexão, cookie fixo. ``ritmo(op)`` é chamado antes de cada pedido crítico."""
    def __init__(self, modulo, cookie, parar, base=None, relogio=time.monotonic):
        sys.path.insert(0, str(RAIZ)) if str(RAIZ) not in sys.path else None
        from src import siaa_http_client as c
        self.c, self.modulo, self.parar, self.base, self.relogio = c, modulo, parar, base, relogio
        self.s = pi.Mensageiro({**c.DEFAULT_HEADERS, "Cookie": cookie})
        self.pedidos, self.ritmo, self.contador, self.viu, self.trocou, self.tempo = [], None, None, lambda e: None, lambda e: None, (10, PEDIDO_S); self.prazo = PEDIDO_S
    def pede(self, op, metodo, url, referer=None, dados=None, etapa=""):
        if op in dm.CRITICAS and self.ritmo: self.ritmo(op)
        if self.parar.is_set(): raise Parar("outra_parte_parou")
        if self.contador and (m := self.contador()): raise Parar(m)
        c = self.c; alvo = url.replace(c.ORIGIN, self.base, 1) if self.base else url
        if self.base and not alvo.startswith("http://127.0.0.1:"): raise Parar("ensaio_fora_do_computador")
        cab = {**c._ajax_headers(), "Referer": referer or url} if dados else {**c.GET_EXTRA_HEADERS, **({"Referer": referer} if referer else {})}
        i = self.relogio(); tipo, status, texto = "", 0, ""
        try: tipo, status, texto = self.s.pedir(metodo, alvo, cab, dados, self.tempo, self.prazo)
        except pi.NaoEncerrou: raise Parar("pedido_nao_encerrou") from None
        finally: self.pedidos.append({"op": op, "inicio": i, "fim": self.relogio(), "ok": status == 200, "etapa": etapa})
        if tipo == "nao_enviado": raise Parar("sem_conexao")
        if tipo != "ok": raise Parar("sem_resposta")   # o SIAA pode ter recebido e ainda estar executando
        if 300 <= status < 400 or status in (401, 403): self._cai("sessao_recusada")
        if status != 200: self._cai("erro_do_siaa")
        t = texto.lower()
        if "j_username" in t or "my.policy" in t or "login.microsoftonline" in t or c._is_access_denied_html(texto): self._cai("sessao_recusada")
        if "<error-name>" in t: self._cai("erro_do_siaa")
        return texto
    def _cai(self, motivo): self.pedidos[-1]["ok"] = False; raise Parar(motivo)

class Leitura:
    """Lê uma pessoa inteira em um módulo e devolve o formato do detector. ``esperado``: {tela: contagem} da leitura a sós.

    Com ``esperado``, cada tela é comparada assim que chega: a primeira diferença impede o próximo pedido dos dois lados.
    """
    def __init__(self, cli, pessoa, chave, esperado=None):
        self.cli, self.p, self.chave, self.esperado = cli, pessoa, chave, esperado
        self.r = {"pessoa": pessoa["id"], "modulo": cli.modulo, "campos": [], "titulos": [], "pedidos": cli.pedidos, "telas": {}}
        self.diferente = False
    def _guarda(self, nome, itens, titulos=()):
        tela = nome.split(":", 1)[1]; self.r["campos"] += [(f"{tela}:{i[0]}", repr(i[1:])) for i in itens]; self.r["titulos"] += titulos
        parte = {"modulo": self.cli.modulo, "campos": [(i[0], repr(i[1:])) for i in itens], "titulos": list(titulos)}
        self.r["telas"][nome] = dm.impressao(parte, self.chave)
        if self.esperado is not None and self.r["telas"][nome] != self.esperado.get(nome):
            self.diferente = True; self.cli.parar.set(); raise Parar("conteudo_diferente")
    def ler(self):
        for k, m in enumerate(self.p["matriculas"]): getattr(self, self.cli.modulo)(k, m)
        return self.r
    # Financeiro: abrir é um GET com a matrícula no endereço; as telas de títulos não dizem de quem são
    def abrir_financeiro(self, m):
        c = self.cli.c; url = f"{c.FIN_CONSULTA}?init=1&cod_empr={m['empresa']}&cod_inst={m['inst']}&rgm_alun={m['rgm']}"
        t = Tela(self.cli.pede("selecao", "GET", url, c.ORIGIN + "/", etapa="fin_abrir"))
        if not any(m["rgm"].lstrip("0") in x for x in t.textos()): raise Parar("aluno_nao_abriu")
        return url, t
    def financeiro(self, k, m):
        c, cli = self.cli.c, self.cli; url, t = self.abrir_financeiro(m); self._guarda(f"{k}:abertura", t.itens)
        v = {x: m[x] for x in ("rgm", "inst", "empresa")}; dados = c.FIN_BASE + "dadosCadastrais.xhtml"
        self._guarda(f"{k}:quem_antes", self._quem(cli.pede("leitura", "GET", dados, url, etapa="fin_quem")))
        for nome, alvo in (("vencidos", c.FIN_VENCIDOS), ("a_vencer", c.FIN_AVENCER), ("pagos", c.FIN_PAGOS)):
            html = cli.pede("leitura", "GET", alvo, url, etapa=f"fin_{nome}"); t = Tela(html); ts = titulos_da_tela(t, html, nome, v)
            det = self._portadores(html, ts) if nome == "vencidos" else []
            self._guarda(f"{k}:{nome}", [i for i in t.itens if i[0] != "linha"] + det, ts)
            self.r["campos"] += [(f"{nome}:linha", repr(ln)) for ln in t.linhas]
        self._guarda(f"{k}:quem_depois", self._quem(cli.pede("leitura", "GET", dados, url, etapa="fin_quem")))
    def _quem(self, html):
        t = Tela(html)
        if not t.textos(): raise Parar("aluno_nao_abriu")
        return t.itens + [("linha", *ln) for ln in t.linhas]
    def _portadores(self, html, ts):
        """Abre o detalhe de cada vencido (a seta da linha). Número e vencimento do detalhe têm de ser os da linha."""
        c = self.cli.c; m = re.search(r'id="([\w:]+:dtVencidos)"', html); vs = c._extract_view_state_from_html(html); o = []
        if ts and not (m and vs): raise Parar("tela_nao_reconhecida")
        for n, t in enumerate(ts[:PORTADORES]):
            tid = m.group(1); form = tid.split(":")[0]
            x = self.cli.pede("leitura", "POST", c.FIN_VENCIDOS, c.FIN_VENCIDOS, etapa="fin_detalhe", dados={
                "javax.faces.partial.ajax": "true", "javax.faces.source": tid, "javax.faces.partial.execute": tid, "javax.faces.partial.render": tid, tid: tid,
                f"{tid}_rowExpansion": "true", f"{tid}_expandedRowIndex": str(n), f"{tid}_encodeFeature": "true", f"{tid}_skipChildren": "true", form: form, "javax.faces.ViewState": vs})
            up = c._parse_partial_response(x); vs = c._view_state_from_updates(up, x) or vs
            tx = [w for u, h in up.items() if "ViewState" not in u for i in [Tela(h)] for w in i.textos() + [z for ln in i.linhas for z in ln]]
            depois = lambda rot: next((tx[i + 1] for i, w in enumerate(tx[:-1]) if _chave(w) == rot), None)
            if depois("numerotitulo") not in (t["numero"], t["numero"].partition(" - ")[0]) or depois("datavencimento") != t["vencimento"]: raise Parar("detalhe_de_outro_titulo")
            t["portador"] = depois("portador") or "nao_informado"; o += [("detalhe", n, w) for w in tx]
        return o
    # Acadêmico: a empresa e o aluno ficam guardados na sessão; ViewState não separa
    def _posta(self, op, campos, vs, etapa):
        c = self.cli.c; x = self.cli.pede(op, "POST", c.ENDPOINT, c.ENDPOINT, {**campos, "javax.faces.ViewState": vs}, etapa)
        up = c._parse_partial_response(x); return "\n".join(h for u, h in up.items() if "ViewState" not in u), c._view_state_from_updates(up, x) or vs
    def abrir_academico(self, m):
        c, emp = self.cli.c, "-1" if m.get("presencial") else m["empresa"]
        vs = self.tela_academica()
        vs = self.trocar_empresa(emp, vs)
        f = {**c._build_search_form(m["rgm"], vs), "formPrincipal:empresas_input": emp}; f.pop("javax.faces.ViewState")
        h, vs = self._posta("selecao", f, vs, "ac_buscar"); linhas = Tela(h).linhas
        i = [n for n, ln in enumerate(linhas) if m["rgm"].lstrip("0") in [w.lstrip("0") for w in ln] and m["inst"] in ln]
        if len(i) != 1: raise Parar("aluno_nao_abriu")
        f = {**c._build_load_form(m["rgm"], vs, i[0]), "formPrincipal:empresas_input": emp}; f.pop("javax.faces.ViewState")
        h, _ = self._posta("selecao", f, vs, "ac_carregar"); return linhas[i[0]], Tela(h)
    def tela_academica(self):
        """Abre a tela e informa qual empresa o seletor mostra, antes de qualquer troca."""
        c = self.cli.c; h = self.cli.pede("acessorio", "GET", c.ENDPOINT, etapa="ac_tela"); vs = c._extract_view_state_from_html(h)
        if not vs: raise Parar("tela_nao_reconhecida")
        self.cli.viu(Tela(h).selecoes.get("formPrincipal:empresas_input")); return vs
    def trocar_empresa(self, emp, vs):
        self.cli.trocou(emp)
        sel = "formPrincipal:empresas"
        h, vs = self._posta("selecao", {"javax.faces.partial.ajax": "true", "formPrincipal": "formPrincipal", "formPrincipal:empresas_input": emp, "formPrincipal:filterAluno": "",
            "formPrincipal:tipoEnade_input": "1", "javax.faces.source": sel, "javax.faces.partial.execute": sel, "javax.faces.partial.render": "formPrincipal",
            "javax.faces.behavior.event": "change", "javax.faces.partial.event": "change"}, vs, "ac_empresa")
        if ("opcao", emp, "") not in Tela(h).itens: raise Parar("empresa_nao_trocou")
        return vs
    def academico(self, k, m):
        c = self.cli.c; linha, t = self.abrir_academico(m); self._guarda(f"{k}:abertura", [("linha", *linha), *t.itens])
        for nome in ("dados.xhtml", "matricula.xhtml", "documentoPendente.xhtml", "dados.xhtml"):
            chave = f"{k}:{nome}" + ("#2" if f"{k}:{nome}" in self.r["telas"] else "")
            self._guarda(chave, self._quem(self.cli.pede("leitura", "GET", urljoin(c.IFRAME_BASE_URL, nome), c.ENDPOINT, etapa="ac_" + nome.split(".")[0])))

def restaurar(cli, chave, original):
    """Devolve o seletor à empresa que estava lá antes da prova e confere abrindo a tela de novo. Devolve None ou o motivo da falha."""
    visto = []; cli.ritmo = None; cli.viu = visto.append; l = Leitura(cli, {"id": "-", "matriculas": []}, chave)
    try: l.trocar_empresa(original, l.tela_academica()); l.tela_academica(); return None if visto[-1] == original else "empresa_nao_trocou"
    except Parar as e: return e.motivo

# ---------------------------------------------------------------- vigia: geração, renovação e pings
class Vigia:
    """Fala só com a session-api, só com GET. O cookie nunca sai deste objeto e do Cliente."""
    def __init__(self, url, token):
        self.s = pi.Mensageiro({"Authorization": f"Bearer {token}"}); self.url, self.ate = url.rstrip("/"), 0
    def _le(self, caminho):
        try: r = self.s.pedir("GET", self.url + caminho, tempo=(6, 6), prazo=max(.01, self.ate - time.monotonic())); assert r[:2] == ("ok", 200); return json.loads(r[2])
        except (Exception, pi.NaoEncerrou): raise Parar("session_api_sem_resposta") from None
    def foto(self):
        """Geração = publicação de que o cookie descende. O keepalive que só atualiza cookies não a muda; uma renovação muda."""
        ger, jsess, ck = {}, {}, {}; self.ate = time.monotonic() + LEITURA_S   # prazo dos quatro pedidos juntos
        for m in MODULOS:
            d = self._le(f"/session/{m}"); p = d.get("publicacao") or {}; j = re.search(r"(?:^|;\s*)JSESSIONID=([^;]+)", d.get("cookie") or "")
            if not j or not p.get("publicacao_id") or not p.get("consistente"): raise Parar("geracao_desconhecida")
            ger[m], jsess[m], ck[m] = p["publicacao_id"], hashlib.sha256(j.group(1).encode()).hexdigest(), d["cookie"]
        self.cookies = ck   # só troca com os dois em mãos: uma falha no meio não deixa a devolução sem cookie
        if jsess["academico"] == jsess["financeiro"]: raise Parar("modulos_com_a_mesma_sessao")
        linhas = self._le("/history?limit=40").get("rows", [])
        if not linhas or any(not {"ts", "module", "estado"} <= set(x) or not _hora(x["ts"]) for x in linhas): raise Parar("session_api_mudou")   # sem isto não há como evitar os pings
        pings = {m: max((x["ts"] for x in linhas if x["module"] == m), default="") for m in MODULOS}
        ruins = {m for m in MODULOS if next((x["estado"] for x in reversed(linhas) if x["module"] == m), "") not in ("VIVO", "disponivel")}
        return {"geracao": ger, "jsess": jsess, "pings": pings, "ruins": ruins, "renovando": self._le("/renovacao/status").get("estado") == "em_execucao"}

# ---------------------------------------------------------------- pares
class Compasso:
    """Alinha os dois lados. Cada lado corre até a sua âncora; dali em diante os pedidos críticos saem juntos, até um acabar."""
    def __init__(self, ancoras, espera=45): self.b = threading.Barrier(2); self.anc = dict(zip(MODULOS, ancoras)); self.espera, self.on = espera, set()
    def ritmo(self, modulo):
        def f(op):
            if modulo not in self.on and op != self.anc[modulo]: return
            self.on.add(modulo)
            try: self.b.wait(self.espera)
            except threading.BrokenBarrierError: pass
        return f
    def fim(self): self.b.abort()

# nome: (âncoras, combinações exigidas (op no Acadêmico, op no Financeiro), quem abre outra pessoa antes)
PROVAS = {
    "abertura_x_abertura": (SS, [SS], None),
    "busca_x_titulos": (SL, [SL], None),
    "matricula_x_abertura": (LS, [LS], None),
    "aba_no_academico": (SL, [SL], "academico"),     # o Acadêmico abre 2 e volta para 1 enquanto o Financeiro lê 1
    "aba_no_financeiro": (LS, [LS], "financeiro"),   # o Financeiro abre 2 e volta para 1 enquanto o Acadêmico lê 1
    "mesma_pessoa": (SL, [SL], None),
}
def plano(nome, ids, presencial=None):
    """[(prova, pessoa no Acadêmico, pessoa no Financeiro)]. Os papéis se invertem e as duplas rodam a cada par."""
    duplas = [(a, b) for i, a in enumerate(ids) for b in ids[i + 1:]]; duplas = [d for x in duplas for d in (x, x[::-1])]; i = iter(range(10 ** 6)); o = []
    q = {"par": {"abertura_x_abertura": 1},
         "piloto": dict.fromkeys(("abertura_x_abertura", "busca_x_titulos", "matricula_x_abertura", "aba_no_academico", "aba_no_financeiro"), 1),
         "completa": {"abertura_x_abertura": 7, "busca_x_titulos": 7, "matricula_x_abertura": 6, "aba_no_academico": 4, "aba_no_financeiro": 4, "mesma_pessoa": 3, "pior_caso": 4}}[nome]
    if q.get("pior_caso") and not presencial: raise ValueError("a prova completa precisa de uma pessoa presencial")
    for p, n in q.items():
        for v in range(n):
            a, b = duplas[next(i) % len(duplas)]
            if p == "pior_caso": o.append(("matricula_x_abertura", a, presencial) if v % 2 else ("busca_x_titulos", presencial, a))   # no Acadêmico, a presencial exige busca sem empresa
            elif p in ("mesma_pessoa", "aba_no_academico", "aba_no_financeiro"): o.append((p, a, a) if p == "mesma_pessoa" else (p, a, a, b))
            else: o.append((p, a, b))
    return o

# "janela": tempo autorizado mínimo para começar. "reserva": depois disto nenhuma consulta começa; o resto é da devolução.
# "unica": nada se repete. Ping no meio ou falta de sobreposição encerra a prova como inconclusiva.
#
# par, a primeira prova supervisionada. Uma leitura custa 8 pedidos no Acadêmico e até 9 no Financeiro (6 + PORTADORES).
#   antes: 2 pessoas x 2 módulos = 34 | par: 17 | depois: 34 | total 85. Não há folga: qualquer pedido a mais é defeito e para a prova.
#   devolução, à parte: 3 pedidos, até 2 vezes. Teto absoluto: 91.
# 600 s no total, com tudo dando errado: 203 de consulta e 397 de RESERVA_FIM_S. Cada parcela é prazo absoluto, garantido por morte do processo.
LIMITES = {"par": {"pedidos": 85, "segundos": 600, "bloco": 1, "janela": 600, "pessoas": 2, "antes": None, "reserva": RESERVA_FIM_S, "unica": True},
           "piloto": {"pedidos": 700, "segundos": 1800, "bloco": 5, "janela": 1800, "pessoas": 2, "antes": "par", "reserva": RESERVA_FIM_S, "unica": False},
           "completa": {"pedidos": 2600, "segundos": 7200, "bloco": 6, "janela": 5400, "pessoas": 4, "antes": "piloto", "reserva": RESERVA_FIM_S, "unica": False}}
PARES = {"par": 1, "piloto": 5, "completa": 35}

class Prova:
    def __init__(self, pessoas, vigia, cliente, registro, nome="piloto", relogio=time.monotonic, dormir=time.sleep, agora=lambda: datetime.now(timezone.utc), esperar_ping=True, restante=lambda: float("inf"), origem="simulada", commit=None, autorizacao=None, t0=None, pausa=None):
        """``t0``: quando a pessoa confirmou; o tempo da prova corre desde aí. ``restante``: segundos que ainda faltam da autorização. É perguntado antes de CADA pedido.
        ``pausa``: a exclusividade da fila, confirmada antes de cada pedido. Só um ensaio pode não ter.
        ``origem``: "real" só com o cliente e o vigia de verdade; qualquer ensaio é "simulada", mesmo que ninguém diga."""
        if origem != "simulada" and not (origem == "real" and cliente is Cliente and type(vigia) is Vigia and type(pausa) is pf.Pausa and commit and autorizacao): raise ValueError("origem real so com cliente, vigia, pausa, commit e autorizacao de verdade")
        self.quem = {"origem": origem, "commit": commit, "autorizacao": autorizacao}
        self.pausa, self.perdas = pausa, []   # causas de cada perda da pausa
        self.P = {p["id"]: p for p in pessoas}; self.vigia, self.cliente, self.reg, self.nome = vigia, cliente, registro, nome
        self.rel, self.dormir, self.agora, self.esperar_ping, self.lim = relogio, dormir, agora, esperar_ping, LIMITES[nome]
        pres = next((p["id"] for p in pessoas if any(m.get("presencial") for m in p["matriculas"])), None)
        self.fila = deque(plano(nome, [i for i in self.P if i != pres or nome != "completa"], pres)); self.total = len(self.fila)
        self.chave, self.parar, self.vereditos, self.cobertura, self.tempos = dm.nova_chave(), threading.Event(), [], Counter(), defaultdict(list)
        self.n, self.trava, self.t0, self.descartados, self.lentos, self.refeitos = 0, threading.Lock(), relogio() if t0 is None else t0, 0, 0, 0
        self.unica = self.lim["unica"]; self.nd, self.interrompida, self.base = 0, False, None   # pedidos da devolução; a pessoa pediu para parar; foto do início
        self.restante = (lambda: min(restante(), self.lim["segundos"] - (self.rel() - self.t0))) if self.unica else restante
        self.original, self.empresa, self.incerto = None, None, False   # empresa antes da prova; última pedida por nós; pedido sem resposta
    def _conta(self):
        """Motivo para não fazer o próximo pedido, ou None."""
        if self.interrompida: return "interrompida_pela_pessoa"
        if not self._pausada(): return "pausa_perdida"
        if self.pausa and self.pausa.restante() < self.lim["reserva"]: return "pausa_no_fim"
        if self.restante() < self.lim["reserva"]: return "autorizacao_encerrada"
        with self.trava:
            if self.n >= self.lim["pedidos"] or self.rel() - self.t0 > self.lim["segundos"]: return "teto_de_pedidos"
            self.n += 1
    def _pausada(self):
        """Pergunta agora se a fila ainda é nossa. Uma perda fica anotada para sempre: a prova já não pode ser aprovada nem reprovada."""
        if self.pausa is None or self.pausa.confirmar(): return True
        with self.trava:
            if not self.perdas or self.retomada: self.perdas.append(self.pausa.causa); self.retomada = False
        return False
    retomada = False
    def _retomar(self, precisa):
        """Pega a trava de novo, se ela se perdeu, enquanto ainda couberem ``precisa`` segundos. Sem ela, nada é pedido ao SIAA."""
        while not self._pausada():
            if self.restante() < precisa + pf.ABRIR_S + pf.VALIDADE_S or self.pausa.sobra() < precisa: return False   # a pausa retomada só tem o que sobrou da primeira
            m = self.pausa.abrir()
            if m is None: self.retomada = True; self.reg({"etapa": "pausa", "motivo": "retomada"}); return True
            self.dormir(RETOMAR_S)
        return True
    def _conta_devolucao(self):
        if not self._pausada(): return "pausa_perdida"
        if self.pausa and self.pausa.restante() < UM_PEDIDO_S: return "pausa_no_fim"
        if self.restante() < UM_PEDIDO_S: return "autorizacao_encerrada"
        if self.nd >= DEVOLVER * TENTATIVAS: return "teto_de_pedidos"
        self.nd += 1
    def interromper(self, *_):
        """Ctrl+C: nenhum pedido novo de consulta. O que está em andamento termina e a empresa é devolvida."""
        self.interrompida = True; print("Parando. Vou devolver a empresa; nao feche esta janela.")
    def _cli(self, m): c = self.cliente(m, self.vigia.cookies[m], self.parar); c.contador, c.viu, c.trocou = self._conta, self._viu, self._trocou; return c
    def _viu(self, e):
        """A primeira tela diz a empresa original. As seguintes têm de mostrar a última que pedimos; senão o seletor não serve de prova."""
        if not e: raise Parar("empresa_original_desconhecida")
        if self.empresa is None:
            if self.original is None: self.reg({"etapa": "empresa", "original": e, "sessao": _sessao(self.base)})   # permite devolver depois, se este programa morrer
            self.original = e
        elif e != self.empresa: raise Parar("seletor_nao_confiavel")
    def _trocou(self, e): self.empresa = e
    def _anota(self, motivo):
        if motivo in ("sem_resposta", "pedido_nao_encerrou"): self.incerto = True   # só liga: os dois lados chamam ao mesmo tempo
        return motivo
    def _confere(self, foto, base):
        if foto["renovando"]: raise Parar("renovacao_em_curso")
        if foto["geracao"] != base["geracao"] or foto["jsess"] != base["jsess"]: raise Parar("geracao_mudou")
        if foto["ruins"]: raise Parar("modulo_sem_confirmacao")
    # --- a sós
    def sozinha(self, pid, m):
        cli = self._cli(m); l = Leitura(cli, self.P[pid], self.chave); r = l.ler()
        for p in cli.pedidos: self.tempos[p["etapa"]].append(p["fim"] - p["inicio"])
        return r
    def referencias(self, ids):
        """Alterna pessoa e módulo: nunca duas leituras seguidas da mesma pessoa no mesmo módulo."""
        return {(i, m): self.sozinha(i, m) for m in MODULOS for i in ids}
    def preparar(self):
        """Antes de qualquer pedido simultâneo: telas estáveis e pessoas diferentes o bastante para a troca aparecer."""
        a, b = self.referencias(self.P), self.referencias(self.P)
        if any(a[k]["telas"] != b[k]["telas"] for k in a): raise Parar("tela_instavel_a_sos")
        self.diferentes(a); return b
    def diferentes(self, a):
        ids, cegas = list(self.P), 0
        for i, x in enumerate(ids):
            for y in ids[i + 1:]:
                if not all(dm.discrimina(a[x, m], a[y, m], self.chave) for m in MODULOS): raise Parar("pessoas_parecidas_demais")
                cegas += len(dm.telas_cegas(a[x, "financeiro"], a[y, "financeiro"], self.chave))
        self.reg({"etapa": "preparo", "pessoas": len(ids), "titulos": sum(len(a[i, "financeiro"]["titulos"]) for i in ids), "telas_em_que_a_troca_nao_apareceria": cegas})
    # --- juntos
    def par(self, prova, pa, pf, outra=None, refs=None):
        anc, exig, abre = PROVAS[prova]; comp = Compasso(anc); saida, erros = {}, {}
        def lado(m, pid):
            cli = self._cli(m); cli.ritmo = comp.ritmo(m); l = Leitura(cli, self.P[pid], self.chave, refs[pid, m]["telas"]); saida[m] = l
            try:
                if abre == m: getattr(l, "abrir_" + m)(self.P[outra]["matriculas"][0])
                l.ler()
            except Parar as e: erros[m] = self._anota(e.motivo); self.parar.set()
            except Exception as e: erros[m] = "falha_" + type(e).__name__; self.parar.set()
            finally: comp.fim()
        T = [threading.Thread(target=lado, args=x) for x in zip(MODULOS, (pa, pf))]; [t.start() for t in T]
        while any(t.is_alive() for t in T):   # espera curta: no Windows, só assim o Ctrl+C é percebido
            try: [t.join(.2) for t in T]
            except KeyboardInterrupt: self.interrompida = True
        erros = {m: e for m, e in erros.items() if e != "outra_parte_parou"} or erros
        ra, rf = saida["academico"].r, saida["financeiro"].r; self.ultimo = saida; faltam = dm.falta_evidencia(ra, rf, exig)
        v = {m: dm.julgar(r, refs[r["pessoa"], m], refs[r["pessoa"], m], [refs[i, m] for i in self.P if (i, m) in refs], self.chave, faltam) for m, r in zip(MODULOS, (ra, rf))}
        # um lado interrompido por causa do outro fica com telas a menos: isso não é uma segunda falha
        for m in MODULOS:
            if v[m] == "incompleta" and not saida[m].diferente: v[m] = "interrompida"
        juntos = dm.simultaneidade(ra, rf); self.cobertura.update({f"{a}_x_{b}": n for (a, b), n in juntos.items()})
        lento = max([(p["fim"] - p["inicio"]) / max(st.median(self.tempos[p["etapa"]]), .001) for r in (ra, rf) for p in r["pedidos"] if self.tempos[p["etapa"]]], default=0)
        self.reg({"etapa": "par", "prova": prova, "academico": pa, "financeiro": pf, "vereditos": v, "simultaneos": {f"{a}_x_{b}": n for (a, b), n in juntos.items()},
                  "pedidos": len(ra["pedidos"]) + len(rf["pedidos"]), "lentidao_maxima": round(lento, 1), **({"erros": erros} if erros else {})})
        ruim = [x for x in dm.VEREDITOS if x in v.values() and x not in dm.CONTINUAM]
        if ruim: self.vereditos.append(ruim[0]); raise Parar(ruim[0])
        if erros: raise Parar(next(iter(erros.values())))
        # Lentidão compara a mediana do par com a mediana a sós: um pedido lento isolado não para a prova
        med = st.median([(p["fim"] - p["inicio"]) / max(st.median(self.tempos[p["etapa"]]), .001) for r in (ra, rf) for p in r["pedidos"] if self.tempos[p["etapa"]]])
        self.lentos += med > 2
        if self.lentos >= 3: raise Parar("lentidao")
        return ra, rf, "sem_sobreposicao" if faltam else "igual"
    def _janela(self):
        """Espera o keepalive passar pelos dois módulos, para o bloco caber entre dois pings."""
        if self.unica:   # quem espera o ping é o main, antes de a pessoa confirmar e de os 10 minutos começarem
            f = self.vigia.foto()
            if self.esperar_ping and idade_do_ping(f, self.agora()) > PING_FRESCO_S: raise Parar("sem_janela_entre_pings")
            return f
        fim = self.rel() + 720
        while True:
            if self.restante() < PING_MINIMO_S + RESERVA_FIM_S: raise Parar("autorizacao_encerrada")   # um bloco não caberia mais
            f = self.vigia.foto()
            if not self.esperar_ping: return f
            if idade_do_ping(f, self.agora()) <= PING_FRESCO_S and not f["renovando"]: return f
            if self.rel() > fim: raise Parar("sem_janela_entre_pings")
            self.dormir(5)
    def _acabando(self, foto):
        return self.esperar_ping and (self.agora() - min(_hora(p) for p in foto["pings"].values())).total_seconds() > PING_MINIMO_S - PING_FOLGA_S
    def bloco(self, k, base):
        foto = self._janela(); self._confere(foto, base)
        # um bloco usa uma dupla só: menos referências, menos pedidos ao SIAA e cabe entre dois pings
        dupla = set(max(self.fila, key=lambda p: len(set(p[1:])))[1:]); pares = [p for p in self.fila if set(p[1:]) <= dupla][:self.lim["bloco"]]
        for p in pares: self.fila.remove(p)
        ids = sorted(dupla)
        if len(ids) < 2: ids += [i for i in self.P if i not in ids][:1]    # sem segunda pessoa não há com o que comparar
        antes, feitos, adiados = self.referencias(ids), [], []
        if self.nome == "par": self.diferentes(antes)   # sem a segunda leitura a sós: menos pedidos; a de depois mostra se a tela é estável
        for p in pares:
            if self._acabando(foto):
                if self.unica: raise Parar("sem_janela_entre_pings")
                adiados.append(p); continue
            agora = self.vigia.foto(); self._confere(agora, base)
            if self.unica and agora["pings"] != foto["pings"]: raise Parar("pings_no_meio")   # antes de qualquer pedido simultâneo
            feitos.append((p, self.par(*p[:3], outra=p[3] if len(p) > 3 else None, refs=antes)))
        depois = self.referencias(ids); final = self.vigia.foto(); self._confere(final, base)
        if final["pings"] != foto["pings"]:
            self.descartados += 1; self.reg({"etapa": "bloco", "bloco": k, "descartado": "ping_no_meio"})
            if self.descartados > 1 or self.unica: raise Parar("pings_no_meio")
            self.fila.extendleft(reversed(pares)); return
        self.fila.extendleft(reversed(adiados))
        for p, (ra, rf, quase) in feitos:
            v = [dm.julgar(r, antes[r["pessoa"], m], depois[r["pessoa"], m], [x[i, m] for x in (antes, depois) for i in ids], self.chave, [1] if quase != "igual" else ()) for m, r in zip(MODULOS, (ra, rf))]
            pior = next((x for x in dm.VEREDITOS[1:] if x in v), "igual"); self.vereditos.append(pior)
            if pior == "sem_sobreposicao":
                self.refeitos += 1; self.fila.append(p)
                if self.refeitos > 5 or self.unica: raise Parar("sem_simultaneidade")
        r = dm.resumo(self.vereditos); self.reg({"etapa": "bloco", "bloco": k, "validos": r["validos"], "faltam": len(self.fila)})
        if r["parar"]: raise Parar(next(x for x in self.vereditos if x not in dm.CONTINUAM))
    def rodar(self):
        motivo = None; self.reg({"etapa": "inicio", "plano": self.nome, **self.quem, "hora": self._hora_utc()})
        try:
            base = self.base = self.vigia.foto(); self._confere(base, base); k = 0
            if self.nome != "par": self.preparar()
            while self.fila: k += 1; self.bloco(k, base)
        except Parar as e: motivo = self._anota(e.motivo)
        except KeyboardInterrupt: motivo = "interrompida_pela_pessoa"; self.parar.set(); self.incerto = True   # cortou um pedido no meio
        except Exception as e: motivo = "falha_" + type(e).__name__
        if not self._pausada(): self.reg({"etapa": "pausa", "motivo": "perdida", "causa": self.perdas[0], "na_consulta": motivo})   # confere depois da última resposta
        voltou = self.devolver_empresa(motivo)
        if self.perdas: motivo = "pausa_perdida"   # outra consulta pode ter mexido na sessão: nem o que deu certo nem o que deu errado vale
        if motivo is None and not voltou: motivo = "empresa_nao_restaurada"
        r = dm.resumo(self.vereditos); cobriu = all(self.cobertura[f"{a}_x_{b}"] for a, b in ((SS,) if self.nome == "par" else (SS, SL, LS)))
        res = "reprovada" if motivo in ("mistura", "associacao", "divergente", "detalhe_de_outro_titulo") else "aprovada" if motivo is None and voltou and r["validos"] == self.total and cobriu else "inconclusiva"
        fim = {"etapa": "fim", "plano": self.nome, "resultado": res, "motivo": motivo, "pares_validos": r["validos"], "pares_previstos": self.total, "teto_95": r["teto_95"] and round(r["teto_95"], 3),
               "simultaneos": dict(self.cobertura), "pedidos": self.n + self.nd, "pedidos_da_devolucao": self.nd, "segundos": round(self.rel() - self.t0), "empresa_restaurada": voltou, "pedido_sem_resposta": self.incerto, "pausa": self.perdas[0] if self.perdas else "mantida" if self.pausa else "sem_pausa", **self.quem, "hora": self._hora_utc()}
        return self.reg.fechar(fim)
    def _hora_utc(self): return self.agora().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    def devolver_empresa(self, motivo):
        """True se nada foi trocado ou se a empresa original voltou, conferida na tela. Só com a mesma sessão e dentro da autorização."""
        if self.empresa is None: return True
        if motivo in ("sessao_recusada", "geracao_mudou", "renovacao_em_curso", "seletor_nao_confiavel", "pedido_nao_encerrou"): return False
        espera = self.incerto
        for _ in range(TENTATIVAS):
            uma = FOTO_S + DEVOLVER * UM_PEDIDO_S
            if not self._retomar((QUARENTENA_S if espera else 0) + uma): return False   # sem exclusividade, não toca no seletor
            if self.restante() < (QUARENTENA_S if espera else 0) + uma: return False
            if espera:
                self.dormir(QUARENTENA_S); espera = False
                if not self._retomar(uma): return False
              # uma consulta atrasada poderia desfazer a troca; um pedido da própria devolução, não: ele pede a empresa original
            try:
                if (f := self.vigia.foto())["renovando"] or _sessao(f) != _sessao(self.base): return False   # a sessão que mudamos já não é a em uso
            except Parar: pass   # sem a session-api, tenta com o cookie que já temos
            c = self.cliente("academico", self.vigia.cookies["academico"], threading.Event()); c.contador = self._conta_devolucao
            falha = restaurar(c, self.chave, self.original)
            if falha is None and self._pausada(): return True
            if falha is None: continue   # voltou, mas a pausa caiu no meio: outra consulta pode ter trocado de novo
            self._anota(falha)
            if falha in ("sessao_recusada", "autorizacao_encerrada", "teto_de_pedidos", "pedido_nao_encerrou"): return False
        return False

def _sessao(foto): return hashlib.sha256((foto["geracao"]["academico"] + foto["jsess"]["academico"]).encode()).hexdigest()
def idade_do_ping(foto, agora): return max((agora - _hora(p)).total_seconds() for p in foto["pings"].values())
def _hora(t): return datetime.fromisoformat(t.replace("Z", "+00:00")) if t else datetime(2000, 1, 1, tzinfo=timezone.utc)

# ---------------------------------------------------------------- registro e autorização
PERMITIDAS = {"etapa", "prova", "academico", "financeiro", "vereditos", "simultaneos", "pedidos", "lentidao_maxima", "erros", "pessoas", "titulos", "telas_em_que_a_troca_nao_apareceria", "bloco", "descartado",
              "validos", "faltam", "plano", "resultado", "motivo", "pares_validos", "pares_previstos", "teto_95", "segundos", "empresa_restaurada", "pedido_sem_resposta", "origem", "commit", "autorizacao", "hora", "linhas", "conferencia", "original", "sessao", "pedidos_da_devolucao", "pausa", "causa", "na_consulta"}
FORMATO = {"original": r"-1|\d{1,3}", "sessao": r"[0-9a-f]{64}", "commit": r"[0-9a-f]{40}", "autorizacao": r"[0-9a-f]{64}", "conferencia": r"[0-9a-f]{64}", "hora": r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ"}   # os únicos textos fora da regra geral
class Registro:
    """Só chaves conhecidas; todo texto tem de ser código em minúsculas. Qualquer outra coisa é erro, não linha.
    A última linha leva a contagem e o resumo das anteriores: arquivo cortado, juntado ou editado por engano não serve de evidência."""
    def __init__(self, arquivo=None, tela=print): self.f, self.tela, self.linhas, self.h = arquivo, tela, [], hashlib.sha256()
    def fechar(self, fim): fim = {**fim, "linhas": len(self.linhas), "conferencia": self._resumo(fim)}; self(fim); return fim
    def _resumo(self, fim): h = self.h.copy(); h.update(json.dumps(fim, ensure_ascii=False).encode()); return h.hexdigest()
    def _limpo(self, v):
        if v is None or isinstance(v, (bool, int, float)): return True
        if isinstance(v, str): return bool(re.fullmatch(r"p\d{1,2}|(?!.*\d{4})[A-Za-z0-9_]{1,50}", v))
        return isinstance(v, dict) and all(self._limpo(k) and self._limpo(x) for k, x in v.items())
    def __call__(self, d):
        if set(d) - PERMITIDAS or not self._limpo({k: v for k, v in d.items() if k not in FORMATO}) or not all(d.get(k) is None or re.fullmatch(f, str(d[k])) for k, f in FORMATO.items()): raise ValueError("registro com conteudo nao permitido")
        ln = json.dumps(d, ensure_ascii=False); self.linhas.append(d); self.h.update((ln + "\n").encode()); self.tela(ln)
        if self.f:
            with open(self.f, "a", encoding="utf-8") as f: f.write(ln + "\n")

def conferir_pessoas(ps, nome):
    e = []
    if len(ps) != LIMITES[nome]["pessoas"]: e.append("quantidade de pessoas errada")
    if [p.get("id") for p in ps] != [f"p{i + 1}" for i in range(len(ps))]: e.append("ids devem ser p1, p2...")
    ms = [m for p in ps for m in p.get("matriculas", [])]
    if any(set(m) - {"rgm", "inst", "empresa", "presencial"} or not all(str(m.get(k, "")).isdigit() for k in ("rgm", "inst", "empresa")) for m in ms) or not all(p.get("matriculas") for p in ps): e.append("matricula incompleta")
    if len({m.get("empresa") for m in ms}) < 2: e.append("precisa de ao menos duas empresas")
    if nome == "par" and any(len(p.get("matriculas", [])) != 1 for p in ps): e.append("na primeira prova, uma matricula por pessoa")
    if nome != "par" and not any(len(p.get("matriculas", [])) > 1 for p in ps): e.append("ao menos uma pessoa com duas matriculas")
    if nome == "completa" and not any(m.get("presencial") for m in ms): e.append("precisa de uma pessoa presencial")
    return e
PROIBIDO = (("06:30", "09:00"), ("22:00", "24:00"))   # abertura e limpeza do servidor
HORA = r"([01]\d|2[0-3]):[0-5]\d"
JANELA_PROVA, JANELA_RECUPERACAO = ("inicio", "fim"), ("recuperacao_inicio", "recuperacao_fim")
CAMPOS = {"plano", "data", *JANELA_PROVA, *JANELA_RECUPERACAO, "commit", "alunos", "pausa", "autorizado_por", "pausar_fila_do_painel", "insights_api_sem_uso", "acompanhante_presente"}
def restante(a, agora, janela=JANELA_PROVA):
    """Segundos até o fim da janela ou até o próximo horário proibido. Zero fora da data ou da janela."""
    a = {"data": a["data"], "inicio": a[janela[0]], "fim": a[janela[1]]}
    h = agora.strftime("%H:%M"); s = lambda x: int(x[:2]) * 3600 + int(x[3:]) * 60
    if a["data"] != agora.strftime("%Y-%m-%d") or not a["inicio"] <= h < a["fim"] or any(i <= h < f for i, f in PROIBIDO): return 0
    return min([s(a["fim"])] + [s(i) for i, _ in PROIBIDO if i > h]) - (agora.hour * 3600 + agora.minute * 60 + agora.second)
class Arquivo:
    """Um arquivo lido UMA vez: a impressão e o conteúdo saem dos mesmos bytes, e só eles são usados."""
    def __init__(self, caminho): self.f = Path(caminho); self.b = self.f.read_bytes(); self.sha = hashlib.sha256(self.b).hexdigest()
    def texto(self): return self.b.decode("utf-8")
    def json(self): return json.loads(self.texto())
    def mudou(self):
        try: return self.f.read_bytes() != self.b
        except OSError: return True
def algum_mudou(*arquivos):
    """Última conferência, depois da frase e antes de pausar a fila."""
    if not any(x.mudou() for x in arquivos if x): return False
    print("Um dos arquivos mudou depois de conferido. Nada foi pausado nem consultado."); return True
class Permissao:
    """A autorização vale durante a prova toda: relê o arquivo e o relógio a cada pergunta. Apagar ou mudar o arquivo encerra a prova."""
    def __init__(self, arquivo, agora=lambda: datetime.now(timezone(timedelta(hours=-3))), janela=JANELA_PROVA): self.arq, self.agora, self.a, self.janela = arquivo, agora, arquivo.json(), janela
    def __call__(self):
        return 0 if self.arq.mudou() else restante(self.a, self.agora(), self.janela)
EVIDENCIA_DIAS, OBSERVACAO_MIN = 7, 60
def conferir_evidencia(texto, plano, commit, agora):
    """Impedimentos do registro da etapa anterior, lido inteiro. Só serve prova REAL, do mesmo commit, recente, aprovada e com a empresa devolvida.
    Protege contra engano; quem quiser falsificar o arquivo consegue. A barreira contra isso é a pessoa que autoriza."""
    if not isinstance(texto, str): return ["registro da etapa anterior ausente"]
    try: L = [json.loads(x) for x in texto.splitlines()]; ini, fim = L[0], L[-1]; corpo = {k: v for k, v in fim.items() if k not in ("linhas", "conferencia")}
    except (ValueError, IndexError, AttributeError): return ["registro da etapa anterior ilegivel"]
    if not all(isinstance(x, dict) for x in L) or [x.get("etapa") for x in L].count("inicio") != 1 or ini.get("etapa") != "inicio" or [x.get("etapa") for x in L].count("fim") != 1 or fim.get("etapa") != "fim": return ["o registro anterior precisa ter uma prova inteira, e so uma"]
    e = []
    if any(x.get("origem") != "real" for x in (ini, fim)): e.append("a etapa anterior foi simulada: so vale prova real")
    h = hashlib.sha256("".join(x + "\n" for x in texto.splitlines()[:-1]).encode()); h.update(json.dumps(corpo, ensure_ascii=False).encode())
    if fim.get("linhas") != len(L) - 1 or fim.get("conferencia") != h.hexdigest(): e.append("registro anterior cortado ou alterado")
    if any(ini.get(k) != fim.get(k) for k in ("plano", "origem", "commit", "autorizacao")) or not re.fullmatch(FORMATO["autorizacao"], str(fim.get("autorizacao"))): e.append("inicio e fim do registro anterior nao combinam")
    if fim.get("plano") != plano: e.append(f"exige a etapa anterior ({plano})")
    if not commit or fim.get("commit") != commit: e.append("a etapa anterior rodou com outro commit")
    try: a, b = (datetime.strptime(x["hora"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) for x in (ini, fim))
    except (KeyError, TypeError, ValueError): e.append("hora da etapa anterior invalida")
    else:
        if not a <= b <= agora: e.append("hora da etapa anterior invalida")
        elif agora - b > timedelta(days=EVIDENCIA_DIAS): e.append(f"a etapa anterior tem mais de {EVIDENCIA_DIAS} dias")
        elif agora - b < timedelta(minutes=OBSERVACAO_MIN): e.append(f"faltam os {OBSERVACAO_MIN} minutos de observacao depois da etapa anterior")
    n = PARES.get(plano)
    if fim.get("resultado") != "aprovada" or fim.get("motivo") is not None or fim.get("pedido_sem_resposta") is not False or not (fim.get("pares_validos") == fim.get("pares_previstos") == n): e.append("a etapa anterior nao foi aprovada por inteiro")
    if fim.get("pausa") != "mantida": e.append("a etapa anterior nao teve a fila pausada do comeco ao fim")
    if fim.get("empresa_restaurada") is not True: e.append("a etapa anterior nao devolveu a empresa")
    return e
def conferir_janelas(a):
    """As duas janelas, sem olhar o relógio. A de recuperação começa durante a da prova, para não haver espera se ela cair cedo, e acaba depois."""
    h = [a[k] for k in JANELA_PROVA + JANELA_RECUPERACAO]
    if not all(isinstance(x, str) and re.fullmatch(HORA, x) for x in h): return ["horario invalido nas janelas"]
    i, f, ri, rf = (int(x[:2]) * 60 + int(x[3:]) for x in h); e = []
    if not i < f: e.append("janela da prova invalida")
    if not i <= ri <= f: e.append("a recuperacao precisa comecar dentro da janela da prova")
    if not RECUPERA_DEPOIS_MIN[0] <= rf - f <= RECUPERA_DEPOIS_MIN[1]: e.append("a recuperacao precisa acabar de %d a %d min depois da janela da prova" % RECUPERA_DEPOIS_MIN)
    if any(h[2] < y and x < h[3] for x, y in PROIBIDO): e.append("a janela de recuperacao entra em horario proibido")
    return e
def conferir_comum(a, agora, commit, limpo):
    """O que vale para a prova e para a recuperação. As janelas já foram conferidas."""
    e = []
    if a["plano"] not in LIMITES: e.append("plano desconhecido")
    if a["data"] != agora.strftime("%Y-%m-%d"): e.append("autorizacao de outro dia")
    if not re.fullmatch(r"[0-9a-f]{40}", str(a["commit"])) or a["commit"] != commit: e.append("commit diferente do autorizado")
    if not re.fullmatch(r"[0-9a-f]{64}", str(a["alunos"])): e.append("falta a impressao do arquivo de alunos")
    if not re.fullmatch(r"[0-9a-f]{64}", str(a["pausa"])): e.append("falta a impressao do arquivo da pausa")
    if not limpo: e.append("codigo alterado depois do commit")
    if not str(a["autorizado_por"]).strip(): e.append("sem responsavel")
    return e + [f"{k} nao confirmado" for k in ("pausar_fila_do_painel", "insights_api_sem_uso", "acompanhante_presente") if a[k] is not True]
def conferir_recuperacao(a, agora, commit, limpo):
    """Impedimentos do ``devolver``. Só vale a janela de recuperação: a da prova não serve, nem o resto do dia."""
    if not isinstance(a, dict) or set(a) != CAMPOS: return ["campos da autorizacao diferentes do esperado"]
    if e := conferir_janelas(a): return e
    e = conferir_comum(a, agora, commit, limpo); r = restante(a, agora, JANELA_RECUPERACAO)
    if a["plano"] in LIMITES and not LIMITES[a["plano"]]["unica"]: e.append("a recuperacao so cobre a primeira prova")
    if r == 0: e.append(f"fora da janela de recuperacao ({a['recuperacao_inicio']} as {a['recuperacao_fim']})")
    elif r < RECUPERA_S: e.append(f"faltam menos de {RECUPERA_S} s para o fim da janela de recuperacao: nao cabe inteira")
    return e
def conferir_autorizacao(a, agora, commit, limpo, anterior=None):
    """Lista de impedimentos. Vazia = pode. ``agora`` no horário de Brasília. ``anterior``: o texto inteiro do registro da etapa anterior."""
    if not isinstance(a, dict) or set(a) != CAMPOS: return ["campos da autorizacao diferentes do esperado"]
    if e := conferir_janelas(a): return e
    e = conferir_comum(a, agora, commit, limpo)
    if not a["inicio"] <= agora.strftime("%H:%M") < a["fim"]: e.append("fora do horario autorizado")
    elif any(i <= agora.strftime("%H:%M") < f for i, f in PROIBIDO): e.append("horario proibido: abertura ou limpeza do servidor")
    elif a["plano"] in LIMITES and restante(a, agora) < LIMITES[a["plano"]]["janela"]: e.append("o tempo que resta da janela e menor que o minimo do plano")
    quer = LIMITES.get(a["plano"], {}).get("antes")
    if quer: e += conferir_evidencia(anterior, quer, commit, agora)
    return e
def _git(*a): return subprocess.run(["git", "-C", str(RAIZ), *a], capture_output=True, text=True).stdout.strip()
def fora_do_repositorio(f): return subprocess.run(["git", "-C", str(Path(f).resolve().parent), "rev-parse"], capture_output=True).returncode != 0

def esperar_pela_vez(vigia, dizer=print, agora=lambda: datetime.now(timezone.utc), dormir=time.sleep, limite=600):
    """Antes da confirmação: espera o keepalive acabar de passar. Só fala com a session-api. Motivo para não começar, ou None."""
    for n in range(limite // 5):
        try: f = vigia.foto()
        except Parar as e: return e.motivo
        if f["renovando"]: return "renovacao_em_curso"
        if f["ruins"]: return "modulo_sem_confirmacao"
        if (i := idade_do_ping(f, agora())) <= 30: return None
        if n % 6 == 0: dizer(f"Esperando o proximo ping (o ultimo foi ha {i:.0f} s). Nada foi consultado no SIAA.")
        dormir(5)
    return "sem_ping"
def ler_pausa(arquivo, minutos=PAUSA_MIN): d = arquivo.json(); return pf.Pausa([x.replace("CARREGAR", pf.CARREGAR) for x in d["comando"]], d["trava"], minutos)
def soltar(pausa, incerto, dormir=time.sleep):
    """Libera a fila. Com pedido sem resposta, espera antes: o SIAA ainda pode terminá-lo. Ctrl+C libera na hora."""
    try:
        if incerto and pausa.confirmar(): print("Um pedido ficou sem resposta: seguro a fila por mais 3 min. Ctrl+C libera agora."); dormir(max(0, min(QUARENTENA_S, pausa.restante() - 10)))
    except KeyboardInterrupt: pass
    pausa.soltar(); print("Fila liberada.")
BR = lambda: datetime.now(timezone(timedelta(hours=-3)))
def devolver(arq_aut, arq_pausa, registro, dormir=time.sleep, agora=BR):
    """Recuperação: o programa morreu depois de trocar a empresa. Só vale na janela de recuperação, com a mesma sessão e com a fila pausada por este comando.
    Uma execução por autorização, gasta quando a fila é pausada; antes disso nada mudou e pode ser chamada de novo. No máximo 3 pedidos."""
    try: aut = arq_aut.json(); e = conferir_recuperacao(aut, agora(), _git("rev-parse", "HEAD"), _git("status", "--porcelain", "--untracked-files=no") == "")
    except (ValueError, TypeError, KeyError): print("Autorizacao ilegivel. Nada foi consultado."); return 2
    if e: print("RECUPERACAO NAO AUTORIZADA:"); [print(" -", x) for x in e]; return 2
    if aut["pausa"] != arq_pausa.sha: print("O arquivo da pausa nao e o autorizado. Nada foi consultado."); return 2
    try: arq_reg = Arquivo(registro); L = [json.loads(x) for x in arq_reg.texto().splitlines()]; ini = L[0]; emp = next((x for x in L if x["etapa"] == "empresa"), None); ultimo = arq_reg.f.stat().st_mtime
    except (OSError, ValueError, LookupError, TypeError): print("Registro ilegivel. Nada foi consultado."); return 2
    if ini.get("origem") != "real" or ini.get("autorizacao") != arq_aut.sha: print("O registro nao e desta autorizacao. Nada foi consultado."); return 2
    if emp is None or any(x.get("empresa_restaurada") is True for x in L): print("Nada a devolver."); return 0
    gasta = Path(str(arq_aut.f) + ".recuperada")
    if gasta.exists() or any(x["etapa"] in ("recuperacao", "devolucao") for x in L): print("A recuperacao desta autorizacao ja foi usada. Nada foi consultado."); return 2
    v = Vigia(os.environ["SIAA_SESSION_URL"], os.environ["SIAA_SESSION_TOKEN"])
    if m := _sem_o_que_devolver(v, emp): print(m[1], "Nada foi pausado, e a recuperacao nao foi gasta."); return m[0]   # só a session-api: nada de pausar a fila à toa
    frase = f"DEVOLVER EMPRESA {aut['data']}"
    if not sys.stdin.isatty() or input(f"Uma unica vez, ate 3 pedidos ao SIAA; a fila do painel sera pausada. Digite {frase}: ").strip() != frase: print("Cancelado. Nada foi consultado."); return 2
    if algum_mudou(arq_aut, arq_pausa, arq_reg): return 2
    perm = Permissao(arq_aut, agora, JANELA_RECUPERACAO); sobra = perm()   # a pessoa pode ter demorado para digitar
    if sobra < RECUPERA_S: print("A janela de recuperacao ja nao comporta a devolucao. Nada foi pausado nem consultado."); return 2
    pausa = ler_pausa(arq_pausa, min(PAUSA_MIN, sobra / 60)); estado = {"incerto": False}   # a pausa nunca passa do fim da janela
    if m := pausa.abrir(): pausa.soltar(); print("Nao devolvida:", m, "- nada foi consultado no SIAA e a recuperacao nao foi gasta. Da para tentar de novo dentro da janela."); return 1
    try:
        try: gasta.touch(exist_ok=False); Registro(registro)({"etapa": "recuperacao"})   # nas duas marcas: copiar a autorizacao com outro nome nao da outra execucao
        except OSError: print("A recuperacao ja foi usada ou nao pode ser marcada. Nada foi consultado."); return 2
        return _devolver(emp, registro, pausa, perm, ultimo, estado, dormir)
    finally: soltar(pausa, estado["incerto"], dormir)
def _sem_o_que_devolver(v, emp):
    try: f = v.foto()
    except Parar as e: return 1, f"Nao devolvida: {e.motivo}."
    if f["renovando"]: return 1, "Nao devolvida: renovacao em curso."
    if _sessao(f) != emp["sessao"]: return 0, "A sessao ja foi trocada: nada a devolver."
def _devolver(emp, registro, pausa, perm, ultimo, estado, dormir):
    espera = QUARENTENA_S + UM_PEDIDO_S; dormir(min(espera, max(0, espera - (time.time() - ultimo))))   # um pedido de antes ainda pode terminar
    v = Vigia(os.environ["SIAA_SESSION_URL"], os.environ["SIAA_SESSION_TOKEN"])
    if m := _sem_o_que_devolver(v, emp): print(m[1]); return m[0]
    if perm() < DEVOLVER * (UM_PEDIDO_S + pf.VALIDADE_S): print("Nao devolvida: a autorizacao acabou ou mudou durante a espera. Nada foi consultado no SIAA."); return 1
    n = iter(range(DEVOLVER)); c = Cliente("academico", v.cookies["academico"], threading.Event())
    def contador():
        if perm() < UM_PEDIDO_S + pf.VALIDADE_S: return "autorizacao_encerrada"
        if not pausa.confirmar(): return "pausa_perdida"
        if next(n, None) is None: return "teto_de_pedidos"
        estado["incerto"] = True   # Ctrl+C no meio de um pedido: o SIAA ainda pode termina-lo
    c.contador = contador; falha = restaurar(c, dm.nova_chave(), emp["original"]); estado["incerto"] = falha in ("sem_resposta", "pedido_nao_encerrou")
    if falha is None and not pausa.confirmar(): falha = "pausa_perdida"
    Registro(registro)({"etapa": "devolucao", "empresa_restaurada": falha is None, "motivo": falha}); print("Empresa devolvida." if falha is None else f"Nao devolvida: {falha}. Nao ha segunda execucao: avise os administradores."); return 0 if falha is None else 1

def main(argv=None):
    logging.disable(logging.CRITICAL)     # requests e urllib3 escreveriam o endereço, que tem a matrícula
    ap = argparse.ArgumentParser(); ap.add_argument("modo", choices=("simulado", "conferir", "real", "devolver")); ap.add_argument("plano", nargs="?", default="par", choices=tuple(LIMITES))
    for x in ("--defeito", "--autorizacao", "--alunos", "--anterior", "--registro", "--pausa"): ap.add_argument(x)
    a = ap.parse_args(argv)
    if a.modo == "simulado":
        import siaa_simulado
        painel = siaa_simulado.Painel(); pausa = painel.pausa(max(PAUSA_MIN, LIMITES[a.plano]["segundos"] // 60 + 5))
        if m := pausa.abrir(): print("Nao comecou:", m); return 2
        try: fim = siaa_simulado.ensaiar(a.plano, a.defeito, Registro(a.registro), pausa=pausa)
        finally: pausa.soltar(); painel.fechar()
        return 0 if fim["resultado"] == "aprovada" else 1
    if a.modo == "devolver":
        if not a.autorizacao or not a.registro or not a.pausa or not (os.environ.get("SIAA_SESSION_URL") and os.environ.get("SIAA_SESSION_TOKEN")): print("faltam --autorizacao, --pausa, --registro, SIAA_SESSION_URL ou SIAA_SESSION_TOKEN"); return 2
        return devolver(Arquivo(a.autorizacao), Arquivo(a.pausa), a.registro, agora=BR)
    if not a.autorizacao or not a.alunos or not a.pausa: print("faltam --autorizacao, --alunos e --pausa"); return 2
    arqs = arq_aut, arq_al, arq_pausa, arq_ant = [Arquivo(f) if f else None for f in (a.autorizacao, a.alunos, a.pausa, a.anterior)]; aut, ps = arq_aut.json(), arq_al.json(); br = datetime.now(timezone(timedelta(hours=-3)))
    ant = arq_ant.texto() if arq_ant else None; usada = Path(a.autorizacao + ".usada")
    e = conferir_autorizacao(aut, br, _git("rev-parse", "HEAD"), _git("status", "--porcelain", "--untracked-files=no") == "", ant)
    e += conferir_pessoas(ps, aut["plano"]) if aut.get("plano") in LIMITES else []
    if aut.get("alunos") != arq_al.sha: e.append(f"alunos diferentes dos autorizados; impressao deste arquivo: {arq_al.sha}")
    if not fora_do_repositorio(a.alunos): e.append("o arquivo de alunos nao pode ficar dentro de um repositorio")
    if aut.get("pausa") != arq_pausa.sha: e.append(f"pausa diferente da autorizada; impressao deste arquivo: {arq_pausa.sha}")
    if not fora_do_repositorio(a.pausa): e.append("o arquivo da pausa nao pode ficar dentro de um repositorio")
    if aut.get("plano") in LIMITES and not LIMITES[aut["plano"]]["unica"]: e.append(f"a pausa de {PAUSA_MIN} min so cobre a primeira prova; as outras precisam de outra decisao")
    if usada.exists(): e.append("autorizacao ja usada: cada prova precisa de uma nova")
    if a.registro and Path(a.registro).exists(): e.append("o registro ja existe: use um arquivo novo")
    if not (os.environ.get("SIAA_SESSION_URL") and os.environ.get("SIAA_SESSION_TOKEN")): e.append("sem SIAA_SESSION_URL ou SIAA_SESSION_TOKEN")
    if e: print("NAO AUTORIZADO:"); [print(" -", x) for x in e]; return 2
    if a.modo == "conferir": print(f"Autorizacao em ordem. Nada foi consultado. Prova: {aut['inicio']} as {aut['fim']}; recuperacao, se precisar: {aut['recuperacao_inicio']} as {aut['recuperacao_fim']}."); return 0
    if not a.registro: print("falta --registro"); return 2
    frase = f"AUTORIZO {aut['plano'].upper()} {aut['data']}"
    if not sys.stdin.isatty(): print("Cancelado: precisa de uma pessoa no terminal. Nada foi consultado."); return 2
    vigia, unica = Vigia(os.environ["SIAA_SESSION_URL"], os.environ["SIAA_SESSION_TOKEN"]), LIMITES[aut["plano"]]["unica"]
    if unica and (m := esperar_pela_vez(vigia)): print("Nao comecou:", m, "- nada foi consultado e a autorizacao continua valendo."); return 2
    pi.aquecer()   # processos dos pedidos prontos antes de o tempo correr
    disse = input(f"Prova REAL, so leitura. Digite {frase}: "); t0 = time.monotonic()   # os 10 minutos correm daqui, com a reconferencia dentro
    if disse.strip() != frase: print("Cancelado. Nada foi consultado."); return 2
    perm = Permissao(arq_aut)
    if unica and perm() < LIMITES[aut["plano"]]["janela"] and not arq_aut.mudou(): print("A janela autorizada ja nao comporta a prova. Nada foi consultado."); return 2   # a pessoa pode ter demorado para digitar
    pausa = ler_pausa(arq_pausa)
    if algum_mudou(*arqs): return 2
    if m := pausa.abrir(): print("Nao comecou:", m, "- nada foi consultado e a autorizacao continua valendo."); pausa.soltar(); return 2
    fim = {}
    try: fim = _rodar(a, aut, ps, vigia, perm, pausa, usada, t0); return fim if isinstance(fim, int) else 0 if fim["resultado"] == "aprovada" else 1
    finally: signal.signal(signal.SIGINT, signal.default_int_handler); soltar(pausa, isinstance(fim, dict) and fim.get("pedido_sem_resposta"))
def _rodar(a, aut, ps, vigia, perm, pausa, usada, t0):
    if LIMITES[aut["plano"]]["unica"]:
        try: velho = idade_do_ping(vigia.foto(), datetime.now(timezone.utc)) > 60
        except Parar: velho = True
        if velho: print("Passou da hora de comecar: rode de novo. Nada foi consultado e a autorizacao continua valendo."); return 2
    try: usada.touch(exist_ok=False)      # antes de tudo: dois terminais nao rodam com a mesma autorizacao
    except OSError: print("Autorizacao ja usada. Nada foi consultado."); return 2
    prova = Prova(ps, vigia, Cliente, Registro(a.registro), aut["plano"], restante=perm, origem="real", commit=aut["commit"], autorizacao=perm.arq.sha, t0=t0, pausa=pausa)
    signal.signal(signal.SIGINT, prova.interromper); fim = prova.rodar()
    if not fim.get("empresa_restaurada", True): print(f"A empresa NAO voltou. Rode devolver, com os mesmos arquivos, uma vez e ate as {aut['recuperacao_fim']}. O comando recusa se faltarem menos de {RECUPERA_S} s.")
    return fim
if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8"); raise SystemExit(main())
