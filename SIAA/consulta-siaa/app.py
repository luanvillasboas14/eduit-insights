"""
Consultas SIAA — app local (base para novas consultas).

Autossuficiente: não depende de .env, cookies/ nem de servidor externo.
Cada consulta usa o cookie que vem no cURL que você colar.

Consultas:
  1) Matérias do Aluno por RGM  (Acadêmico → Consulta Acadêmica → Histórico)

Como adicionar novas consultas:
  - crie a função de backend (ex.: buscar_xyz(cookie, ...));
  - adicione um <div class="card"> na PAGE com um <form id="formXyz">;
  - registre uma rota (@app.route("/xyz", methods=["POST"])) devolvendo JSON;
  - trate o submit no <script> (fetch -> render).

Rodar (com Python): python app.py
Empacotar num .exe portátil: python build_exe.py
"""
from __future__ import annotations

import html
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import unicodedata
import webbrowser
from datetime import date, datetime
from threading import Lock

import requests
from flask import Flask, jsonify, render_template_string, request
from openpyxl import load_workbook

app = Flask(__name__)

PORT = 5100

# Config local (guarda URL/chave do Supabase pra não redigitar). Fica ao lado do
# .exe (quando empacotado) ou do app.py.
BASE_DIR = (os.path.dirname(sys.executable) if getattr(sys, "frozen", False)
            else os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "siaa_config.json")


def _load_config() -> dict:
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return {}


def _save_config(novos: dict):
    try:
        cfg = _load_config()
        cfg.update(novos)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f)
    except Exception:  # noqa: BLE001
        pass

_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
       "(KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36 Edg/147.0.0.0")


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


# ============================================================ MATÉRIAS
# Fluxo (usa o cookie do Acadêmico — sem token de 30 min):
#   1) GET consultaAcademico.jsf?init=true          -> ViewState
#   2) POST buscar (RGM + empresa)                  -> carrega o aluno na sessão
#   3) GET historico.xhtml                          -> grid de disciplinas + turmas
#   4) (p/ cada turma extra) POST troca de turma    -> grid daquele semestre
CONS_BASE = "https://siaa.cruzeirodosul.edu.br/siaa_academico/secure/academico/consulta/wacdcon18"
CONS_JSF = CONS_BASE + "/consultaAcademico.jsf"
CONS_HIST = CONS_BASE + "/historico.xhtml"

HDR_JSF_NAV = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
    "User-Agent": _UA,
    "sec-ch-ua": '"Microsoft Edge";v="147", "Not.A/Brand";v="8", "Chromium";v="147"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
}
HDR_JSF_AJAX = {
    "Accept": "application/xml, text/xml, */*; q=0.01",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    "Faces-Request": "partial/ajax",
    "Origin": "https://siaa.cruzeirodosul.edu.br",
    "User-Agent": _UA,
    "X-Requested-With": "XMLHttpRequest",
    "sec-ch-ua": '"Microsoft Edge";v="147", "Not.A/Brand";v="8", "Chromium";v="147"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
}


def _sessao_cookie(cookie: str) -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": _UA})
    for parte in cookie.split(";"):
        parte = parte.strip()
        if not parte or "=" not in parte:
            continue
        k, v = parte.split("=", 1)
        s.cookies.set(k.strip(), v.strip(), domain=".siaa.cruzeirodosul.edu.br", path="/")
    return s


def _viewstate(text: str):
    m = (re.search(r'<update id="[^"]*ViewState[^"]*"><!\[CDATA\[(.*?)\]\]></update>', text, re.DOTALL)
         or re.search(r'name="javax\.faces\.ViewState"[^>]*value="([^"]+)"', text)
         or re.search(r'id="[^"]*ViewState[^"]*"[^>]*value="([^"]+)"', text))
    return m.group(1) if m else None


def _parse_materias_grid(html_text: str):
    """De cada linha do grid extrai (sigla, nome completo, resultado).

    Baseia-se nos spans com id 'nome_disciplina' (título = nome completo, texto =
    sigla) e 'tipo_resultado' — mais robusto que posição de coluna.
    """
    out = []
    for row in re.findall(r'<tr[^>]*data-ri="\d+"[^>]*>(.*?)</tr>', html_text, re.DOTALL):
        mnome = re.search(r'nome_disciplina"[^>]*?title="([^"]*)"[^>]*>\s*([^<]*)', row, re.DOTALL)
        if not mnome:
            continue
        nome = html.unescape(mnome.group(1)).strip()
        sigla = html.unescape(mnome.group(2)).strip()
        mres = re.search(r'tipo_resultado"[^>]*?title="([^"]*)"', row)
        resultado = html.unescape(mres.group(1)).strip() if mres else ""
        out.append({"sigla": sigla, "nome": nome, "resultado": resultado})
    return out


def _turmas_do_historico(html_text: str):
    """Retorna (turma_selecionada, [(value, label), ...]) do dropdown formNota:turmas."""
    m = re.search(r'id="formNota:turmas_input".*?</select>', html_text, re.DOTALL)
    bloco = m.group(0) if m else html_text
    turmas, selec = [], None
    for val, attrs, label in re.findall(r'<option value="(\d+)"([^>]*)>([^<]*)</option>', bloco):
        turmas.append((val, re.sub(r"\s+", " ", html.unescape(label)).strip()))
        if "selected" in attrs:
            selec = val
    return selec, turmas


def _troca_turma(s: requests.Session, vs: str, valor: str) -> str:
    from urllib.parse import quote
    body = ("javax.faces.partial.ajax=true"
            "&javax.faces.source=formNota%3Aturmas"
            "&javax.faces.partial.execute=formNota%3Aturmas"
            "&javax.faces.partial.render=formNota+formDadosDisciplina"
            "&javax.faces.behavior.event=change"
            "&javax.faces.partial.event=change"
            "&formNota=formNota"
            f"&formNota%3Aturmas_input={valor}"
            f"&javax.faces.ViewState={quote(vs, safe='')}")
    r = s.post(CONS_HIST, data=body, headers={**HDR_JSF_AJAX, "Referer": CONS_HIST}, timeout=90)
    return r.text


def buscar_materias(cookie: str, rgm: str, empresa: str = "12"):
    from urllib.parse import quote
    rgm = re.sub(r"\D", "", rgm or "")
    if not rgm:
        raise ValueError("Informe um RGM (só números).")
    empresa = re.sub(r"\D", "", empresa or "") or "12"
    s = _sessao_cookie(cookie)

    r0 = s.get(CONS_JSF, params={"init": "true"}, headers=HDR_JSF_NAV, timeout=60, allow_redirects=False)
    if _redirecionou(r0):
        raise SessaoExpirada("Sessão do SIAA (acadêmico) expirada.")
    vs = _viewstate(r0.text)
    if not vs:
        raise SessaoExpirada("Não consegui iniciar a Consulta Acadêmica (sessão expirada?).")

    body = ("javax.faces.partial.ajax=true&javax.faces.source=formPrincipal%3AbtnBuscar"
            "&javax.faces.partial.execute=%40all&javax.faces.partial.render=formPrincipal"
            "&formPrincipal%3AbtnBuscar=formPrincipal%3AbtnBuscar&formPrincipal=formPrincipal"
            f"&formPrincipal%3Aempresas_focus=&formPrincipal%3Aempresas_input={empresa}"
            f"&formPrincipal%3AfilterAluno={rgm}&formPrincipal%3AtabelaListaAlunos_rppDD=10"
            "&formPrincipal%3AtipoEnade_focus=&formPrincipal%3AtipoEnade_input=1"
            f"&javax.faces.ViewState={quote(vs, safe='')}")
    rb = s.post(CONS_JSF, data=body, headers={**HDR_JSF_AJAX, "Referer": CONS_JSF + "?init=true"}, timeout=60)
    mnome = re.search(r'filterAluno"[^>]*value="([^"]*)"', rb.text)
    aluno = html.unescape(mnome.group(1)).strip() if mnome else ""

    rh = s.get(CONS_HIST, headers={**HDR_JSF_NAV, "Referer": CONS_JSF, "Sec-Fetch-Dest": "iframe"},
               timeout=60, allow_redirects=False)
    if _redirecionou(rh):
        raise SessaoExpirada("Sessão do SIAA (acadêmico) expirada.")
    html_hist = rh.text
    vs_h = _viewstate(html_hist)
    selec, turmas = _turmas_do_historico(html_hist)

    materias = list(_parse_materias_grid(html_hist))
    vistos = {selec}
    for val, _label in turmas:
        if val in vistos or not vs_h:
            continue
        vistos.add(val)
        try:
            txt = _troca_turma(s, vs_h, val)
            vs_h = _viewstate(txt) or vs_h
            materias.extend(_parse_materias_grid(txt))
        except requests.RequestException:
            continue

    unicas, chave = [], set()
    for m in materias:
        k = (m["sigla"], m["nome"], m["resultado"])
        if k not in chave:
            chave.add(k)
            unicas.append(m)
    return {"aluno": aluno or rgm, "rgm": rgm, "materias": unicas}


# ============================================================ RGMs POR DATA DE MATRÍCULA
# Upload da planilha "Relação de matriculados por polo". Filtros fixos (nativos):
#   Negócio = GRADUAÇÃO   e   Tipo Matrícula = NOVA MATRICULA.
# Depois filtra pela Data Matrícula escolhida e devolve os RGMs distintos do dia.
NEG_ALVO = "GRADUACAO"          # exclui POS-GRADUACAO e COLEGIO
TIPO_ALVO = "NOVA MATRICULA"


def _norm(s) -> str:
    s = "" if s is None else str(s)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip().upper()


def _data_iso(v):
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y"):
        try:
            return datetime.strptime(s[:len(fmt) + 2] if len(s) > len(fmt) else s, fmt).date().isoformat()
        except ValueError:
            continue
    return s[:10]


def extrair_rgms_matriculados(file_stream, data_alvo: str):
    wb = load_workbook(file_stream, read_only=True, data_only=True)
    ws = wb[wb.sheetnames[0]]
    it = ws.iter_rows(values_only=True)
    try:
        header = next(it)
    except StopIteration:
        raise ValueError("Planilha vazia.")
    idx = {_norm(h): j for j, h in enumerate(header)}

    def achar(*cands):
        for c in cands:
            if c in idx:
                return idx[c]
        return None

    c_rgm = achar("RGM")
    c_neg = achar("NEGOCIO")
    c_tipo = achar("TIPO MATRICULA")
    c_data = achar("DATA MATRICULA")
    faltando = [nome for nome, c in
                (("RGM", c_rgm), ("Negócio", c_neg), ("Tipo Matrícula", c_tipo), ("Data Matrícula", c_data))
                if c is None]
    if faltando:
        raise ValueError("Colunas não encontradas na planilha: " + ", ".join(faltando))

    maxc = max(c_rgm, c_neg, c_tipo, c_data)
    rgms, vistos, total = [], set(), 0
    for row in it:
        if not row or len(row) <= maxc:
            continue
        if _norm(row[c_neg]) != NEG_ALVO:
            continue
        if _norm(row[c_tipo]) != TIPO_ALVO:
            continue
        if _data_iso(row[c_data]) != data_alvo:
            continue
        total += 1
        rgm = re.sub(r"\.0$", "", str(row[c_rgm]).strip())
        if rgm and rgm not in vistos:
            vistos.add(rgm)
            rgms.append(rgm)
    return {"data": data_alvo, "total": total, "rgms": rgms}


# ============================================================ LOTE: RGMs -> Supabase
# Para cada RGM: busca as matérias (fluxo Consulta Acadêmica) e faz upsert na
# tabela materias_alunos do Supabase (via PostgREST). Roda em segundo plano com
# delay configurável entre alunos e progresso consultável.
JOB = {
    "running": False, "total": 0, "feitos": 0, "salvos": 0, "rgm_atual": "",
    "erros": [], "sem_materias": [], "mensagem": "", "cancelar": False,
    "inicio": None, "fim": None,
}
JOB_LOCK = Lock()


def salvar_supabase(url: str, key: str, rgm: str, aluno: str, materias: list) -> int:
    """Upsert de UMA linha por aluno na tabela materias_alunos (chave: rgm).

    A coluna `materias` é um JSON com a lista dos nomes completos das disciplinas
    (sem repetição). Retorna a quantidade de matérias gravadas.
    """
    nomes, vistos = [], set()
    for m in materias:
        nome = (m.get("nome") or m.get("disciplina") or m.get("sigla") or "").strip()
        if nome and nome not in vistos:
            vistos.add(nome)
            nomes.append(nome)
    if not nomes:
        return 0
    base = re.sub(r"/rest/v1/?$", "", url.strip().rstrip("/"))
    endpoint = base + "/rest/v1/materias_alunos?on_conflict=rgm"
    payload = {"rgm": rgm, "aluno": aluno, "materias": nomes, "qtd_materias": len(nomes)}
    r = requests.post(endpoint, json=payload, timeout=30, headers={
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates,return=minimal",
    })
    if r.status_code >= 300:
        raise RuntimeError(f"Supabase HTTP {r.status_code}: {r.text[:200]}")
    return len(nomes)


def _worker_lote(cookie: str, rgms: list, empresa: str, delay: float, url: str, key: str):
    for rgm in rgms:
        with JOB_LOCK:
            if JOB["cancelar"]:
                JOB["mensagem"] = "Cancelado pelo usuário."
                break
            JOB["rgm_atual"] = rgm
        try:
            d = buscar_materias(cookie, rgm, empresa)
            n = salvar_supabase(url, key, rgm, d["aluno"], d["materias"])
            with JOB_LOCK:
                JOB["salvos"] += n
                if n == 0:
                    JOB["sem_materias"].append(rgm)
        except SessaoExpirada as exc:
            with JOB_LOCK:
                JOB["erros"].append({"rgm": rgm, "erro": f"sessão: {exc}"})
                JOB["mensagem"] = ("Sessão do SIAA expirada — parei aqui. Pegue o cURL "
                                   "de novo e recomece a partir dos que faltaram.")
                JOB["feitos"] += 1
            break
        except Exception as exc:  # noqa: BLE001
            with JOB_LOCK:
                JOB["erros"].append({"rgm": rgm, "erro": str(exc)[:200]})
        with JOB_LOCK:
            JOB["feitos"] += 1
        time.sleep(delay)
    with JOB_LOCK:
        JOB["running"] = False
        JOB["rgm_atual"] = ""
        JOB["fim"] = datetime.now().strftime("%H:%M:%S")
        if not JOB["mensagem"]:
            JOB["mensagem"] = "Concluído."


# ============================================================ web
PAGE = """<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="UTF-8">
<title>Consultas SIAA</title>
<style>
  body{font-family:Segoe UI,Arial,sans-serif;max-width:860px;margin:32px auto;padding:0 20px;color:#1e293b}
  h1{font-size:22px}
  h2{font-size:18px;margin-top:6px}
  .card{border:1px solid #e2e8f0;border-radius:12px;padding:20px 22px;margin-bottom:26px;box-shadow:0 1px 3px rgba(0,0,0,.05);border-top:4px solid #2563eb}
  ol{color:#475569;line-height:1.55;font-size:14px}
  textarea{width:100%;height:120px;font-family:Consolas,monospace;font-size:12px;padding:10px;border:1px solid #cbd5e1;border-radius:8px;box-sizing:border-box}
  label{font-weight:600;display:block;margin:12px 0 6px}
  input[type=text]{padding:8px;border:1px solid #cbd5e1;border-radius:8px;width:140px}
  button{margin-top:14px;color:#fff;border:0;padding:11px 20px;font-size:15px;border-radius:8px;cursor:pointer;background:#2563eb}
  button:disabled{background:#94a3b8;cursor:wait}
  .msg{margin-top:12px;font-weight:600;font-size:14px}
  .err{color:#dc2626}
  code{background:#e2e8f0;padding:1px 5px;border-radius:4px}
  .row{display:flex;gap:20px;align-items:flex-end;flex-wrap:wrap}
  table.mat{border-collapse:collapse;width:100%;margin-top:14px;font-size:13px}
  table.mat th,table.mat td{border:1px solid #e2e8f0;padding:6px 9px;text-align:left}
  table.mat th{background:#eff6ff;font-weight:600}
  table.mat tr:nth-child(even) td{background:#f8fafc}
</style></head><body>
<h1>Consultas SIAA</h1>

<div class="card">
  <h2>Matérias do Aluno por RGM</h2>
  <ol>
    <li>SIAA → <b>Acadêmico → Consulta → Consulta Acadêmica</b>.</li>
    <li>Busque qualquer aluno. <b>F12 → Network</b> → qualquer requisição <code>consultaAcademico.jsf</code> → <b>Copiar como cURL (bash)</b>.</li>
    <li>Cole abaixo, digite o RGM que você quer e clique em <b>Buscar matérias</b> (aparece na tela).</li>
  </ol>
  <form id="formMaterias">
    <label>Cole o cURL (módulo Acadêmico / consultaAcademico.jsf)</label>
    <textarea name="curl" placeholder="curl '.../wacdcon18/consultaAcademico.jsf' -b 'JSESSIONID=...'"></textarea>
    <div class="row">
      <div><label>RGM</label><input type="text" name="rgm" placeholder="48131831"></div>
      <div><label>Empresa</label><input type="text" name="empresa" value="12"></div>
    </div>
    <button type="submit">Buscar matérias</button>
    <div class="msg msgMat"></div>
    <div id="tabelaMat"></div>
  </form>
</div>

<div class="card">
  <h2>RGMs por Data de Matrícula</h2>
  <ol>
    <li>Suba a planilha <b>Relação de matriculados por polo</b> (.xlsx).</li>
    <li>O app já aplica os filtros fixos: <b>Negócio = Graduação</b> e <b>Tipo Matrícula = NOVA MATRICULA</b>.</li>
    <li>Escolha a <b>data</b> (Data Matrícula) e clique em <b>Extrair RGMs</b> — a lista aparece pronta pra copiar.</li>
  </ol>
  <form id="formMatric">
    <label>Planilha (.xlsx)</label>
    <input type="file" name="arquivo" accept=".xlsx,.xlsm">
    <div class="row">
      <div><label>Data da matrícula</label><input type="date" name="data" style="width:170px"></div>
    </div>
    <button type="submit">Extrair RGMs</button>
    <div class="msg msgMatric"></div>
    <div id="saidaMatric"></div>
  </form>
</div>

<div class="card">
  <h2>Consultar matérias em lote → Supabase</h2>
  <ol>
    <li>Cole o cURL do <b>Acadêmico</b> (consultaAcademico.jsf) e a lista de <b>RGMs</b> (um por linha — dá pra puxar da consulta acima).</li>
    <li>Defina o <b>intervalo</b> entre alunos (segundos) pra não sobrecarregar o SIAA.</li>
    <li>Preencha o <b>Supabase</b> (URL do projeto + chave <b>service_role</b>) e clique em <b>Iniciar</b>. Grava na tabela <code>materias_alunos</code>.</li>
  </ol>
  <form id="formLote">
    <label>cURL (Acadêmico / consultaAcademico.jsf)</label>
    <textarea name="curl" placeholder="curl '.../wacdcon18/consultaAcademico.jsf' -b 'JSESSIONID=...'"></textarea>
    <label>RGMs (um por linha) <button type="button" id="puxarRgms" style="margin:0 0 0 8px;padding:3px 8px;font-size:12px;background:#64748b">Usar RGMs da consulta acima</button></label>
    <textarea name="rgms" id="loteRgms" placeholder="48131831&#10;48061867&#10;..."></textarea>
    <div class="row">
      <div><label>Empresa</label><input type="text" name="empresa" value="12" style="width:90px"></div>
      <div><label>Intervalo (s)</label><input type="text" name="delay" value="3" style="width:90px"></div>
    </div>
    <label>Supabase — URL do projeto</label>
    <input type="text" name="supabase_url" id="supaUrl" placeholder="https://xxxx.supabase.co" style="width:100%;box-sizing:border-box">
    <label>Supabase — chave (service_role) <span id="keyInfo" style="font-weight:400;color:#64748b"></span></label>
    <input type="password" name="supabase_key" id="supaKey" placeholder="cole a chave service_role" style="width:100%;box-sizing:border-box">
    <div style="margin-top:14px">
      <button type="submit" id="loteBtn">Iniciar</button>
      <button type="button" id="loteCancel" style="background:#dc2626;display:none">Cancelar</button>
    </div>
    <div class="msg msgLote"></div>
    <div id="loteProg" style="display:none;margin-top:12px">
      <div style="background:#e2e8f0;border-radius:8px;height:14px;overflow:hidden">
        <div id="loteBar" style="height:100%;width:0;background:#2563eb;transition:width .3s"></div>
      </div>
      <div id="loteInfo" style="margin-top:8px;font-size:13px;color:#475569"></div>
      <div id="loteErros" style="margin-top:6px;font-size:12px;color:#dc2626"></div>
    </div>
  </form>
</div>

<script>
  // --- lote RGMs -> Supabase ---
  (function(){
    const fl=document.getElementById('formLote');
    const btn=document.getElementById('loteBtn'), cancel=document.getElementById('loteCancel');
    const msg=fl.querySelector('.msgLote'), prog=document.getElementById('loteProg');
    const bar=document.getElementById('loteBar'), info=document.getElementById('loteInfo'), errosDiv=document.getElementById('loteErros');
    let timer=null;
    fetch('/config').then(r=>r.json()).then(c=>{
      if(c.supabase_url) document.getElementById('supaUrl').value=c.supabase_url;
      if(c.tem_key){ document.getElementById('supaKey').placeholder='(chave salva — deixe em branco pra reutilizar)'; document.getElementById('keyInfo').textContent='— já tem uma chave salva'; }
    }).catch(()=>{});
    document.getElementById('puxarRgms').addEventListener('click',()=>{
      const src=document.getElementById('rgmsOut');
      if(src && src.value.trim()){ document.getElementById('loteRgms').value=src.value; }
      else { msg.className='msg err'; msg.textContent='Extraia os RGMs na consulta acima primeiro.'; }
    });
    function render(s){
      prog.style.display='block';
      const pct=s.total?Math.round(100*s.feitos/s.total):0;
      bar.style.width=pct+'%';
      info.innerHTML='<b>'+s.feitos+'/'+s.total+'</b> alunos · <b>'+s.salvos+'</b> matérias gravadas'
        + (s.rgm_atual?(' · processando RGM '+s.rgm_atual):'')
        + (s.sem_materias&&s.sem_materias.length?(' · '+s.sem_materias.length+' sem matérias'):'');
      if(s.erros&&s.erros.length){ errosDiv.textContent=s.erros.length+' erro(s): '+s.erros.slice(0,5).map(e=>e.rgm+' ('+e.erro+')').join('; ')+(s.erros.length>5?'…':''); }
      else { errosDiv.textContent=''; }
    }
    function poll(){
      fetch('/lote/status').then(r=>r.json()).then(s=>{
        render(s);
        if(!s.running){
          clearInterval(timer); timer=null;
          btn.disabled=false; cancel.style.display='none';
          msg.style.color = s.mensagem&&s.mensagem.indexOf('expirada')>=0 ? '#dc2626' : '#16a34a';
          msg.className='msg'; msg.textContent=(s.mensagem||'Concluído.')+' ('+s.salvos+' matérias, '+s.feitos+'/'+s.total+' alunos)';
        }
      }).catch(()=>{});
    }
    fl.addEventListener('submit', async(e)=>{
      e.preventDefault();
      btn.disabled=true; errosDiv.textContent='';
      msg.className='msg'; msg.style.color='#475569'; msg.textContent='Iniciando…';
      try{
        const res=await fetch('/lote/iniciar',{method:'POST',body:new FormData(fl),headers:{'X-Requested-With':'fetch'}});
        const j=await res.json();
        if(j.error){ msg.className='msg err'; msg.textContent=j.error; btn.disabled=false; return; }
        msg.textContent='Rodando… '+j.total+' RGM(s). Pode deixar em segundo plano.';
        cancel.style.display='inline-block';
        prog.style.display='block'; bar.style.width='0%';
        timer=setInterval(poll,1500); poll();
      }catch(err){ msg.className='msg err'; msg.textContent='Não foi possível falar com o app.'; btn.disabled=false; }
    });
    cancel.addEventListener('click',()=>{ fetch('/lote/cancelar',{method:'POST'}); cancel.disabled=true; setTimeout(()=>cancel.disabled=false,1000); });
  })();
</script>

<script>
  const fmm=document.getElementById('formMatric');
  fmm.addEventListener('submit', async(e)=>{
    e.preventDefault();
    const b=fmm.querySelector('button'), m=fmm.querySelector('.msgMatric'), out=document.getElementById('saidaMatric');
    const txt=b.textContent; b.disabled=true; out.innerHTML='';
    m.className='msg'; m.style.color='#475569'; m.textContent='Processando a planilha… (pode levar alguns segundos)';
    try{
      const res=await fetch('/matriculados',{method:'POST',body:new FormData(fmm),headers:{'X-Requested-With':'fetch'}});
      const j=await res.json();
      if(j.error){ m.className='msg err'; m.textContent=j.error; }
      else{
        m.style.color='#16a34a'; m.textContent=j.rgms.length+' RGM(s) distintos em '+j.data+' (linhas encontradas: '+j.total+').';
        out.innerHTML='<label>RGMs (um por linha)</label>'+
          '<textarea id="rgmsOut" readonly style="height:220px">'+j.rgms.join('\\n')+'</textarea>'+
          '<button type="button" id="copiarBtn" style="background:#0f766e">Copiar RGMs</button>'+
          '<span id="copOk" style="margin-left:10px;color:#16a34a;font-weight:600"></span>';
        document.getElementById('copiarBtn').addEventListener('click',async()=>{
          const t=document.getElementById('rgmsOut'); t.select();
          try{ await navigator.clipboard.writeText(t.value); }catch(_){ document.execCommand('copy'); }
          document.getElementById('copOk').textContent='Copiado!';
        });
      }
    }catch(err){ m.className='msg err'; m.textContent='Não foi possível falar com o app. A janela preta (ConsultaSIAA) está aberta?'; }
    finally{ b.disabled=false; b.textContent=txt; }
  });
</script>

<script>
  function esc(s){return (s||'').replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));}
  const fm=document.getElementById('formMaterias');
  fm.addEventListener('submit', async(e)=>{
    e.preventDefault();
    const b=fm.querySelector('button'), m=fm.querySelector('.msgMat'), tb=document.getElementById('tabelaMat');
    const txt=b.textContent; b.disabled=true; tb.innerHTML='';
    m.className='msg'; m.style.color='#475569'; m.textContent='Buscando matérias…';
    try{
      const res=await fetch('/materias',{method:'POST',body:new FormData(fm),headers:{'X-Requested-With':'fetch'}});
      const j=await res.json();
      if(j.error){ m.className='msg err'; m.textContent=j.error; }
      else{
        m.style.color='#16a34a'; m.textContent=j.aluno+' — '+j.materias.length+' matéria(s).';
        let h='<table class="mat"><thead><tr><th>Sigla</th><th>Disciplina</th><th>Resultado</th></tr></thead><tbody>';
        for(const x of j.materias){ h+='<tr><td>'+esc(x.sigla)+'</td><td>'+esc(x.nome)+'</td><td>'+esc(x.resultado)+'</td></tr>'; }
        tb.innerHTML=h+'</tbody></table>';
      }
    }catch(err){ m.className='msg err'; m.textContent='Não foi possível falar com o app. A janela preta (ConsultaSIAA) está aberta?'; }
    finally{ b.disabled=false; b.textContent=txt; }
  });
</script>
</body></html>"""


@app.route("/")
def index():
    return render_template_string(PAGE)


@app.route("/materias", methods=["POST"])
def rota_materias():
    try:
        cookie = extrair_cookie(request.form.get("curl", ""))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    rgm = (request.form.get("rgm") or "").strip()
    empresa = (request.form.get("empresa") or "12").strip()
    try:
        dados = buscar_materias(cookie, rgm, empresa)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except SessaoExpirada as exc:
        return jsonify({"error": f"Sessão expirada — pegue o cURL do Acadêmico de novo. ({exc})"}), 409
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"Falha: {exc}"}), 500
    if not dados["materias"]:
        return jsonify({"error": "Nenhuma matéria encontrada (confira o RGM e a empresa)."}), 200
    return jsonify(dados)


@app.route("/matriculados", methods=["POST"])
def rota_matriculados():
    f = request.files.get("arquivo")
    if not f or not f.filename:
        return jsonify({"error": "Selecione a planilha (.xlsx)."}), 400
    data_alvo = (request.form.get("data") or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", data_alvo):
        return jsonify({"error": "Escolha uma data válida."}), 400
    try:
        dados = extrair_rgms_matriculados(io.BytesIO(f.read()), data_alvo)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:  # noqa: BLE001
        return jsonify({"error": f"Falha ao ler a planilha: {exc}"}), 500
    if not dados["rgms"]:
        return jsonify({"error": f"Nenhum RGM com NOVA MATRICULA de Graduação em {data_alvo}."}), 200
    return jsonify(dados)


@app.route("/config")
def rota_config():
    cfg = _load_config()
    return jsonify({"supabase_url": cfg.get("supabase_url", ""),
                    "tem_key": bool(cfg.get("supabase_key"))})


@app.route("/lote/iniciar", methods=["POST"])
def rota_lote_iniciar():
    with JOB_LOCK:
        if JOB["running"]:
            return jsonify({"error": "Já existe um lote em andamento."}), 409
    try:
        cookie = extrair_cookie(request.form.get("curl", ""))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    rgms = [re.sub(r"\D", "", x) for x in re.split(r"[\s,;]+", request.form.get("rgms", ""))]
    rgms = list(dict.fromkeys(x for x in rgms if x))
    if not rgms:
        return jsonify({"error": "Cole ao menos um RGM."}), 400
    empresa = (request.form.get("empresa") or "12").strip()
    try:
        delay = float((request.form.get("delay") or "3").replace(",", "."))
    except ValueError:
        delay = 3.0
    delay = max(0.0, min(delay, 60.0))
    url = (request.form.get("supabase_url") or "").strip()
    key = (request.form.get("supabase_key") or "").strip()
    if not key:
        key = _load_config().get("supabase_key", "")
    if not url or not key:
        return jsonify({"error": "Informe a URL e a chave (service_role) do Supabase."}), 400
    _save_config({"supabase_url": url, "supabase_key": key})
    with JOB_LOCK:
        JOB.update({"running": True, "total": len(rgms), "feitos": 0, "salvos": 0,
                    "rgm_atual": "", "erros": [], "sem_materias": [], "mensagem": "",
                    "cancelar": False, "inicio": datetime.now().strftime("%H:%M:%S"),
                    "fim": None})
    threading.Thread(target=_worker_lote,
                     args=(cookie, rgms, empresa, delay, url, key), daemon=True).start()
    return jsonify({"ok": True, "total": len(rgms)})


@app.route("/lote/status")
def rota_lote_status():
    with JOB_LOCK:
        return jsonify(dict(JOB))


@app.route("/lote/cancelar", methods=["POST"])
def rota_lote_cancelar():
    with JOB_LOCK:
        JOB["cancelar"] = True
    return jsonify({"ok": True})


# ============================================================ inicialização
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
    _porta_pronta()
    url = f"http://127.0.0.1:{PORT}"
    chrome = _achar_chrome()
    if chrome:
        try:
            subprocess.Popen([chrome, url])
            return
        except Exception:  # noqa: BLE001
            pass
    webbrowser.open(url)


def _servir():
    try:
        from waitress import serve
    except Exception:  # noqa: BLE001
        app.run(host="127.0.0.1", port=PORT, debug=False, threaded=True)
        return
    serve(app, host="127.0.0.1", port=PORT, threads=8,
          channel_timeout=1800, cleanup_interval=60, ident="ConsultaSIAA")


if __name__ == "__main__":
    print(f"Consultas SIAA — abra http://127.0.0.1:{PORT}")
    threading.Timer(0.2, _abrir_navegador).start()
    _servir()
