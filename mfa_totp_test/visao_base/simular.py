"""Simulador de decisões sobre as falhas históricas. Roda o código REAL dos protótipos; nada é enviado.

Responde, por falha e por estratégia, só o que o dado permite, em quatro níveis que nunca se misturam:
  REPETICAO  decisão recalculada na captura daquela falha (só a etapa que falhou);
  HISTORICO  o que aconteceu de fato depois;
  SIMULADO   a regra do protótipo permitiria uma nova tentativa (a chance dela dar certo NÃO é conhecida);
  IMPOSSIVEL sem captura ou sem registro para decidir.

Uso: python -m visao_base.simular <hist> <listas.json> <repo com recuperacao.py> <repo com renovacao_sem_login.py> [saida.json]
"""
from __future__ import annotations

import collections
import csv
import importlib.util
import json
import os
import sys
from datetime import datetime, timedelta

from visao_base.construir import SAIDA

PRAZO_S = 480.0


def carregar(nome, caminho):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    m = importlib.util.module_from_spec(spec)
    sys.modules[nome] = m
    spec.loader.exec_module(m)
    return m


def tsv(p):
    return list(csv.DictReader(open(p, encoding="utf-8"), delimiter="\t"))


def modulo_da_falha(x):
    etapa = x["interr"].split("|")[0].strip()
    for m in ("academico", "financeiro", "inscricoes"):
        if etapa.startswith(m):
            return m
    if x["erro"] != "coleta_falhou":
        return "login"
    return next((m for m, c in (("academico", "acad"), ("financeiro", "fin")) if "/falhou/" in x[c]), "desconhecido")


def main():
    hist, listas, repo_rec, repo_api = sys.argv[1:5]
    rec = carregar("recuperacao", os.path.join(repo_rec, "mfa_totp_test/canvas_remote/recuperacao.py"))
    sl = carregar("sem_login_api", os.path.join(repo_api, "src/renovacao_sem_login.py"))
    execs = tsv(os.path.join(hist, "execucoes.tsv"))
    perdas = collections.defaultdict(list)
    for p in tsv(os.path.join(hist, "perdas.tsv")):
        perdas[p["id"]].append(p)
    m = json.load(open(SAIDA, encoding="utf-8"))
    inc_rede, inc_menu = {}, set()
    for a in m["amostras"]:
        if a["componente"] == "rede_nome":
            inc_rede[a["arquivo"]] = a["incidente"]
        elif a["componente"] == "menu_item":
            inc_menu.add(a["incidente"])
    repeticao = collections.defaultdict(list)
    for r in json.load(open(listas, encoding="utf-8")):
        repeticao[(inc_rede[r["arquivo"]], r["spec"])].append(r)

    saida = []
    for x in execs:
        if x["estado"] == "concluida":
            continue
        mod = modulo_da_falha(x)
        partes = [p.strip() for p in x["interr"].split("|")]
        etapa, texto = partes[0] if partes[0] != "?" else "", partes[1] if len(partes) > 1 else ""
        classe, motivo = rec.classificar(texto)
        pedidos = [n for n, c in (("academico", "acad"), ("financeiro", "fin")) if "nao_solicitado" not in x[c]]
        restante = PRAZO_S - float(x["dur_s"] or 0)
        r = dict(id=x["id"], versao=x["versao"], criada=x["criada"], tipo=x["tipo"], erro=x["erro"], modulo=mod, texto=texto,
                 classe=classe, restante=round(restante), abertura=x["criada"][11:16] == "10:30",
                 perda_min={p["m"]: float(p["perda"]) for p in perdas.get(x["id"], [])})
        fora = mod == "inscricoes"
        # leitura repetida na captura da própria falha
        caps = repeticao.get((x["id"], mod), [])
        r["captura"] = len(caps)
        r["leitura"] = {c: f"{sum(k[c] == 'ok' for k in caps)}/{len(caps)}" for c in
                        ("certo", "atual", "tess_apoio", "paddle_tess_apoio", "paddle_tess_primaria")} if caps else {}
        r["menu_na_base"] = x["id"] in inc_menu
        # R3 e independência: regras do executor, com o tempo que sobrava de verdade
        passo = rec.Maquina().proximo(mod, rec.etapa_curta(etapa), classe, motivo, "s", restante)
        r["r3"] = passo.nivel == "R3" and not fora
        r["r3_motivo"] = passo.motivo
        seguir, porque = rec.pode_seguir(classe, restante, True, True, True)
        r["independencia"] = bool(mod == "academico" and "financeiro" in pedidos and seguir)
        r["independencia_motivo"] = porque
        # R4: regra da API, supondo portal confirmado (o dado não existia)
        ex = dict(estado="falhou", tipo=x["tipo"], erro=x["erro"], login=x["login"],
                  modulos={mod: {"coleta": "falhou", "http": 302 if "/302/" in x["acad" if mod == "academico" else "fin"] else None}},
                  evidencia={"falha_coleta": dict(modulo=mod, etapa=rec.etapa_curta(etapa), classe=classe, motivo=motivo,
                                                   portal_autenticado=True)})
        r["r4"] = bool(not fora and sl.elegivel(ex, mod))
        saida.append(r)

    alvo = [r for r in saida if r["modulo"] != "inscricoes"]
    print(f"execucoes {len(execs)} falhas {len(saida)} | fora (Inscricoes) {len(saida) - len(alvo)} | em analise {len(alvo)}")
    print("por tipo:", dict(collections.Counter(r["classe"] if r["erro"] == "coleta_falhou" else r["erro"] for r in alvo)))
    for rot, f in (("com captura da lista que falhou", lambda r: r["captura"]), ("R3 entraria (sem chance conhecida)", lambda r: r["r3"]),
                   ("Financeiro seguiria depois do Academico", lambda r: r["independencia"]), ("R4 seria pedido pela API", lambda r: r["r4"]),
                   ("R3 ou R4", lambda r: r["r3"] or r["r4"]), ("nada se aplica", lambda r: not (r["r3"] or r["r4"] or r["independencia"] or r["captura"] or r["menu_na_base"]))):
        s = [r for r in alvo if f(r)]
        print(f"{rot}: {len(s)}/{len(alvo)}", [r["id"][3:] for r in s])
    print("\nREPETICAO na captura da falha (aceitas/capturas)")
    for r in alvo:
        if r["captura"] or r["menu_na_base"]:
            print(" ", r["id"], r["versao"], r["modulo"][:4], r["texto"] or "-", r["leitura"] or "menu: ver tabela de menu", "R3" if r["r3"] else "", "R4" if r["r4"] else "")
    print("\nAberturas das 07:30 com falha")
    for r in alvo:
        if r["abertura"]:
            fim = datetime.fromisoformat(r["criada"]) + timedelta(seconds=PRAZO_S - r["restante"])
            cedo = (fim + timedelta(minutes=5)).strftime("%H:%M"), (fim + timedelta(minutes=20)).strftime("%H:%M")
            print(" ", r["id"], r["criada"][5:10], r["modulo"], r["texto"] or r["erro"], "R3=" + ("sim" if r["r3"] else "nao:" + r["r3_motivo"]),
                  "R4=" + ("sim, inicio UTC entre %s e %s" % cedo if r["r4"] else "nao"), "Fin=" + ("sim" if r["independencia"] else "nao"), "perda_min", r["perda_min"])
    if len(sys.argv) > 5:
        json.dump(saida, open(sys.argv[5], "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
