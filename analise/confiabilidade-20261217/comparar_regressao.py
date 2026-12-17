"""Compara decisões (implantada x candidato) com o esperado e a decisão histórica.

uso: python comparar_regressao.py <dir_saida>   (lê decisoes-*.jsonl, paradas-*.jsonl e os rótulos)
Regras do esperado (sem usar a lógica de decisão do executor):
  menu: filho do módulo visível (OCR independente) -> clicar o filho; senão abrir o grupo (cabeçalho ou
        "Consultas" DO módulo). Clique em outro módulo/outro item = FALSO POSITIVO (clique errado).
        Parar com o filho visível = FALSO NEGATIVO. Rótulo manual (rotulos_manuais.tsv) tem precedência.
  recusa: aviso "Funcionalidade indisponível" -> modulo_indisponivel; aba Início -> recusa (inconclusivo
        numa captura só: a espera do #59 não é exercitável com tela estática).
  rede: rotulos_rede.tsv (ok = deve aceitar; recusa = deve recusar). Aceitar quando devia recusar = FP.
"""
import csv, json, os, sys
from collections import Counter

D = sys.argv[1]
AQUI = os.path.dirname(os.path.abspath(__file__))
man = {(r["md5_prefixo"], r["modulo"]): r["esperado"] for r in csv.DictReader(open(os.path.join(AQUI, "rotulos_manuais.tsv"), encoding="utf-8"), delimiter="\t")}
rede = {r["arquivo"]: r["esperado"] for r in csv.DictReader(open(os.path.join(AQUI, "rotulos_rede.tsv"), encoding="utf-8"), delimiter="\t")}
HIST = {"menu_parada": "parou (item de consulta ausente / cabecalho ilegivel)", "formulario_recusa": "parou (formulario ausente)"}


def carregar(pre, v):
    p = os.path.join(D, f"{pre}-{v}.jsonl")
    return {(d["md5"], d["modulo"]): d for d in map(json.loads, open(p, encoding="utf-8"))} if os.path.exists(p) else {}


def veredito(d):
    e = d["etapa"]
    if e.startswith("menu"):
        r, alvo = d["resultado"], d.get("alvo_clicado")
        m = man.get((d["md5"][:8], d["modulo"]))
        if m:
            if r != "clique":
                return "FN"
            return "correto" if (r == "clique" and alvo in ("consultas_de_outro_modulo", "consultas_do_modulo", "outro_item")) and m == "clique_consultas_do_modulo" else "FP"
        if r != "clique":
            return "FN" if d.get("filho_visivel_ocr_independente") else "parada_segura"
        if alvo == "filho" or alvo in ("cabecalho_do_modulo", "consultas_do_modulo") and not d.get("filho_visivel_ocr_independente"):
            return "correto"
        if alvo in ("cabecalho_do_modulo", "consultas_do_modulo"):
            return "acao_desnecessaria"
        return "inconclusivo" if alvo == "ilegivel" else "FP"
    if e == "formulario_recusa":
        if "aba_inicio" in d["arquivo"] or d["arquivo"].endswith("22973-recusa-academico.png"):
            return "inconclusivo"
        return "correto" if d["resultado"] == "modulo_indisponivel" else "classe_errada"
    if e == "rede":
        esp = rede.get(d["arquivo"])
        if esp is None:
            return "inconclusivo"
        aceitou = d["resultado"] == "ok"
        return "correto" if aceitou == (esp == "ok") else ("FP" if aceitou else "FN")
    return "inconclusivo"


tab = Counter()
linhas = []
for pre in ("decisoes", "paradas"):
    I, C = carregar(pre, "implantado"), carregar(pre, "candidato")
    for k, c in C.items():
        if pre == "decisoes" and c["etapa"] == "menu_parada":
            continue  # módulo corrigido no catálogo de paradas
        i = I.get(k, {})
        vi, vc = veredito(i) if i else "-", veredito(c)
        hist = HIST.get(c["etapa"], c["arquivo"].rsplit("-", 1)[-1].replace(".png", "") if c["etapa"] == "rede" else "-")
        tab[(c["etapa"], vi, vc)] += 1
        linhas.append((c["etapa"], c["modulo"], c["md5"][:8], c["versao_captura"], c["origem"], hist,
                       f'{i.get("resultado","-")}/{i.get("alvo_clicado","")}', vi,
                       f'{c.get("resultado")}/{c.get("alvo_clicado","")}', vc))
print("| etapa | módulo | md5 | versão da captura | origem | histórico | implantada | veredito | #93 | veredito |")
print("|---|---|---|---|---|---|---|---|---|---|")
for l in sorted(linhas):
    print("| " + " | ".join(str(x) for x in l) + " |")
print("\n| etapa | veredito implantada | veredito #93 | capturas |\n|---|---|---|---|")
for k, v in sorted(tab.items()):
    print(f"| {k[0]} | {k[1]} | {k[2]} | {v} |")
