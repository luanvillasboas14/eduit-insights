"""Auditoria das falhas da renovação por versão do executor efetivamente implantada.

Entrada: etapas_por_execucao.tsv (gerado por extrair_etapas.py; só estados, etapas e motivos).
Para cada assinatura de falha: ocorrências, última, versão, PR que trata, quantas execuções
posteriores à correção EXERCITARAM a etapa (linha "etapa <módulo>_<etapa>" no log, ok ou erro) e
reincidências. Ausência de reincidência sem exercício não é validação.
"""
import collections, re, sys
ARQ = sys.argv[1] if len(sys.argv) > 1 else "etapas_por_execucao.tsv"
# Início efetivo de cada imagem (UTC): "iniciada" do pre-exec seguinte; #86 pelo registro da implantação.
VERS = [("pre-#52", "0000"), ("#52", "2026-11-30T14:43"), ("#54", "2026-11-30T18:52"), ("#56", "2026-12-01T14:55"),
        ("#57", "2026-12-01T17:39"), ("#58", "2026-12-02T16:12"), ("#59", "2026-12-02T19:24"), ("#60", "2026-12-05T20:17"),
        ("#68", "2026-12-08T16:37"), ("#69", "2026-12-10T13:18"), ("#71", "2026-12-10T15:24"), ("#72", "2026-12-10T17:42"),
        ("#73/74", "2026-12-14T15:44"), ("#82", "2026-12-15T18:58"), ("#86", "2026-12-16T20:54")]
INI = dict(VERS)
def versao(t):
    v = VERS[0][0]
    for n, i in VERS:
        if t >= i: v = n
    return v
ex = []
with open(ARQ, encoding="utf-8") as f:
    next(f)
    for l in f:
        t, rn, est, err, interr, tnx, div, full, et = (l.rstrip("\n").split("\t") + [""])[:9]
        ex.append(dict(t=t, rn=rn, est=est, err=err, interr=interr, et=et.split(), v=versao(t), full=full == "1",
                       div=div == "1"))
# assinatura: (rótulo, classe, padrão da parada, etapa exercitada (regex sobre nomes), PR que trata, início da versão)
SIG = [
 ("filtro da Rede sem texto", "visual", r"_rede filtro da rede nao recebeu", r"^(academico|financeiro)_rede$", "#72 (após #69)", "#72"),
 ("menu da Rede ausente", "visual", r"_rede menu da rede ausente", r"^(academico|financeiro)_rede$", "#68", "#68"),
 ("Buscar ausente", "visual", r"_busca buscar ausente", r"^(academico|financeiro)_busca$", "#68 (formulário carregado)", "#68"),
 ("Rede com quantidade 1", "visual", r"_busca rede limpa quantidade", r"^(academico|financeiro)_busca$", "#68 (diagnóstico)", "#68"),
 ("lista da Rede ilegível", "visual", r"_busca rede limpa lista ilegivel", r"^(academico|financeiro)_busca$", "#71", "#71"),
 ("Rede limpa 'ok' sem conclusão", "visual", r"_busca rede limpa ok$", r"^(academico|financeiro)_busca$", "sem PR identificado", None),
 ("nome não exato (Acad/Fin)", "visual", r"^(academico|financeiro)_busca rede limpa nome nao exato", r"^(academico|financeiro)_busca$", "#82 (#75/#76)", "#82"),
 ("tipo não XHR", "visual", r"_busca rede limpa tipo nao xhr", r"^(academico|financeiro)_busca$", "#86", "#86"),
 ("formulário ausente após o menu", "visual", r"^(academico|financeiro)_menu formulario ausente", r"^(academico|financeiro)_menu$", "#59 (espera 20 s); sem PR para as reincidências", "#59"),
 ("item de consulta ausente", "visual", r"_menu item de consulta ausente", r"^(academico|financeiro)_menu$", "#88 (não implantado)", None),
 ("cópia de requisição antiga (probe 302)", "visual", r"^(academico|inscricoes)_copia probe nao autenticado", r"^(academico|financeiro|inscricoes)_copia$", "#56 (Inscrições), #60 (Acad/Fin)", "#60"),
 ("módulo com sessão expirada (probe 302)", "sessão expirada", r"^financeiro_copia probe nao autenticado", r"^(academico|financeiro)_copia$", "nenhum", None),
 ("módulo indisponível", "sistema remoto (SIAA)", r"modulo_indisponivel", r"^(academico|financeiro)_busca$", "#68 (1 reabertura) → #82 (#81)", "#82"),
 ("Inscrições: formulário ausente", "visual", r"^inscricoes_menu formulario ausente", r"^inscricoes_menu$", "#52", "#52"),
 ("Inscrições: tela acadêmica na Rede", "visual", r"^inscricoes_rede", r"^inscricoes_rede$", "#54", "#54"),
 ("Inscrições: limpeza da Rede", "visual", r"^inscricoes_limpeza", r"^inscricoes_limpeza$", "#57", "#57"),
 ("Inscrições: nome não exato", "visual", r"^inscricoes_abertura .*nome nao exato", r"^inscricoes_abertura$", "#58", "#58"),
]
def exerc(e, rx):
    return any(re.match(rx, s.split(":")[0]) for s in e["et"])
def por_modulo(depois, rx):
    c = collections.Counter()
    for e in depois:
        for m in {s.split(":")[0].split("_")[0] for s in e["et"] if re.match(rx, s.split(":")[0])}:
            c[m] += 1
    return c
AB = {"academico": "A", "financeiro": "F", "inscricoes": "I"}
out = []
for rot, cls, pad, etx, pr, vfix in SIG:
    occ = [e for e in ex if re.search(pad, e["interr"])]
    if not occ: continue
    last = occ[-1]
    if vfix:
        t0 = INI[vfix]
        depois = [e for e in ex if e["t"] >= t0]
        pm = por_modulo(depois, etx)
        ex_n = f"{sum(1 for e in depois if exerc(e, etx))} exec (" + " ".join(f"{AB[m]}{n}" for m, n in sorted(pm.items())) + ")"
        rei = [e["rn"] for e in depois if re.search(pad, e["interr"])]
        antes = [e["rn"] for e in occ if e["t"] < t0]
        out.append((rot, cls, len(occ), last["t"][:16], last["rn"], last["v"], pr, ex_n, len(rei), ",".join(rei) or "-"))
    else:
        out.append((rot, cls, len(occ), last["t"][:16], last["rn"], last["v"], pr, "—", "—", "-"))
# Falhas antes da coleta (login/pré-login), classificadas à mão a partir dos registros
LOGIN = [
 ("pré-login: tela não reconhecida (Windows App/portal)", "visual (pré-login)", ["rn-8905d8fb","rn-e5d0405a","rn-87dafc3e","rn-51a21e23","rn-f1dc7cff","rn-f85bf395","rn-21f9433a","rn-94e52173","rn-8c60e3d0"], "#68 (moldura), #73 (carregamento), #82 (#80/#81)", "#82", "inicio"),
 ("callback OIDC: tempo esgotado na transição", "autenticação", ["rn-c42bcd7f"], "#74", "#73/74", "full"),
 ("janela do Edge remoto sem controles", "visual (pré-login)", ["rn-ea35641e"], "27/11 (pré-#52)", "#52", "inicio"),
 ("remoto desconectado", "infraestrutura", ["rn-280df26f"], "nenhum", None, None),
]
for rot, cls, ids, pr, vfix, pred in LOGIN:
    occ = [e for e in ex if e["rn"] in ids]
    last = occ[-1]
    if vfix:
        depois = [e for e in ex if e["t"] >= INI[vfix]]
        ex_n = sum(1 for e in depois if (e["full"] if pred == "full" else bool(e["et"]) or e["full"]))
        rei = [e["rn"] for e in depois if e["rn"] in ids]
        out.append((rot, cls, len(occ), last["t"][:16], last["rn"], last["v"], pr, ex_n, len(rei), ",".join(rei) or "-"))
    else:
        out.append((rot, cls, len(occ), last["t"][:16], last["rn"], last["v"], pr, "—", "—", "-"))
print("| Assinatura | Classe | Execuções | Última | Execução | Versão | PR que trata | Execuções posteriores que exercitaram a etapa | Reincidências |")
print("|---|---|---|---|---|---|---|---|---|")
for r in out:
    print("| " + " | ".join(str(x) for x in r[:9]) + (f" ({r[9]})" if r[9] != "-" else "") + " |")
print()
print("execucoes por versao:")
import collections
c = collections.Counter((e["v"], e["est"]) for e in ex)
for n, _ in VERS:
    tot = sum(v for (vv, _), v in c.items() if vv == n)
    if tot: print(f"  {n}: {tot} ({c.get((n,'concluida'),0)} concluidas)")
print("pos-#86 etapas:", [ (e["rn"], [s for s in e["et"] if "busca" in s or "menu" in s]) for e in ex if e["v"] == "#86"])
print("pos-#82 busca exercitada:", [(e["rn"], [s for s in e["et"] if s.endswith("_busca:ok") or s.endswith("_busca:x")]) for e in ex if e["v"] in ("#82", "#86")])
print("sem log:", sum(1 for e in ex if not e["et"] and e["interr"] == "-" and not e["full"] and e["est"] != "concluida"))
