# C1 (#94): falhas depois do envio de credencial (revisão de 17/12/2026)

**Pergunta:** algum desfecho do renovador depois de a credencial sair pode levar a API (main `4b59f7c`) a atribuir uma nova autenticação automática para a mesma queda?

**Método:**
- Ferramenta: `ops/verificar_c1_contra_api.py`, que usa a API real com relógio injetado, totalmente offline.
- Execução: marcar `credenciais_enviadas` e encerrar como o #94 encerraria.
- Queda: os dois módulos ficam expirados, com evidência fresca a cada 5 min, durante 6 h.
- Sondagem: `sondar` a cada passo.
- Política: com repetição ligada (como em produção) e desligada.

| Desfecho (como o #94 relata) | Origem no renovador | Novas atribuições em 6 h |
|---|---|---|
| `incerta` / `saida_inesperada` | exceção na supervisão; o filho é encerrado | 0 |
| `incerta` / `prazo_excedido` | prazo duro de 510 s | 0 |
| `cancelada` com credencial | a API converte em `incerta` | 0 |
| `falhou` / `login_falhou` | — | 0 |
| `falhou` / `mfa_herdado_ou_ambiguo` | — | 0 |
| `interrompida` / `reinicio_executor` | `atual.json` encontrado ao subir | 0 |
| `interrompida` / `prazo_excedido` | — | 0 |
| relato perdido (nada chega) | a API encerra pelo lease ou pelo prazo de 600 s | 0 |
| *referência:* `falhou` / coleta 302 com login ok | política aprovada (`LIMITE_COLETA_302 = 1`) | 1 com repetição; 0 sem |

## Cobertura do lado do executor (testes existentes, todos passando)

- **Envio de credencial antes do fim:**
  - `test_timeout_depois_das_credenciais_incerta`;
  - `test_cancelada_nunca_com_credenciais`;
  - `test_excecao_na_supervisao_encerra_o_filho_e_relata`.
- **Encerramento do filho:**
  - `test_encerramento_do_executor_deixa_execucao_aberta`;
  - `test_laco_encerra_prova_sem_supervisao`;
  - `test_encerrada_depois_das_credenciais_deixa_a_prova_concluir`: não corta o MFA no meio.
- **Reinício do renovador:**
  - `test_reinicio_com_execucao_aberta_informa_interrompida_sem_reexecutar`;
  - `test_reinicio_espera_prova_anterior_viva`;
  - `test_reinicio_depois_da_falha_reconcilia_sem_reexecutar`.
- **Perda do relato em memória:**
  - `test_encerrada_com_concluir_nao_entregue_guarda_e_reenvia_sem_reexecutar`;
  - `test_reentrega_da_mesma_atribuicao_nao_roda_duas_vezes`;
  - `test_reentrega_depois_da_falha_nao_roda_mesmo_sem_registro_em_disco`;
  - `test_falha_ao_registrar_executada_tambem_nao_roda`.

## Conclusão

- **Fato:**
  - Nenhum desfecho do #94 depois de credencial abre nova autenticação automática.
  - A barreira está na API, não no executor:
    - `incerta` e `interrompida` nunca repetem;
    - `falhou` só repete nas classes sem credencial ou na coleta 302 com login ok.
  - O executor, por sua vez, nunca reexecuta uma atribuição já iniciada: reentrega, reinício e falha de disco.
- **Ponto de atenção (política existente, fora do #94):** a coleta 302 com login ok permite 1 repetição por episódio, que é uma segunda autenticação. Ela foi aprovada antes; o limite por queda do #92/#97 é o que a tornaria "uma por queda".
- **Lacuna:** a prova é offline. A confirmação real exige uma prova supervisionada com publicação 0.
