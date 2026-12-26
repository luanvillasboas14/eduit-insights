# Saída do replay (imagem Linux do executor, --network none, 23/12)

API: `src/renovacao.py` da main. Renovador: `9039eae` (base implantada). Gerado por `ops/replay_prazos_abertura.py` (seções 1 a 5).

## 1. Abertura: um Renovar automático por cenário (código real, relógio simulado)
### normal
- A: concluida/- aca=ok/ok fin=ok/ok fim=444s sinais=- evid=desconhecido@desconhecida tardio=None
- C: concluida/- aca=ok/ok fin=ok/ok fim=444s sinais=- evid=desconhecido@desconhecida tardio=None
- D: concluida/- aca=ok/ok fin=ok/ok fim=444s sinais=- evid=desconhecido@desconhecida tardio=None
- E: concluida/- aca=ok/ok fin=ok/ok fim=444s sinais=- evid=desconhecido@desconhecida tardio=None
- F: concluida/- aca=ok/ok fin=ok/ok fim=444s sinais=- evid=desconhecido@desconhecida tardio=None
### coleta lenta
- A: falhou/coleta_falhou aca=ok/ok fin=nao_executada/nao_executada fim=480s sinais=- evid=sim@desconhecida tardio=None
- C: concluida/- aca=ok/ok fin=ok/ok fim=500s sinais=- evid=desconhecido@desconhecida tardio=None
- D: concluida/- aca=ok/ok fin=ok/ok fim=500s sinais=- evid=desconhecido@desconhecida tardio=None
- E: falhou/coleta_falhou aca=ok/ok fin=nao_executada/nao_executada fim=480s sinais=- evid=sim@desconhecida tardio=None
- F: concluida/- aca=ok/ok fin=ok/ok fim=500s sinais=- evid=desconhecido@desconhecida tardio=None
### reconexao + lenta
- A: falhou/coleta_falhou aca=ok/ok fin=nao_executada/nao_executada fim=480s sinais=- evid=sim@desconhecida tardio=None
- C: concluida/- aca=ok/ok fin=ok/ok fim=510s sinais=- evid=desconhecido@desconhecida tardio=None
- D: concluida/- aca=ok/ok fin=ok/ok fim=510s sinais=- evid=desconhecido@desconhecida tardio=None
- E: falhou/coleta_falhou aca=ok/ok fin=nao_executada/nao_executada fim=480s sinais=- evid=sim@desconhecida tardio=None
- F: concluida/- aca=ok/ok fin=ok/ok fim=510s sinais=- evid=desconhecido@desconhecida tardio=None
### vm 30 + reconexao + lenta
- A: falhou/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=180s sinais=- evid=sim@login_remoto tardio=None
- C: concluida/- aca=ok/ok fin=ok/ok fim=540s sinais=- evid=desconhecido@desconhecida tardio=None
- D: concluida/- aca=ok/ok fin=ok/ok fim=540s sinais=- evid=desconhecido@desconhecida tardio=None
- E: falhou/coleta_falhou aca=ok/ok fin=nao_executada/nao_executada fim=510s sinais=- ext=30 evid=sim@desconhecida tardio=None
- F: concluida/- aca=ok/ok fin=ok/ok fim=540s sinais=- ext=30 evid=desconhecido@desconhecida tardio=None
### vm 60 + reconexao + lenta
- A: falhou/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=180s sinais=- evid=sim@login_remoto tardio=None
- C: concluida/- aca=ok/ok fin=ok/ok fim=570s sinais=- evid=desconhecido@desconhecida tardio=None
- D: concluida/- aca=ok/ok fin=ok/ok fim=570s sinais=- evid=desconhecido@desconhecida tardio=None
- E: falhou/coleta_falhou aca=ok/ok fin=nao_executada/nao_executada fim=540s sinais=- ext=60 evid=sim@desconhecida tardio=None
- F: concluida/- aca=ok/ok fin=ok/ok fim=570s sinais=- ext=60 evid=desconhecido@desconhecida tardio=None
### vm 120 + reconexao + lenta
- A: falhou/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=180s sinais=- evid=sim@login_local tardio=None
- C: concluida/- aca=ok/ok fin=ok/ok fim=630s sinais=- evid=desconhecido@desconhecida tardio=None
- D: concluida/- aca=ok/ok fin=ok/ok fim=630s sinais=- evid=desconhecido@desconhecida tardio=None
- E: falhou/coleta_falhou aca=ok/ok fin=nao_executada/nao_executada fim=600s sinais=- ext=120 evid=sim@desconhecida tardio=None
- F: concluida/- aca=ok/ok fin=ok/ok fim=630s sinais=- ext=120 evid=desconhecido@desconhecida tardio=None
### vm 180 + reconexao + lenta
- A: falhou/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=180s sinais=- evid=sim@login_local tardio=None
- C: falhou/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=300s sinais=- evid=sim@login_remoto tardio=None
- D: concluida/- aca=ok/ok fin=ok/ok fim=690s sinais=- evid=desconhecido@desconhecida tardio=None
- E: falhou/coleta_falhou aca=ok/ok fin=nao_executada/nao_executada fim=660s sinais=- ext=180 evid=sim@desconhecida tardio=None
- F: concluida/- aca=ok/ok fin=ok/ok fim=690s sinais=- ext=180 evid=desconhecido@desconhecida tardio=None
### vm 240 + reconexao + lenta
- A: falhou/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=180s sinais=- evid=sim@login_local tardio=None
- C: falhou/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=300s sinais=- evid=sim@login_local tardio=None
- D: concluida/- aca=ok/ok fin=ok/ok fim=750s sinais=- evid=desconhecido@desconhecida tardio=None
- E: falhou/coleta_falhou aca=ok/ok fin=nao_executada/nao_executada fim=720s sinais=- ext=240 evid=sim@desconhecida tardio=None
- F: concluida/- aca=ok/ok fin=ok/ok fim=750s sinais=- ext=240 evid=desconhecido@desconhecida tardio=None
### sem login local, vm 120 + lenta
- A: falhou/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=180s sinais=- evid=nao@login_remoto tardio=None
- C: concluida/- aca=ok/ok fin=ok/ok fim=594s sinais=- evid=desconhecido@desconhecida tardio=None
- D: concluida/- aca=ok/ok fin=ok/ok fim=594s sinais=- evid=desconhecido@desconhecida tardio=None
- E: concluida/- aca=ok/ok fin=ok/ok fim=594s sinais=- ext=120 evid=desconhecido@desconhecida tardio=None
- F: concluida/- aca=ok/ok fin=ok/ok fim=594s sinais=- ext=120 evid=desconhecido@desconhecida tardio=None
### tela desconhecida no login remoto aos 55 s
- A: falhou/tela_desconhecida aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=56s sinais=- evid=nao@login_remoto tardio=None
- C: falhou/tela_desconhecida aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=56s sinais=- evid=nao@login_remoto tardio=None
- D: falhou/tela_desconhecida aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=56s sinais=- evid=nao@login_remoto tardio=None
- E: falhou/tela_desconhecida aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=56s sinais=- evid=nao@login_remoto tardio=None
- F: falhou/tela_desconhecida aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=56s sinais=- evid=nao@login_remoto tardio=None
### VM que nunca termina, prova responde ao SIGINT
- A: incerta/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=513s sinais=SIGINT@510 evid=sim@login_local tardio=None
- C: incerta/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=723s sinais=SIGINT@720 evid=sim@login_local tardio=None
- D: incerta/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=903s sinais=SIGINT@900 evid=sim@login_local tardio=None
- E: incerta/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=753s sinais=SIGINT@750 ext=240 evid=sim@login_local tardio=None
- F: incerta/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=963s sinais=SIGINT@960 ext=240 evid=sim@login_local tardio=None
### VM que nunca termina, prova presa ignora SIGINT
- A: incerta/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=518s sinais=SIGINT@510,SIGTERM@518 evid=sim@login_local tardio=None
- C: incerta/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=728s sinais=SIGINT@720,SIGTERM@728 evid=sim@login_local tardio=None
- D: incerta/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=908s sinais=SIGINT@900,SIGTERM@908 evid=sim@login_local tardio=None
- E: incerta/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=758s sinais=SIGINT@750,SIGTERM@758 ext=240 evid=sim@login_local tardio=None
- F: incerta/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=968s sinais=SIGINT@960,SIGTERM@968 ext=240 evid=sim@login_local tardio=None

## 2. Mecanismos (código real)
- heartbeat: coleta longa sem linhas (o renovador mantém a API viva) [C]: concluida/- aca=ok/ok fin=ok/ok fim=500s sinais=- evid=desconhecido@desconhecida tardio=None
  - chamadas relevantes: [(0.0, 'sondar', 200), (499.5, 'concluir', 200)]
  - progresso aceitos=32 maior intervalo sem progresso aceito=20s
- rede cai 60-260 s (depois das credenciais locais): API encerra por falta de heartbeat; prova segue [A]: interrompida/sem_heartbeat aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=444s sinais=- evid=-@- tardio=concluida
  - chamadas relevantes: [(0.0, 'sondar', 200), (69.0, 'progresso', 0), (89.0, 'progresso', 0), (109.0, 'progresso', 0), (129.0, 'progresso', 0), (141.0, 'progresso', 0), (141.0, 'progresso', 0), (161.0, 'progresso', 0)]
  - progresso aceitos=6 maior intervalo sem progresso aceito=392s
- rede cai 1-150 s sem credencial ainda (VM 240, sem login local): execução fantasma [A]: interrompida/sem_heartbeat aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=164s sinais=SIGINT@160 evid=-@- tardio=cancelada
  - chamadas relevantes: [(0.0, 'sondar', 200), (20.5, 'progresso', 0), (40.5, 'progresso', 0), (60.5, 'progresso', 0), (80.5, 'progresso', 0), (100.5, 'progresso', 0), (120.5, 'progresso', 0), (140.5, 'progresso', 0)]
  - progresso aceitos=3 maior intervalo sem progresso aceito=163s
- concluir com resposta perdida: ciclo1=concluida atual.json fase=concluindo → ciclo2=nenhuma concluir=[(444.5, 200), (474.5, 409)] atual.json=nao provas=1 API=concluida
- lease: atribuída sem progresso → interrompida/lease_expirado (91 s; LEASE_S=90)
- resposta do sondar perdida: ciclo1=api_indisponivel ciclo2=concluida provas=1 → concluida
- renovar repetido de execução já iniciada: ciclo=reentrega provas=1
- encerramento aos 100 s: ciclo=encerrado atual.json=sim sinais=[('SIGINT', 100.0), ('SIGKILL', 102.0)] → reinício: ciclo=nenhuma provas=1 API=interrompida/reinicio_executor

## 3. Compatibilidade entre versões (executor x API)
- executor C com API A: interrompida/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=630s sinais=- evid=-@- tardio=concluida
- executor D com API A: interrompida/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=630s sinais=- evid=-@- tardio=concluida
- executor D com API C: concluida/- aca=ok/ok fin=ok/ok fim=630s sinais=- evid=desconhecido@desconhecida tardio=None
- executor A com API C: falhou/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=180s sinais=- evid=sim@login_local tardio=None
- executor A com API D: falhou/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=180s sinais=- evid=sim@login_local tardio=None
- executor E com API A: interrompida/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=600s sinais=- ext=120 evid=-@- tardio=falhou
- executor F com API C: concluida/- aca=ok/ok fin=ok/ok fim=630s sinais=- ext=120 evid=desconhecido@desconhecida tardio=None

## 4. Tentativas automáticas em 60 min a partir da primeira sondagem
### falha repetível persistente (tela desconhecida no login remoto aos 55 s, sem credencial na etapa)
- A: 3 tentativa(s) [+0.0min, +5.9min, +21.9min] vivos=[] última=falhou/tela_desconhecida evid=nao bloqueado=True próxima=revisar_e_liberar
- C: 3 tentativa(s) [+0.0min, +5.9min, +21.9min] vivos=[] última=falhou/tela_desconhecida evid=nao bloqueado=True próxima=revisar_e_liberar
- D: 3 tentativa(s) [+0.0min, +5.9min, +21.9min] vivos=[] última=falhou/tela_desconhecida evid=nao bloqueado=True próxima=revisar_e_liberar
- E: 3 tentativa(s) [+0.0min, +5.9min, +21.9min] vivos=[] última=falhou/tela_desconhecida evid=nao bloqueado=True próxima=revisar_e_liberar
- F: 3 tentativa(s) [+0.0min, +5.9min, +21.9min] vivos=[] última=falhou/tela_desconhecida evid=nao bloqueado=True próxima=revisar_e_liberar
### coleta lenta: Acadêmico publicado, Financeiro cortado pelo prazo
- A: 1 tentativa(s) [+0.0min] vivos=['academico'] última=falhou/coleta_falhou evid=sim bloqueado=True próxima=revisar_e_liberar
- C: 1 tentativa(s) [+0.0min] vivos=['academico', 'financeiro'] última=concluida/None evid=desconhecido bloqueado=None próxima=nenhuma
- D: 1 tentativa(s) [+0.0min] vivos=['academico', 'financeiro'] última=concluida/None evid=desconhecido bloqueado=None próxima=nenhuma
- E: 1 tentativa(s) [+0.0min] vivos=['academico'] última=falhou/coleta_falhou evid=sim bloqueado=True próxima=revisar_e_liberar
- F: 1 tentativa(s) [+0.0min] vivos=['academico', 'financeiro'] última=concluida/None evid=desconhecido bloqueado=None próxima=nenhuma
### VM 240 + reconexão (login estoura com credencial local)
- A: 1 tentativa(s) [+0.0min] vivos=[] última=falhou/prazo_excedido evid=sim bloqueado=True próxima=revisar_e_liberar
- C: 1 tentativa(s) [+0.0min] vivos=[] última=falhou/prazo_excedido evid=sim bloqueado=True próxima=revisar_e_liberar
- D: 1 tentativa(s) [+0.0min] vivos=['academico', 'financeiro'] última=concluida/None evid=desconhecido bloqueado=None próxima=nenhuma
- E: 1 tentativa(s) [+0.0min] vivos=['academico', 'financeiro'] última=concluida/None evid=desconhecido bloqueado=None próxima=nenhuma
- F: 1 tentativa(s) [+0.0min] vivos=['academico', 'financeiro'] última=concluida/None evid=desconhecido bloqueado=None próxima=nenhuma
### VM 240 sem login local (login estoura sem credencial)
- A: 1 tentativa(s) [+0.0min] vivos=[] última=falhou/prazo_excedido evid=nao bloqueado=True próxima=revisar_e_liberar
- C: 1 tentativa(s) [+0.0min] vivos=[] última=falhou/prazo_excedido evid=nao bloqueado=True próxima=revisar_e_liberar
- D: 1 tentativa(s) [+0.0min] vivos=['academico', 'financeiro'] última=concluida/None evid=desconhecido bloqueado=None próxima=nenhuma
- E: 1 tentativa(s) [+0.0min] vivos=['academico', 'financeiro'] última=concluida/None evid=desconhecido bloqueado=None próxima=nenhuma
- F: 1 tentativa(s) [+0.0min] vivos=['academico', 'financeiro'] última=concluida/None evid=desconhecido bloqueado=None próxima=nenhuma

## 5. Episódio reavaliado na abertura (limite herdado de 2 tentativas, código real)
### véspera: coleta lenta (Acadêmico publicado, Financeiro cortado) às 20:00
- abertura com a mesma falha repetível (tela desconhecida):
  - A: véspera 1 tent. bloq=True | abertura 2 tent. [+0.1min, +6.0min] reavaliado=sim (limite 2) vivos=[] última=falhou/tela_desconhecida bloqueado=True próxima=revisar_e_liberar
  - C: véspera 1 tent. bloq=None | abertura 3 tent. [+0.1min, +6.0min, +21.9min] reavaliado=nao vivos=[] última=falhou/tela_desconhecida bloqueado=True próxima=revisar_e_liberar
  - F: véspera 1 tent. bloq=None | abertura 3 tent. [+0.1min, +6.0min, +21.9min] reavaliado=nao vivos=[] última=falhou/tela_desconhecida bloqueado=True próxima=revisar_e_liberar
- abertura com coleta lenta outra vez:
  - A: véspera 1 tent. bloq=True | abertura 1 tent. [+0.1min] reavaliado=sim (limite 2) vivos=['academico'] última=falhou/coleta_falhou bloqueado=True próxima=revisar_e_liberar
  - C: véspera 1 tent. bloq=None | abertura 1 tent. [+0.1min] reavaliado=nao vivos=['academico', 'financeiro'] última=concluida/None bloqueado=None próxima=nenhuma
  - F: véspera 1 tent. bloq=None | abertura 1 tent. [+0.1min] reavaliado=nao vivos=['academico', 'financeiro'] última=concluida/None bloqueado=None próxima=nenhuma
- abertura com VM 200 s + reconexão:
  - A: véspera 1 tent. bloq=True | abertura 1 tent. [+0.1min] reavaliado=sim (limite 2) vivos=[] última=falhou/prazo_excedido bloqueado=True próxima=revisar_e_liberar
  - C: véspera 1 tent. bloq=None | abertura 1 tent. [+0.1min] reavaliado=nao vivos=[] última=falhou/prazo_excedido bloqueado=True próxima=revisar_e_liberar
  - F: véspera 1 tent. bloq=None | abertura 1 tent. [+0.1min] reavaliado=nao vivos=['academico', 'financeiro'] última=concluida/None bloqueado=None próxima=nenhuma
- abertura normal:
  - A: véspera 1 tent. bloq=True | abertura 1 tent. [+0.1min] reavaliado=sim (limite 2) vivos=['academico', 'financeiro'] última=concluida/None bloqueado=None próxima=nenhuma
  - C: véspera 1 tent. bloq=None | abertura 1 tent. [+0.1min] reavaliado=nao vivos=['academico', 'financeiro'] última=concluida/None bloqueado=None próxima=nenhuma
  - F: véspera 1 tent. bloq=None | abertura 1 tent. [+0.1min] reavaliado=nao vivos=['academico', 'financeiro'] última=concluida/None bloqueado=None próxima=nenhuma
### véspera: tela desconhecida persistente às 20:00 (3 tentativas gastas)
- abertura com a mesma falha repetível (tela desconhecida):
  - A: véspera 3 tent. bloq=True | abertura 2 tent. [+0.1min, +6.0min] reavaliado=sim (limite 2) vivos=[] última=falhou/tela_desconhecida bloqueado=True próxima=revisar_e_liberar
  - C: véspera 3 tent. bloq=True | abertura 2 tent. [+0.1min, +6.0min] reavaliado=sim (limite 2) vivos=[] última=falhou/tela_desconhecida bloqueado=True próxima=revisar_e_liberar
  - F: véspera 3 tent. bloq=True | abertura 2 tent. [+0.1min, +6.0min] reavaliado=sim (limite 2) vivos=[] última=falhou/tela_desconhecida bloqueado=True próxima=revisar_e_liberar
- abertura com coleta lenta outra vez:
  - A: véspera 3 tent. bloq=True | abertura 1 tent. [+0.1min] reavaliado=sim (limite 2) vivos=['academico'] última=falhou/coleta_falhou bloqueado=True próxima=revisar_e_liberar
  - C: véspera 3 tent. bloq=True | abertura 1 tent. [+0.1min] reavaliado=sim (limite 2) vivos=['academico', 'financeiro'] última=concluida/None bloqueado=None próxima=nenhuma
  - F: véspera 3 tent. bloq=True | abertura 1 tent. [+0.1min] reavaliado=sim (limite 2) vivos=['academico', 'financeiro'] última=concluida/None bloqueado=None próxima=nenhuma
- abertura com VM 200 s + reconexão:
  - A: véspera 3 tent. bloq=True | abertura 1 tent. [+0.1min] reavaliado=sim (limite 2) vivos=[] última=falhou/prazo_excedido bloqueado=True próxima=revisar_e_liberar
  - C: véspera 3 tent. bloq=True | abertura 1 tent. [+0.1min] reavaliado=sim (limite 2) vivos=[] última=falhou/prazo_excedido bloqueado=True próxima=revisar_e_liberar
  - F: véspera 3 tent. bloq=True | abertura 1 tent. [+0.1min] reavaliado=sim (limite 2) vivos=['academico', 'financeiro'] última=concluida/None bloqueado=None próxima=nenhuma
- abertura normal:
  - A: véspera 3 tent. bloq=True | abertura 1 tent. [+0.1min] reavaliado=sim (limite 2) vivos=['academico', 'financeiro'] última=concluida/None bloqueado=None próxima=nenhuma
  - C: véspera 3 tent. bloq=True | abertura 1 tent. [+0.1min] reavaliado=sim (limite 2) vivos=['academico', 'financeiro'] última=concluida/None bloqueado=None próxima=nenhuma
  - F: véspera 3 tent. bloq=True | abertura 1 tent. [+0.1min] reavaliado=sim (limite 2) vivos=['academico', 'financeiro'] última=concluida/None bloqueado=None próxima=nenhuma

