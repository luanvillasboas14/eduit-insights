"""
App local — Relatórios do SIAA (Excel).

Autossuficiente: não depende de .env, cookies/ nem do servidor de sessão.
Cada relatório usa o cookie que vem no cURL que você colar.

Relatórios:
  1) Posição de Matrícula de Veteranos  (módulo FINANCEIRO / wtesger01)
  2) Alunos sem Rematrícula Posterior    (módulo ACADÊMICO / wacdrel89)

Rodar (com Python): python app_relatorios.py
Empacotar num .exe portátil: python build_exe.py
"""
from __future__ import annotations

import io
import os
import re
import shutil
import subprocess
import threading
import time
import webbrowser
import zipfile
from datetime import datetime
from io import BytesIO
from xml.etree import ElementTree as ET

import requests
from flask import Flask, jsonify, render_template_string, request, send_file
from openpyxl import Workbook

app = Flask(__name__)

PORT = 5099
COD_EMPR = "12"
DESC_EMPR = "GRADUAÇÃO EAD (CSED)"

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/156.0.0.0 Safari/537.36 Edg/156.0.0.0")

# ---------------------------------------------------------------- financeiro
FIN_REL_BASE = "https://siaa.cruzeirodosul.edu.br/siaa_financeiro/secure/fin/wtesger01"
XML_GRID = FIN_REL_BASE + "/XML/XMLgridRel1.jsp"
COMBO_POLO_FIN = FIN_REL_BASE + "/XML/XMLcomboPolo.jsp"

HEADERS_FIN = {
    "Accept": "*/*",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Referer": FIN_REL_BASE + "/index.jsp",
    "User-Agent": _UA,
    "X-Requested-With": "XMLHttpRequest",
    "sec-ch-ua": '"Not:A-Brand";v="8", "Chromium";v="156", "Microsoft Edge";v="156"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
}

ROTULOS_FIN = {
    "polo": "Polo (idPolo)", "polo_nome": "Polo", "campus": "Campus", "rgm": "RGM",
    "nome": "Nome", "fonere": "Fone Residencial", "fonecom": "Fone Comercial",
    "fonecel": "Fone Celular", "email": "Email", "curso": "Curso", "serie": "Série",
    "qtddoc": "Qtd. Documentos", "dtpag": "Data Pagamento", "valorpgto": "Valor Pago",
    "valortit": "Valor Título", "ende": "Endereço", "cidade": "Cidade",
    "estado": "Estado", "cep": "CEP",
}

# ---------------------------------------------------------------- acadêmico
ACAD_BASE = "https://siaa.cruzeirodosul.edu.br/siaa_academico/secure/academico/wacdrel89"
GERA_EXCEL = ACAD_BASE + "/geraExcel.jsp"
COMBO_POLO_ACAD = ACAD_BASE + "/comboPolo.xml.jsp"

# Lista-mestre de polos (empresa 12). O comboPolo do SIAA é INCOMPLETO: não lista
# alguns polos que ainda têm alunos veteranos (ex.: 2188 Vila Mariana, 3137 Itapira).
# Por isso mantemos esta lista fixa e a unimos com o combo ao vivo (que pode trazer
# polos novos). Se descobrir outro polo fora do dropdown, é só adicionar aqui.
POLOS_CONHECIDOS = {
    "43": "São Paulo - Santana 2 - SP",
    "45": "São Paulo - Morumbi (Vila Progredior) - SP",
    "50": "São Paulo - Barra Funda - SP",
    "1823": "Taboão da Serra - Jardim Mituzi - SP",
    "1876": "São Paulo - Sapopemba (Vila Ema) - SP",
    "2188": "São Paulo - Vila Mariana - SP",
    "2257": "São Paulo - Freguesia do Ó (Moinho Velho) - SP",
    "2841": "São Paulo - Vila Prudente 2 - SP",
    "3135": "Campinas - Ouro Verde (Jardim Cristina) - SP",
    "3136": "Capivari - Centro - SP",
    "3137": "Itapira - Centro (Santo Antônio) - SP",
    "3146": "Taboão da Serra - Centro (Parque Santos Dumont) - SP",
    "7984": "São Paulo - Sapopemba (Vila Ema) (Braz Cubas) - SP",
    "8008": "São Paulo - Barra Funda (Braz Cubas) - SP",
    "8009": "São Paulo - Vila Prudente 2 (Braz Cubas) - SP",
    "8023": "Taboão da Serra - Jardim Mituzi (Braz Cubas) - SP",
    "8024": "São Paulo - Vila Progredior (Braz Cubas) - SP",
    "8065": "São Paulo - Freguesia do Ó (Moinho Velho) (Braz Cubas) - SP",
    "8726": "Capivari - Centro (Braz Cubas) - SP",
    "8727": "Taboão da Serra - Centro (Parque Santos Dumont) (Braz Cubas) - SP",
    "8932": "São Paulo - Ibirapuera (Indianópolis) - SP",
    "9195": "São Paulo - Ibirapuera (Indianópolis) (Braz Cubas) - SP",
}

# Polos de Pós EAD. O XMLcomboPole só devolve os vinculados ao usuário logado
# (11), mas o export aceita qualquer id_polo. Fixamos a lista-mestra (13) e
# unimos com o que o combo trouxer, pra nunca faltar polo.
POLOS_POS = {
    "43": "São Paulo - Santana 2 - SP",
    "45": "São Paulo - Morumbi (Vila Progredior) - SP",
    "50": "São Paulo - Barra Funda - SP",
    "1823": "Taboão da Serra - Jardim Mituzi - SP",
    "1876": "São Paulo - Sapopemba (Vila Ema) - SP",
    "2188": "São Paulo - Vila Mariana - SP",
    "2257": "São Paulo - Freguesia do Ó (Moinho Velho) - SP",
    "2841": "São Paulo - Vila Prudente 2 - SP",
    "3135": "Campinas - Ouro Verde (Jardim Cristina) - SP",
    "3136": "Capivari - Centro - SP",
    "3137": "Itapira - Centro (Santo Antônio) - SP",
    "3146": "Taboão da Serra - Centro (Parque Santos Dumont) - SP",
    "8932": "São Paulo - Ibirapuera (Indianópolis) - SP",
}

HEADERS_ACAD = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Referer": ACAD_BASE + "/index.jsp?novoSiaa=1",
    "Sec-Fetch-Dest": "iframe",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
    "Sec-Fetch-User": "?1",
    "Upgrade-Insecure-Requests": "1",
    "User-Agent": _UA,
    "sec-ch-ua": '"Not:A-Brand";v="8", "Chromium";v="156", "Microsoft Edge";v="156"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
}

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


class SessaoExpirada(RuntimeError):
    """Cookie morto — pegue o cURL de novo."""


# ============================================================ util cookie
def extrair_cookie(raw: str) -> str:
    raw = (raw or "").strip()
    for pat in (r"(?:-b|--cookie)\s+'([^']*)'", r'(?:-b|--cookie)\s+"([^"]*)"'):
        m = re.search(pat, raw)
        if m and "JSESSIONID" in m.group(1):
            return _limpar(m.group(1))
    m = re.search(r"""-H\s+(['"])\s*[Cc]ookie:\s*(?P<v>.*?)\1""", raw, re.DOTALL)
    if m and "JSESSIONID" in m.group("v"):
        return _limpar(m.group("v"))
    m = re.search(r"(?im)^\s*[Cc]ookie:\s*(.+)$", raw)
    if m and "JSESSIONID" in m.group(1):
        return _limpar(m.group(1))
    if "JSESSIONID" in raw:
        return _limpar(re.sub(r"(?i)^cookie:\s*", "", raw))
    raise ValueError("Não encontrei um cookie com JSESSIONID no texto colado.")


def _limpar(v: str) -> str:
    return re.sub(r"\s+", " ", v.replace("\r", " ").replace("\n", " ")).strip()


def _redirecionou(resp: requests.Response) -> bool:
    return resp.status_code in (301, 302, 303, 307, 308) or \
        "access_denied" in (resp.headers.get("Location") or "")


# ============================================================ VETERANOS
def _parse_grid_xml(xml_bytes: bytes):
    text = xml_bytes.decode("iso-8859-1", errors="replace")
    root = ET.fromstring(text)
    colunas = []
    head = root.find("head")
    if head is not None:
        for col in head.findall("column"):
            cid = col.get("id") or f"col{len(colunas)}"
            colunas.append((cid, (col.text or "").strip()))
    linhas = []
    for row in root.findall("row"):
        registro = {}
        for i, cell in enumerate(row.findall("cell")):
            cid = colunas[i][0] if i < len(colunas) else f"col{i}"
            registro[cid] = (cell.text or "").strip()
        if registro:
            linhas.append(registro)
    return colunas, linhas


def listar_polos_fin(cookie: str):
    resp = requests.get(COMBO_POLO_FIN, params={"codEmpr": COD_EMPR},
                        headers={**HEADERS_FIN, "Cookie": cookie}, timeout=30, allow_redirects=False)
    if _redirecionou(resp):
        raise SessaoExpirada("Sessão do SIAA (financeiro) expirada.")
    if resp.status_code != 200:
        raise RuntimeError(f"XMLcomboPolo.jsp retornou {resp.status_code}")
    text = resp.content.decode("iso-8859-1", errors="replace")
    pares = re.findall(r'<option\s+value="(\d+)"[^>]*>\s*(.*?)\s*</option>', text, re.DOTALL)
    return [(pid, re.sub(r"\s+", " ", nome).strip()) for pid, nome in pares]


def baixar_veteranos_polo(cookie: str, ano: str, id_polo: str):
    params = {"anoLeti": ano, "descEmpr": DESC_EMPR, "codEmpr": COD_EMPR,
              "idPolo": id_polo, "codCurso": "0"}
    resp = requests.get(XML_GRID, params=params,
                        headers={**HEADERS_FIN, "Cookie": cookie}, timeout=90, allow_redirects=False)
    if _redirecionou(resp):
        raise SessaoExpirada("Sessão do SIAA (financeiro) expirada.")
    if resp.status_code != 200:
        raise RuntimeError(f"XMLgridRel1.jsp retornou {resp.status_code}")
    return _parse_grid_xml(resp.content)


def gerar_veteranos(cookie: str, ano: str):
    pares = listar_polos_fin(cookie)
    colunas = []
    linhas_all = []
    for id_polo, nome in pares:
        cols, linhas = baixar_veteranos_polo(cookie, ano, id_polo)
        if cols:
            colunas = cols
        for reg in linhas:
            reg["polo"] = id_polo
            reg["polo_nome"] = nome
        linhas_all.extend(linhas)

    wb = Workbook()
    ws = wb.active
    ws.title = "Veteranos"
    col_ids = ["polo", "polo_nome"] + [cid for cid, _ in colunas]
    ws.append([ROTULOS_FIN.get(c, c) for c in col_ids])
    for reg in linhas_all:
        ws.append([reg.get(c, "") for c in col_ids])
    _ajustar_larguras(ws, len(col_ids))
    return _wb_bytes(wb), len(linhas_all)


# ============================================================ REMATRÍCULA
def listar_polos_acad(cookie: str):
    resp = requests.get(COMBO_POLO_ACAD, params={"a_dhx_rSeed": str(int(time.time() * 1000))},
                        headers={**HEADERS_ACAD, "Cookie": cookie}, timeout=30, allow_redirects=False)
    if _redirecionou(resp):
        raise SessaoExpirada("Sessão do SIAA (acadêmico) expirada.")
    if resp.status_code != 200:
        raise RuntimeError(f"comboPolo.xml.jsp retornou {resp.status_code}")
    text = resp.content.decode("iso-8859-1", errors="replace")
    pares = re.findall(r"<option\s+value\s*=\s*'(\d+)'[^>]*><!\[CDATA\[(.*?)\]\]>", text, re.DOTALL)
    return [(pid, re.sub(r"\s+", " ", nome).strip()) for pid, nome in pares]


def _col_key(letra: str) -> int:
    n = 0
    for ch in letra:
        n = n * 26 + (ord(ch) - 64)
    return n


_DATE_FMT_IDS = {14, 15, 16, 17, 18, 19, 20, 21, 22, 27, 30, 36, 45, 46, 47, 50, 57}


def _carregar_estilos(z):
    """Retorna dict {style_index: is_date_bool} a partir de xl/styles.xml."""
    try:
        root = ET.fromstring(z.read("xl/styles.xml"))
    except Exception:
        return {}
    num_fmts = {}
    for nf in root.iter(f"{NS}numFmt"):
        fid = nf.get("numFmtId")
        code = (nf.get("formatCode") or "").lower()
        if fid is not None:
            num_fmts[int(fid)] = code
    estilos = {}
    cell_xfs = root.find(f"{NS}cellXfs")
    if cell_xfs is None:
        return {}
    for idx, xf in enumerate(cell_xfs.findall(f"{NS}xf")):
        fid = int(xf.get("numFmtId", "0"))
        is_date = fid in _DATE_FMT_IDS
        if not is_date and fid in num_fmts:
            code = num_fmts[fid]
            if any(ch in code for ch in ("d", "m", "y")) and "0" not in code.replace("m", ""):
                is_date = True
        estilos[idx] = is_date
    return estilos


def _serial_para_data(v: str):
    try:
        n = float(v)
    except (TypeError, ValueError):
        return v
    from datetime import datetime, timedelta
    base = datetime(1899, 12, 30)
    try:
        return (base + timedelta(days=n)).strftime("%d/%m/%Y")
    except OverflowError:
        return v


def _fmt_numero(v: str):
    """Número cru do xlsx (pode vir em científico) → string legível, sem notação científica."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return v
    if f == int(f):
        return str(int(f))
    return ("%f" % f).rstrip("0").rstrip(".")


def _extrair_planilha(content: bytes):
    """Do .xlsm cru dos relatórios do SIAA: retorna (header {letra:label}, linhas [{letra:valor}]).

    Detecta o cabeçalho por heurística (1ª linha com >=3 colunas A-D preenchidas e A
    não sendo URL), pra funcionar com qualquer relatório (veteranos, rematrícula,
    inadimplentes...), cujos cabeçalhos diferem. Formata números (sem científico) e
    converte datas serial (via styles.xml) para dd/mm/aaaa.
    """
    z = zipfile.ZipFile(io.BytesIO(content))
    estilos = _carregar_estilos(z)
    try:
        shared = [t.text or "" for t in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(f"{NS}t")]
    except Exception:
        shared = []
    root = ET.fromstring(z.read("xl/worksheets/sheet1.xml"))
    linhas = []
    for row in root.iter(f"{NS}row"):
        cells = {}
        for c in row.findall(f"{NS}c"):
            ref = c.get("r", "")
            m = re.match(r"[A-Z]+", ref)
            if not m:
                continue
            letra = m.group(0)
            tipo = c.get("t")
            t = c.find(f"{NS}is/{NS}t")
            if tipo == "inlineStr" or t is not None:
                val = t.text if t is not None else ""
            else:
                v = c.find(f"{NS}v")
                raw = v.text if v is not None else ""
                if tipo == "s":
                    try:
                        val = shared[int(raw)]
                    except (ValueError, IndexError, TypeError):
                        val = raw
                elif tipo == "str":
                    val = raw
                else:
                    s_idx = int(c.get("s", "-1"))
                    if estilos.get(s_idx):
                        val = _serial_para_data(raw)
                    else:
                        val = _fmt_numero(raw)
            cells[letra] = val or ""
        if cells:
            linhas.append(cells)

    header_idx = None
    for i, l in enumerate(linhas):
        a = (l.get("A") or "").strip()
        if not a or a.lower().startswith("http"):
            continue
        preenchidas = sum(1 for k in ("A", "B", "C", "D") if (l.get(k) or "").strip())
        if preenchidas >= 3:
            header_idx = i
            break
    if header_idx is None:
        return {}, []
    header = linhas[header_idx]
    data = [d for d in linhas[header_idx + 1:]
            if any((d.get(k) or "").strip() for k in ("A", "B", "C"))]
    return header, data


def _baixar_rematricula_polo(cookie: str, ano: str, sem: str, id_polo: str, tentativas: int = 6):
    """Baixa 1 polo. O SIAA às vezes responde 302 (throttle do F5); tenta várias vezes."""
    params = {"cod_empr": COD_EMPR, "cod_inst": "0", "ano_leti": ano, "sem_leti": sem,
              "nm_fili": "0 - GERAL", "id_polo": id_polo, "desc_polo": "-"}
    ultimo = None
    for t in range(tentativas):
        try:
            resp = requests.get(GERA_EXCEL, params=params,
                                headers={**HEADERS_ACAD, "Cookie": cookie}, timeout=120, allow_redirects=False)
        except requests.RequestException:
            time.sleep(min(2.0 * (t + 1), 12))
            continue
        if resp.status_code == 200 and resp.content[:2] == b"PK":
            return _extrair_planilha(resp.content)
        ultimo = resp
        time.sleep(min(2.0 * (t + 1), 12))
    raise SessaoExpirada(
        f"polo {id_polo}: geraExcel falhou (HTTP {ultimo.status_code if ultimo else '?'})"
    )


def gerar_rematricula(cookie: str, ano: str, sem: str):
    # une o combo ao vivo (pode ter polos novos) com a lista-mestre (combo é incompleto)
    ids = dict(POLOS_CONHECIDOS)
    try:
        for pid, nome in listar_polos_acad(cookie):
            ids.setdefault(pid, nome)
    except SessaoExpirada:
        raise
    except Exception:  # noqa: BLE001
        pass  # se o combo falhar, seguimos só com a lista-mestre
    polos = sorted(ids.items(), key=lambda kv: int(kv[0]))

    header_global = {}
    linhas_all = []
    falhas = []
    ok = 0
    consecutivas = 0

    def _coletar(id_polo):
        nonlocal header_global, ok
        header, data = _baixar_rematricula_polo(cookie, ano, sem, id_polo)
        if header and not header_global:
            header_global = header
        linhas_all.extend(data)
        ok += 1

    # 1ª passada
    for id_polo, _nome in polos:
        try:
            _coletar(id_polo)
            consecutivas = 0
        except SessaoExpirada:
            falhas.append((id_polo, _nome))
            consecutivas += 1
            # se os primeiros polos falham em sequência, a sessão provavelmente morreu
            if ok == 0 and consecutivas >= 5:
                raise SessaoExpirada("Sessão do SIAA (acadêmico) expirada — pegue o cURL de novo.")
        time.sleep(0.8)

    # 2ª passada nos que falharam (throttle intermitente costuma passar)
    if falhas and ok > 0:
        restantes = []
        for id_polo, nome in falhas:
            time.sleep(2.0)
            try:
                _coletar(id_polo)
            except SessaoExpirada:
                restantes.append((id_polo, nome))
        falhas = restantes

    if ok == 0:
        raise SessaoExpirada("Nenhum polo retornou dados — sessão do SIAA (acadêmico) provavelmente expirada.")

    letras = sorted({k for k in header_global} | {k for d in linhas_all for k in d}, key=_col_key)
    wb = Workbook()
    ws = wb.active
    ws.title = "Sem Rematricula"
    ws.append([header_global.get(l, l) for l in letras])
    for d in linhas_all:
        ws.append([d.get(l, "") for l in letras])
    _ajustar_larguras(ws, len(letras))

    # aba de AVISO se algum polo não pôde ser coletado (nunca perde em silêncio)
    if falhas:
        wsa = wb.create_sheet("AVISO_polos_incompletos")
        wsa.append(["ATENCAO: os polos abaixo falharam e NAO entraram no relatorio."])
        wsa.append(["Rode de novo (o SIAA derruba requisicoes as vezes) ou consulte manualmente."])
        wsa.append(["id_polo", "nome_polo"])
        for pid, nome in falhas:
            wsa.append([pid, nome])

    return _wb_bytes(wb), len(linhas_all), [p for p, _ in falhas]


# ============================================================ INADIMPLENTES PÓS
FIN_INAD_BASE = "https://siaa.cruzeirodosul.edu.br/siaa_financeiro/secure/fin/wfinrel21"
COMBO_POLE_INAD = FIN_INAD_BASE + "/XML/XMLcomboPole.jsp"
GERA_INAD_DIR = FIN_INAD_BASE + "/report/"
INAD_ARQUIVOS = {
    "analitico": "geraExcelAnalitico.xlsx.jsp",     # base por aluno
    "consolidado": "geraExcelConsolidado.xlsx.jsp",  # resumo mensal por polo
}
HEADERS_INAD_NAV = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Referer": FIN_INAD_BASE + "/index.jsp",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "same-origin",
    "Upgrade-Insecure-Requests": "1",
    "User-Agent": _UA,
    "sec-ch-ua": '"Not:A-Brand";v="8", "Chromium";v="156", "Microsoft Edge";v="156"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
}


def listar_polos_inad(cookie: str):
    resp = requests.get(COMBO_POLE_INAD, params={"a_dhx_rSeed": str(int(time.time() * 1000))},
                        headers={**HEADERS_FIN, "Cookie": cookie}, timeout=30, allow_redirects=False)
    if _redirecionou(resp):
        raise SessaoExpirada("Sessão do SIAA (financeiro) expirada.")
    if resp.status_code != 200:
        raise RuntimeError(f"XMLcomboPole.jsp retornou {resp.status_code}")
    text = resp.content.decode("iso-8859-1", errors="replace")
    pares = re.findall(
        r"<option\s+value\s*=\s*['\"]?(\d+)['\"]?[^>]*>(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?</option>",
        text, re.DOTALL)
    return [(pid, re.sub(r"\s+", " ", nome).strip()) for pid, nome in pares if pid != "0"]


def _baixar_inad_polo(cookie: str, tipo: str, id_polo: str,
                      dta_inicial: str = "", dta_final: str = "", tentativas: int = 6):
    url = GERA_INAD_DIR + INAD_ARQUIVOS[tipo]
    params = {"id_polo": id_polo, "desc_polo": f"({id_polo})"}
    if tipo == "analitico":
        params["dta_inicial"] = dta_inicial
        params["dta_final"] = dta_final
    ultimo = None
    for t in range(tentativas):
        try:
            resp = requests.get(url, params=params, headers={**HEADERS_INAD_NAV, "Cookie": cookie},
                                timeout=180, allow_redirects=False)
        except requests.RequestException:
            time.sleep(min(3.0 * (t + 1), 20))
            continue
        if resp.status_code == 200 and resp.content[:2] == b"PK":
            return _extrair_planilha(resp.content)
        ultimo = resp
        time.sleep(min(3.0 * (t + 1), 20))
    raise SessaoExpirada(
        f"polo {id_polo}: {INAD_ARQUIVOS[tipo]} falhou (HTTP {ultimo.status_code if ultimo else '?'})"
    )


def gerar_inadimplentes(cookie: str, tipo: str, dta_inicial: str = "", dta_final: str = ""):
    ids = dict(POLOS_POS)
    try:
        for pid, nome in listar_polos_inad(cookie):
            ids.setdefault(pid, nome)
    except SessaoExpirada:
        raise
    except Exception:  # noqa: BLE001
        pass  # se o combo falhar, seguimos só com a lista-mestra
    polos = sorted(ids.items(), key=lambda kv: int(kv[0]))
    if not polos:
        raise SessaoExpirada("Nenhum polo listado — confira a sessão (Pós + datas selecionadas no SIAA).")

    header_global = {}
    linhas_all = []
    falhas = []
    ok = 0
    consecutivas = 0

    def _coletar(id_polo):
        nonlocal header_global, ok
        header, data = _baixar_inad_polo(cookie, tipo, id_polo, dta_inicial, dta_final)
        if header and not header_global:
            header_global = header
        linhas_all.extend(data)
        ok += 1

    pausa = 1.5 if tipo == "analitico" else 0.8
    for id_polo, _nome in polos:
        try:
            _coletar(id_polo)
            consecutivas = 0
        except SessaoExpirada:
            falhas.append((id_polo, _nome))
            consecutivas += 1
            if ok == 0 and consecutivas >= 5:
                raise SessaoExpirada("Sessão do SIAA (financeiro) expirada — pegue o cURL de novo.")
        time.sleep(pausa)

    if falhas and ok > 0:
        restantes = []
        for id_polo, nome in falhas:
            time.sleep(2.0)
            try:
                _coletar(id_polo)
            except SessaoExpirada:
                restantes.append((id_polo, nome))
        falhas = restantes

    if ok == 0:
        raise SessaoExpirada("Nenhum polo retornou dados — sessão expirada ou empresa/datas não selecionadas.")

    letras = sorted({k for k in header_global} | {k for d in linhas_all for k in d}, key=_col_key)
    wb = Workbook()
    ws = wb.active
    ws.title = "Inadimplentes"
    ws.append([header_global.get(l, l) for l in letras])
    for d in linhas_all:
        ws.append([d.get(l, "") for l in letras])
    _ajustar_larguras(ws, len(letras))

    if falhas:
        wsa = wb.create_sheet("AVISO_polos_incompletos")
        wsa.append(["ATENCAO: os polos abaixo falharam e NAO entraram no relatorio. Rode de novo."])
        wsa.append(["id_polo", "nome_polo"])
        for pid, nome in falhas:
            wsa.append([pid, nome])

    return _wb_bytes(wb), len(linhas_all), [p for p, _ in falhas]


# ============================================================ helpers Excel
def _ajustar_larguras(ws, n):
    for i in range(1, n + 1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = 20


def _wb_bytes(wb) -> bytes:
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ============================================================ web
PAGE = """<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="UTF-8">
<title>Relatórios SIAA</title>
<style>
  body{font-family:Segoe UI,Arial,sans-serif;max-width:820px;margin:32px auto;padding:0 20px;color:#1e293b}
  h1{font-size:22px}
  h2{font-size:18px;margin-top:6px}
  .card{border:1px solid #e2e8f0;border-radius:12px;padding:20px 22px;margin-bottom:26px;box-shadow:0 1px 3px rgba(0,0,0,.05)}
  .fin{border-top:4px solid #16a34a}.acad{border-top:4px solid #2563eb}
  ol{color:#475569;line-height:1.55;font-size:14px}
  textarea{width:100%;height:130px;font-family:Consolas,monospace;font-size:12px;padding:10px;border:1px solid #cbd5e1;border-radius:8px;box-sizing:border-box}
  label{font-weight:600;display:block;margin:12px 0 6px}
  input[type=text]{padding:8px;border:1px solid #cbd5e1;border-radius:8px;width:90px}
  button{margin-top:14px;color:#fff;border:0;padding:11px 20px;font-size:15px;border-radius:8px;cursor:pointer}
  .fin button{background:#16a34a}.acad button{background:#2563eb}
  button:disabled{background:#94a3b8;cursor:wait}
  .msg{margin-top:12px;font-weight:600;font-size:14px}
  .err{color:#dc2626}
  code{background:#e2e8f0;padding:1px 5px;border-radius:4px}
  .row{display:flex;gap:20px;align-items:flex-end;flex-wrap:wrap}
</style></head><body>
<h1>Relatórios SIAA</h1>

<div class="card fin">
  <h2>1) Posição de Matrícula de Veteranos</h2>
  <ol>
    <li>SIAA → <b>Financeiro → Relatórios → Posição de Matrícula de Veteranos</b>.</li>
    <li>Em <b>Tipo de Planilha</b>: <b>"1 - Matrícula paga e não efetivada"</b> e gere.</li>
    <li><b>F12 → Network</b> → requisição <code>XMLgridRel1.jsp</code> → <b>Copiar como cURL (bash)</b>.</li>
  </ol>
  <form class="f" method="POST" action="/veteranos">
    <label>Cole o cURL (módulo Financeiro)</label>
    <textarea name="curl" placeholder="curl '.../siaa_financeiro/...' -b 'JSESSIONID=...'"></textarea>
    <label>Ano/Semestre</label>
    <input type="text" name="ano" value="2026/2">
    <br><button type="submit">Gerar Excel</button>
    <div class="msg __MSGVET__"></div>
  </form>
</div>

<div class="card acad">
  <h2>2) Alunos Matriculados Sem Rematrícula Posterior</h2>
  <ol>
    <li>SIAA → <b>Acadêmico → Relatórios → Alunos Matriculados Sem Rematrícula Posterior</b>.</li>
    <li>Preencha empresa/semestre/polo e clique em <b>Exportar</b> (pode dar o aviso de IP, tudo bem).</li>
    <li><b>F12 → Network</b> → requisição <code>geraExcel.jsp</code> → <b>Copiar como cURL (bash)</b>.</li>
  </ol>
  <form class="f" method="POST" action="/rematricula">
    <label>Cole o cURL (módulo Acadêmico)</label>
    <textarea name="curl" placeholder="curl '.../siaa_academico/.../geraExcel.jsp...' -b 'JSESSIONID=...'"></textarea>
    <div class="row">
      <div><label>Ano</label><input type="text" name="ano" value="2026"></div>
      <div><label>Semestre</label><input type="text" name="sem" value="1"></div>
    </div>
    <button type="submit">Gerar Excel (todos os polos)</button>
    <div class="msg __MSGACAD__"></div>
  </form>
</div>

<div class="card acad">
  <h2>3) Alunos Inadimplentes por Polo (Pós EAD)</h2>
  <ol>
    <li>SIAA → troque a empresa para <b>Pós EAD</b> → <b>Financeiro → Relatórios → Relação de Alunos Inadimplentes Por Polo</b>.</li>
    <li><b>F12 → Network</b> → abra o dropdown de <b>Polo</b> → copie a requisição <code>XMLcomboPole.jsp</code> como <b>cURL (bash)</b>.</li>
    <li>A empresa (Pós) fica na sessão do cURL. As datas abaixo são enviadas pelo app (só valem pro Analítico).</li>
  </ol>
  <form class="f" method="POST" action="/inadimplentes">
    <label>Cole o cURL (módulo Financeiro / Pós)</label>
    <textarea name="curl" placeholder="curl '.../siaa_financeiro/secure/fin/wfinrel21/...' -b 'f5_cspm=...; JSESSIONID=...'"></textarea>
    <label>Tipo</label>
    <select name="tipo" style="padding:8px;border:1px solid #cbd5e1;border-radius:8px">
      <option value="analitico">Analítico (base por aluno)</option>
      <option value="consolidado">Consolidado (resumo mensal por polo)</option>
    </select>
    <div style="display:flex;gap:16px;margin-top:10px">
      <div><label>Data Inicial</label><input type="text" name="dta_inicial" placeholder="dd/mm/aaaa" style="padding:8px;border:1px solid #cbd5e1;border-radius:8px"></div>
      <div><label>Data Final</label><input type="text" name="dta_final" placeholder="dd/mm/aaaa" style="padding:8px;border:1px solid #cbd5e1;border-radius:8px"></div>
    </div>
    <br><button type="submit">Gerar Excel (todos os polos)</button>
    <div class="msg __MSGINAD__"></div>
  </form>
</div>

<script>
  function nomeArquivo(cd, fallback){
    if(cd){ const m=/filename\\*?=(?:UTF-8''|")?([^";]+)/i.exec(cd); if(m) return decodeURIComponent(m[1].replace(/"/g,'')); }
    return fallback;
  }
  document.querySelectorAll('form.f').forEach(f=>{
    f.addEventListener('submit', async (e)=>{
      e.preventDefault();
      const b=f.querySelector('button'), m=f.querySelector('.msg');
      const txt=b.textContent;
      b.disabled=true; m.className='msg'; m.style.color='#475569';
      m.textContent='Gerando… varrendo todos os polos. Pode levar de 30s a alguns minutos. Não feche a página.';
      try{
        const res=await fetch(f.action,{method:'POST',body:new FormData(f),headers:{'X-Requested-With':'fetch'}});
        const ct=res.headers.get('Content-Type')||'';
        if(ct.includes('spreadsheet')){
          const blob=await res.blob();
          const nome=nomeArquivo(res.headers.get('Content-Disposition'),'relatorio.xlsx');
          const url=URL.createObjectURL(blob);
          const a=document.createElement('a'); a.href=url; a.download=nome; document.body.appendChild(a); a.click(); a.remove();
          setTimeout(()=>URL.revokeObjectURL(url),4000);
          m.style.color='#16a34a'; m.textContent='Pronto! Baixando '+nome;
        } else {
          let msg='Falha inesperada.';
          try{ const j=await res.json(); if(j&&j.error) msg=j.error; }catch(_){}
          m.className='msg err'; m.textContent=msg;
        }
      }catch(err){
        m.className='msg err';
        m.textContent='Não foi possível falar com o app. Verifique se a janela preta (RelatorioVeteranos) está aberta e tente de novo.';
      }finally{
        b.disabled=false; b.textContent=txt;
      }
    });
  });
</script>
</body></html>"""


@app.route("/")
def index():
    return render_template_string(
        PAGE.replace("__MSGVET__", "").replace("__MSGACAD__", "").replace("__MSGINAD__", ""))


def _is_ajax() -> bool:
    return request.headers.get("X-Requested-With") == "fetch"


def _erro(msg: str, alvo: str, code: int):
    if _is_ajax():
        return jsonify({"error": msg}), code
    html = (PAGE.replace("__MSGVET__", "err" if alvo == "vet" else "")
                .replace("__MSGACAD__", "err" if alvo == "acad" else "")
                .replace("__MSGINAD__", "err" if alvo == "inad" else ""))
    # injeta a mensagem no único div que ficou com classe "msg err"
    html = html.replace('<div class="msg err"></div>', f'<div class="msg err">{msg}</div>', 1)
    return html, code


def _download(conteudo: bytes, nome: str):
    return send_file(BytesIO(conteudo), as_attachment=True, download_name=nome,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.route("/veteranos", methods=["POST"])
def rota_veteranos():
    try:
        cookie = extrair_cookie(request.form.get("curl", ""))
    except ValueError as exc:
        return _erro(str(exc), "vet", 400)
    ano = (request.form.get("ano") or "2026/2").strip()
    try:
        conteudo, n = gerar_veteranos(cookie, ano)
    except SessaoExpirada:
        return _erro("Sessão expirada — pegue o cURL do Financeiro de novo.", "vet", 409)
    except Exception as exc:  # noqa: BLE001
        return _erro(f"Falha: {exc}", "vet", 500)
    if n == 0:
        return _erro("Nenhuma linha. Confira o ano/semestre e se o cookie é do Financeiro.", "vet", 200)
    hoje = datetime.now().strftime("%Y-%m-%d")
    return _download(conteudo, f"veteranos_{ano.replace('/', '-')}_{hoje}.xlsx")


@app.route("/rematricula", methods=["POST"])
def rota_rematricula():
    try:
        cookie = extrair_cookie(request.form.get("curl", ""))
    except ValueError as exc:
        return _erro(str(exc), "acad", 400)
    ano = (request.form.get("ano") or "2026").strip()
    sem = (request.form.get("sem") or "1").strip()
    try:
        conteudo, n, falhas = gerar_rematricula(cookie, ano, sem)
    except SessaoExpirada as exc:
        return _erro(f"Sessão expirada — pegue o cURL do Acadêmico de novo. ({exc})", "acad", 409)
    except Exception as exc:  # noqa: BLE001
        return _erro(f"Falha: {exc}", "acad", 500)
    if n == 0:
        return _erro("Nenhum aluno sem rematrícula encontrado (confira ano/semestre).", "acad", 200)
    hoje = datetime.now().strftime("%Y-%m-%d")
    return _download(conteudo, f"sem_rematricula_{ano}-{sem}_{hoje}.xlsx")


@app.route("/inadimplentes", methods=["POST"])
def rota_inadimplentes():
    try:
        cookie = extrair_cookie(request.form.get("curl", ""))
    except ValueError as exc:
        return _erro(str(exc), "inad", 400)
    tipo = (request.form.get("tipo") or "analitico").strip()
    if tipo not in INAD_ARQUIVOS:
        tipo = "analitico"
    dta_i = (request.form.get("dta_inicial") or "").strip()
    dta_f = (request.form.get("dta_final") or "").strip()
    if tipo == "analitico" and not (dta_i and dta_f):
        return _erro("Para o Analítico, informe Data Inicial e Data Final (dd/mm/aaaa).", "inad", 400)
    try:
        conteudo, n, _ = gerar_inadimplentes(cookie, tipo, dta_i, dta_f)
    except SessaoExpirada as exc:
        return _erro(f"Sessão expirada ou empresa/datas não selecionadas no SIAA. ({exc})", "inad", 409)
    except Exception as exc:  # noqa: BLE001
        return _erro(f"Falha: {exc}", "inad", 500)
    if n == 0:
        return _erro("Nenhum inadimplente encontrado (confira empresa Pós + datas na sessão do SIAA).", "inad", 200)
    hoje = datetime.now().strftime("%Y-%m-%d")
    return _download(conteudo, f"inadimplentes_pos_{tipo}_{hoje}.xlsx")


@app.route("/polos")
def rota_polos():
    from flask import jsonify
    return jsonify({"total": len(POLOS_CONHECIDOS), "ids": sorted(POLOS_CONHECIDOS, key=int)})


def _achar_chrome():
    candidatos = [
        shutil.which("chrome"),
        os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"),
                     "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                     "Google", "Chrome", "Application", "chrome.exe"),
        os.path.join(os.environ.get("LOCALAPPDATA", ""),
                     "Google", "Chrome", "Application", "chrome.exe"),
    ]
    for c in candidatos:
        if c and os.path.exists(c):
            return c
    return None


def _porta_pronta(timeout_total: float = 15.0) -> bool:
    import socket
    fim = time.time() + timeout_total
    while time.time() < fim:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            if s.connect_ex(("127.0.0.1", PORT)) == 0:
                return True
        time.sleep(0.3)
    return False


def _abrir_navegador():
    _porta_pronta()  # só abre quando o servidor estiver aceitando conexão
    url = f"http://127.0.0.1:{PORT}"
    chrome = _achar_chrome()
    if chrome:
        try:
            subprocess.Popen([chrome, url])
            return
        except Exception:  # noqa: BLE001
            pass
    webbrowser.open(url)  # cai no navegador padrão se não achar o Chrome


def _servir():
    """Sobe um servidor WSGI robusto (waitress) que aguenta requisições longas
    sem resetar a conexão. Cai no dev server do Flask só se o waitress faltar."""
    try:
        from waitress import serve
    except Exception:  # noqa: BLE001
        app.run(host="127.0.0.1", port=PORT, debug=False, threaded=True)
        return
    # channel_timeout alto: a varredura de todos os polos (Analítico) pode passar
    # de 1 min; sem isso a conexão seria cortada no meio e o navegador mostraria
    # ERR_CONNECTION_RESET.
    serve(app, host="127.0.0.1", port=PORT, threads=8,
          channel_timeout=1800, cleanup_interval=60, ident="RelatoriosSIAA")


if __name__ == "__main__":
    print(f"Relatórios SIAA — abra http://127.0.0.1:{PORT}")
    threading.Timer(0.2, _abrir_navegador).start()
    _servir()
