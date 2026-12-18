# Incidente de 18/12/2026: texto destacado na tela remota

Sem merge e sem deploy. Este documento acompanha o PR da correção e registra as análises pedidas.

## Fatos comprovados

### 07:30 BRT, automática `rn-5b4d0346`

- **Login:** completo, em 7 ações e 96 s.
- **Acadêmico:**
  - menu, filtro da Rede, formulário e limpeza: ok;
  - depois do Buscar, as 2 linhas `consultaAcademico.jsf` estavam na lista (200, xhr), mas as 3 leituras deram `nome_nao_exato`;
  - a releitura da célula Nome deu `0/1`.
- **Financeiro:** não executado (`falha_anterior`).
- **Captura 68:** o texto do painel inteiro do DevTools estava selecionado (fundo azul nas células e no rodapé "2 / 4 solicitações"). É seleção de texto do documento, não seleção de linha.
- **Reprodução:** feita na imagem implantada (`fcf6414fe4ec`, Tesseract 5.3.0, `--network none`). Com a seleção, `nome_nao_exato`. Com os mesmos pixels desselecionados, `ok` com 2 linhas. **A seleção explica a recusa.**

### 08:35 BRT, manual autorizada `rn-16fbe511`

- **Login:** o portal foi reaproveitado, com 0 ações e sem credencial.
- **Acadêmico:** parada em `academico_menu`, com `item de consulta ausente`.
- **Captura 7:** "Consulta Acadêmica" com o **destaque de nó selecionado** da árvore. É o realce natural do último item clicado, deixado pela execução das 07:30. Não é seleção de texto nem foco.
- **Reprodução:** na imagem implantada, a árvore lida é idêntica à do log (`2:consulta:folha*`). A primeira variante de leitura dá "consulta". A faixa azul invertida (x2 e x3) dá "consulta academica". No nível das folhas não havia conhecidos, então a primeira leitura com letras era aceita.

### Duas causas diferentes, com um traço comum

As duas falhas vêm de texto claro sobre fundo azul, mas os mecanismos são distintos:
- **Rede:** seleção de texto do documento;
- **Menu:** estado de seleção da árvore PrimeFaces.

Não são a mesma causa.

### Intervenção autorizada no noVNC (sob a trava)

- **Clique numa área vazia da lista:** removeu a seleção da Rede.
- **Recolher e reabrir o grupo Acadêmico:** o destaque continuou.
- **Botão Início do SIAA:** uma requisição na página (rodapé da Rede de 4 para 5 solicitações). A aba "Consulta Acadêmica" continuou aberta e o destaque continuou.
- **Conclusão:** nem recolher o menu nem o botão Início reinicializam a árvore. O "Renovar agora" não foi repetido.

### Indisponibilidade do SIAA

Não houve. Os pings deram 302 (sessão expirada) e as consultas do Buscar das 07:30 responderam 200.

### Reincidência

`nome_nao_exato` já tinha ocorrido em 12/12 (`rn-e0d421b8`) e 14/12 (`rn-200c5277`), no Financeiro. Desde o #93 é a primeira vez. O destaque residual no menu só atinge uma execução que **reaproveita o portal** depois de uma falha. Uma execução com login completo recebe uma página nova.

## Correção (este PR)

O ponto comum é o destaque azul. A detecção de cor já existente é reaproveitada, e cada leitor trata o seu caso sem flexibilizar a aceitação.

1. **Menu, folha destacada** (`menu_arvore.py`).
   - Uma folha de nível 2 **destacada** passa a ter rótulos conhecidos (`FOLHAS_CONHECIDAS`). As variantes de leitura que já existiam continuam até uma delas se parecer com uma folha conhecida.
   - A decisão continua exigindo o padrão exato do filho. Se nenhuma variante ler o nome inteiro, o resultado é o mesmo de antes (`item de consulta ausente`).
   - Folhas não destacadas não mudam.
2. **Rede, seleção de texto** (`rede_limpa.py`).
   - Recusas de leitura (`nome_nao_exato`, `nome_ambiguo`, `leitura_contraditoria`, `sem_200`, `lista_ilegivel`) com seleção azul detectada na lista ganham **uma** desseleção por espera: um clique numa área branca da lista (`collect_flow._remover_selecao`, que já existia). Sem tecla, sem mudar o filtro, sem nova consulta.
   - Imediatamente antes do clique, uma captura nova (só pixels) precisa mostrar a seleção ainda presente e o bloco de 60x24 px ainda branco; senão, nenhum clique.
   - Depois dela, a confirmação recomeça (duas capturas novas e iguais). A espera ganha 25 s uma única vez, limitada pelo prazo global (a espera normal de 20 s não comportava a desseleção e as duas leituras).
   - Sem seleção detectada, nada é clicado. Tráfego concorrente não aciona a desseleção.
3. **Contradição no menu:** na folha destacada, todas as variantes de leitura são lidas. Folhas conhecidas diferentes entre elas deixam a linha ilegível, e a decisão espera.

### Testes (`test_destaque_20261218.py`, capturas reais, Tesseract real, na imagem implantada)

- Menu, nas duas capturas reais: a folha é lida como "consulta academica" e a decisão é `clicar_filho` na faixa da linha.
- A mesma captura para o Financeiro continua em `abrir_cabecalho`.
- Uma folha que só lê o prefixo continua `item de consulta ausente` (sem flexibilizar).
- Rede:
  - a seleção explica a recusa;
  - uma desseleção leva à confirmação;
  - uma seleção persistente para com um único clique;
  - uma recusa sem seleção não clica;
  - tráfego concorrente não clica.
- **Mutação:** com o código implantado, os testes centrais falham (os dois menus e os dois casos da Rede).

## Fase 3: por que uma falha de coleta bloqueou os dois módulos

**Reprodução** do `_finalizar` da `rn-5b4d0346` em memória, nas três versões (`main` implantada, #83 `candidato/api-20261215` e #102 `feat/prioridade-academico`), com `SIAA_RENOVACAO_REPETICAO=1`. As três dão o mesmo resultado da produção:
- Acadêmico `falha_execucao` e Financeiro `nao_executado`;
- `repetir=False`;
- orçamento em 1 de 3.

**Causa:** `_classe_repeticao` só repete:
- `coleta_302` (coleta falhou com HTTP 302 depois de login ok);
- transitórios de login sem credencial enviada.

`coleta_falhou` com HTTP nulo (falha visual) não tem classe. O orçamento não chega a ser consultado. O Financeiro é bloqueado de forma conservadora porque nem foi tentado. Nem o #83 nem o #102 mudam isso.

**Alternativa proposta (não implementada).** O executor passa a relatar a classe da falha, e a API mapeia cada classe:

| Classe relatada | Repete? | Limite |
|---|---|---|
| Falha visual comprovada (`interface_visual`) | sim, sem login novo se o portal estiver autenticado | 1 por episódio |
| Indisponibilidade institucional (`indisponivel_siaa`) | não conta como falha do módulo | espera a próxima janela de disponibilidade |
| Falha de autenticação | inalterado | inalterado |
| Falha de coleta genérica | não | — |
| Módulo não executado (`falha_anterior` de outro módulo) | herda a decisão do módulo que falhou | não consome tentativa própria |
| Resultado incerto | não | inalterado |

- **Limites preservados:** 3 execuções por episódio, esperas de 5 e 15 min, e a proteção contra repetição sem progresso (uma segunda falha visual na mesma etapa bloqueia).
- **Hoje:** o ganho não teria vindo da política, porque a repetição reaproveitaria o portal com o destaque e falharia igual (foi o que aconteceu na manual). A ordem certa é primeiro a correção visual (este PR), depois a classe na política.

## Fase 4: indicadores de 17/12 (janela 08:30–22:30 BRT = 11:30–01:30Z, 840 min)

| | Acadêmico | Financeiro |
|---|---|---|
| Disponibilidade na janela | 94,2 % (48,7 min fora) | 95,5 % (37,4 min fora) |
| Herdada da madrugada (08:30 → publicação manual 08:59:55) | 29,9 min | 29,9 min |
| HTTP 503 das 19:27 BRT (22:27:13 → 22:39:35Z) | 12,4 min, voltou sem execução (mesma sessão) | — |
| Expiração com recuperação automática | 21:23 BRT `rn-e8d00fbf`: 6,4 min | 12:51 BRT `rn-75f24e8d`: 7,5 min |
| Disponibilidade sem a herdada | 97,7 % | 99,1 % |
| Pronto às 08:30 | não | não |
| Recuperação sem intervenção humana | 2 de 2 quedas na janela (1 automática, 1 sem execução) | 1 de 1 (automática) |

- Fonte: `keepalive_history.tsv` (pings a cada ~5 min, cobertura 100 %) e as execuções finalizadas. Cálculo da seção 6 do #98.
- **Definições:**
  - o tempo fora vai do 1º ping ruim ao 1º ping 200 seguinte;
  - "pausa" depois de uma expiração conta como indisponível.

## Fase 6: resiliência da coleta

- **Recuperação local e limitada:** este PR já faz uma, para a seleção na Rede: um clique, uma vez por espera, sem tecla, sem login e sem nova consulta.
  - No menu, a recuperação é de leitura (mesma captura). Nenhum clique a mais.
  - Uma terceira, não implementada: com `item de consulta ausente` **e** a folha destacada, reler a mesma captura só na faixa azul antes de parar. Com a correção, isso já está coberto.
- **Por que o Financeiro não é tentado depois da falha do Acadêmico:**
  - `collect_flow.run` encerra a coleta em qualquer exceção ("Qualquer falha encerra a coleta"), porque o estado visual depois de uma falha é desconhecido (DevTools aberto com o filtro do outro módulo, menu expandido, abas abertas);
  - a publicação seletiva já preserva o que foi validado antes.
- **Proposta (não implementada):** seguir para o Financeiro só quando todas estas condições valerem:
  - o login compartilhado concluiu;
  - a falha do Acadêmico é de interface visual (classe `falha_coleta` de `rede_limpa`/menu, nunca sessão expirada, indisponibilidade ou autenticação);
  - restam pelo menos 150 s do prazo (a coleta do Financeiro medida em 17/12 levou ~130 s);
  - o DevTools é fechado e reaberto e a aba "Início" é reposta antes do menu do Financeiro.
- **Risco:** a cadeia de cliques passa a começar de um estado menos conhecido. Precisa de uma prova supervisionada antes de ligar, com uma flag desligada por padrão.

## Fase 7: dependência do OCR do DevTools remoto

| Alternativa | O que muda | Limitações | Esforço | Riscos |
|---|---|---|---|---|
| A. OCR mais robusto (este PR + normalização de destaque compartilhada) | Leitores tratam texto claro sobre azul | Continua visual; cada componente novo pede fixtures | Baixo | Baixo; aceitação inalterada |
| B. Estado visual conhecido no início (fechar DevTools, recarregar `home.jsf` antes do menu quando o portal foi reaproveitado) | Elimina o resíduo da execução anterior | Recarregar é 1 requisição a mais ao SIAA; precisa de uma prova | Baixo-médio | Médio: recarregar pode expor avisos novos |
| C. Copiar o cURL pelo menu de contexto sem ler a lista (atalho do DevTools na linha focada) | Menos OCR da lista | Ainda precisa achar a linha certa | Médio | Médio: pode copiar a linha errada |
| D. Exportar HAR do DevTools remoto e ler o arquivo no host remoto | Dados estruturados | O host remoto não tem saída de rede nem disco compartilhado (só o clipboard); HAR contém cookies | Alto | Alto: dado sensível em arquivo |
| E. Extensão ou CDP no Edge remoto | Leitura estruturada dos cookies | Proibido por regra do projeto (sem CDP no DOM do Edge remoto); EDR | — | Descartado |
| F. Acesso institucional (conta de serviço, API ou sessão mais longa) | Elimina o OCR e o MFA diário | Decisão da instituição; a TI está de férias | Político | — |

**Recomendação:** A (este PR) agora, B como próximo PR com prova supervisionada, e F como pedido formal. C, D e E não.

## Frente nova (itens 1 a 6)

1. **Estado visual conhecido no início:** sim, é desejável. Hoje `prepare_start` fecha o menu de contexto, os avisos e o DevTools e clica na **aba** "Início". A árvore do menu e as abas de consulta ficam como estavam. Proposta: alternativa B, só quando o portal foi reaproveitado.
2. **O clique em Início reinicializa a árvore?** Não (comprovado hoje). O botão Início do cabeçalho fez 1 requisição e manteve a aba e o destaque. A aba "Início" usada por `prepare_start` só troca a aba.
3. **Evitar que uma execução que falhou comprometa a seguinte:**
   - este PR torna o destaque legível (a seguinte não para mais nele);
   - a alternativa B remove o resíduo;
   - registrar no fim de cada execução que falhou um "estado residual" (DevTools aberto, filtro, menu expandido) para a seguinte decidir.
4. **Leitura OCR de itens destacados:** implementada no menu (folhas) e, na Rede, pela desseleção. As raízes e os grupos já tinham leitura do destaque. A cor do destaque é medida pelos critérios que já existiam (`_azul` e `_regioes_selecionadas`).
5. **Origem da seleção na Rede (hipótese, não comprovada):**
   - `_replace_filter_text` clica no campo e envia `Control+A`;
   - se o foco não ficou no campo, o `Control+A` seleciona o documento do DevTools;
   - a digitação não muda o filtro, que já tinha o mesmo texto da véspera, e por isso a releitura do filtro passa;
   - as linhas que chegam depois do Buscar entram na seleção.

   A confirmação do filtro só lê o texto do campo e não a seleção do restante. **Proposta:** depois do `Control+A`, uma captura. Se houver azul fora da caixa do campo, desselecionar com um clique numa área vazia e repetir o clique no campo uma vez. Sem capturas reais desse instante, não foi implementado (não há como testar contra o real).
6. **Recuperação local limitada:** ver a Fase 6. Implementada só para a seleção na Rede, com no máximo um clique por espera.
