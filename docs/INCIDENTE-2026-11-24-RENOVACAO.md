# Incidente 24/11/2026 — renovação presa (Financeiro 302, Acadêmico reexpirado)

Horários em UTC (BRT = UTC−3). A investigação (seções até "Fora deste marco") foi só com leitura. A implantação
da correção A e a recuperação assistida, autorizadas depois, estão na seção final.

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
  lido em 24/11 14:46:20 (11:46 BRT); Marcelo não tinha lido até ~14:50 e marcou como lido às 15:53:55.
  **Marcação de leitura não comprova popup exibido.**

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

## Correção A (implantada em 24/11 — ver seção final)

Reexpiração de módulo resolvido + alvos confirmados em "Renovar agora"/"Liberar"
(API #36 `fix/reexpiracao-modulo-resolvido`, painel #142 `fix/renovacao-alvos-confirmados`).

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
- (Recuperação dos dois módulos: feita depois da correção A — ver seção final.)

---

## Implantação da correção A e recuperação assistida (24/11, 15:14–16:20 UTC)

Autorizadas pelo usuário. Renovações suspensas durante a troca (v16 → v17) e restauradas ao final
(`ativa=true`, `suspensa=false`, v18).

### Versões
- API #36: head `8a7347d` → merge `f75da78` (`main`); um Deploy do Compose `eduit_insights` (o 1º clique, logo
  após o login no EasyPanel, não disparou — confirmado no histórico de deploys antes do 2º); contêineres
  recriados às 15:49:38. `renovacao.py` `4f5890140f` e `diagnostico.py` `882b86779a` iguais à `main` nos 4
  serviços. Saúde, agenda (`4fe476b864e3eb66`), sessões e históricos preservados.
- Painel #142: head `ffcbd6e` → merge `adf758b` (`master`); workflow 45430158566 ok; imagem `b7cf0021e27d`;
  hashes iguais à `master`; `SIAA_AVISOS_INCIDENTES=1` preservada.

### Backups (`docker save`) — `/var/lib/siaa-retencao/pre-reexpiracao-20261124/`
| Arquivo | sha256 |
|---|---|
| `api.tar.gz` (4 imagens `banco_eduit_insights-*:pre-reexpiracao`) | `2a424c57e89c4c07bf04c95f9d0585b135d9ec4e076e812246745be80659a7c3` |
| `painel.tar.gz` (`ghcr.io/mfpi1209/dcz-crm-sync:pre-reexpiracao`, imagem `cc6823366cc4`) | `b435909a949c2558232af74bd6d409362029f3f764b81f25288f2e77c744611f` |
| `IDS.txt` | `d3402a6f89d0a909f9fcbc3b10627a8048a5f5698e0bc56b6f4b4c406721a1b5` |

Contêineres de retenção (Exited): `siaa-retencao-pre-reexpiracao-{keepalive,insights-api,session-api,alertas,painel}`.

### Antes da recuperação
- Depois do deploy da API: Acadêmico reaberto (`reexpirado_em` 15:44:26, sem bloqueio, tentativa consumida);
  Financeiro bloqueado; `renovar_agora` e `liberar` = Acadêmico e Financeiro; `automatica` vazia.
- Painel (Conexão SIAA, admin): "Renovar agora atinge: Acadêmico e Financeiro"; Acadêmico "Expirou de novo
  (… só por ação manual)". Os dois módulos em 302 às 16:04 (evidência atual). "Liberar" não foi usado.

### Recuperação (um único pedido manual)
- 16:06, pelo botão "Renovar agora" do painel; confirmação exibida: "Módulos atingidos: Acadêmico e Financeiro".
- Execução `rn-beea82f…` (manual): login local e remoto, coleta e publicação dos dois. **`concluida`/`completo`
  às 16:11:23**: Acadêmico 200/publicado/validado; Financeiro 200/publicado/validado
  (`confirmacao … destaque=financeiro`). Episódio encerrado.
- Keepalive às 16:11:40: acadêmico e financeiro 200 (`disponivel`); inscrições `sessao_expirada` (manual).
- Alertas: incidente de renovação recuperado na API às 16:11:50; no painel, o aviso #64 foi reescrito como
  "SIAA recuperado: Renovação SIAA bloqueada" (normal, expira em 01/12) às 16:12:29.
- Próximo ciclo agendado do keepalive às 16:19:08 (~7,5 min): acadêmico e financeiro 200 (`disponivel`).
- Estado final: renovação `ativa=true`, `suspensa=false` (v18), sem episódio nem execução; monitor sem
  incidentes abertos; agenda, sessões e históricos preservados.

- Conferência às 16:29: Acadêmico e Financeiro `valida` (ciclo agendado 16:26:44, 200); última renovação
  `rn-beea82f…` `concluida`/`completo`; sem execução, episódio, `atual.json` ou trava da prova ocupada; monitor sem
  incidentes; agenda com o mesmo hash. Inscrições `atualizacao_manual` (302, fluxo manual).

### O que foi validado ao vivo
- Reabertura do módulo reexpirado (Acadêmico) só com evidência atual, sem tentativa automática.
- "Renovar agora" exibindo e atingindo os dois módulos; uma execução manual, sem automática duplicada.
- Publicação e validação dos dois; episódio encerrado; aviso #64 reescrito como recuperado.

### Pendências (não validadas)
- Caminho "Liberar" com alvos confirmados (uma tentativa por módulo) não foi usado ao vivo.
- Causa do 302: hipótese consistente (na recuperação, `destaque=financeiro` e coleta 200), mas não comprovada; o
  atalho `requisicao 200 ja visivel` continuou sendo usado (com a aba confirmada).
  Em 25/11 (`rn-953d3b65`) houve aba ambígua com o atalho e coleta 200 (ver a seção de 25/11).
- Proposta C (aba financeira ambígua → requisição nova) não implementada; B (recuo das verificações) fora.
- Filtro da Rede (#24): a âncora não foi exercitada (rótulo lido normalmente).
- Popup de incidente real no painel continua não comprovado (há registro de leitura do aviso #64 por Fabio e
  Marcelo; leitura não prova popup).

## Evidência de 25/11 — duas renovações automáticas completas (sem a proposta C)

Lido em 25/11 às 12:23 UTC, só por consulta (`/renovacao/status`, `renovacao_execucoes.jsonl` e linhas não
sensíveis de `rn-*.log`). Nada foi forçado nem alterado.

| Execução | Tipo / motivo | Início–fim (UTC) | BRT | Login | Acadêmico | Financeiro |
|---|---|---|---|---|---|---|
| `rn-953d3b65…` (ep `ep-f3bf28d6…`) | automática / `sessao_expirada` | 25/11 02:10:10–02:14:13 | 24/11 23:10–23:14 | ok | publicação ok, validada, 200 | publicação ok, validada, 200 |
| `rn-4766ed85…` (ep `ep-398f4de6…`) | automática / `sessao_expirada` | 25/11 10:30:18–10:34:06 | 25/11 07:30–07:34 | ok | publicação ok, validada, 200 | publicação ok, validada, 200 |

- As duas terminaram `concluida`/`completo`, e as consultas dos consumidores voltaram 200 sem login: acadêmico
  encontrado, com 4 iframes; financeiro com 0 vencidos, 0 a vencer e 30 pagos.
- Estado às 12:23 UTC: renovação ativa e não suspensa (versão 18). Sem execução em andamento e sem episódio
  (`monitorando`). Keepalive às 12:20:24 com Acadêmico e Financeiro em 200 `disponivel`. Inscrições em 302,
  que é o fluxo manual.
- **Não atribuir à proposta C:** o executor em produção não contém C. O `collect_flow.py` do contêiner tem
  sha256 `f23af793…` e não tem `_gerar_consulta_nova`, e o PR #38 continua sem merge e sem deploy. As
  renovações rodaram com o código da correção A (API e painel) e do #24 (executor).
- Confirmação da aba Financeiro: em `rn-4766ed85` foi `destaque=financeiro`. Em `rn-953d3b65` foi
  **`destaque=ausente`**, com o atalho `requisicao 200 ja visivel financeiro`, e mesmo assim a coleta deu 200 e a
  publicação foi validada.
- Efeito sobre a hipótese do 302: contando as 8 coletas da investigação, a recuperação `rn-beea82f` e estas
  duas, há 3 coletas com aba ambígua. Duas deram 302 e uma deu 200. Logo, a aba ambígua com reaproveitamento da
  linha visível **nem sempre** falha. Isso é compatível com a hipótese (só falha quando a linha visível é
  anterior ao login), mas não a comprova. A causa do 302 continua sendo **hipótese**.
