# Proposta: prazos da abertura (não implantar sem aprovação)

Documento separado do #118. Nada aqui muda produção. A simulação está em `ops/simular_prazos_abertura.py`
e é reproduzível offline.

## Prazos atuais (fatos, código implantado)

| Onde | Constante | Valor |
|---|---|---|
| prova (`prova_sessao`) | `_LOGIN_BUDGET` | 180 s (login = `min(180, restante)`) |
| renovador | `PRAZO_PROVA_S` + `MARGEM_PRAZO_S` | 480 + 30 = 510 s de prazo duro; depois SIGINT 8, SIGTERM 4 e SIGKILL 2 s |
| renovador | sondagem / heartbeat | 30 s / 20 s |
| API (`renovacao.py`) | `PRAZO_S` + `FOLGA_PRAZO_S` | 480 + 120 = 600 s desde o início → `interrompida/prazo_excedido` |
| API | `LEASE_S` / `HEARTBEAT_MAX_S` / `PENDENTE_MAX_S` | 90 / 120 / 600 s |
| API | `LIMITE_EXECUCOES_AUTOMATICAS` / `ESPERAS_REPETICAO_S` | 3 por episódio (reavaliado na abertura: 2) / 300 e 900 s |

A API devolve `prazo_s` no `renovar`, mas o renovador usa a própria constante. Os dois lados precisam
mudar juntos.

## Medições usadas

- Login local: 29 s.
- Recurso → login concluído: 112 s.
- Coleta e publicação: 302 s (21/12) ou 357 s (23/12). O Acadêmico fica pronto 160 a 167 s depois do início da coleta.
- Reconexão: 10 s no caso típico e 25 s no pior.

## Resultado da simulação

Configurações (login, prova, renovador, API):
- **A** (atual): 180 / 480 / 510 / 600;
- **B**: 180 / 540 / 570 / 600;
- **C** (Codex): 300 / 660 / 720 / 780.

| Cenário | A | B | C |
|---|---|---|---|
| Sem VM, sem reconexão, coleta normal | dois módulos | dois módulos | dois módulos |
| Sem VM, sem reconexão, coleta lenta | **só Acadêmico** | dois módulos | dois módulos |
| Sem VM, com reconexão (login 151 s), coleta lenta | **só Acadêmico** | dois módulos (folga 32 s) | dois módulos (folga 152 s) |
| VM 30 s + reconexão | **login excede (181/180)** | **login excede** | dois módulos |
| VM 60 s | login excede | login excede | dois módulos |
| VM 120 s | login excede | login excede | dois módulos (folga 32 s) |
| VM 180 / 240 s | login excede | login excede | **login excede** |

Margem entre o fim do renovador (prazo duro + encerramento) e a API:

| Configuração | Margem |
|---|---|
| A | 76 s |
| B | **16 s** |
| C | 46 s |

Conclusões:
1. **B não ajuda a abertura.** O gargalo é o login de 180 s, não a prova. B só cobre a coleta lenta e
   reduz a margem contra a API para 16 s.
2. **C** cobre a VM até cerca de 120 s com reconexão, e a coleta lenta. VM de 180 a 240 s não cabe em
   nenhuma configuração razoável. Para esses casos, a alternativa é aquecer a VM antes do horário
   (decisão de agenda, fora deste documento).
3. **Tentativas entre 07:30 e 08:30:** cabem as 3 do episódio em qualquer configuração. Com o prazo
   cheio, em C a terceira termina às 08:28. Na prática, porém:
   - uma falha depois das credenciais locais não é repetível (`REPETIVEIS_SEM_CREDENCIAL` exige
     `credencial_na_etapa=nao`), então a abertura tem uma tentativa e depois `revisar_e_liberar`;
   - o episódio reavaliado na abertura tem limite 2.

## Impactos de C (se aprovada)

- **Mudanças:**
  - prova: `_LOGIN_BUDGET` 300;
  - renovador: `PRAZO_PROVA_S` 660 e `MARGEM_PRAZO_S` 60;
  - API: `PRAZO_S` 660 (`FOLGA_PRAZO_S` 120 mantido → 780).
- **Não mudam:** lease 90 s, heartbeat 20/120 s, sondagem 30 s, `prova.lock` (segura a prova
  inteira), esperas e limites de tentativas e credenciais, `PENDENTE_MAX_S` e agenda.
- **Execução mais longa:**
  - a trava do executor fica até 12 min ocupada por tentativa (antes 8,5);
  - um Renovar manual nesse intervalo espera mais;
  - a 1ª tentativa da abertura pode ir até cerca de 07:42.
- **Reinício:** sem mudança. `atual.json` aberto vira `interrompida` (`reinicio_executor`), sem reexecutar.
- **Recuperação parcial** (só Acadêmico) passa a ser rara.
  - Pelo código do #116 (`_falha_tecnica_de_coleta` com `SIAA_RENOVACAO_REPETICAO_TECNICA=1`), um
    Financeiro cortado pelo prazo, sem HTTP, tende a ser repetido automaticamente.
  - Isso não foi confirmado em produção.
- **Ordem de implantação** (compatibilidade entre versões):
  1. API primeiro: o prazo maior na API é inofensivo com o executor antigo, que termina antes.
  2. Executor depois.
  - Na ordem inversa, o executor novo pode passar dos 600 s da API antiga e virar `interrompida`
    com relato tardio.
- **Rollback:** na ordem inversa (executor e depois API). Sem estado persistente novo. Execuções em
  andamento durante a troca seguem o prazo do processo que as iniciou.

## Recomendação

- Implantar primeiro o #118, sem mudar prazos, e medir.
- Se a VM ou a reconexão empurrarem o login para além de 180 s em produção, aplicar **C** completo,
  nunca B.
- O pré-aquecimento da VM fica como proposta à parte.
