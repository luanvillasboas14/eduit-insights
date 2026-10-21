"""
Coletor de relatórios do SIAA (módulo financeiro / wtesger01).

Reproduz o feed XML (DHTMLX) que popula o grid na tela — o mesmo que o SIAA
bloqueia por IP no download em Excel, mas que responde normalmente via XHR.

Relatório atual: "Posição de Matrícula de Veteranos", Tipo 1
(Matrícula paga e não efetivada) -> XMLgridRel1.jsp

Sessão: usa os cookies do módulo FINANCEIRO (mesmos do painel). Lê via
SIAA_SESSION_URL (servidor de sessão) com fallback para cookies/financeiro.txt.

Uso:
    python relatorios_siaa.py --polos 3135
    python relatorios_siaa.py --polos 3135,3140,3200 --ano 2026/2 --out veteranos.xlsx
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.env_loader import load_project_env  # noqa: E402

load_project_env()

from src.siaa_http_client import _load_cookie_header  # noqa: E402

FIN_REL_BASE = "https://siaa.cruzeirodosul.edu.br/siaa_financeiro/secure/fin/wtesger01"
XML_GRID = FIN_REL_BASE + "/XML/XMLgridRel1.jsp"
COMBO_POLO = FIN_REL_BASE + "/XML/XMLcomboPolo.jsp"

HEADERS = {
    "Accept": "*/*",
    "Accept-Language": "pt-BR,pt;q=0.9,en;q=0.8",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Referer": FIN_REL_BASE + "/index.jsp",
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/147.0.0.0 Safari/537.36 Edg/147.0.0.0"),
    "X-Requested-With": "XMLHttpRequest",
    "sec-ch-ua": '"Microsoft Edge";v="147", "Not.A/Brand";v="8", "Chromium";v="147"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
}


class SessaoExpirada(RuntimeError):
    """Cookie financeiro morto — precisa re-semear no servidor de sessão."""


def _parse_grid_xml(xml_bytes: bytes) -> tuple[list[tuple[str, str]], list[dict[str, str]]]:
    """Retorna (colunas [(id,label)], linhas [{col_id: valor}])."""
    text = xml_bytes.decode("iso-8859-1", errors="replace")
    root = ET.fromstring(text)

    colunas: list[tuple[str, str]] = []
    head = root.find("head")
    if head is not None:
        for col in head.findall("column"):
            cid = col.get("id") or f"col{len(colunas)}"
            label = (col.text or "").strip()
            colunas.append((cid, label))

    linhas: list[dict[str, str]] = []
    for row in root.findall("row"):
        cells = row.findall("cell")
        registro: dict[str, str] = {}
        for i, cell in enumerate(cells):
            cid = colunas[i][0] if i < len(colunas) else f"col{i}"
            registro[cid] = (cell.text or "").strip()
        if registro:
            linhas.append(registro)
    return colunas, linhas


def listar_polos(cookie: str, cod_empr: str) -> list[tuple[str, str]]:
    """Retorna [(idPolo, nome)] a partir do combo XMLcomboPolo.jsp."""
    resp = requests.get(
        COMBO_POLO,
        params={"codEmpr": cod_empr},
        headers={**HEADERS, "Cookie": cookie},
        timeout=30,
        allow_redirects=False,
    )
    if resp.status_code in (301, 302, 303, 307, 308) or "access_denied" in (resp.headers.get("Location") or ""):
        raise SessaoExpirada(
            f"Sessão financeiro expirada (HTTP {resp.status_code}). Re-semeie o cookie financeiro."
        )
    if resp.status_code != 200:
        raise RuntimeError(f"XMLcomboPolo.jsp retornou {resp.status_code}")
    text = resp.content.decode("iso-8859-1", errors="replace")
    pares = re.findall(r'<option\s+value="(\d+)"[^>]*>\s*(.*?)\s*</option>', text, re.DOTALL)
    return [(pid, re.sub(r"\s+", " ", nome).strip()) for pid, nome in pares]


def baixar_relatorio(
    *,
    cookie: str,
    ano_leti: str,
    cod_empr: str,
    desc_empr: str,
    id_polo: str,
    cod_curso: str = "0",
) -> tuple[list[tuple[str, str]], list[dict[str, str]]]:
    params = {
        "anoLeti": ano_leti,
        "descEmpr": desc_empr,
        "codEmpr": cod_empr,
        "idPolo": id_polo,
        "codCurso": cod_curso,
    }
    resp = requests.get(
        XML_GRID,
        params=params,
        headers={**HEADERS, "Cookie": cookie},
        timeout=90,
        allow_redirects=False,
    )
    if resp.status_code in (301, 302, 303, 307, 308) or "access_denied" in (resp.headers.get("Location") or ""):
        raise SessaoExpirada(
            f"Sessão financeiro expirada (HTTP {resp.status_code}). Re-semeie o cookie financeiro."
        )
    if resp.status_code != 200:
        raise RuntimeError(f"XMLgridRel1.jsp retornou {resp.status_code}")
    return _parse_grid_xml(resp.content)


ROTULOS = {
    "polo": "Polo (idPolo)",
    "polo_nome": "Polo",
    "campus": "Campus",
    "rgm": "RGM",
    "nome": "Nome",
    "fonere": "Fone Residencial",
    "fonecom": "Fone Comercial",
    "fonecel": "Fone Celular",
    "email": "Email",
    "curso": "Curso",
    "serie": "Série",
    "qtddoc": "Qtd. Documentos",
    "dtpag": "Data Pagamento",
    "valorpgto": "Valor Pago",
    "valortit": "Valor Título",
    "ende": "Endereço",
    "cidade": "Cidade",
    "estado": "Estado",
    "cep": "CEP",
}


def salvar_excel(colunas: list[tuple[str, str]], linhas: list[dict[str, str]], path: Path) -> None:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Relatorio"

    col_ids = [cid for cid, _ in colunas]
    prefixo = [c for c in ("polo", "polo_nome") if c not in col_ids]
    col_ids = prefixo + col_ids
    labels = [ROTULOS.get(cid, cid) for cid in col_ids]
    ws.append(labels)
    for reg in linhas:
        ws.append([reg.get(cid, "") for cid in col_ids])

    for i, _ in enumerate(col_ids, start=1):
        ws.column_dimensions[ws.cell(row=1, column=i).column_letter].width = 22
    wb.save(path)


def main() -> int:
    ap = argparse.ArgumentParser(description="Coletor de relatórios SIAA (Posição de Matrícula de Veteranos)")
    ap.add_argument("--polos", help="idPolo(s) separados por vírgula, ex.: 3135,3140")
    ap.add_argument("--todos", action="store_true", help="Descobre e varre TODOS os polos da empresa")
    ap.add_argument("--ano", default="2026/2", help="anoLeti (padrão 2026/2)")
    ap.add_argument("--empresa", default="12", help="codEmpr (padrão 12)")
    ap.add_argument("--desc-empresa", default="GRADUAÇÃO EAD (CSED)", help="descEmpr")
    ap.add_argument("--curso", default="0", help="codCurso (0 = geral)")
    ap.add_argument("--out", default="relatorio_veteranos.xlsx", help="arquivo .xlsx de saída")
    args = ap.parse_args()

    cookie = _load_cookie_header(module="financeiro")
    if "JSESSIONID" not in cookie:
        print("[ERRO] Cookie financeiro não encontrado (defina SIAA_SESSION_URL/TOKEN ou cookies/financeiro.txt).",
              file=sys.stderr)
        return 1

    nomes_polo: dict[str, str] = {}
    if args.todos:
        try:
            pares = listar_polos(cookie, args.empresa)
        except SessaoExpirada as exc:
            print(f"[ERRO] {exc}", file=sys.stderr)
            return 2
        nomes_polo = {pid: nome for pid, nome in pares}
        polos = [pid for pid, _ in pares]
        print(f"[OK] {len(polos)} polos descobertos na empresa {args.empresa}")
    elif args.polos:
        polos = [p.strip() for p in args.polos.split(",") if p.strip()]
    else:
        print("[ERRO] Informe --polos <ids> ou --todos.", file=sys.stderr)
        return 1

    todas_linhas: list[dict[str, str]] = []
    colunas: list[tuple[str, str]] = []

    for polo in polos:
        try:
            cols, linhas = baixar_relatorio(
                cookie=cookie,
                ano_leti=args.ano,
                cod_empr=args.empresa,
                desc_empr=args.desc_empresa,
                id_polo=polo,
                cod_curso=args.curso,
            )
        except SessaoExpirada as exc:
            print(f"[ERRO] {exc}", file=sys.stderr)
            return 2
        if cols:
            colunas = cols
        for reg in linhas:
            reg["polo"] = polo
            reg["polo_nome"] = nomes_polo.get(polo, "")
        todas_linhas.extend(linhas)
        print(f"[OK] Polo {polo} {nomes_polo.get(polo, '')}: {len(linhas)} linha(s)")

    if not colunas:
        print("[AVISO] Nenhuma coluna/linha retornada.", file=sys.stderr)
        return 3

    out_path = Path(args.out)
    salvar_excel(colunas, todas_linhas, out_path)
    print(f"[OK] {len(todas_linhas)} linha(s) salvas em {out_path.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
