## F5 — resultado (5000 sequências por parte, sementes 0..4999)

| propriedade | violações | primeira semente | detalhe |
|---|---|---|---|
| P1_segunda_credencial_na_execucao | 0 | - |  |
| P1_mais_de_uma_credencial | 0 | - |  |
| P1_N1_repetido_para_a_mesma_evidencia_entre_execucoes | 1214 | 2 | {'ed7e': 2, 'e24c': 1, 'ed08': 1} |
| P2_execucao_duplicada | 0 | - |  |
| P3_publicacao_sem_validacao | 0 | - |  |
| P4_logoff_com_saudavel | 0 | - |  |
| P4_tocou_saudavel | 0 | - |  |
| P5_laco_infinito | 0 | - |  |
| P5_estado_sem_saida | 0 | - |  |
| P6_pendente_sem_resultado | 0 | - |  |
| P6_alvo_sem_registro (pedido contraditorio) | 95 | 6 | ['academico'] |
| P7_credencial_sem_permissao | 0 | - |  |

Parte B — N1 repetido para a mesma evidência, pelo resultado da execução anterior: {'sem_progresso_autenticado': 1230, 'interrompida': 344, 'n1_negado_sem_tempo': 136, 'publicado': 1}

Parte C (renovador real, falha de gravação de atual.json com o filho iniciado): {'excecao_escapou': 'OSError', 'filho_vivo_sem_leitor': True, 'sinais_no_filho': [], 'concluir_ou_interrompida': 0, 'proximo_ciclo_livre': False}
