"""#128 com e sem #110: folga até o prazo de 480 s e efeito nos prazos C e F. Só aritmética, offline.

Fatos: duração total e soma das leituras (lista da Rede + página do canvas) de três renovações reais.
Estimativas: fator de aceleração. "servidor" = medida do próprio #110 no servidor (medianas 3,0-6,9 s ->
2,7-3,3 s); "2 CPUs" e "1 CPU" = benchmark local de 27/12 na imagem do executor. A economia é TETO: parte
das leituras ocorre dentro de esperas por página, que não encurtam."""
import sim_janeiro_ag as s
REAIS = {"18/12 13:41Z": (437.3, 139.4 + 36.5), "18/12 00:24Z": (232.1, 53.5 + 26.6), "21/12 10:30Z": (404.2, 153.8 + 31.2)}
FATOR = {"servidor, minimo (1,1x)": 1.1, "2 CPUs (1,6x)": 1.6, "servidor, maximo (2,1x)": 2.1, "1 CPU (3,3x)": 3.3}
print("| Renovação real | Total s | Leitura s | Folga até 480 s |", " | ".join(f"Economia {k}" for k in FATOR), "|\n|" + "---|" * (4 + len(FATOR)))
for n, (tot, ocr) in REAIS.items():
    print(f"| {n} | {tot:.0f} | {ocr:.0f} ({100*ocr/tot:.0f} %) | {480-tot:.0f} | " + " | ".join(f"{ocr*(1-1/f):.0f} s (folga {480-tot+ocr*(1-1/f):.0f})" for f in FATOR.values()) + " |")
print("\n| Cfg (sem pessoa) | cenário | #110 | Acad. % | Fin. % | min fora/dia |\n|---|---|---|---|---|---|")
for i, nome in ((0, "favorável"), (1, "central"), (2, "desfavorável")):
    for c in "CDE":
        for liga in (0, 1):
            v = s.cenario(i)
            if liga:  # [H] a folga recuperada evita metade dos cortes por prazo; a VM longa é espera externa: não muda
                v = {**v, "s_lenta": v["s_lenta"] / 2, "p_estouro": v["p_estouro"] / 2, "p_rede_lenta": v["p_rede_lenta"] / 3}
            d = s.dia(c, v); print(f"| {c} | {nome} | {'com' if liga else 'sem'} | {d['disp_a']:.1f} | {d['disp_f']:.1f} | {d['min_indisp']:.0f} |")
