"""Demo isolada do Eduit Insights — Flask standalone, sem banco local do painel.

Rodar via ponto de entrada único:
    python run.py --serve
    python run.py --rgm 47546751 --from-siaa-http --debug
"""
from __future__ import annotations

import sys
from pathlib import Path as _Path

# Garante que a raiz do projeto está no sys.path
if str(_Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(_Path(__file__).resolve().parents[1]))

import json
import logging
import os
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

import requests
from flask import Flask, jsonify, render_template_string, request

from src.env_loader import get_project_root, load_project_env
from src import session_store
from src.parser import (
    fetch_latest_captura,
    parse_captura_payload,
    persist_parsed_to_supabase,
    process_captura_file,
    process_siaa_http_rgm,
)

load_project_env()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
log = logging.getLogger("eduit_insights")

_PROJECT_ROOT = get_project_root()


def _get_supabase_url() -> str:
    return (os.environ.get("SUPABASE_URL", "") or "").rstrip("/")


def _get_supabase_key() -> str:
    return os.environ.get("SUPABASE_KEY", "") or ""


CAPTURAS_DIR = _PROJECT_ROOT / "capturas_siaa"
ONLINE_REQUEST_FILE = _PROJECT_ROOT / "data" / "eduit_insights_online_request.json"
SIAA_COOKIES_BASE = _PROJECT_ROOT / "cookies"
SIAA_COOKIE_FILES = {
    "academico": SIAA_COOKIES_BASE / "academico.txt",
    "financeiro": SIAA_COOKIES_BASE / "financeiro.txt",
}

app = Flask(__name__)

# ---------------------------------------------------------------------------
# Supabase REST
# ---------------------------------------------------------------------------

def _supabase_headers() -> dict[str, str]:
    key = _get_supabase_key()
    return {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
    }


def _supabase_configured() -> bool:
    return bool(_get_supabase_url() and _get_supabase_key())


def _supabase_get(table: str, params: list[tuple[str, str]]) -> tuple[list[dict], Optional[str]]:
    if not _supabase_configured():
        return [], "SUPABASE_URL e SUPABASE_KEY não configurados."

    url = f"{_get_supabase_url()}/rest/v1/{table}"
    try:
        resp = requests.get(url, headers=_supabase_headers(), params=params, timeout=20)
    except requests.RequestException as exc:
        return [], f"Erro de rede ao consultar Supabase: {exc}"

    if resp.status_code >= 300:
        body = (resp.text or "")[:400]
        return [], f"Supabase retornou {resp.status_code}: {body}"

    data = resp.json()
    return (data if isinstance(data, list) else []), None


def _normalize_rgm(value: str) -> str:
    return re.sub(r"\D", "", (value or "").strip())


def _captura_file_path(rgm: str) -> Path:
    rgm_norm = _normalize_rgm(rgm)
    if not rgm_norm:
        raise ValueError("RGM inválido")
    return CAPTURAS_DIR / f"{rgm_norm}.json"


def _save_captura_payload(payload: dict) -> Path:
    rgm = _normalize_rgm(str(payload.get("rgm", "")))
    if not rgm:
        raise ValueError("Campo rgm é obrigatório")

    payload = {**payload, "rgm": rgm}
    CAPTURAS_DIR.mkdir(parents=True, exist_ok=True)
    path = _captura_file_path(rgm)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _public_base_url() -> str:
    base = (os.environ.get("EDUIT_INSIGHTS_PUBLIC_URL", "") or "").rstrip("/")
    if base:
        return base
    return request.host_url.rstrip("/")


def _capture_api_url() -> str:
    return f"{_public_base_url()}/api/capturar-aluno"


def _page_context(**extra: Any) -> dict[str, Any]:
    base = _public_base_url()
    return {
        "capture_api_url": f"{base}/api/capturar-aluno",
        "api_base_url": base,
        **extra,
    }


def _corsify(response):
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    return response


def _check_api_auth():
    """Se EDUIT_API_TOKEN estiver definido, exige Authorization: Bearer <token> ou ?token=.

    Retorna None se autorizado (ou se a auth estiver desligada), ou uma resposta
    401 já corsificada caso o token não bata.
    """
    expected = os.environ.get("EDUIT_API_TOKEN", "").strip()
    if not expected:
        return None  # auth desligada quando o token não está configurado
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        token = auth[7:].strip()
    else:
        token = (request.args.get("token") or "").strip()
    if token == expected:
        return None
    resp = _corsify(jsonify({"ok": False, "error": "nao autorizado"}))
    resp.status_code = 401
    return resp


def _load_online_request() -> Optional[dict]:
    if not ONLINE_REQUEST_FILE.exists():
        return None
    try:
        data = json.loads(ONLINE_REQUEST_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def _save_online_request(data: dict) -> None:
    ONLINE_REQUEST_FILE.parent.mkdir(parents=True, exist_ok=True)
    ONLINE_REQUEST_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _set_online_request(rgm: str, status: str) -> dict:
    now = datetime.now().isoformat(timespec="seconds")
    payload = {
        "rgm": _normalize_rgm(rgm),
        "status": status,
        "requested_at": now,
    }
    if status == "completed":
        existing = _load_online_request() or {}
        payload["requested_at"] = existing.get("requested_at", now)
        payload["completed_at"] = now
    _save_online_request(payload)
    return payload


def _process_and_save_supabase(payload: dict) -> dict[str, Any]:
    """Parseia captura bruta e persiste no Supabase."""
    if not _supabase_configured():
        raise RuntimeError("SUPABASE_URL e SUPABASE_KEY não configurados")

    parsed = parse_captura_payload(payload)
    for line in parsed.logs:
        log.info("[parser] %s", line)
    supa = persist_parsed_to_supabase(parsed)
    log.info(
        "[parser] Supabase OK captura_id=%s rgm=%s docs=%s titulos=%s",
        supa["captura_id"],
        supa["rgm"],
        supa["documentos"],
        supa["titulos"],
    )
    return {
        "parsed": {
            "rgm": parsed.rgm,
            "documentos_count": len(parsed.documentos),
            "titulos_count": len(parsed.titulos),
            "nome": parsed.captura.get("nome"),
            "logs": parsed.logs,
        },
        "supabase": supa,
    }


def _try_process_saved_captura(payload: dict) -> Optional[dict[str, Any]]:
    if not _supabase_configured():
        log.warning("[parser] Supabase não configurado — captura salva só em disco")
        return None
    try:
        return _process_and_save_supabase(payload)
    except Exception as exc:
        log.exception("[parser] Falha ao processar captura: %s", exc)
        return {"error": str(exc)}


def _fetch_latest_captura(rgm: str) -> tuple[Optional[dict], Optional[str]]:
    rgm_norm = _normalize_rgm(rgm)
    if not rgm_norm:
        return None, "Informe um RGM válido."

    for order_col in ("created_at.desc", "capturado_em.desc", "id.desc"):
        rows, err = _supabase_get(
            "siaa_capturas",
            [
                ("select", "*"),
                ("rgm", f"eq.{rgm_norm}"),
                ("order", order_col),
                ("limit", "1"),
            ],
        )
        if err:
            return None, err
        if rows:
            return rows[0], None

    return None, None


def _fetch_documentos(captura_id: Any) -> tuple[list[dict], Optional[str]]:
    return _supabase_get(
        "siaa_documentos",
        [
            ("select", "*"),
            ("captura_id", f"eq.{captura_id}"),
            ("order", "id.asc"),
        ],
    )


def _fetch_titulos(captura_id: Any) -> tuple[list[dict], Optional[str]]:
    return _supabase_get(
        "siaa_titulos_financeiros",
        [
            ("select", "*"),
            ("captura_id", f"eq.{captura_id}"),
            ("order", "id.asc"),
        ],
    )


# ---------------------------------------------------------------------------
# Insights
# ---------------------------------------------------------------------------

def _pick(row: dict, *keys: str, default: str = "") -> str:
    for key in keys:
        val = row.get(key)
        if val is not None and str(val).strip() != "":
            return str(val).strip()
    return default


def _norm_situacao(value: str) -> str:
    return (value or "").strip().casefold()


def _parse_date(value: Any) -> Optional[date]:
    if not value:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    text = str(value).strip()
    # Tenta formatos sem fatiamento — o fatiamento anterior quebrava datas BR (dd/mm/yyyy)
    # pois text[:8] produzia "25/05/20" que Python 3.13+ rejeita para %d/%m/%Y.
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
    except ValueError:
        return None


def _fmt_money(value: Any) -> str:
    if value is None:
        return "—"
    try:
        f = float(value)
        # Formata como R$ 1.234,56
        return "R$ {:,.2f}".format(f).replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return "—"


def _to_num(value: Any) -> float:
    """Coage valores numéricos que podem vir como str do Supabase (ex.: '302.11' ou '302,11')."""
    if value is None or value == "":
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip()
    # Formato decimal EN (ex.: "302.11") ou inteiro
    if re.match(r"^\d+(\.\d+)?$", s):
        try:
            return float(s)
        except (ValueError, TypeError):
            return 0.0
    # Formato decimal BR com vírgula (ex.: "302,11")
    if re.match(r"^\d+,\d+$", s):
        try:
            return float(s.replace(",", "."))
        except (ValueError, TypeError):
            return 0.0
    # Fallback genérico
    try:
        return float(s.replace(".", "").replace(",", "."))
    except (ValueError, TypeError):
        return 0.0


def analisar_pagamentos(titulos: list[dict]) -> dict:
    from collections import Counter

    mensalidades = [
        t for t in titulos
        if t.get("categoria") == "pagos"
        and "mensalidade" in (t.get("tipo_titulo") or "").lower()
    ]
    qtd_analisada = len(mensalidades)

    dias: list[int] = []
    for t in mensalidades:
        d = _parse_date(t.get("data_pagamento"))
        if d is not None:
            dias.append(d.day)

    if len(dias) >= 2:
        dia_min = min(dias)
        dia_max = max(dias)
        dia_medio = round(sum(dias) / len(dias))
        amplitude = dia_max - dia_min
        if amplitude <= 3:
            consistencia = "Muito consistente"
        elif amplitude <= 7:
            consistencia = "Consistente"
        else:
            consistencia = "Irregular"
        if consistencia == "Muito consistente" and dia_min == dia_max:
            frase = f"Sempre paga no dia {dia_min}."
        else:
            frase = f"Costuma pagar entre o dia {dia_min} e {dia_max} do mês (média: dia {dia_medio})."
    else:
        dia_min = dia_max = dia_medio = amplitude = None
        consistencia = "Sem dados"
        frase = "Histórico de pagamentos insuficiente para identificar um padrão de dia."

    valores = [_to_num(t.get("valor_pago")) for t in mensalidades if t.get("valor_pago") is not None]
    if valores:
        sorted_v = sorted(valores)
        mid = len(sorted_v) // 2
        valor_tipico: float = (
            sorted_v[mid]
            if len(sorted_v) % 2 == 1
            else (sorted_v[mid - 1] + sorted_v[mid]) / 2
        )
    else:
        valor_tipico = None

    def _strip_code(tp: str) -> str:
        return re.sub(r"^\d+-", "", (tp or "").strip())

    formas = [
        _strip_code(t.get("tipo_pagamento") or "")
        for t in mensalidades
        if (t.get("tipo_pagamento") or "").strip()
    ]
    forma_predominante = Counter(formas).most_common(1)[0][0] if formas else "—"
    if not forma_predominante:
        forma_predominante = "—"

    atrasos_num: list[int] = []
    em_dia = 0
    for t in mensalidades:
        try:
            a = int(t.get("atraso") or 0)
            atrasos_num.append(a)
            if a == 0:
                em_dia += 1
        except (ValueError, TypeError):
            pass

    pct_em_dia = round(100 * em_dia / len(atrasos_num)) if atrasos_num else 0
    atraso_medio = round(sum(atrasos_num) / len(atrasos_num), 1) if atrasos_num else 0.0

    return {
        "frase": frase,
        "consistencia": consistencia,
        "dia_min": dia_min,
        "dia_max": dia_max,
        "dia_medio": dia_medio,
        "amplitude": amplitude,
        "valor_tipico": valor_tipico,
        "forma_predominante": forma_predominante,
        "qtd_analisada": qtd_analisada,
        "pct_em_dia": pct_em_dia,
        "atraso_medio": atraso_medio,
    }


def _is_titulo_vencido(titulo: dict, today: date) -> bool:
    # Títulos vindos da categoria "vencidos" já são vencidos por definição —
    # o endpoint financeiro/vencidos.xhtml só retorna títulos em atraso.
    if titulo.get("categoria") == "vencidos":
        return True

    situacao = _norm_situacao(_pick(titulo, "situacao", "status", "situacao_titulo"))
    if situacao in {"vencido", "inadimplente", "atrasado", "em atraso"}:
        return True
    if situacao in {"pago", "quitado", "baixado", "cancelado"}:
        return False
    if titulo.get("vencido") is True:
        return True

    venc = _parse_date(_pick(titulo, "vencimento", "data_vencimento", "dt_vencimento", "data_venc"))
    if venc and venc < today:
        return True
    return False


def _doc_label(doc: dict) -> str:
    return _pick(doc, "tipo", "nome", "documento", "descricao", default="Documento")


def _situacao_resumo_phrase(situacao: str) -> str:
    sit = (situacao or "não informada").strip().lower()
    if sit in {"em curso", "matriculado", "ativo"}:
        return f"Aluno {sit}"
    return f"Aluno com situação {sit}"


def _build_status_geral(
    recusados: list[dict],
    pendentes: list[dict],
    vencidos: list[dict],
) -> dict[str, str]:
    if recusados or vencidos:
        return {"label": "Crítico", "emoji": "🔴", "tone": "critical"}
    if pendentes:
        return {"label": "Atenção", "emoji": "🟡", "tone": "warning"}
    return {"label": "Regular", "emoji": "🟢", "tone": "ok"}


def _build_resumo_atendimento(
    situacao_acad: str,
    recusados: list[dict],
    pendentes: list[dict],
    vencidos: list[dict],
) -> str:
    sit = _situacao_resumo_phrase(situacao_acad)
    fin = "financeiro em atenção" if vencidos else "financeiro regular"

    if recusados:
        doc = "com documentação recusada que exige ação imediata"
    elif pendentes:
        doc = "com pendência documental que exige ação"
    else:
        doc = "sem pendências críticas identificadas"

    return f"{sit}, {fin}, {doc}."


def _fmt_datetime(value: Any) -> str:
    """Formata ISO datetime para DD/MM/AAAA às HH:MM (fuso local)."""
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        # convert to UTC-3 (Brasilia without DST)
        from datetime import timezone as _tz, timedelta as _td
        brt = _tz(offset=_td(hours=-3))
        dt_local = dt.astimezone(brt)
        return dt_local.strftime("%d/%m/%Y às %H:%M")
    except (ValueError, TypeError):
        raw = str(value)[:16].replace("T", " ")
        return raw


def build_insights(
    captura: Optional[dict],
    documentos: list[dict],
    titulos: list[dict],
) -> dict[str, Any]:
    today = date.today()
    _NA = "Não identificado na consulta atual"

    if not captura:
        return {
            "status_geral": {"label": "Sem dados", "tone": "neutral", "detail": "Nenhuma captura encontrada para este RGM."},
            "risco": {"title": "Risco", "value": "—", "detail": "", "tone": "neutral", "status_label": ""},
            "resumo_atendimento": "Nenhuma captura encontrada para este RGM. Verifique o número ou aguarde nova sincronização.",
            "aluno": {
                "title": "Aluno",
                "value": _NA,
                "fields": [],
                "tone": "neutral",
                "status_label": "",
            },
            "documentacao": {"title": "Documentação", "value": _NA, "detail": "", "tone": "neutral", "status_label": ""},
            "financeiro": {"title": "Financeiro", "value": _NA, "detail": "", "tone": "neutral", "status_label": ""},
            "proxima_acao": {
                "title": "Próxima Melhor Ação",
                "value": "Verificar RGM",
                "detail": "Confira o RGM informado ou aguarde nova captura no SIAA.",
                "tone": "neutral",
                "status_label": "",
            },
            "siaa_online": False,
            "meta": None,
            "financeiro_detalhe": None,
        }

    nome = _pick(captura, "nome", "nome_aluno", "aluno", default="")
    curso = _pick(captura, "curso", "curso_nome", default="")
    situacao_acad = _pick(captura, "situacao_academica", "situacao", "status_academico", default="")
    rgm_txt = _pick(captura, "rgm", default="")
    serie = _pick(captura, "serie", default="")
    periodo = _pick(captura, "periodo", default="")
    fonte = _pick(captura, "fonte", default="")

    created_raw = _pick(captura, "created_at", "capturado_em", default="")
    ultima_consulta = _fmt_datetime(created_raw) or _NA

    # Normalise display values — never show blank, technical null or default strings
    _bad = {"", "none", "null", "nan", "(nome não informado)", "não informada"}
    def _display(v: str) -> str:
        return v.strip() if v and v.strip().lower() not in _bad else _NA

    nome_d = _display(nome)
    curso_d = _display(curso)
    sit_d = _display(situacao_acad)
    rgm_d = rgm_txt if rgm_txt else _NA

    # Build structured aluno fields list
    aluno_fields: list[dict] = [
        {"label": "Nome", "value": nome_d},
        {"label": "RGM", "value": rgm_d},
        {"label": "Curso", "value": curso_d},
        {"label": "Situação acadêmica", "value": sit_d},
    ]
    if serie or periodo:
        aluno_fields.append({"label": "Série / Período", "value": f"{serie or '—'} / {periodo or '—'}"})
    aluno_fields.append({"label": "Última consulta", "value": ultima_consulta})

    # Status pill for aluno card
    sit_lower = (situacao_acad or "").strip().lower()
    if sit_lower in ("em curso", "matriculado", "ativo"):
        aluno_tone = "ok"
    elif sit_lower in ("cancelado", "cancelada", "trancado", "trancada"):
        aluno_tone = "critical"
    else:
        aluno_tone = "neutral"

    recusados = [d for d in documentos if _norm_situacao(_pick(d, "situacao", "status")) == "recusado"]
    pendentes = [d for d in documentos if _norm_situacao(_pick(d, "situacao", "status")) == "pendente"]
    vencidos_lst = [t for t in titulos if t.get("categoria") == "vencidos"]
    avencer_lst  = [t for t in titulos if t.get("categoria") == "a_vencer"]
    pagos_lst    = [t for t in titulos if t.get("categoria") == "pagos"]
    vencidos = vencidos_lst  # alias para compatibilidade com blocos abaixo

    # Documentação card
    if recusados:
        doc_value = "Problema crítico"
        doc_tone = "critical"
        doc_detail = "Recusados: " + ", ".join(_doc_label(d) for d in recusados[:5])
        if len(recusados) > 5:
            doc_detail += f" (+{len(recusados) - 5})"
        doc_label_pill = "Crítico"
    elif pendentes:
        doc_value = "Pendência"
        doc_tone = "warning"
        doc_detail = "Pendentes: " + ", ".join(_doc_label(d) for d in pendentes[:5])
        if len(pendentes) > 5:
            doc_detail += f" (+{len(pendentes) - 5})"
        doc_label_pill = "Atenção"
    elif documentos:
        doc_value = "Regular"
        doc_tone = "ok"
        doc_detail = f"{len(documentos)} documento(s) analisado(s) sem pendências críticas."
        doc_label_pill = "Regular"
    else:
        doc_value = _NA
        doc_tone = "neutral"
        doc_detail = ""
        doc_label_pill = ""

    # Financeiro card
    if vencidos_lst:
        fin_value = "Em atenção"
        fin_tone = "critical"
        fin_detail = (
            f"{len(vencidos_lst)} vencido(s) · "
            f"{len(avencer_lst)} a vencer · "
            f"{len(pagos_lst)} pago(s)"
        )
        fin_label_pill = "Crítico"
    elif titulos:
        fin_value = "Regular"
        fin_tone = "ok"
        fin_detail = (
            f"{len(vencidos_lst)} vencido(s) · "
            f"{len(avencer_lst)} a vencer · "
            f"{len(pagos_lst)} pago(s)"
        )
        fin_label_pill = "Regular"
    else:
        fin_value = "Regular"
        fin_tone = "ok"
        fin_detail = "Nenhum título financeiro vinculado à captura."
        fin_label_pill = "Regular"

    # Risco card
    if recusados or vencidos:
        risco_value = "Alto"
        risco_tone = "critical"
        risco_detail = "Documentação recusada ou títulos vencidos requerem ação imediata."
        risco_pill = "Crítico"
    elif pendentes:
        risco_value = "Moderado"
        risco_tone = "warning"
        risco_detail = "Pendências documentais identificadas. Ação recomendada em breve."
        risco_pill = "Atenção"
    else:
        risco_value = "Baixo"
        risco_tone = "ok"
        risco_detail = "Nenhuma pendência crítica identificada na consulta atual."
        risco_pill = "Regular"

    # Próxima ação
    if recusados:
        prox_value = "Reenvio de documentação"
        prox_detail = "Entrar em contato para orientar o aluno no reenvio do documento recusado."
        prox_tone = "critical"
        prox_pill = "Urgente"
    elif pendentes:
        prox_value = "Envio de documentação"
        prox_detail = "Solicitar envio da documentação pendente para evitar bloqueios futuros."
        prox_tone = "warning"
        prox_pill = "Atenção"
    elif vencidos:
        prox_value = "Regularização financeira"
        prox_detail = "Orientar regularização financeira para evitar impacto na jornada acadêmica."
        prox_tone = "critical"
        prox_pill = "Urgente"
    else:
        prox_value = "Acompanhamento padrão"
        prox_detail = "Aluno sem fricção crítica identificada. Manter acompanhamento de rotina."
        prox_tone = "ok"
        prox_pill = "Padrão"

    status_geral = _build_status_geral(recusados, pendentes, vencidos)
    status_geral["detail"] = _build_resumo_atendimento(situacao_acad, recusados, pendentes, vencidos)
    resumo_atendimento = status_geral["detail"]

    return {
        "status_geral": status_geral,
        "resumo_atendimento": resumo_atendimento,
        "aluno": {
            "title": "Dados do Aluno",
            "fields": aluno_fields,
            "tone": aluno_tone,
            "status_label": sit_d if sit_d != _NA else "",
        },
        "risco": {
            "title": "Risco",
            "value": risco_value,
            "detail": risco_detail,
            "tone": risco_tone,
            "status_label": risco_pill,
        },
        "documentacao": {
            "title": "Documentação",
            "value": doc_value,
            "detail": doc_detail,
            "tone": doc_tone,
            "status_label": doc_label_pill,
        },
        "financeiro": {
            "title": "Financeiro",
            "value": fin_value,
            "detail": fin_detail,
            "tone": fin_tone,
            "status_label": fin_label_pill,
        },
        "proxima_acao": {
            "title": "Próxima Melhor Ação",
            "value": prox_value,
            "detail": prox_detail,
            "tone": prox_tone,
            "status_label": prox_pill,
        },
        "siaa_online": fonte == "siaa_http",
        "meta": {
            "captura_id": captura.get("id"),
            "documentos_count": len(documentos),
            "titulos_count": len(titulos),
            "ultima_consulta": ultima_consulta,
        },
        "financeiro_detalhe": {
            "vencidos": {
                "tem": bool(vencidos_lst),
                "count": len(vencidos_lst),
                "total": sum(_to_num(t.get("total")) for t in vencidos_lst),
                "itens": [
                    {
                        "tipo_titulo": t.get("tipo_titulo", ""),
                        "numero_titulo": t.get("numero_titulo", ""),
                        "vencimento": t.get("vencimento", ""),
                        "atraso": t.get("atraso", ""),
                        "total": t.get("total"),
                    }
                    for t in vencidos_lst
                ],
            },
            "a_vencer": {
                "count": len(avencer_lst),
                "total": sum(_to_num(t.get("total")) for t in avencer_lst),
                "itens": [
                    {
                        "tipo_titulo": t.get("tipo_titulo", ""),
                        "numero_titulo": t.get("numero_titulo", ""),
                        "vencimento": t.get("vencimento", ""),
                        "total": t.get("total"),
                    }
                    for t in avencer_lst
                ],
            },
            "pagos": {
                "count": len(pagos_lst),
                "itens": [
                    {
                        "tipo_titulo": t.get("tipo_titulo", ""),
                        "numero_titulo": t.get("numero_titulo", ""),
                        "data_pagamento": t.get("data_pagamento", ""),
                        "valor_pago": t.get("valor_pago"),
                        "tipo_pagamento": t.get("tipo_pagamento", ""),
                        "atraso": t.get("atraso", ""),
                    }
                    for t in pagos_lst
                ],
                "analise": analisar_pagamentos(titulos),
            },
        },
    }


# ---------------------------------------------------------------------------
# Captura rápida (SIAA → arquivo local)
# ---------------------------------------------------------------------------

def _build_capture_snippet(api_url: str) -> str:
    return f"""(async function eduitInsightsCapturar() {{
  const API = '{api_url}';

  function onlyDigits(v) {{ return String(v || '').replace(/\\D/g, ''); }}

  function collectFrames(doc, parentSrc) {{
    const out = [];
    if (!doc) return out;
    doc.querySelectorAll('iframe').forEach((f, i) => {{
      try {{
        const childDoc = f.contentDocument || (f.contentWindow && f.contentWindow.document);
        const entry = {{
          index: i,
          id: f.id || '',
          name: f.name || '',
          src: f.src || f.getAttribute('src') || '',
          parent_src: parentSrc || '',
          html: childDoc && childDoc.documentElement ? childDoc.documentElement.outerHTML : '',
        }};
        out.push(entry);
        if (childDoc) out.push(...collectFrames(childDoc, entry.src));
      }} catch (e) {{
        out.push({{ index: i, src: f.src || '', erro: String(e) }});
      }}
    }});
    return out;
  }}

  function pickRgm() {{
    const href = location.href;
    const patterns = [/rgm[=\\/](\\d{{6,}})/i, /\\/aluno\\/(\\d{{6,}})/i, /rgm=(\\d{{6,}})/i];
    for (const re of patterns) {{
      const m = href.match(re);
      if (m) return m[1];
    }}
    const candidates = [...document.querySelectorAll('input, [data-rgm], .rgm, #rgm, span, td, strong')]
      .map(el => onlyDigits(el.value || el.textContent || el.getAttribute('data-rgm')))
      .filter(v => v.length >= 6 && v.length <= 12);
    if (candidates.length) return candidates[0];
    const manual = prompt('Informe o RGM do aluno:');
    return onlyDigits(manual);
  }}

  const rgm = pickRgm();
  if (!rgm) {{
    console.error('[Eduit Insights] RGM não encontrado.');
    return;
  }}

  const payload = {{
    rgm,
    url: location.href,
    titulo: document.title,
    html: document.documentElement.outerHTML,
    iframes: collectFrames(document),
    capturado_em: new Date().toISOString(),
    source: 'iframe_export',
  }};

  const resp = await fetch(API, {{
    method: 'POST',
    headers: {{ 'Content-Type': 'application/json' }},
    body: JSON.stringify(payload),
  }});
  const data = await resp.json();
  if (!resp.ok || !data.success) {{
    console.error('[Eduit Insights] Falha na captura:', data);
    return data;
  }}
  console.log('[Eduit Insights] Captura salva:', data);
  return data;
}})();"""


@app.route("/api/capturar-aluno", methods=["POST", "OPTIONS"])
def api_capturar_aluno():
    if request.method == "OPTIONS":
        return _corsify(jsonify({"ok": True}))

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        resp = jsonify({"success": False, "error": "JSON inválido"})
        resp.status_code = 400
        return _corsify(resp)

    rgm = _normalize_rgm(str(payload.get("rgm", "")))
    if not rgm:
        resp = jsonify({"success": False, "error": "Campo rgm é obrigatório"})
        resp.status_code = 400
        return _corsify(resp)

    try:
        path = _save_captura_payload(payload)
    except ValueError as exc:
        resp = jsonify({"success": False, "error": str(exc)})
        resp.status_code = 400
        return _corsify(resp)
    except OSError as exc:
        resp = jsonify({"success": False, "error": f"Falha ao salvar arquivo: {exc}"})
        resp.status_code = 500
        return _corsify(resp)

    rel = path.relative_to(_PROJECT_ROOT).as_posix()
    processed = _try_process_saved_captura(payload)
    resp = jsonify({"success": True, "rgm": rgm, "file": rel, "processed": processed})
    return _corsify(resp)


# ---------------------------------------------------------------------------
# Captura online assistida (SIAA logado + polling)
# ---------------------------------------------------------------------------

def _build_online_capturer_snippet(base_url: str) -> str:
    return f"""(function eduitInsightsCapturadorSIAA() {{
  const BASE = '{base_url}';
  const PENDING_URL = BASE + '/api/captura-online-pendente';
  const RECEBER_URL = BASE + '/api/receber-captura-online';
  const POLL_MS = 4000;

  function onlyDigits(v) {{ return String(v || '').replace(/\\D/g, ''); }}

  function collectFrames(doc, parentSrc) {{
    const out = [];
    if (!doc) return out;
    doc.querySelectorAll('iframe').forEach((f, i) => {{
      try {{
        const childDoc = f.contentDocument || (f.contentWindow && f.contentWindow.document);
        const entry = {{
          index: i,
          id: f.id || '',
          name: f.name || '',
          src: f.src || f.getAttribute('src') || '',
          parent_src: parentSrc || '',
          html: childDoc && childDoc.documentElement ? childDoc.documentElement.outerHTML : '',
        }};
        out.push(entry);
        if (childDoc) out.push(...collectFrames(childDoc, entry.src));
      }} catch (e) {{
        out.push({{ index: i, src: f.src || '', erro: String(e) }});
      }}
    }});
    return out;
  }}

  async function enviarCaptura(rgm) {{
    const payload = {{
      rgm: onlyDigits(rgm),
      url: location.href,
      titulo: document.title,
      html: document.documentElement.outerHTML,
      iframes: collectFrames(document),
      capturado_em: new Date().toISOString(),
      source: 'capturador_siaa',
    }};
    const resp = await fetch(RECEBER_URL, {{
      method: 'POST',
      headers: {{ 'Content-Type': 'application/json' }},
      body: JSON.stringify(payload),
    }});
    const data = await resp.json();
    if (!resp.ok || !data.success) {{
      console.error('[Eduit Insights] Falha ao enviar captura online:', data);
      return data;
    }}
    console.log('[Eduit Insights] Captura online recebida:', data);
    alert('Captura do RGM ' + payload.rgm + ' enviada com sucesso.');
    return data;
  }}

  async function tick() {{
    const resp = await fetch(PENDING_URL);
    const data = await resp.json();
    if (!data.has_pending) return;
    const rgm = onlyDigits(data.rgm);
    if (!rgm) return;
    const ok = confirm(
      '[Eduit Insights] Solicitação pendente para RGM ' + rgm + '.\\n\\n' +
      'Abra/consulte esse aluno no SIAA com os iframes acadêmico e financeiro carregados, ' +
      'depois clique em OK para capturar e enviar.'
    );
    if (!ok) return;
    await enviarCaptura(rgm);
  }}

  console.log('[Eduit Insights] Capturador SIAA ativo. Polling:', PENDING_URL);
  tick();
  return setInterval(tick, POLL_MS);
}})();"""


@app.route("/api/solicitar-captura-online", methods=["POST", "OPTIONS"])
def api_solicitar_captura_online():
    if request.method == "OPTIONS":
        return _corsify(jsonify({"ok": True}))

    body = request.get_json(silent=True) or {}
    rgm = _normalize_rgm(str(body.get("rgm", "")))
    if not rgm:
        resp = jsonify({"success": False, "error": "Campo rgm é obrigatório"})
        resp.status_code = 400
        return _corsify(resp)

    req = _set_online_request(rgm, "pending")
    resp = jsonify({"success": True, "rgm": req["rgm"], "status": "pending"})
    return _corsify(resp)


@app.route("/api/captura-online-pendente", methods=["GET", "OPTIONS"])
def api_captura_online_pendente():
    if request.method == "OPTIONS":
        return _corsify(jsonify({"ok": True}))

    req = _load_online_request()
    if req and req.get("status") == "pending" and req.get("rgm"):
        resp = jsonify({"has_pending": True, "rgm": req["rgm"], "status": "pending"})
    else:
        resp = jsonify({"has_pending": False})
    return _corsify(resp)


@app.route("/api/receber-captura-online", methods=["POST", "OPTIONS"])
def api_receber_captura_online():
    if request.method == "OPTIONS":
        return _corsify(jsonify({"ok": True}))

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        resp = jsonify({"success": False, "error": "JSON inválido"})
        resp.status_code = 400
        return _corsify(resp)

    rgm = _normalize_rgm(str(payload.get("rgm", "")))
    if not rgm:
        resp = jsonify({"success": False, "error": "Campo rgm é obrigatório"})
        resp.status_code = 400
        return _corsify(resp)

    pending = _load_online_request()
    if pending and pending.get("status") == "pending":
        pending_rgm = _normalize_rgm(str(pending.get("rgm", "")))
        if pending_rgm and pending_rgm != rgm:
            resp = jsonify({
                "success": False,
                "error": f"RGM recebido ({rgm}) difere da solicitação pendente ({pending_rgm})",
            })
            resp.status_code = 409
            return _corsify(resp)

    try:
        saved_payload = {**payload, "rgm": rgm, "source": "captura_online"}
        path = _save_captura_payload(saved_payload)
        _set_online_request(rgm, "completed")
        processed = _try_process_saved_captura(saved_payload)
    except ValueError as exc:
        resp = jsonify({"success": False, "error": str(exc)})
        resp.status_code = 400
        return _corsify(resp)
    except OSError as exc:
        resp = jsonify({"success": False, "error": f"Falha ao salvar arquivo: {exc}"})
        resp.status_code = 500
        return _corsify(resp)

    resp = jsonify({
        "success": True,
        "rgm": rgm,
        "file": path.relative_to(_PROJECT_ROOT).as_posix(),
        "processed": processed,
    })
    return _corsify(resp)


@app.route("/api/processar-captura", methods=["POST", "OPTIONS"])
def api_processar_captura():
    if request.method == "OPTIONS":
        return _corsify(jsonify({"ok": True}))

    body = request.get_json(silent=True) or {}
    rgm = _normalize_rgm(str(body.get("rgm", "")))
    if not rgm:
        resp = jsonify({"success": False, "error": "Campo rgm é obrigatório"})
        resp.status_code = 400
        return _corsify(resp)

    path = _captura_file_path(rgm)
    if not path.exists():
        resp = jsonify({"success": False, "error": f"Arquivo não encontrado: {path.name}"})
        resp.status_code = 404
        return _corsify(resp)

    try:
        result = process_captura_file(path, save_supabase=True)
    except Exception as exc:
        log.exception("[parser] Erro ao processar %s", path)
        resp = jsonify({"success": False, "error": str(exc)})
        resp.status_code = 500
        return _corsify(resp)

    resp = jsonify({"success": True, **result})
    return _corsify(resp)


# ---------------------------------------------------------------------------
# UI
# ---------------------------------------------------------------------------

PAGE_HTML = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>Eduit Insights</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link href="https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700;800&display=swap" rel="stylesheet">
  <style>
    :root {
      --bg-main: #0b1623;
      --bg-card: #122033;
      --bg-elevated: #1a2942;
      --text-primary: #e6edf6;
      --text-muted: #8ba3c0;
      --border: rgba(76, 112, 154, 0.30);
      --accent: #22d3ee;
      --accent-dim: rgba(34, 211, 238, 0.12);
      --ok: #34d399;
      --ok-dim: rgba(52, 211, 153, 0.12);
      --warn: #fbbf24;
      --warn-dim: rgba(251, 191, 36, 0.12);
      --crit: #f87171;
      --crit-dim: rgba(248, 113, 113, 0.12);
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: 'Manrope', system-ui, sans-serif;
      background: var(--bg-main);
      color: var(--text-primary);
      min-height: 100vh;
      line-height: 1.5;
    }
    .wrap { max-width: 1100px; margin: 0 auto; padding: 2.5rem 1.25rem 3rem; }

    /* ── Header ────────────────────────────────── */
    .page-header { margin-bottom: 1.75rem; }
    .siaa-tag {
      display: inline-flex; align-items: center; gap: .45rem;
      font-size: .72rem; font-weight: 700; letter-spacing: .07em;
      text-transform: uppercase;
      color: var(--ok); background: var(--ok-dim);
      border: 1px solid rgba(52, 211, 153, .28);
      padding: .32rem .65rem; border-radius: 999px; margin-bottom: .65rem;
    }
    .siaa-tag .dot {
      width: 6px; height: 6px; border-radius: 50%;
      background: var(--ok); flex-shrink: 0;
      animation: pulse 2s ease-in-out infinite;
    }
    @keyframes pulse { 0%,100%{opacity:1} 50%{opacity:.35} }
    .demo-tag {
      display: inline-flex; align-items: center; gap: .4rem;
      font-size: .72rem; font-weight: 700; letter-spacing: .08em;
      text-transform: uppercase;
      color: var(--accent); background: var(--accent-dim);
      border: 1px solid rgba(34, 211, 238, .25);
      padding: .35rem .65rem; border-radius: 999px; margin-bottom: .75rem;
    }
    h1 { font-size: clamp(1.6rem, 4vw, 2.1rem); font-weight: 800; letter-spacing: -.02em; margin-bottom: .3rem; }
    .subtitle { color: var(--text-muted); max-width: 54ch; font-size: .95rem; }

    /* ── Search ──────────────────────────────────── */
    .search-card {
      background: linear-gradient(145deg, var(--bg-card), var(--bg-elevated));
      border: 1px solid var(--border); border-radius: 16px;
      padding: 1.25rem; margin-bottom: 1.5rem;
      box-shadow: 0 12px 40px rgba(0,0,0,.25);
    }
    form { display: flex; flex-wrap: wrap; gap: .75rem; align-items: end; }
    label {
      display: block; font-size: .78rem; font-weight: 600;
      color: var(--text-muted); margin-bottom: .35rem;
      text-transform: uppercase; letter-spacing: .06em;
    }
    .field { flex: 1 1 220px; }
    input[type="text"] {
      width: 100%; background: var(--bg-main);
      border: 1px solid var(--border); color: var(--text-primary);
      border-radius: 10px; padding: .75rem .9rem; font: inherit;
      outline: none; transition: border-color .15s, box-shadow .15s;
    }
    input[type="text"]:focus {
      border-color: rgba(34, 211, 238, .55);
      box-shadow: 0 0 0 3px rgba(34, 211, 238, .12);
    }
    button {
      background: linear-gradient(135deg, #0891b2, #22d3ee);
      color: #042f3a; border: none; border-radius: 10px;
      padding: .78rem 1.35rem; font: inherit; font-weight: 700;
      cursor: pointer; transition: transform .12s, filter .12s; white-space: nowrap;
    }
    button:hover { filter: brightness(1.06); transform: translateY(-1px); }
    button.btn-secondary {
      background: var(--bg-elevated); color: var(--text-primary);
      border: 1px solid rgba(34, 211, 238, .35);
    }
    button.btn-secondary:hover { filter: brightness(1.08); }
    button:disabled { opacity: .55; cursor: not-allowed; transform: none; }

    /* ── Alerts ─────────────────────────────────── */
    .alert { border-radius: 12px; padding: .85rem 1rem; margin-bottom: 1rem; font-size: .92rem; border: 1px solid; display: flex; align-items: flex-start; gap: .55rem; }
    .alert-icon { flex-shrink: 0; font-size: 1rem; margin-top: .05rem; }
    .alert-error {  background: var(--crit-dim);   border-color: rgba(248,113,113,.35); color: #fecaca; }
    .alert-info   { background: var(--accent-dim); border-color: rgba(34,211,238,.25);  color: #a5f3fc; flex-direction: column; align-items: flex-start; }
    .alert-ok     { background: var(--ok-dim);     border-color: rgba(52,211,153,.35);  color: #a7f3d0; }
    .alert-warn   { background: var(--warn-dim);   border-color: rgba(251,191,36,.35);  color: #fde68a; }

    /* refresh button — inline link styled as secondary button */
    .btn-refresh {
      display: inline-flex; align-items: center; gap: .4rem;
      background: var(--bg-elevated); color: var(--text-primary);
      border: 1px solid rgba(34,211,238,.4); border-radius: 10px;
      padding: .76rem 1.2rem; font-family: inherit; font-size: .9rem; font-weight: 700;
      text-decoration: none; cursor: pointer; white-space: nowrap;
      transition: filter .12s, transform .12s;
    }
    .btn-refresh:hover { filter: brightness(1.1); transform: translateY(-1px); }
    .btn-refresh.loading { opacity: .65; pointer-events: none; }
    .btn-refresh-inline {
      display: inline-block;
      background: var(--accent-dim); color: var(--accent);
      border: 1px solid rgba(34,211,238,.35); border-radius: 8px;
      padding: .4rem .85rem; font-size: .85rem; font-weight: 700;
      text-decoration: none; transition: filter .12s;
    }
    .btn-refresh-inline:hover { filter: brightness(1.1); }

    /* loading overlay shown while refresh=1 is processing */
    .loading-bar {
      position: fixed; top: 0; left: 0; right: 0; height: 3px; z-index: 999;
      background: linear-gradient(90deg, var(--accent), var(--ok), var(--accent));
      background-size: 200% 100%;
      animation: slide 1.2s linear infinite;
    }
    @keyframes slide { 0%{background-position:100% 0} 100%{background-position:-100% 0} }

    /* ── Insights layout ────────────────────────── */
    .insights { display: flex; flex-direction: column; gap: 1rem; }

    /* ── Card aluno ─────────────────────────────── */
    .card-aluno {
      background: linear-gradient(145deg, var(--bg-card), var(--bg-elevated));
      border: 1px solid var(--border); border-radius: 16px;
      padding: 1.4rem 1.5rem; position: relative; overflow: hidden;
    }
    .card-aluno::before {
      content: ""; position: absolute; top: 0; left: 0; right: 0; height: 3px;
      background: var(--card-accent, var(--accent));
    }
    .card-aluno.tone-ok  { --card-accent: var(--ok);  border-color: rgba(52, 211, 153, .28); }
    .card-aluno.tone-critical { --card-accent: var(--crit); border-color: rgba(248, 113, 113, .28); }
    .card-aluno.tone-neutral  { --card-accent: var(--accent); }
    .aluno-head { display: flex; align-items: center; justify-content: space-between; gap: 1rem; margin-bottom: 1.1rem; }
    .aluno-head h2 { font-size: .72rem; text-transform: uppercase; letter-spacing: .08em; color: var(--text-muted); font-weight: 700; }
    .aluno-fields {
      display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: .85rem 2rem;
    }
    .aluno-field label { font-size: .7rem; text-transform: uppercase; letter-spacing: .07em; color: var(--text-muted); font-weight: 700; display: block; margin-bottom: .2rem; }
    .aluno-field .fval { font-size: .97rem; font-weight: 600; color: var(--text-primary); line-height: 1.35; }
    .aluno-field .fval.na { color: var(--text-muted); font-style: italic; font-weight: 400; }

    /* ── 4-card grid ──────────────────────────── */
    .grid4 { display: grid; grid-template-columns: repeat(2, 1fr); gap: 1rem; }
    .card {
      background: var(--bg-card); border: 1px solid var(--border);
      border-radius: 14px; padding: 1.15rem 1.2rem 1.2rem;
      display: flex; flex-direction: column; gap: .45rem;
      position: relative; overflow: hidden;
    }
    .card::before {
      content: ""; position: absolute; top: 0; left: 0; right: 0; height: 3px;
      background: var(--card-accent, var(--border));
    }
    .card.tone-ok       { --card-accent: var(--ok);   border-color: rgba(52, 211, 153, .22); }
    .card.tone-warning  { --card-accent: var(--warn);  border-color: rgba(251, 191, 36, .22); }
    .card.tone-critical { --card-accent: var(--crit);  border-color: rgba(248, 113, 113, .22); }
    .card.tone-neutral  { --card-accent: rgba(139, 163, 192, .5); }
    .card-head { display: flex; align-items: center; justify-content: space-between; gap: .75rem; }
    .card h2 { font-size: .72rem; text-transform: uppercase; letter-spacing: .08em; color: var(--text-muted); font-weight: 700; }
    .card .value { font-size: 1.3rem; font-weight: 800; letter-spacing: -.02em; line-height: 1.25; }
    .card .detail { font-size: .86rem; color: var(--text-muted); margin-top: auto; line-height: 1.45; }
    .card.tone-ok .value       { color: var(--ok); }
    .card.tone-warning .value  { color: var(--warn); }
    .card.tone-critical .value { color: var(--crit); }

    /* Pill */
    .pill {
      display: inline-block; align-self: flex-start; flex-shrink: 0;
      font-size: .67rem; font-weight: 700; text-transform: uppercase; letter-spacing: .06em;
      padding: .26rem .55rem; border-radius: 999px; border: 1px solid transparent;
    }
    .card.tone-ok .pill       { background: var(--ok-dim);   color: var(--ok);   border-color: rgba(52,211,153,.25); }
    .card.tone-warning .pill  { background: var(--warn-dim); color: var(--warn); border-color: rgba(251,191,36,.25); }
    .card.tone-critical .pill { background: var(--crit-dim); color: var(--crit); border-color: rgba(248,113,113,.25); }
    .card.tone-neutral .pill  { background: rgba(139,163,192,.12); color: var(--text-muted); }
    .aluno-head .pill-sit.tone-ok       { background: var(--ok-dim);   color: var(--ok);   border: 1px solid rgba(52,211,153,.3);  padding: .3rem .7rem; border-radius: 999px; font-size: .72rem; font-weight: 700; }
    .aluno-head .pill-sit.tone-critical { background: var(--crit-dim); color: var(--crit); border: 1px solid rgba(248,113,113,.3); padding: .3rem .7rem; border-radius: 999px; font-size: .72rem; font-weight: 700; }
    .aluno-head .pill-sit.tone-neutral  { background: var(--accent-dim); color: var(--accent); border: 1px solid rgba(34,211,238,.25); padding: .3rem .7rem; border-radius: 999px; font-size: .72rem; font-weight: 700; }

    /* ── Ação card (full width) ──────────────────── */
    .card-acao {
      background: linear-gradient(145deg, var(--bg-card), var(--bg-elevated));
      border: 1px solid var(--border); border-radius: 14px;
      padding: 1.25rem 1.3rem; display: flex; flex-direction: column; gap: .5rem;
      position: relative; overflow: hidden;
    }
    .card-acao::before {
      content: ""; position: absolute; top: 0; left: 0; right: 0; height: 3px;
      background: var(--card-accent, var(--border));
    }
    .card-acao.tone-ok       { --card-accent: var(--ok);   border-color: rgba(52,211,153,.22); }
    .card-acao.tone-warning  { --card-accent: var(--warn);  border-color: rgba(251,191,36,.22); }
    .card-acao.tone-critical { --card-accent: var(--crit);  border-color: rgba(248,113,113,.22); }
    .card-acao .card-head { display: flex; align-items: center; justify-content: space-between; gap: .75rem; margin-bottom: .2rem; }
    .card-acao h2 { font-size: .72rem; text-transform: uppercase; letter-spacing: .08em; color: var(--text-muted); font-weight: 700; }
    .card-acao .value { font-size: 1.15rem; font-weight: 800; letter-spacing: -.01em; }
    .card-acao .detail { font-size: .93rem; color: var(--text-muted); line-height: 1.5; }

    /* ── Footer ─────────────────────────────────── */
    .insights-footer { margin-top: .5rem; font-size: .75rem; color: var(--text-muted); text-align: right; opacity: .7; }

    /* ── Capture sections ───────────────────────── */
    .capture-section { margin-top: 2.25rem; }
    .capture-card {
      background: linear-gradient(145deg, var(--bg-card), var(--bg-elevated));
      border: 1px solid var(--border); border-radius: 16px; padding: 1.25rem;
      box-shadow: 0 12px 40px rgba(0,0,0,.2);
    }
    .capture-card + .capture-card { margin-top: 1rem; }
    .capture-card h2 { font-size: 1.05rem; font-weight: 800; margin-bottom: .35rem; }
    .capture-card p { color: var(--text-muted); font-size: .9rem; margin-bottom: 1rem; max-width: 70ch; }
    .capture-steps { display: grid; gap: .45rem; margin-bottom: 1rem; font-size: .86rem; color: var(--text-muted); }
    .snippet-wrap { position: relative; }
    pre.snippet {
      background: #070f18; border: 1px solid var(--border); border-radius: 12px;
      padding: 1rem; overflow: auto; font-size: .74rem; line-height: 1.45;
      color: #c9d8ea; max-height: 340px; white-space: pre;
    }
    .btn-copy {
      position: absolute; top: .65rem; right: .65rem;
      background: var(--bg-elevated); color: var(--text-primary);
      border: 1px solid var(--border); padding: .45rem .75rem;
      font-size: .75rem; font-weight: 700; border-radius: 8px; cursor: pointer;
    }
    .btn-copy:hover { filter: brightness(1.08); transform: none; }
    .copy-ok { color: var(--ok); font-size: .78rem; margin-top: .5rem; min-height: 1.1rem; }
    .online-box { display: flex; flex-wrap: wrap; gap: .75rem; align-items: center; margin-top: .75rem; }
    .online-msg { margin-top: .75rem; min-height: 1.2rem; font-size: .88rem; color: var(--ok); }

    /* ── Responsive ──────────────────────────────── */
    @media (max-width: 720px) {
      .grid4 { grid-template-columns: 1fr; }
      .aluno-fields { grid-template-columns: repeat(2, 1fr); }
    }
    @media (max-width: 480px) {
      .wrap { padding-top: 1.5rem; }
      .aluno-fields { grid-template-columns: 1fr; }
      button { width: 100%; }
    }

    /* ── Detalhe financeiro (details/summary) ────── */
    .fin-details-group { display: flex; flex-direction: column; gap: .6rem; margin-top: 1rem; }
    .fin-details {
      background: var(--bg-card); border: 1px solid var(--border);
      border-radius: 14px; overflow: hidden;
    }
    .fin-details.tone-critical { border-color: rgba(248,113,113,.28); }
    .fin-details.tone-ok       { border-color: rgba(52,211,153,.22); }
    .fin-details summary {
      display: flex; align-items: center; justify-content: space-between; gap: .75rem;
      padding: .95rem 1.15rem; cursor: pointer; list-style: none;
      font-weight: 700; font-size: .92rem; user-select: none;
      position: relative;
    }
    .fin-details summary::-webkit-details-marker { display: none; }
    .fin-details summary::after {
      content: "▸"; font-size: .8rem; color: var(--text-muted);
      transition: transform .2s; flex-shrink: 0;
    }
    .fin-details[open] summary::after { transform: rotate(90deg); }
    .fin-details summary .fin-sum-left { display: flex; align-items: center; gap: .6rem; flex: 1; min-width: 0; }
    .fin-details summary .fin-sum-title { white-space: nowrap; }
    .fin-details summary .fin-sum-badge {
      font-size: .67rem; font-weight: 700; letter-spacing: .06em; text-transform: uppercase;
      padding: .22rem .5rem; border-radius: 999px; border: 1px solid transparent; white-space: nowrap;
    }
    .fin-details.tone-critical summary .fin-sum-badge { background: var(--crit-dim); color: var(--crit); border-color: rgba(248,113,113,.3); }
    .fin-details.tone-ok       summary .fin-sum-badge { background: var(--ok-dim);   color: var(--ok);   border-color: rgba(52,211,153,.28); }
    .fin-details.tone-neutral  summary .fin-sum-badge { background: rgba(139,163,192,.12); color: var(--text-muted); }
    .fin-details .fin-body { padding: 0 1.15rem 1rem; border-top: 1px solid var(--border); }
    .fin-analise {
      background: var(--bg-elevated); border-radius: 10px;
      padding: .85rem 1rem; margin-bottom: .85rem; margin-top: .75rem;
      display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: .55rem .9rem;
    }
    .fin-analise-item label { font-size: .67rem; text-transform: uppercase; letter-spacing: .07em; color: var(--text-muted); font-weight: 700; display: block; margin-bottom: .15rem; }
    .fin-analise-item .val { font-size: .94rem; font-weight: 700; color: var(--text-primary); }
    .fin-analise-frase { font-size: .92rem; color: var(--text-primary); margin-bottom: .7rem; margin-top: .75rem; line-height: 1.5; }
    .fin-table-wrap { overflow-x: auto; margin-top: .5rem; }
    .fin-table {
      width: 100%; border-collapse: collapse; font-size: .82rem;
    }
    .fin-table th {
      text-align: left; font-size: .68rem; text-transform: uppercase; letter-spacing: .06em;
      color: var(--text-muted); font-weight: 700; padding: .5rem .6rem;
      border-bottom: 1px solid var(--border); white-space: nowrap;
    }
    .fin-table td {
      padding: .52rem .6rem; color: var(--text-primary); border-bottom: 1px solid rgba(76,112,154,.12);
      vertical-align: top;
    }
    .fin-table tr:last-child td { border-bottom: none; }
    .fin-table tr:hover td { background: rgba(255,255,255,.025); }
    .fin-empty { color: var(--text-muted); font-size: .87rem; padding: .75rem 0; }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="page-header">
      {% if insights and insights.siaa_online %}
      <div class="siaa-tag"><span class="dot"></span>Consulta online ao SIAA realizada automaticamente</div>
      {% else %}
      <div class="demo-tag">Eduit Insights</div>
      {% endif %}
      <h1>Eduit Insights</h1>
      <p class="subtitle">Consulta inteligente ao SIAA — documentação, financeiro e próxima ação em um único painel.</p>
    </div>

    <div class="search-card">
      <form method="get" action="/eduit-insights">
        <div class="field">
          <label for="rgm">RGM do aluno</label>
          <input id="rgm" name="rgm" type="text" inputmode="numeric" placeholder="Ex.: 49212028"
                 value="{{ rgm|e }}" autocomplete="off" autofocus>
        </div>
        <button type="submit">Buscar</button>
        {% if rgm %}
        <a href="/eduit-insights?rgm={{ rgm|e }}&refresh=1" class="btn-refresh">
          Consultar SIAA agora
        </a>
        {% endif %}
      </form>
    </div>

    {# ── Status messages ── #}
    {% if refresh_status == 'ok' %}
    <div class="alert alert-ok">
      <span class="alert-icon">&#10003;</span>
      {{ refresh_message }}
    </div>
    {% elif refresh_status == 'fail' %}
    <div class="alert alert-warn">
      <span class="alert-icon">&#9888;</span>
      {{ refresh_message }}
    </div>
    {% elif refresh_status == 'not_found' %}
    <div class="alert alert-info">
      {{ refresh_message }}
      <div style="margin-top:.65rem;">
        <a href="/eduit-insights?rgm={{ rgm|e }}&refresh=1" class="btn-refresh-inline">Consultar SIAA agora</a>
      </div>
    </div>
    {% endif %}

    {% if config_error %}
    <div class="alert alert-error">{{ config_error }}</div>
    {% endif %}
    {% if error %}
    <div class="alert alert-error">{{ error }}</div>
    {% endif %}
    {% if searched and not error and not config_error and not found and not refresh_status %}
    <div class="alert alert-info">
      Nenhuma captura encontrada no Supabase para o RGM <strong>{{ rgm|e }}</strong>.
      <div style="margin-top:.65rem;">
        <a href="/eduit-insights?rgm={{ rgm|e }}&refresh=1" class="btn-refresh-inline">Consultar SIAA agora</a>
      </div>
    </div>
    {% endif %}

    {% if insights %}
    {% set status = insights.status_geral %}
    <div class="insights">

      {# ── Card aluno ── #}
      {% set aluno = insights.aluno %}
      <article class="card-aluno tone-{{ aluno.tone }}">
        <div class="aluno-head">
          <h2>{{ aluno.title }}</h2>
          {% if aluno.status_label %}
          <span class="pill-sit tone-{{ aluno.tone }}">{{ aluno.status_label }}</span>
          {% endif %}
        </div>
        <div class="aluno-fields">
          {% for f in aluno.fields %}
          <div class="aluno-field">
            <label>{{ f.label }}</label>
            <div class="fval {% if f.value == 'Não identificado na consulta atual' %}na{% endif %}">{{ f.value }}</div>
          </div>
          {% endfor %}
        </div>
      </article>

      {# ── 4-card grid ── #}
      <div class="grid4">

        {# Status geral #}
        <article class="card tone-{{ status.tone }}">
          <div class="card-head">
            <h2>Status Geral</h2>
            <span class="pill">{{ status.label }}</span>
          </div>
          <div class="value">{{ status.label }}</div>
          {% if status.detail %}<p class="detail">{{ status.detail }}</p>{% endif %}
        </article>

        {# Risco #}
        {% set risco = insights.risco %}
        <article class="card tone-{{ risco.tone }}">
          <div class="card-head">
            <h2>{{ risco.title }}</h2>
            {% if risco.status_label %}<span class="pill">{{ risco.status_label }}</span>{% endif %}
          </div>
          <div class="value">{{ risco.value }}</div>
          {% if risco.detail %}<p class="detail">{{ risco.detail }}</p>{% endif %}
        </article>

        {# Documentação e Financeiro #}
        {% for key in ['documentacao', 'financeiro'] %}
        {% set card = insights[key] %}
        <article class="card tone-{{ card.tone }}">
          <div class="card-head">
            <h2>{{ card.title }}</h2>
            {% if card.status_label %}<span class="pill">{{ card.status_label }}</span>{% endif %}
          </div>
          <div class="value">{{ card.value }}</div>
          {% if card.detail %}<p class="detail">{{ card.detail }}</p>{% endif %}
        </article>
        {% endfor %}

      </div>

      {# ── Detalhe financeiro (barras clicáveis) ── #}
      {% if insights.financeiro_detalhe %}
      {% set fd = insights.financeiro_detalhe %}
      <div class="fin-details-group">

        {# Vencidos #}
        {% set fv = fd.vencidos %}
        <details class="fin-details {% if fv.tem %}tone-critical{% else %}tone-ok{% endif %}">
          <summary>
            <span class="fin-sum-left">
              <span class="fin-sum-title">Títulos vencidos</span>
              {% if fv.tem %}
              <span class="fin-sum-badge">R$ {{ "%.2f"|format(fv.total)|replace(".", ",")|replace(",", ".", 1) if fv.total else "0,00" }} ({{ fv.count }})</span>
              {% else %}
              <span class="fin-sum-badge">Nenhum vencido</span>
              {% endif %}
            </span>
          </summary>
          <div class="fin-body">
            {% if fv.itens %}
            <div class="fin-table-wrap">
              <table class="fin-table">
                <thead><tr>
                  <th>Tipo</th><th>Nº Título</th><th>Vencimento</th><th>Atraso</th><th>Total</th>
                </tr></thead>
                <tbody>
                {% for it in fv.itens %}
                <tr>
                  <td>{{ it.tipo_titulo }}</td>
                  <td>{{ it.numero_titulo }}</td>
                  <td>{{ it.vencimento }}</td>
                  <td>{{ it.atraso }}</td>
                  <td>{{ it.total|float|round(2) if it.total is not none else "—" }}</td>
                </tr>
                {% endfor %}
                </tbody>
              </table>
            </div>
            {% else %}
            <p class="fin-empty">Nenhum título vencido.</p>
            {% endif %}
          </div>
        </details>

        {# A vencer #}
        {% set fa = fd.a_vencer %}
        <details class="fin-details tone-neutral">
          <summary>
            <span class="fin-sum-left">
              <span class="fin-sum-title">A vencer</span>
              <span class="fin-sum-badge">{{ fa.count }} título(s)</span>
            </span>
          </summary>
          <div class="fin-body">
            {% if fa.itens %}
            <div class="fin-table-wrap">
              <table class="fin-table">
                <thead><tr>
                  <th>Tipo</th><th>Nº Título</th><th>Vencimento</th><th>Total</th>
                </tr></thead>
                <tbody>
                {% for it in fa.itens %}
                <tr>
                  <td>{{ it.tipo_titulo }}</td>
                  <td>{{ it.numero_titulo }}</td>
                  <td>{{ it.vencimento }}</td>
                  <td>{{ it.total|float|round(2) if it.total is not none else "—" }}</td>
                </tr>
                {% endfor %}
                </tbody>
              </table>
            </div>
            {% else %}
            <p class="fin-empty">Nenhum título a vencer.</p>
            {% endif %}
          </div>
        </details>

        {# Pagos #}
        {% set fp = fd.pagos %}
        {% set an = fp.analise %}
        <details class="fin-details tone-ok">
          <summary>
            <span class="fin-sum-left">
              <span class="fin-sum-title">Pagos</span>
              <span class="fin-sum-badge">{{ fp.count }} pago(s)</span>
            </span>
          </summary>
          <div class="fin-body">
            <p class="fin-analise-frase">{{ an.frase }}</p>
            {% if an.consistencia != "Sem dados" %}
            <div class="fin-analise">
              <div class="fin-analise-item"><label>Consistência</label><span class="val">{{ an.consistencia }}</span></div>
              {% if an.dia_medio %}<div class="fin-analise-item"><label>Dia médio</label><span class="val">{{ an.dia_medio }}</span></div>{% endif %}
              {% if an.valor_tipico %}<div class="fin-analise-item"><label>Valor típico</label><span class="val">R$ {{ "%.2f"|format(an.valor_tipico)|replace(".", ",") }}</span></div>{% endif %}
              <div class="fin-analise-item"><label>Forma predominante</label><span class="val">{{ an.forma_predominante }}</span></div>
              {% if an.qtd_analisada %}<div class="fin-analise-item"><label>Mensalidades analisadas</label><span class="val">{{ an.qtd_analisada }}</span></div>{% endif %}
              {% if an.pct_em_dia is defined %}<div class="fin-analise-item"><label>Em dia</label><span class="val">{{ an.pct_em_dia }}%</span></div>{% endif %}
            </div>
            {% endif %}
            {% if fp.itens %}
            <div class="fin-table-wrap">
              <table class="fin-table">
                <thead><tr>
                  <th>Tipo</th><th>Nº Título</th><th>Data Pagamento</th><th>Valor Pago</th><th>Forma</th><th>Atraso</th>
                </tr></thead>
                <tbody>
                {% for it in fp.itens %}
                <tr>
                  <td>{{ it.tipo_titulo }}</td>
                  <td>{{ it.numero_titulo }}</td>
                  <td>{{ it.data_pagamento }}</td>
                  <td>{{ it.valor_pago|float|round(2) if it.valor_pago is not none else "—" }}</td>
                  <td>{{ it.tipo_pagamento }}</td>
                  <td>{{ it.atraso }}</td>
                </tr>
                {% endfor %}
                </tbody>
              </table>
            </div>
            {% else %}
            <p class="fin-empty">Nenhum pagamento registrado.</p>
            {% endif %}
          </div>
        </details>

      </div>
      {% endif %}

      {# ── Próxima melhor ação ── #}
      {% set acao = insights.proxima_acao %}
      <article class="card-acao tone-{{ acao.tone }}">
        <div class="card-head">
          <h2>{{ acao.title }}</h2>
          {% if acao.status_label %}<span class="pill" style="font-size:.67rem;font-weight:700;text-transform:uppercase;letter-spacing:.06em;padding:.26rem .55rem;border-radius:999px;border:1px solid transparent;
            {% if acao.tone == 'ok' %}background:var(--ok-dim);color:var(--ok);border-color:rgba(52,211,153,.25);
            {% elif acao.tone == 'warning' %}background:var(--warn-dim);color:var(--warn);border-color:rgba(251,191,36,.25);
            {% elif acao.tone == 'critical' %}background:var(--crit-dim);color:var(--crit);border-color:rgba(248,113,113,.25);
            {% else %}background:rgba(139,163,192,.12);color:var(--text-muted);{% endif %}">{{ acao.status_label }}</span>{% endif %}
        </div>
        <div class="value" style="{% if acao.tone == 'ok' %}color:var(--ok){% elif acao.tone == 'warning' %}color:var(--warn){% elif acao.tone == 'critical' %}color:var(--crit){% endif %}">{{ acao.value }}</div>
        {% if acao.detail %}<p class="detail">{{ acao.detail }}</p>{% endif %}
      </article>

      {% if insights.meta %}
      <p class="insights-footer">
        Captura #{{ insights.meta.captura_id | truncate(8, True, '') }}
        &nbsp;·&nbsp; {{ insights.meta.documentos_count }} documento(s)
        &nbsp;·&nbsp; {{ insights.meta.titulos_count }} título(s)
        &nbsp;·&nbsp; {{ insights.meta.ultima_consulta }}
      </p>
      {% endif %}

    </div>
    {% endif %}

    <div class="insights-footer-spacer"></div>
  </div>

  <script>
    // Show loading bar when the user navigates to ?refresh=1
    (function () {
      const links = document.querySelectorAll('a[href*="refresh=1"]');
      links.forEach(function (a) {
        a.addEventListener('click', function () {
          const bar = document.createElement('div');
          bar.className = 'loading-bar';
          document.body.prepend(bar);
          a.classList.add('loading');
          a.textContent = 'Consultando SIAA...';
        });
      });
    })();
  </script>
</body>
</html>
"""


@app.route("/siaa-session/update", methods=["POST", "OPTIONS"])
def siaa_session_update():
    if request.method == "OPTIONS":
        resp = jsonify({"ok": True})
        resp.headers["Access-Control-Allow-Origin"] = "*"
        resp.headers["Access-Control-Allow-Headers"] = "Content-Type"
        resp.headers["Access-Control-Allow-Methods"] = "POST, OPTIONS"
        return resp

    # Autenticação por token (quando SIAA_SESSION_TOKEN está configurado).
    # Aceita o token via header X-Session-Token ou Authorization: Bearer <token>.
    provided = request.headers.get("X-Session-Token")
    if not provided:
        auth = request.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            provided = auth[7:]
    if not session_store.check_token(provided):
        resp = jsonify({"ok": False, "error": "Token de sessão inválido ou ausente."})
        resp.status_code = 401
        resp.headers["Access-Control-Allow-Origin"] = "*"
        return resp

    data = request.get_json(silent=True) or {}
    module = (data.get("module") or "").strip().lower()
    cookies = (data.get("cookies") or "").strip()
    url = (data.get("url") or "").strip()

    if session_store.modulo_manual(module):
        # Módulo manual só é cadastrado pelo cURL validado (painel -> session-api).
        resp = jsonify({"ok": False, "error": "modulo atualizado so pelo painel (cURL)"})
        resp.status_code = 400
        resp.headers["Access-Control-Allow-Origin"] = "*"
        return resp
    try:
        target = session_store.save_module_cookies(module, cookies)
    except ValueError as exc:
        resp = jsonify({"ok": False, "error": str(exc)})
        resp.status_code = 400
        resp.headers["Access-Control-Allow-Origin"] = "*"
        return resp

    app.logger.info("[SiaaSession] Cookies %s atualizados (%d chars) — url=%s", module, len(cookies), url)

    resp = jsonify({
        "ok": True,
        "module": module,
        "saved_to": target.name,
        "cookie_len": len(cookies),
        "url": url,
    })
    resp.headers["Access-Control-Allow-Origin"] = "*"
    return resp


_SIAA_SESSION_PAGE = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Eduit Insights — Atualizar Sessão SIAA</title>
<style>
  :root {
    --bg: #0b1623; --card: #122033; --elevated: #1a2942;
    --text: #e6edf6; --muted: #8da4be; --border: rgba(76,112,154,.30);
    --accent: #3b82f6; --green: #22c55e; --amber: #f59e0b;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body { background: var(--bg); color: var(--text); font-family: 'Segoe UI', system-ui, sans-serif;
         min-height: 100vh; padding: 2rem 1rem; }
  .container { max-width: 760px; margin: 0 auto; }
  h1 { font-size: 1.4rem; font-weight: 700; margin-bottom: .25rem; }
  .subtitle { color: var(--muted); font-size: .9rem; margin-bottom: 2rem; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 12px;
          padding: 1.5rem; margin-bottom: 1.5rem; }
  .card-header { display: flex; align-items: center; gap: .6rem; margin-bottom: 1rem; }
  .badge { font-size: .7rem; font-weight: 700; padding: .2rem .55rem; border-radius: 9999px;
           text-transform: uppercase; letter-spacing: .05em; }
  .badge-blue  { background: rgba(59,130,246,.18); color: #93c5fd; border: 1px solid rgba(59,130,246,.3); }
  .badge-green { background: rgba(34,197,94,.18);  color: #86efac; border: 1px solid rgba(34,197,94,.3); }
  h2 { font-size: 1rem; font-weight: 600; }
  .steps { margin-bottom: 1rem; color: var(--muted); font-size: .875rem; line-height: 1.7; }
  .steps b { color: var(--text); }
  pre { background: var(--elevated); border: 1px solid var(--border); border-radius: 8px;
        padding: 1rem; font-size: .8rem; line-height: 1.6; overflow-x: auto;
        white-space: pre; color: #a5f3fc; }
  .copy-btn { margin-top: .75rem; background: var(--accent); color: #fff; border: none;
              border-radius: 8px; padding: .45rem 1rem; font-size: .8rem; font-weight: 600;
              cursor: pointer; transition: opacity .15s; }
  .copy-btn:hover { opacity: .85; }
  .copy-btn.copied { background: var(--green); }
  .status { margin-top: .75rem; font-size: .8rem; min-height: 1.2rem; }
  .status.ok   { color: var(--green); }
  .status.err  { color: #f87171; }
  .notice { background: rgba(245,158,11,.10); border: 1px solid rgba(245,158,11,.3);
            border-radius: 8px; padding: .9rem 1rem; font-size: .83rem; color: #fcd34d;
            line-height: 1.6; }
  .notice b { color: #fde68a; }
</style>
</head>
<body>
<div class="container">
  <h1>Atualizar Sessão SIAA</h1>
  <p class="subtitle">Execute o snippet no console do navegador enquanto estiver logado no SIAA.</p>

  <!-- Sessão Acadêmica -->
  <div class="card">
    <div class="card-header">
      <span class="badge badge-blue">Acadêmico</span>
      <h2>Sessão Acadêmica (siaa_academico)</h2>
    </div>
    <div class="steps">
      <b>1.</b> Abra o SIAA Acadêmico no navegador e faça login.<br>
      <b>2.</b> Acesse a tela de Consulta de Aluno (<code>consultaAcademico.jsf</code>).<br>
      <b>3.</b> Pressione F12 → aba <b>Console</b> → cole e execute o snippet abaixo.
    </div>
    <pre id="snip-ac">fetch("http://127.0.0.1:5055/siaa-session/update", {
  method: "POST",
  headers: {"Content-Type": "application/json"},
  body: JSON.stringify({
    module: "academico",
    url: location.href,
    cookies: document.cookie
  })
}).then(r => r.json()).then(d => {
  console.log("[Eduit] Sessão acadêmica:", d);
  if (d.ok) alert("Sessão acadêmica atualizada! " + d.cookie_len + " chars salvos.");
  else alert("Erro: " + d.error);
})</pre>
    <button class="copy-btn" onclick="copySnippet('snip-ac', this)">Copiar snippet</button>
    <div class="status" id="status-ac"></div>
  </div>

  <!-- Sessão Financeira -->
  <div class="card">
    <div class="card-header">
      <span class="badge badge-green">Financeiro</span>
      <h2>Sessão Financeira (siaa_financeiro)</h2>
    </div>
    <div class="steps">
      <b>1.</b> Ainda logado, navegue até <b>Consulta de Aluno → aba Financeiro</b>
               (ou acesse <code>consultaTesouraria.jsf</code> diretamente).<br>
      <b>2.</b> Pressione F12 → aba <b>Console</b> → cole e execute o snippet abaixo.
    </div>
    <pre id="snip-fin">fetch("http://127.0.0.1:5055/siaa-session/update", {
  method: "POST",
  headers: {"Content-Type": "application/json"},
  body: JSON.stringify({
    module: "financeiro",
    url: location.href,
    cookies: document.cookie
  })
}).then(r => r.json()).then(d => {
  console.log("[Eduit] Sessão financeira:", d);
  if (d.ok) alert("Sessão financeira atualizada! " + d.cookie_len + " chars salvos.");
  else alert("Erro: " + d.error);
})</pre>
    <button class="copy-btn" onclick="copySnippet('snip-fin', this)">Copiar snippet</button>
    <div class="status" id="status-fin"></div>
  </div>

  <!-- Aviso -->
  <div class="notice">
    <b>⚠ Observação:</b> Execute o snippet dentro do SIAA já logado.
    Se o cookie <code>JSESSIONID</code> não aparecer em <code>document.cookie</code>,
    ele está marcado como <b>HttpOnly</b> e não é acessível por JavaScript —
    nesse caso, copie o valor do cabeçalho <b>Cookie</b> manualmente pelo
    DevTools → aba <b>Network</b> → clique em qualquer request → cabeçalho <b>Cookie</b>
    e cole diretamente em <code>siaa_academico_cookies.txt</code> ou
    <code>siaa_financeiro_cookies.txt</code>.
  </div>
</div>

<script>
function copySnippet(id, btn) {
  const text = document.getElementById(id).textContent;
  navigator.clipboard.writeText(text).then(() => {
    btn.textContent = "Copiado!";
    btn.classList.add("copied");
    setTimeout(() => { btn.textContent = "Copiar snippet"; btn.classList.remove("copied"); }, 2000);
  });
}
</script>
</body>
</html>"""


@app.route("/siaa-session")
def siaa_session_page():
    return _SIAA_SESSION_PAGE


@app.route("/")
def index():
    return render_template_string(
        '<!DOCTYPE html><meta http-equiv="refresh" content="0;url=/eduit-insights">'
    )


@app.route("/api/aluno/<rgm>", methods=["GET", "OPTIONS"])
def api_aluno(rgm):
    if request.method == "OPTIONS":
        return _corsify(jsonify({"ok": True}))

    auth_err = _check_api_auth()
    if auth_err:
        return auth_err

    rgm_norm = _normalize_rgm(rgm)
    if not rgm_norm:
        resp = _corsify(jsonify({"ok": False, "error": "RGM inválido"}))
        resp.status_code = 400
        return resp

    do_refresh = request.args.get("refresh", "0") == "1"

    if not _supabase_configured():
        resp = _corsify(jsonify({"ok": False, "error": "SUPABASE_URL e SUPABASE_KEY não configurados."}))
        resp.status_code = 500
        return resp

    refresh_status = None
    refresh_message = None
    if do_refresh:
        try:
            process_siaa_http_rgm(rgm_norm, save_supabase=True, debug=False)
            refresh_status = "ok"
            refresh_message = "Consulta online ao SIAA realizada automaticamente."
        except Exception as exc:
            log.warning("[api_aluno] refresh falhou rgm=%s: %s", rgm_norm, exc)
            refresh_status = "fail"
            refresh_message = "Não foi possível consultar o SIAA agora. Exibindo a última captura disponível."

    captura, err = _fetch_latest_captura(rgm_norm)
    if err:
        resp = _corsify(jsonify({"ok": False, "error": err, "rgm": rgm_norm}))
        resp.status_code = 502
        return resp

    if not captura:
        return _corsify(jsonify({
            "ok": True,
            "found": False,
            "rgm": rgm_norm,
            "refresh_status": refresh_status or "not_found",
            "refresh_message": refresh_message or "Nenhuma captura encontrada para este RGM.",
            "insights": build_insights(None, [], []),
        }))

    captura_id = captura.get("id")
    documentos, doc_err = _fetch_documentos(captura_id)
    titulos, tit_err = _fetch_titulos(captura_id)

    if doc_err or tit_err:
        resp = _corsify(jsonify({
            "ok": False,
            "error": " · ".join([e for e in (doc_err, tit_err) if e]),
            "rgm": rgm_norm,
        }))
        resp.status_code = 502
        return resp

    insights = build_insights(captura, documentos, titulos)
    return _corsify(jsonify({
        "ok": True,
        "found": True,
        "rgm": rgm_norm,
        "refresh_status": refresh_status,
        "refresh_message": refresh_message,
        "insights": insights,
    }))


@app.route("/eduit-insights")
def eduit_insights():
    rgm = (request.args.get("rgm") or "").strip()
    do_refresh = request.args.get("refresh", "0") == "1"
    base = _public_base_url()
    ctx = _page_context(
        rgm=rgm,
        searched=bool(rgm),
        found=False,
        insights=None,
        error=None,
        config_error=None,
        refresh_status=None,   # None | "ok" | "fail" | "not_found"
        refresh_message=None,
        capture_snippet="",
        online_capturer_snippet="",
    )

    if not _supabase_configured():
        ctx["config_error"] = (
            "Configure SUPABASE_URL e SUPABASE_KEY no ambiente ou no arquivo .env na raiz do projeto."
        )
        return render_template_string(PAGE_HTML, **ctx)

    if not rgm:
        return render_template_string(PAGE_HTML, **ctx)

    # ── refresh=1 : consulta online ao SIAA ─────────────────────────────────
    if do_refresh:
        try:
            process_siaa_http_rgm(rgm, save_supabase=True, debug=False)
            ctx["refresh_status"] = "ok"
            ctx["refresh_message"] = "Consulta online ao SIAA realizada automaticamente."
        except Exception as exc:
            log.warning("[eduit_insights] refresh falhou rgm=%s: %s", rgm, exc)
            ctx["refresh_status"] = "fail"
            ctx["refresh_message"] = (
                "Não foi possível consultar o SIAA agora. Exibindo a última captura disponível."
            )

    # ── lê última captura do Supabase ───────────────────────────────────────
    captura, err = _fetch_latest_captura(rgm)
    if err:
        ctx["error"] = err
        return render_template_string(PAGE_HTML, **ctx)

    if not captura:
        ctx["refresh_status"] = ctx.get("refresh_status") or "not_found"
        ctx["refresh_message"] = ctx.get("refresh_message") or (
            "Nenhuma captura encontrada para este RGM. Clique em Consultar SIAA agora."
        )
        ctx["insights"] = build_insights(None, [], [])
        return render_template_string(PAGE_HTML, **ctx)

    ctx["found"] = True
    captura_id = captura.get("id")
    documentos, doc_err = _fetch_documentos(captura_id)
    titulos, tit_err = _fetch_titulos(captura_id)

    errors = [e for e in (doc_err, tit_err) if e]
    if errors:
        ctx["error"] = " · ".join(errors)
        return render_template_string(PAGE_HTML, **ctx)

    ctx["insights"] = build_insights(captura, documentos, titulos)
    return render_template_string(PAGE_HTML, **ctx)



def _print_latest_summary(data: dict[str, Any], rgm: str) -> None:
    """Imprime resumo formatado da última captura de um RGM."""
    SQL_QUERY = f"""\
-- SQL para consulta manual:
SELECT *
FROM siaa_capturas
WHERE rgm = '{rgm}'
ORDER BY created_at DESC
LIMIT 1;"""

    if not data.get("ok"):
        print(f"\n{'='*60}")
        print(f"  Última captura — RGM {rgm}")
        print(f"{'='*60}")
        print(f"  ERRO: {data.get('error', 'Captura não encontrada')}")
        print(f"\n{SQL_QUERY}")
        return

    linha = "-" * 60
    status_icon = {"OK": "[OK]", "PARCIAL": "[~]", "INCOMPLETO": "[!]"}.get(data["status_geral"], "[?]")

    lines = [
        "",
        "=" * 60,
        f"  Última captura — RGM {rgm}",
        "=" * 60,
        f"  captura_id       : {data.get('captura_id') or '—'}",
        f"  created_at       : {data.get('created_at') or data.get('capturado_em') or '—'}",
        f"  fonte            : {data.get('fonte') or '—'}",
        linha,
        f"  rgm              : {data.get('rgm') or '—'}",
        f"  nome             : {data.get('nome') or '(não extraído)'}",
        f"  curso            : {data.get('curso') or '(não extraído)'}",
        f"  situacao_academ. : {data.get('situacao_academica') or '—'}",
        f"  serie/período    : {data.get('serie') or '—'} / {data.get('periodo') or '—'}",
        linha,
        f"  documentos_count : {data.get('documentos_count', 0)}",
        f"  titulos_count    : {data.get('titulos_count', 0)}",
        f"  status DB        : {data.get('status') or '—'}",
        linha,
        f"  {status_icon} status_geral  : {data.get('status_geral')}",
        f"  [->] proxima acao : {data.get('proxima_acao')}",
        "=" * 60,
        "",
        SQL_QUERY,
        "",
    ]
    sys.stdout.buffer.write(("\n".join(lines) + "\n").encode("utf-8", errors="replace"))


def main() -> None:
    """Ponto de entrada principal — chamado por run.py."""
    import argparse as _argparse

    # -----------------------------------------------------------------------
    # CLI mode
    # -----------------------------------------------------------------------
    _cli = _argparse.ArgumentParser(
        description="Eduit Insights — CLI",
        add_help=True,
    )
    _cli.add_argument(
        "subcommand",
        nargs="?",
        choices=["process", "latest"],
        help=(
            "process <rgm|path>  — processa captura JSON em disco | "
            "latest <rgm>        — mostra resumo da última captura no Supabase"
        ),
    )
    _cli.add_argument("target", nargs="?", help="RGM ou caminho do arquivo JSON")
    _cli.add_argument("--rgm", help="RGM do aluno (para --from-siaa-http)")
    _cli.add_argument(
        "--from-siaa-http",
        action="store_true",
        help="Busca o aluno direto no SIAA via HTTP antes de parsear",
    )
    _cli.add_argument(
        "--no-supabase",
        action="store_true",
        help="Não persiste no Supabase",
    )
    _cli.add_argument("--debug", action="store_true", help="Logs detalhados")
    _cli.add_argument(
        "--serve",
        action="store_true",
        help="Sobe o servidor Flask (padrão quando nenhum outro comando é dado)",
    )

    _args, _extra = _cli.parse_known_args()

    # Compat: python eduit_insights_demo.py process <rgm>
    if _args.subcommand == "process" and _args.target:
        _path = Path(_args.target)
        if not _path.exists():
            _path = CAPTURAS_DIR / f"{_normalize_rgm(_args.target)}.json"
        if not _path.exists():
            print(
                f"[ERRO] Arquivo de captura não encontrado: {_path}\n"
                f"       O arquivo JSON é gerado pelo endpoint POST /api/capturar-aluno\n"
                f"       ou via captura online. Para consultar o SIAA diretamente use:\n"
                f"       python run.py --rgm {_args.target} --from-siaa-http",
                file=sys.stderr,
            )
            sys.exit(1)
        _result = process_captura_file(_path, save_supabase=True)
        print(json.dumps(_result, ensure_ascii=False, indent=2))
        sys.exit(0)

    if _args.subcommand == "latest" and _args.target:
        _rgm_latest = _normalize_rgm(_args.target)
        _data = fetch_latest_captura(_rgm_latest)
        _print_latest_summary(_data, _rgm_latest)
        sys.exit(0 if _data.get("ok") else 1)

    # New: python eduit_insights_demo.py --rgm 39982564 --from-siaa-http [--debug]
    if _args.from_siaa_http:
        _rgm = _args.rgm or (_args.target if _args.target else None)
        if not _rgm:
            print("[ERRO] --from-siaa-http requer --rgm <RGM>", file=sys.stderr)
            sys.exit(1)
        if _args.debug:
            logging.getLogger().setLevel(logging.DEBUG)
        print(f"[...] Consultando SIAA para RGM {_normalize_rgm(_rgm)}...")
        try:
            _result = process_siaa_http_rgm(
                _rgm,
                save_supabase=not _args.no_supabase,
                debug=_args.debug,
            )
        except Exception as _exc:
            print(f"[ERRO] Falha na consulta SIAA → {_exc}", file=sys.stderr)
            sys.exit(1)
        print(json.dumps(_result, ensure_ascii=False, indent=2))
        sys.exit(0)

    port = int(os.environ.get("EDUIT_INSIGHTS_PORT", "5055"))
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    print(f"[OK] Eduit Insights iniciando em http://127.0.0.1:{port}/eduit-insights")
    print(f"[OK] Captura API: http://127.0.0.1:{port}/api/capturar-aluno")
    print(f"[OK] Atualizar sessão: http://127.0.0.1:{port}/siaa-session")
    if not _supabase_configured():
        print("[AVISO] SUPABASE_URL / SUPABASE_KEY não configurados.")
    app.run(host="0.0.0.0", port=port, debug=debug)


if __name__ == "__main__":
    main()
