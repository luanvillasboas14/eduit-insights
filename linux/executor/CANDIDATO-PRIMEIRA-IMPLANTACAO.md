# Candidato mínimo para a primeira implantação (não implantar sem aprovação)

Base: `9039eae` (imagem implantada do executor). Conteúdo, e só isto:

| Peça | Commit | Opção | Padrão |
|---|---|---|---|
| #118 reconexão do Windows App | `f8da4cd` (inclui `fcb0e29`, `c201877` e `f1c2106`) | `SIAA_RECONEXAO_WINDOWS_APP` | desligada |
| #115 confirmação lenta da Rede | `298742a` | `SIAA_REDE_CONFIRMACAO_LENTA` | desligada |
| Execução fantasma | `be71b1c` | nenhuma (sempre ativa) | — |

Fora do candidato: o restante do #117, os prazos C (#120/#121) e a extensão F (#122/#123). A API
não muda: o renovador do candidato fala o mesmo contrato da session-api implantada.

## O que muda com as opções desligadas

- **Só a execução fantasma.** Quando o primeiro `progresso` volta 404 ou 409 `execucao_encerrada`,
  a prova não é criada; o renovador relata `cancelada`/`nao_executado`, sem credencial.
  - Antes, a prova era iniciada e cortada em seguida. Isso podia enviar uma credencial a mais.
  - Timeout, falha de rede, 5xx (inclui 503 `estado_ilegivel`) e 409 `execucao_nao_atribuida`
    seguem como hoje: a prova é iniciada.
- O resto é igual ao `9039eae`. Com `SIAA_RECONEXAO_WINDOWS_APP` desligada, o DOM do Windows App
  nem é lido pelo detector (`rx.ler` só roda com a opção), então a revisão da VM abaixo não age.

## Detector da inicialização da VM (revisão de 26/12, no #118)

- **Fato:** o texto REAL do acesso manual de 19/12 é "Status da conexão: Inicialização da máquina
  virtual". Até `fcb0e29` ele era lido como `conectando`, porque só os verbos eram aceitos.
- **Agora (`4b1b9b2` + `c201877`):** o substantivo conta como partida, com caixa, acento, espaços e a
  frase dividida em elementos em linha. Cancelada, interrompida e abortada viram erro. Concluída e
  desfechos soltos tiram a fase. Texto oculto, transparente ou fora da tela não conta. A sessão pronta
  rebaixa a fase para `conectando`, no JS e no Python (`fase_efetiva`).
- **No candidato não há extensão F** (ela é do #123). Aqui `inicializando_vm` e `conectando` esperam
  igual, sem ação, até o prazo; muda só o motivo registrado (`parado tempo esgotado <fase>`).
- **Fase `conectando` persistente com a sessão pronta (`f1c2106`):** antes, o texto antigo de "Status
  da conexão" (ou da VM) com o canvas utilizável fazia o laço esperar até o prazo, mesmo com a sessão
  remota desenhada (reproduzido offline). Agora a espera só cede com evidência positiva, e todas as
  condições valem juntas:
  - sem carregamento HTML;
  - canvas `utilizavel`;
  - DOM sem bloqueio, desfecho ou desconexão, e VM sem erro;
  - captura válida e não uniforme;
  - tela remota reconhecida pelo classificador do login (nem `desconhecida`, nem `desconectado`, nem
    `erro`), com o mesmo estado em 2 conferências seguidas, 4 s entre elas.
  Canvas visível sozinho não basta. Detalhes em `RECONEXAO.md`.
- **Hipótese não comprovada:** a estrutura do DOM daquela tela. As divisões testadas são sintéticas, e
  a leitura é só do frame principal (texto num iframe não seria visto: espera sem extensão).

## Prazo global e a confirmação lenta

- A opção só age quando uma leitura válida esgota a janela de 20 s do Buscar. Nesse caso, faz no
  máximo uma leitura a mais por módulo (pausa de 0,5 s mais uma leitura).
- Pelos logs de 18 a 26/12 (94 leituras), uma leitura do Buscar leva em mediana 6,1 s, p90 9,8 s e
  no máximo 18,1 s.
  - Custo adicional: tipicamente cerca de 10 s, no pior caso observado cerca de 19 s por módulo.
  - Esse custo só aparece no caso em que, sem a opção, a coleta pararia.
- A leitura extra respeita o prazo global (`ensure_deadline`) e não começa com o prazo esgotado.
  - Uma leitura iniciada antes do prazo pode terminar depois dele. Isso já acontece sem a opção.
  - Teste: `test_confirmacao_lenta_buscar`.
- Execuções concluídas, do início da API ao fim (inclui a espera da sondagem), somando 47 casos:
  mediana 232 s, p90 402 s e máximo 497 s (manual, 23/12).
  - Dois módulos com a leitura extra no pior caso somam cerca de 38 s. Isso cabe nos 480 s da prova
    para a mediana e o p90.
  - Uma execução no máximo histórico já estava no limite sem a opção.

## Prova supervisionada (procedimento; não executar sem aprovação)

Segue `PROVA-SUPERVISIONADA-118.md`, com estas diferenças:

1. Código copiado para `/tmp/candidato` no contêiner em execução, com SHA-256 conferido contra o
   commit aprovado. A imagem e o Compose não mudam.
2. As opções valem só no processo da prova: `-e SIAA_RECONEXAO_WINDOWS_APP=1`,
   `-e SIAA_REDE_CONFIRMACAO_LENTA=1` e `-e SIAA_SESSION_PUBLISH=0`, com `SIAA_SESSION_URL` vazio.
3. Critério adicional: em cada módulo, `rede_limpa leitura fase=buscar` termina em `estado=ok`
   confirmado, sem `parado rede limpa ok`. Se houver a leitura extra, o log mostra uma só.
4. A execução fantasma não é exercitada na prova, porque exigiria a API encerrar uma execução. Ela
   está coberta pelos testes contra o código da API implantada.
5. Se a VM estiver inicializando, o log mostra `observado html=inicializando_vm canvas=nao`; sem a
   extensão F, o prazo é o de sempre. Mensagem da VM com a sessão já pronta não pode aparecer como
   `inicializando_vm`.
   Se a fase `conectando` persistir com a sessão pronta, o log mostra
   `observado sessao pronta com fase conectando persistente estado=<estado>` antes de
   `observado canvas=sim`; sem essa linha, a etapa só segue pelo caminho normal.
6. Uma única execução. Em qualquer parada, preservar o log e ir para diagnóstico, sem repetir.

## Implantação (passo separado, depende da prova aprovada)

1. Anotar o ID da imagem atual (rollback).
2. Build da imagem do candidato e troca do serviço, com as duas opções desligadas.
3. Observar uma renovação automática.
4. Ligar uma opção por vez, pelo Environment do serviço, cada uma com uma renovação observada.

**Rollback:** voltar a imagem anotada. Desligar uma opção não exige rebuild: basta removê-la do
Environment e reiniciar o serviço, fora de uma execução (`prova.lock` livre).
