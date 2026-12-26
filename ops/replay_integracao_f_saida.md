# Saída do replay de integração da F (imagem Linux do executor, --network none, 23/12)

API: `feat/extensao-vm-api` (#122, com #120). Renovador e prova: `feat/extensao-vm-executor` (#123, com #118 e #121). Gerado por `ops/replay_integracao_f.py`. Ids de execução são aleatórios do replay.

## I. Sincronização API ↔ renovador ↔ prova (C + F ligados nos dois lados)
- VM 200 s + reconexão, rede normal: concluida/- aca=ok/ok fin=ok/ok fim=654s sinais=- api: prazo=660 oferta=240 ext=200 | filho: EXTENSAO_VM_ARQUIVO=<arq>,EXTENSAO_VM_MAX=240,LOGIN_S=300 tardio=None provas=1
  - renovador: ['renovador execucao rn-f18a8bfaa98a82ddcd2f95bb6dd2e32d prazos=C prova=660 renovador=720 login=300', 'renovador execucao rn-f18a8bfaa98a82ddcd2f95bb6dd2e32d extensao_vm max=240', 'renovador execucao rn-f18a8bfaa98a82ddcd2f95bb6dd2e32d extensao_vm confirmada=10s', 'renovador execucao rn-f18a8bfaa98a82ddcd2f95bb6dd2e32d extensao_vm confirmada=20s']
  - invariantes: ok
- VM 300 s (acima do teto): concluida/- aca=ok/ok fin=ok/ok fim=754s sinais=- api: prazo=660 oferta=240 ext=240 | filho: EXTENSAO_VM_ARQUIVO=<arq>,EXTENSAO_VM_MAX=240,LOGIN_S=300 tardio=None provas=1
  - renovador: ['renovador execucao rn-62483087648bf7db4a66fefdfc6c991b prazos=C prova=660 renovador=720 login=300', 'renovador execucao rn-62483087648bf7db4a66fefdfc6c991b extensao_vm max=240', 'renovador execucao rn-62483087648bf7db4a66fefdfc6c991b extensao_vm confirmada=10s', 'renovador execucao rn-62483087648bf7db4a66fefdfc6c991b extensao_vm confirmada=20s']
  - invariantes: ok
- sem VM (extensão não se aplica): concluida/- aca=ok/ok fin=ok/ok fim=444s sinais=- api: prazo=660 oferta=240 ext=0 | filho: EXTENSAO_VM_ARQUIVO=<arq>,EXTENSAO_VM_MAX=240,LOGIN_S=300 tardio=None provas=1
  - renovador: ['renovador execucao rn-bf6051670ac987804d81ed5eb313ee2f prazos=C prova=660 renovador=720 login=300', 'renovador execucao rn-bf6051670ac987804d81ed5eb313ee2f extensao_vm max=240']
  - invariantes: ok
- tela desconhecida aos 55 s (extensão não se aplica): falhou/tela_desconhecida aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=56s sinais=- api: prazo=660 oferta=240 ext=0 | filho: EXTENSAO_VM_ARQUIVO=<arq>,EXTENSAO_VM_MAX=240,LOGIN_S=300 tardio=None provas=1
  - renovador: ['renovador execucao rn-1293082a528876d65d444bb63843879c prazos=C prova=660 renovador=720 login=300', 'renovador execucao rn-1293082a528876d65d444bb63843879c extensao_vm max=240']
  - invariantes: ok
- VM 200 s, rede de progresso fora 30–260 s (sem confirmação): interrompida/sem_heartbeat aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=300s sinais=- api: prazo=660 oferta=240 ext=0 | filho: EXTENSAO_VM_ARQUIVO=<arq>,EXTENSAO_VM_MAX=240,LOGIN_S=300 tardio=falhou provas=1
  - progresso recusado/perdido: [(32.5, 'progresso', 0), (39.0, 'progresso', 0), (49.0, 'progresso', 0), (59.0, 'progresso', 0), (69.0, 'progresso', 0), (79.0, 'progresso', 0)]
  - renovador: ['renovador execucao rn-d6175a634c5fbe58d8e4178a556d250b prazos=C prova=660 renovador=720 login=300', 'renovador execucao rn-d6175a634c5fbe58d8e4178a556d250b extensao_vm max=240']
  - invariantes: ok
- VM 200 s, resposta de um progresso perdida: concluida/- aca=ok/ok fin=ok/ok fim=654s sinais=- api: prazo=660 oferta=240 ext=200 | filho: EXTENSAO_VM_ARQUIVO=<arq>,EXTENSAO_VM_MAX=240,LOGIN_S=300 tardio=None provas=1
  - renovador: ['renovador execucao rn-d2e57bd113a00a472a3f0bd66d928ba0 prazos=C prova=660 renovador=720 login=300', 'renovador execucao rn-d2e57bd113a00a472a3f0bd66d928ba0 extensao_vm max=240', 'renovador execucao rn-d2e57bd113a00a472a3f0bd66d928ba0 extensao_vm confirmada=10s', 'renovador execucao rn-d2e57bd113a00a472a3f0bd66d928ba0 extensao_vm confirmada=20s']
  - invariantes: ok
- VM 200 s + coleta longa sem linhas (heartbeat): concluida/- aca=ok/ok fin=ok/ok fim=700s sinais=- api: prazo=660 oferta=240 ext=200 | filho: EXTENSAO_VM_ARQUIVO=<arq>,EXTENSAO_VM_MAX=240,LOGIN_S=300 tardio=None provas=1
  - renovador: ['renovador execucao rn-aafeb629ef0ce0e39fce3917f8013c1e prazos=C prova=660 renovador=720 login=300', 'renovador execucao rn-aafeb629ef0ce0e39fce3917f8013c1e extensao_vm max=240', 'renovador execucao rn-aafeb629ef0ce0e39fce3917f8013c1e extensao_vm confirmada=10s', 'renovador execucao rn-aafeb629ef0ce0e39fce3917f8013c1e extensao_vm confirmada=20s']
  - invariantes: ok
- VM 240 s + coleta lenta (publicação parcial): falhou/coleta_falhou aca=ok/ok fin=nao_executada/nao_executada fim=900s sinais=- api: prazo=660 oferta=240 ext=240 | filho: EXTENSAO_VM_ARQUIVO=<arq>,EXTENSAO_VM_MAX=240,LOGIN_S=300 tardio=None provas=1
  - renovador: ['renovador execucao rn-64c9e133d59027566f87c40c942cef84 prazos=C prova=660 renovador=720 login=300', 'renovador execucao rn-64c9e133d59027566f87c40c942cef84 extensao_vm max=240', 'renovador execucao rn-64c9e133d59027566f87c40c942cef84 extensao_vm confirmada=10s', 'renovador execucao rn-64c9e133d59027566f87c40c942cef84 extensao_vm confirmada=20s']
  - invariantes: ok
- VM 240 s + prova travada (não sai no prazo): incerta/prazo_excedido aca=ok/ok fin=nao_executada/nao_executada fim=963s sinais=SIGINT@960 api: prazo=660 oferta=240 ext=240 | filho: EXTENSAO_VM_ARQUIVO=<arq>,EXTENSAO_VM_MAX=240,LOGIN_S=300 tardio=None provas=1
  - renovador: ['renovador execucao rn-5d3947508030beac8c944748d2d11f6d prazos=C prova=660 renovador=720 login=300', 'renovador execucao rn-5d3947508030beac8c944748d2d11f6d extensao_vm max=240', 'renovador execucao rn-5d3947508030beac8c944748d2d11f6d extensao_vm confirmada=10s', 'renovador execucao rn-5d3947508030beac8c944748d2d11f6d extensao_vm confirmada=20s']
  - invariantes: ok
- VM 240 s + prova travada que ignora SIGINT: incerta/prazo_excedido aca=ok/ok fin=nao_executada/nao_executada fim=968s sinais=SIGINT@960,SIGTERM@968 api: prazo=660 oferta=240 ext=240 | filho: EXTENSAO_VM_ARQUIVO=<arq>,EXTENSAO_VM_MAX=240,LOGIN_S=300 tardio=None provas=1
  - renovador: ['renovador execucao rn-94a1fe5bd3d9429fd03fe140f176ac12 prazos=C prova=660 renovador=720 login=300', 'renovador execucao rn-94a1fe5bd3d9429fd03fe140f176ac12 extensao_vm max=240', 'renovador execucao rn-94a1fe5bd3d9429fd03fe140f176ac12 extensao_vm confirmada=10s', 'renovador execucao rn-94a1fe5bd3d9429fd03fe140f176ac12 extensao_vm confirmada=20s']
  - invariantes: ok
- execução fantasma: rede de progresso fora 1–200 s, VM 240, sem login local: interrompida/sem_heartbeat aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=206s sinais=SIGINT@203 api: prazo=660 oferta=240 ext=0 | filho: EXTENSAO_VM_ARQUIVO=<arq>,EXTENSAO_VM_MAX=240,LOGIN_S=300 tardio=cancelada provas=1
  - progresso recusado/perdido: [(3.0, 'progresso', 0), (13.0, 'progresso', 0), (23.0, 'progresso', 0), (33.0, 'progresso', 0), (43.0, 'progresso', 0), (53.0, 'progresso', 0)]
  - renovador: ['renovador execucao rn-44d34b205fdf0d43a97ab70faad88e81 prazos=C prova=660 renovador=720 login=300', 'renovador execucao rn-44d34b205fdf0d43a97ab70faad88e81 extensao_vm max=240']
  - invariantes: ok

## II. Versões misturadas e rollback (VM 200 s + reconexão)
- API C+F, executor sem nada (executor anterior): falhou/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=180s sinais=- api: prazo=660 oferta=240 ext=0 | filho: - tardio=None provas=1
  - invariantes: ok
- API sem nada (API anterior), executor C+F: falhou/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=180s sinais=- api: prazo=480 oferta=None ext=None | filho: - tardio=None provas=1
  - invariantes: ok
- API só C, executor C+F: falhou/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=300s sinais=- api: prazo=660 oferta=None ext=None | filho: LOGIN_S=300 tardio=None provas=1
  - invariantes: ok
- API C+F, executor só C: falhou/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=300s sinais=- api: prazo=660 oferta=240 ext=0 | filho: LOGIN_S=300 tardio=None provas=1
  - invariantes: ok
- API só F, executor só F (sem C): concluida/- aca=ok/ok fin=ok/ok fim=654s sinais=- api: prazo=480 oferta=240 ext=200 | filho: EXTENSAO_VM_ARQUIVO=<arq>,EXTENSAO_VM_MAX=240 tardio=None provas=1
  - invariantes: ok
- API C+F, executor C+F: concluida/- aca=ok/ok fin=ok/ok fim=654s sinais=- api: prazo=660 oferta=240 ext=200 | filho: EXTENSAO_VM_ARQUIVO=<arq>,EXTENSAO_VM_MAX=240,LOGIN_S=300 tardio=None provas=1
  - invariantes: ok
- tudo desligado (produção hoje): falhou/prazo_excedido aca=nao_executada/nao_executada fin=nao_executada/nao_executada fim=180s sinais=- api: prazo=480 oferta=None ext=None | filho: - tardio=None provas=1
  - invariantes: ok
- rollback da API aos 60 s: execução em andamento → concluida/- prazo=660 ext=200; próxima → concluida prazo=480 oferta=None filho={}
- rollback do executor aos 60 s: execução em andamento → concluida/- prazo=660 ext=200; próxima → concluida prazo=660 oferta=240 filho={}

## III. Reinício, cancelamento e reentrega com a F ligada
- reinício aos 120 s durante a VM: ciclo=encerrado ext_api_antes=90 arquivos_restantes=[] → reinício: ciclo=nenhuma API=interrompida/reinicio_executor provas=1
- resposta do sondar perdida + renovar repetido: ciclos=api_indisponivel,concluida,reentrega provas=1 API=concluida ext=100
- progresso fora de ordem/duplicado [30, 30, 10, 120, 60, 120] → API guarda [30, 30, 30, 120, 120, 120]

