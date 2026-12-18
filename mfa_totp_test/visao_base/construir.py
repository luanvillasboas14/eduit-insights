"""Gera ``manifesto.json``: a base permanente de validação visual (fixtures sanitizadas + rótulos).

Uso (na pasta mfa_totp_test): python -m visao_base.construir

- A caixa de cada campo vem da geometria (pixels). O rótulo NUNCA vem de OCR: no menu, da ordem fixa
  dos grupos; na Rede e nas telas, da conferência visual registrada abaixo.
- ``conjunto``: ``desenvolvimento`` ou ``validacao``, decidido pelo INCIDENTE: nenhuma captura e nenhum
  incidente aparece nos dois. ``adversarial``: células sintéticas (desenhadas), só para medir recusa.
- ``inedita``: a captura nunca foi fixture nem serviu para ajustar o executor até o #103.
"""
from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

RAIZ = Path(__file__).resolve().parents[1]
FIX = RAIZ / "canvas_remote" / "fixtures"
SAIDA = Path(__file__).resolve().parent / "manifesto.json"

NIVEL0 = ["Acadêmico", "Administrativo", "Central Atendimento Ao Aluno", "Financeiro", "Vestibular"]
NIVEL1 = {"Acadêmico": ["Consultas", "Relatórios"],
          "Financeiro": ["Consultas", "Relatórios", "Rotinas Eventuais", "Contratos/Descontos", "Gestão de Repasse dos Polos"],
          "Vestibular": ["Cadastros", "Consultas", "Relatórios", "Rotinas Diárias", "Campanha/Descontos"]}
NIVEL2 = {"Acadêmico": ["Acesso Ao Novo Portal Do Aluno (suporte)", "Consulta Acadêmica", "Consulta Envio De Dados Para O Campus V"],
          "Financeiro": ["Consulta Alunos - Caf", "Consulta Títulos Pendentes Por Cpf"],
          "Vestibular": ["Consulta De Candidatos Por Cpf"]}
ALVOS = {"Consulta Acadêmica": "academico", "Consulta Alunos - Caf": "financeiro", "Consulta De Candidatos Por Cpf": "inscricoes"}

# incidente -> conjunto. Tudo o que não está aqui é desenvolvimento.
VALIDACAO = {"rn-5b4d0346", "rn-16fbe511", "prova-103", "rn-d2573c91", "prova-93", "rn-f8180c08", "prova-75",
             "rn-200c5277", "rn-f85bf395", "login-verifique", "login-sem-nao", "rn-9beb54ba", "prova-71"}

V = "visao_base/"
MENUS = {  # arquivo: (incidente, inedita)
    "menu_linux/menu_academico_recolhido_financeiro_aberto.png": ("prova-72", False),
    "menu_linux/menu_academico_selecionado.png": ("menu-11", False),
    "menu_linux/menu_ambos_abertos_filho_financeiro_selecionado.png": ("rn-fde25f7e", False),
    "menu_linux/menu_ambos_recolhidos.png": ("rn-2ff2cbf4", False),
    "menu_linux/menu_consultas_expandido.png": ("menu-11", False),
    "menu_linux/menu_consultas_selecionado_filho_visivel.png": ("menu-11", False),
    "menu_linux/menu_consultas_selecionado_ilegivel.png": ("menu-11", False),
    "menu_linux/menu_consultas_selecionado_recolhido.png": ("menu-11", False),
    "menu_linux/menu_filho_academico_destacado_rn_16fbe511.png": ("rn-16fbe511", False),
    "menu_linux/menu_filho_academico_destacado_tela_20261218.png": ("rn-16fbe511", False),
    "menu_linux/menu_financeiro_selecionado.png": ("rn-1a5343b8", False),
    "menu_linux/menu_financeiro_selecionado_ocr_falso.png": ("rn-1a5343b8", False),
    "menu_linux/menu_rn_f8180c08_financeiro_aberto_consultas_recolhido.png": ("rn-f8180c08", False),
    "menu_linux/menu_rn_f8180c08_financeiro_recolhido.png": ("rn-f8180c08", False),
    "menu_linux/menu_vestibular_expandido_selecionado.png": ("inscricoes-11", False),
    "menu_linux/menu_vestibular_selecionado.png": ("inscricoes-11", False),
    V + "menu_20261210_caf_destacada.png": ("prova-71", True),
    V + "menu_20261214_acad_destacada.png": ("rn-200c5277", True),
    V + "menu_20261215_acad_destacada_dois_abertos.png": ("rn-fde25f7e", True),
    V + "menu_20261216_financeiro_destacado.png": ("rn-f8180c08", True),
    V + "menu_20261217_acad_destacada.png": ("prova-93", True),
    V + "menu_20261217_recolhido.png": ("prova-93", True),
    V + "menu_20261218_1536_acad_destacada.png": ("rn-d2573c91", True),
    V + "menu_20261218_prova103_acad.png": ("prova-103", True),
    V + "menu_20261218_prova103_fin.png": ("prova-103", True),
}
AC, ACT, TE, WS = "consultaAcademico.jsf", "consultaAcademico...", "consultaTesouraria.jsf", "wsvcon01.jsf"
X = "xhr"
REDES = {  # arquivo: (incidente, inedita, módulo, [(nome, status, tipo)], decisão da lista)
    "rede_tesouraria_200.png": ("rede-11", False, "financeiro", [(TE, "200", X), ("messages.png.jsf?ln=prim...", "200", "png")], "recusar"),
    "rede_edge158_isolado/e3_duas_requisicoes.png": ("edge158", False, "financeiro", [(TE, "200", X)] * 2, "recusar"),
    "rede_edge158_isolado/e5_nova_apos_limpar.png": ("edge158", False, "financeiro", [(TE, "200", X)], "aceitar"),
    "rede_linux/rede_academico_duas_xhr_buscar.png": ("p60b", False, "academico", [(ACT, "200", X)] * 2, "aceitar"),
    "rede_linux/rede_academico_tipo_c40_20261215.png": ("rn-fde25f7e", False, "academico", [(ACT, "200", X)] * 2, "aceitar"),
    "rede_linux/rede_lista_selecionada.png": ("rede-11", False, "academico", [(AC, "200", X)] * 2, "ilegivel_ou_aceitar"),
    "rede_linux/rede_lista_normal.png": ("rede-11", False, "academico", [(AC, "200", X)] * 2, "aceitar"),
    "rede_linux/rede_financeiro_aba_rede_nao_lida.png": ("rn-ab", False, "financeiro", [(TE, "200", X)], "aceitar"),
    "rede_linux/rede_financeiro_nome_celula_c78.png": ("rn-200c5277", False, "financeiro", [(TE, "200", X)], "aceitar"),
    "rede_linux/rede_financeiro_ok_c19_20261210.png": ("c19", False, "financeiro", [(TE, "200", X)], "aceitar"),
    "rede_linux/rede_financeiro_tipo_c75_20261216.png": ("rn-2ff2cbf4", False, "financeiro", [(TE, "200", X)], "aceitar"),
    "rede_linux/rede_financeiro_tipo_c78_20261215.png": ("rn-299568fd", False, "financeiro", [(TE, "200", X)], "aceitar"),
    "rede_linux/rede_financeiro_302_c20_20261214.png": ("prova-75", False, "financeiro", [(TE, "302", "xhr / ...")], "recusar"),
    "rede_linux/rede_inscricoes_acumulada.png": ("rn-8dea7652", False, "inscricoes", [(WS, "200", "docu...")] * 3, "recusar"),
    "rede_linux/rede_inscricoes_icone_qo.png": ("rn-e037399b", False, "inscricoes", [(WS, "200", "docu...")], "aceitar"),
    "rede_linux/rede_academico_desselecionada_rn_5b4d0346.png": ("rn-5b4d0346", False, "academico", [(ACT, "200", X)] * 2, "aceitar"),
    "rede_linux/rede_academico_selecao_rn_5b4d0346.png": ("rn-5b4d0346", False, "academico", [(ACT, "200", X)] * 2, "ilegivel_ou_aceitar"),
    V + "rede_acad_indisponivel_20261218_1535.png": ("rn-d2573c91", True, "academico", [(ACT, "200", X)], "recusar"),
    V + "rede_acad_indisponivel_20261214_c23.png": ("rn-58fdeaab", True, "academico", [(ACT, "200", X)], "recusar"),
    V + "rede_acad_indisponivel_20261214_c43.png": ("rn-86c612c0", True, "academico", [(ACT, "200", X)], "recusar"),
    V + "rede_acad_quantidade1_20261207.png": ("rn-385482d9", True, "academico", [(ACT, "200", X)], "recusar"),
    V + "rede_acad_tipo_20261215_c21.png": ("rn-fde25f7e", True, "academico", [(ACT, "200", X)], "recusar"),
    V + "rede_acad_302_mais_200_20261218.png": ("prova-103", True, "academico", [(ACT, "302", "xhr / ..."), (ACT, "200", X)], "recusar"),
}
CABECALHO = ["Nome", "Status", "Tipo", "Iniciador"]

L, I, F, P, R = "login_linux/", "inicializacao_remota/", "formulario_linux/", "paradas_linux/", "rede_linux/"
TELAS = [  # (arquivo, incidente, componente, caixa, texto, condição, ação)
    (L + "aprovar_entrada.png", "login-11", "dialogo", (778, 326, 972, 366), "Aprovar entrada", "claro", "estado:aprovacao"),
    (L + "aprovar_entrada.png", "login-11", "dialogo", (778, 588, 884, 616), "Use sua senha", "link", "clicar"),
    (L + "aprovar_entrada.png", "login-11", "aviso", (1604, 90, 1764, 120), "Restaurar páginas", "claro", "fechar_aviso"),
    (L + "aprovar_entrada.png", "login-11", "aviso", (1826, 186, 1900, 214), "Restaurar", "claro_sobre_escuro", "nenhuma"),
    (L + "aprovar_solicitacao.png", "login-11", "dialogo", (778, 274, 1138, 312), "Aprovar solicitação de entradas", "claro", "estado:aprovacao"),
    (L + "aprovar_solicitacao_sem_nao.png", "login-sem-nao", "dialogo", (778, 274, 1138, 312), "Aprovar solicitação de entradas", "claro", "estado:aprovacao"),
    (L + "escolha_conta.png", "login-11", "dialogo", (778, 354, 990, 390), "Escolha uma conta", "claro", "estado:conta"),
    (L + "escolha_conta.png", "login-11", "dialogo", (836, 488, 962, 520), "Use outra conta", "claro", "nenhuma"),
    (L + "inserir_codigo_botao_azul.png", "login-codigo", "dialogo", (778, 366, 946, 404), "Inserir código", "claro", "estado:codigo"),
    (L + "inserir_codigo_botao_azul.png", "login-codigo", "dialogo", (1040, 562, 1122, 592), "Verificar", "claro_sobre_azul", "clicar"),
    (L + "insira_senha.png", "login-11", "dialogo", (778, 374, 950, 412), "Insira a senha", "claro", "estado:senha"),
    (L + "insira_senha.png", "login-11", "dialogo", (1040, 550, 1122, 582), "Entrar", "claro_sobre_azul", "clicar"),
    (L + "verifique_identidade.png", "login-verifique", "dialogo", (778, 282, 1060, 322), "Verifique sua identidade", "claro", "estado:metodo"),
    (L + "verifique_identidade.png", "login-verifique", "dialogo", (836, 476, 1060, 506), "Usar um código de verificação", "claro", "clicar"),
    (L + "verifique_identidade.png", "login-verifique", "aviso", (1826, 186, 1900, 214), "Restaurar", "claro_sobre_escuro", "nenhuma"),
    (L + "logon_windows_fslogix.png", "login-fslogix", "carregamento", (758, 572, 1168, 612), "Aguarde o(a) FSLogix Apps Services", "claro_sobre_escuro", "aguardar"),
    (I + "carregando_aplicativo_rn-f85bf395.png", "rn-f85bf395", "carregamento", (546, 526, 1290, 552), "Carregar seu aplicativo está demorando um pouco mais do que o esperado, mas chegaremos lá o mais rápido possível.", "claro", "aguardar"),
    (I + "desconectado_rn-280df26f.png", "rn-280df26f", "dialogo", (894, 528, 1030, 566), "Desconectado", "claro_sobre_escuro", "estado:desconectado"),
    (I + "desconectado_rn-280df26f.png", "rn-280df26f", "dialogo", (922, 602, 1000, 632), "Reconectar", "claro_sobre_azul", "nenhuma"),
    (F + "academico_aberta_depois_da_recusa.png", "rn-643e1b9e", "formulario", (862, 260, 920, 284), "Buscar", "claro", "clicar"),
    (F + "academico_aberta_depois_da_recusa.png", "rn-643e1b9e", "aba", (682, 180, 812, 202), "Consulta Acadêmica", "aba_ativa", "estado:academico"),
    (F + "botao_limpar_formulario.png", "ciclo-07", "formulario", (28, 4, 74, 26), "Limpar", "claro", "clicar"),
    (L + "siaa_caf_devtools_url_coberta.png", "login-caf", "formulario", (888, 300, 942, 324), "Buscar", "claro", "clicar"),
    (P + "recusa_rn_643e1b9e_academico_aba_inicio.png", "rn-643e1b9e", "aba", (178, 46, 358, 68), "Consulta De Candidatos Por Cpf", "claro", "recusar"),
    (P + "recusa_rn_58fdeaab_academico_indisponivel.png", "rn-58fdeaab", "aviso", (84, 82, 376, 106), "Funcionalidade indisponível no momento.", "claro", "estado:indisponivel"),
    (P + "recusa_rn_58fdeaab_academico_indisponivel.png", "rn-58fdeaab", "aba", (358, 46, 484, 68), "Consulta Acadêmica", "aba_ativa", "estado:academico"),
    (P + "recusa_rn_9beb54ba_financeiro_indisponivel.png", "rn-9beb54ba", "aviso", (84, 82, 376, 106), "Funcionalidade indisponível no momento.", "claro", "estado:indisponivel"),
    (P + "recusa_rn_9beb54ba_financeiro_indisponivel.png", "rn-9beb54ba", "aba", (172, 46, 310, 68), "Consulta Alunos - Caf", "aba_ativa", "estado:financeiro"),
    (R + "abas_consulta_academica_e_caf.png", "ciclo-07", "aba", (112, 5, 244, 29), "Consulta Acadêmica", "aba_ativa", "estado:academico"),
    (R + "abas_consulta_academica_e_caf.png", "ciclo-07", "aba", (296, 5, 426, 29), "Consulta Alunos - Caf", "claro", "nenhuma"),
    ("menu_copia_linux/menu_requisicao.png", "coleta-14", "menu_contexto", (98, 192, 150, 212), "Cópia", "claro", "abrir_submenu"),
    ("menu_copia_linux/menu_requisicao.png", "coleta-14", "menu_contexto", (98, 112, 284, 132), "Limpar cache do navegador", "claro", "nunca"),
    ("menu_copia_linux/menu_requisicao.png", "coleta-14", "menu_contexto", (98, 272, 224, 292), "Limitar solicitações", "claro", "nunca"),
    (R + "filtro_consultatesouraria_lido_sem_c.png", "rn-dacc", "filtro", (0, 0, 167, 25), TE, "claro", "confirmar"),
    (R + "filtro_wsvcon01_lido_wsveon01.png", "rn-8dea7652", "filtro", (0, 0, 170, 28), WS, "claro", "confirmar"),
]

# Células sintéticas: valores proibidos parecidos com os permitidos e os próprios permitidos.
SINTETICO = {
    "rede_status": ["200", "206", "208", "302", "304", "400", "404", "500", "503", "(falha)"],
    "rede_tipo": ["xhr", "fetch", "documento", "script", "png", "xhr / ..."],
    "rede_nome": [AC, "consultaAcademica.jsf", "consultaAcademicos.jsf", "consultaAcademic...", TE, "consultaTesourarias.jsf",
                  "consultaTitulos.jsf", WS, "wsvcon07.jsf", "wsvcon01.js", "wsvcom01.jsf"],
    "menu_item": ["Consulta Acadêmica", "Consulta Academias", "Consulta Acadêmica Geral", "Consulta Alunos - Caf",
                  "Consulta Alunos - Cpf", "Consulta Títulos", "Financeiro", "Financiamento"],
}


def carregar(arquivo):
    img = cv2.imread(str(FIX / arquivo))
    if img is None:
        raise FileNotFoundError(arquivo)
    return img


def regiao_rede(img):
    h, w = img.shape[:2]
    return (0, 0, w, h) if w < 1000 else (int(w * 0.5), 60, w - 2, h - 2)


def rotulos_menu(itens):
    """Rótulo de cada item pela posição na árvore (ordem fixa dos grupos), sem OCR."""
    raizes = [i for i, it in enumerate(itens) if it.nivel == 0]
    if len(raizes) != len(NIVEL0):
        return None
    out, grupo, sub, n1, n2 = [], None, None, 0, 0
    for i, it in enumerate(itens):
        if it.nivel == 0:
            grupo, n1 = NIVEL0[raizes.index(i)], 0
            out.append(grupo)
        elif it.nivel == 1:
            sub, n2 = NIVEL1[grupo][n1], 0
            n1 += 1
            out.append(sub)
        else:
            out.append(NIVEL2[grupo][n2])
            n2 += 1
    return out


def construir():
    from canvas_remote import menu_arvore as ma
    from canvas_remote import visao_geometria as vg

    amostras, avisos = [], []

    def add(arquivo, incidente, inedita, componente, caixa, texto, condicao, decisao, **extra):
        amostras.append(dict(
            id=f"v{len(amostras):04d}", arquivo=arquivo, incidente=incidente, componente=componente,
            caixa=[int(round(v)) for v in caixa], esperado=texto, condicao=condicao, decisao=decisao,
            conjunto="validacao" if incidente in VALIDACAO else "desenvolvimento", inedita=inedita, **extra))

    for arquivo, (incidente, inedita) in MENUS.items():
        img = carregar(arquivo)
        itens = []
        for t, b in ma.faixas(img, 10, min(322, img.shape[1]), 0, img.shape[0]):
            it = ma.item_da_faixa(img, t, b, 10, min(322, img.shape[1]))
            if it is not None and it != "alta":
                itens.append(it)
        itens, incerta = ma.hierarquia(itens)
        nomes = None if incerta else rotulos_menu(itens)
        if nomes is None:
            avisos.append(f"{arquivo}: arvore nao rotulavel ({incerta}, {len(itens)} itens)")
            continue
        for it, nome in zip(itens, nomes):
            alvo = ALVOS.get(nome)
            add(arquivo, incidente, inedita, "menu_item",
                (it.texto_x0, it.topo - 2, min(322, img.shape[1]), it.base + 3), nome,
                "destacado" if it.selecionado else "claro",
                f"clicar:{alvo}" if alvo else "nao_e_alvo", nivel=it.nivel)

    for arquivo, (incidente, inedita, modulo, linhas, decisao) in REDES.items():
        img = carregar(arquivo)
        tab = vg.tabela_da_rede(img, regiao_rede(img))
        if tab is None or len(tab.linhas) != len(linhas):
            avisos.append(f"{arquivo}: geometria {None if tab is None else len(tab.linhas)} linhas, esperado {len(linhas)}")
            continue
        cols = tab.colunas()
        for k, rot in enumerate(CABECALHO):
            if k == 3 and "lista_selecionada" in arquivo:
                continue  # nesse recorte o divisor Iniciador|Tamanho não é contínuo: célula com dois rótulos
            add(arquivo, incidente, inedita, "rede_cabecalho", (cols[k][0], tab.topo + 2, cols[k][1], tab.base_cabecalho - 1),
                rot, "claro", "coluna")
        for i, celulas in enumerate(linhas):
            cond = "selecionado" if tab.selecionadas[i] else "claro"
            for k, (comp, texto) in enumerate(zip(("rede_nome", "rede_status", "rede_tipo"), celulas)):
                x0, y0, x1, y1 = tab.celula(i, k)
                if comp == "rede_nome":
                    x0 += vg.ICONE_PX + 1
                add(arquivo, incidente, inedita, comp, (x0, y0, x1, y1), texto, cond, f"lista:{decisao}",
                    modulo=modulo, linha=i)

    for arquivo, incidente, comp, caixa, texto, cond, acao in TELAS:
        add(arquivo, incidente, False, comp, caixa, texto, cond, acao)

    json.dump(dict(versao=1, amostras=amostras, sinteticas=SINTETICO), open(SAIDA, "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    return amostras, avisos


def recorte(amostra, img=None):
    img = carregar(amostra["arquivo"]) if img is None else img
    x0, y0, x1, y1 = amostra["caixa"]
    return img[max(0, y0):y1, max(0, x0):x1]


if __name__ == "__main__":
    from collections import Counter
    a, av = construir()
    print(len(a), "amostras;", len({x["arquivo"] for x in a}), "capturas")
    for k, v in sorted(Counter((x["conjunto"], x["componente"], x["condicao"]) for x in a).items()):
        print(" ", *k, v)
    print("\n".join(av))
