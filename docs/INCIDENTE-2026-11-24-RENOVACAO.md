# Incidente 24/11/2026 — renovação presa (Financeiro 302, Acadêmico reexpirado)

Horários em UTC (BRT = UTC−3). Investigação só com leitura; nenhum login, liberação, publicação ou deploy.

## Fatos

- Keepalive: os dois módulos válidos até 01:02; às 01:08 os dois `302` → episódio `ep-afdc900f…`
  (`sessao_expirada`).
- Execução automática `rn-33e2…` (01:08–01:11): login concluído às 01:09; Acadêmico coletado (HTTP 200),
  validado e publicado → `resolvido=true` às 01:11:59. Financeiro: menu ok, confirmação
  `formulario=sim aba=financeiro destaque=ausente`, filtro da Rede confirmado (`consultatesouraria.jsf`),
  busca com `requisicao 200 ja visivel financeiro` (sem clicar Buscar, 2,6 s), cópia ok, sonda **302**
  (`redirect_sessao_expirada_ou_apm`) → nada publicado; Financeiro bloqueado (`falha_execucao`).
- Acadêmico válido de 01:13 a 02:47 (última verificação antes do fim da agenda); expirado desde a manhã
  de 24/11, com evidência válida sobre o cookie publicado.
- Estado em 24/11 ~14:50: `alvos.liberar = [financeiro]`, `alvos.renovar_agora = [financeiro]`,
  `automatica = []`, `proxima_acao = revisar_e_liberar`. O episódio só termina com todos os módulos resolvidos:
  **operação presa** — nenhuma ação atingia o Acadêmico.
- Aviso: #64 gravado em 24/11 01:13:33 (22:13 BRT de 23/11), urgente, só para Fabio e Marcelo. Fabio marcou como
  lido em 24/11 14:46:20 (11:46 BRT); Marcelo não leu. **Marcação de leitura não comprova popup exibido.**

## Causa do 302 (conclusão corrigida)

- Nas 8 execuções com coleta financeira: as 6 com HTTP 200 tiveram `destaque=financeiro`; as 2 falhas
  (19/11 rn-fb3935cc e 24/11 rn-33e2) tiveram `destaque=ausente`. `module_confirmed` só recusa contradição
  (`destaque` diferente), então segue com o destaque ausente.
- `requisicao 200 ja visivel financeiro` apareceu também nas 6 coletas bem-sucedidas. **Isso não exclui** que,
  nesta ocorrência, a linha já visível fosse uma requisição antiga (anterior ao login das 01:09), com cookie
  antigo: nas execuções boas a aba confirmada garantia que a linha visível era da página atual; com a aba
  ambígua, essa garantia não existe.
- **Hipótese mais provável (não comprovada):** com a aba ativa ambígua, a Rede/cópia aproveitou uma requisição
  200 preexistente com cookie anterior ao login → sonda 302. Não há captura da lista para provar (o log não
  registra horário nem origem da linha copiada).

## Correção A (PRs separados, sem deploy)

Reexpiração de módulo resolvido + alvos confirmados em "Renovar agora"/"Liberar"
(`fix/reexpiracao-modulo-resolvido` na API e `fix/renovacao-alvos-confirmados` no painel).

## Proposta C (não implementada) — aba financeira confirmada e requisição nova

Objetivo: nunca copiar uma requisição que pode ser anterior à sessão atual.

1. **Confirmação da aba:** depois de abrir o módulo pelo menu, se `destaque=ausente` (ambíguo), clicar uma vez na
   aba identificada como do módulo e reler. Destaque confirmado → segue o fluxo atual. Ainda ambíguo → segue
   pelo caminho seguro (item 2). Contradição → para como hoje (`_refuse_screen`).
2. **Requisição nova no caminho ambíguo:** não usar o atalho `requisicao 200 ja visivel`. Com a Rede filtrada,
   limpar a lista da Rede (botão "Limpar" do DevTools, lido por OCR, ou o atalho equivalente com o foco no
   DevTools), confirmar a lista vazia por OCR, clicar Buscar uma vez e esperar a linha 200 nova. Lista que não
   esvazia → parada segura com diagnóstico (sem copiar).
3. **Cópia:** só da linha nova; a sonda continua obrigatória antes de publicar.
4. **Diagnóstico sanitizado:** `aba=…`, `destaque=…`, `destaque_apos_clique=…`, `caminho=atalho|requisicao_nova`,
   `linhas_antes_da_limpeza=N`, `lista_vazia=sim|nao`, `linha_nova=sim|nao`; recorte da barra de abas e do
   cabeçalho da Rede com dígitos/e-mails mascarados (mesma sanitização de `_recorte_devtools`). Nunca cookie,
   cURL, ViewState ou dados de aluno.
5. **Escopo e risco:** só executor (`collect_flow.py`); acadêmico e financeiro usam a mesma regra. O caminho
   seguro custa alguns segundos e um clique extra só quando ambíguo. Não altera login, agenda, retries ou
   publicação.
6. **Testes:** fixtures sanitizadas da barra de abas com e sem destaque; lista da Rede com linha preexistente e
   lista limpa; parada segura quando a lista não esvazia; regressão do caminho confirmado (sem mudança).
   Validação ao vivo só numa execução natural ou numa prova autorizada.

## Fora deste marco

- B (recuo das verificações de sessões expiradas/bloqueadas).
- Recuperação dos dois módulos: aguarda a correção A implantada e autorização.
