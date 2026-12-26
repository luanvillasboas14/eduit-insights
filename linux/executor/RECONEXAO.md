# Reconexão do Windows App na abertura (`SIAA_RECONEXAO_WINDOWS_APP`)

Opção **desligada por padrão**. Vazia ou diferente de `1`, `open_resource` faz exatamente o que o
executor implantado (#103) faz.

## Incidentes que motivam a mudança (22/12 e 23/12/2026, 07:30 BRT)

Fatos (logs `rn-466e5649` e `rn-db5c5aef`, sanitizados em `fixtures/renovador_logs`):

1. O login Microsoft **local** terminou (senha e TOTP locais enviados) e a aba voltou para `webclient/avd/...`.
2. O canvas apareceu no DOM com caixa 1919x959, "recurso=indefinida", sem nenhuma frase de espera conhecida.
3. `canvas_actions.refresh` chamou `loc.screenshot(timeout=15000)`. O canvas não estava visível e a
   captura estourou com `playwright TimeoutError`.
4. `open_resource` só trata `RuntimeError`, então a prova caiu com rc=1 e o renovador registrou
   `saida_inesperada`. Nenhuma credencial do recurso, do SIAA ou do MFA remoto saiu.
5. A aba ficou no diálogo "Desconectado" (botões "Reconectar" e "Capturar logs"), com os quatro canvas
   `display:none` e a classe `unused`.
6. Às 09:08 BRT, um único Reconectar (autorizado) levou a "Status da conexão: Abrindo porta remota" em
   2 s e ao login do recurso em 5 s. O Renovar agora seguinte concluiu os dois módulos.

Hipótese não comprovada: a máquina virtual estava sendo inicializada ou a conexão caiu logo após o
login local. Não há captura do instante da falha. A tela final, porém, era "Desconectado".

Histórico relevante: em 14/11/2026 o mesmo botão deixou o canvas preto (2 de 2). Por isso há um
único clique e uma parada com diagnóstico se o canvas não ficar utilizável depois dele.

## O que muda com a opção ligada (só na etapa do recurso)

| Situação | Implantado | Com a opção |
|---|---|---|
| Canvas no DOM, oculto (`existente`) ou ausente | `refresh` espera 15 s e estoura `TimeoutError` (ou `RuntimeError`: 25 s e "tela de recurso não suportada") | Não captura. Espera até 30 s relendo diálogo e fase. Depois para com `canvas nao ficou pronto <estado>` (→ `canvas_indisponivel`) ou `windows_app estado=<x>` (→ `tela_desconhecida`) |
| `TimeoutError` do Playwright na captura (o canvas sumiu no meio) | Derruba a prova (`saida_inesperada`) | Vira observação. A volta seguinte relê o diálogo e a fase. Outras exceções continuam subindo |
| Diálogo "Desconectado" | `parado desconectado` | **Um** clique em Reconectar, se: diálogo reconhecido (aviso + exatamente um botão), nenhuma credencial do recurso enviada nesta execução e ≥ 90 s de prazo de login. Senão, `parado desconectado <motivo>` |
| Desconectado de novo após reconectar | — | `parado desconectado persistente apos reconectar` |
| "Status da conexão" ou "máquina virtual" visível | Só "abrindo porta remota" e "carregando cliente" são reconhecidos | Também `inicializando_vm` e `conectando`: espera sem ação. Ao fim do prazo, `parado tempo esgotado <fase> decorrido=Ns` (→ `prazo_excedido`) |

Distinção do canvas (`reconexao.estado_canvas`):
- `ausente`: nenhum canvas de sessão.
- `existente`: está no DOM, mas sem caixa útil ou oculto.
- `visivel`: visível, mas ambíguo (mais de um, ou `unused`). Não é capturado: espera e, ao fim, para (ver revisão abaixo).
- `utilizavel`: exatamente um canvas visível, de pelo menos 400x300 e sem `unused`.

Credenciais:
- A reconexão nunca reenvia credencial. Só acontece antes da senha do recurso.
- A senha do recurso continua limitada a uma por execução (`senha_recurso` em `done`).
- As credenciais locais não são tocadas (Reconectar não volta ao login Microsoft).
- O estado é local à execução. Uma prova interrompida não é reexecutada pelo renovador.

## Orçamento de tempo (sem mudança de limites)

Prazos atuais:
- prova: 480 s, com login `min(180, restante)`;
- renovador: prazo duro 510 s desde o `renovar`, mais encerramento ordenado de 8 + 4 + 2 s;
- API: `interrompida` em atribuição + 600 s, lease de 90 s e 120 s sem progresso.

Medições reais:

| Execução | Login local | Recurso → login concluído | Coleta + publicação | Total |
|---|---|---|---|---|
| 21/12 07:30 (abertura ok) | incluído | 102 s (login inteiro) | 302 s | 404 s |
| 23/12 09:11 (Renovar, sem login local) | — | 112 s (de 8,8 s a 120,7 s) | 357 s | **478 s de 480** |

Simulação do caso de 22/12 e 23/12 com a reconexão na mesma execução:
- login local até o canvas: 34 s (23/12);
- Desconectado reconhecido: cerca de 3 s, sem a captura de 15 s;
- Reconectar até o login do recurso: 7 s;
- recurso → login concluído: 112 s.
- **Login concluído em cerca de 156 s**: cabe nos 180 s, com 24 s de folga. No pior caso, com a captura
  de 15 s estourando antes, fica em cerca de 171 s.
- Com o ritmo de coleta de 21/12, o total fica em cerca de 458 s (cabe).
- Com o ritmo de 23/12, o total fica em cerca de 513 s (não cabe):
  - o Acadêmico é publicado por volta de 313 s;
  - o Financeiro para no prazo de 480 s.

Conclusões:
- A reconexão cabe no prazo de login.
- O risco é o total. A execução de 23/12 já usou 478 dos 480 s **sem** login local.
- Não alterado aqui. Proposta, se a medição se repetir: prova 540 s e renovador 570 s. Ficariam 30 s
  até os 600 s da API, menos os 14 s do encerramento ordenado, o que reduz a margem contra
  `interrompida`. A alternativa sem mudar limites é a prioridade do Acadêmico, que já garante o
  módulo crítico.

## Inicialização da máquina virtual

- **Texto REAL (19/12, acesso manual, captura do Windows App):** "Status da conexão: Inicialização da
  máquina virtual". Até 26/12 o detector só aceitava os verbos (iniciando, inicializando) e lia esse
  texto como `conectando`, sem extensão. A estrutura do DOM dessa tela não foi capturada: as divisões
  em elementos testadas são sintéticas.
- Tudo é lido só em elementos visíveis de fato: nenhum ancestral com `display:none`,
  `visibility:hidden` ou opacidade 0, e caixa dentro da janela.
  - **`inicializando_vm`** é a única fase que conta tempo para a extensão F. Ela exige:
    - um bloco-folha (elemento não inline sem outro bloco com texto dentro) que cita a VM ("máquina
      virtual" ou "virtual machine"), lido com os descendentes em linha visíveis (a frase pode vir em
      `<span>`/`<b>`), sem acento, em minúsculas e com os espaços colapsados;
    - no mesmo bloco, a partida: verbo (iniciando, inicializando, ligando, "sendo iniciada",
      preparando, starting, booting, initializing, waking…) ou o substantivo "inicialização" /
      "initialization";
    - nenhum sinal contrário na tela e a sessão ainda não pronta.
  - **Sinais contrários (bloqueiam; a VM não define fase):**
    - texto da VM com termo de erro (não foi possível, falha, erro, indisponível, desalocada,
      desligada, parada, tempo limite/esgotado, cancelada, interrompida, abortada, failed, could not,
      unavailable, stopped, timed out, cancelled, interrupted…) → `vm=erro`;
    - título de erro ou aviso de desconexão → `vm=bloqueada`.
  - **Sem extensão, esperando como `conectando`:**
    - texto da VM com desfecho sem erro (concluída, finalizada, pronta, completed, finished…);
    - desfecho solto em outro bloco (concluída, cancelada, interrompida, falha, tempo limite…) →
      `vm=encerrada`;
    - sessão pronta (um único canvas de sessão visível ≥ 400x300, sem `unused`): a mensagem é antiga ou
      persistente → `vm=persistente`. O Python repete a regra (`fase_efetiva`) antes de conceder tempo.
  - **Texto da VM sem partida:** espera como `conectando`, sem extensão.
  - **Prioridade no laço do recurso:** parada > diálogo bloqueado > clicar (Conectar, Entrar com a
    senha) > espera. A tela de senha é tratada antes da fase, e a desconexão tem caminho próprio.
  - **Demais casos:** "status da conexão", "iniciando" e "starting" fora do texto da VM continuam
    `conectando`.
  - **Testes:** a regra foi revisada em 26/12, com 7 mensagens de partida e 21 de erro testadas no
    Chromium (`FaseDaMaquinaVirtualTest`). Na mesma data, `InicializacaoDaVmTest` cobre o texto real em
    10 formas (caixa, acento NFD/sem acento, espaços, divisão em elementos), as 6 negativas da revisão
    em 4 formas cada, desfecho distante, mensagem oculta/fora da tela, parte oculta da frase, sessão
    pronta, canvas oculto, desconexão e diálogo de erro; `FaseEfetivaTest` cobre a defesa no Python.
- **Fase `conectando` persistente com a sessão pronta (revisão de 26/12, Codex):** antes, o texto
  antigo ("Status da conexão…" ou a inicialização da VM) com o canvas utilizável fazia o laço esperar
  até o prazo (`parado tempo esgotado conectando`, reproduzido em `FasePersistenteComSessaoProntaTest`).
  Agora a espera só cede com evidência positiva, e todas as condições abaixo precisam valer:
  - nenhuma mensagem HTML de carregamento (`abrindo_porta`, `carregando`);
  - canvas `utilizavel` (um único canvas de sessão, sem `unused`, sem ambiguidade);
  - a leitura do DOM afirma `bloqueio=false` e `desfecho=false`, sem desconexão, e `vm` vazio ou
    `persistente` (leitura sem esses campos não autoriza);
  - captura do canvas escolhido válida (nem marca-d'água nem `unused`) e não uniforme (preta, branca,
    uma cor);
  - o classificador do login remoto reconhece a tela sem ambiguidade, e o estado não é `desconhecida`,
    `canvas_ausente`, `desconectado` nem `erro`;
  - o mesmo estado é reconhecido em 2 conferências seguidas, com 4 s entre elas.
  Só então o laço segue para a entrega normal da etapa, que repete as guardas do canvas. Canvas
  visível sozinho nunca basta. No log: `observado fase conectando persistente tela remota=<estado>` e
  `observado sessao pronta com fase conectando persistente estado=<estado>`. Telas de carregamento,
  Edge em branco, preta, branca e desconexão remota (capturas reais) continuam esperando até o prazo.
- No acesso manual, a inicialização já levou mais de 3 min. Isso não cabe no orçamento do login
  (180 s, com cerca de 30 s de login local e cerca de 112 s depois do recurso).
- Com a opção ligada, a execução espera sem ação e para com motivo explícito. Não envia a senha do
  recurso.
- Proposta (não implementada): disparar a abertura alguns minutos antes, ou fazer uma sondagem que
  apenas abra a conexão, sem credencial, para aquecer a máquina virtual. As duas exigem decisão sobre
  agenda e política.

## Ativação e rollback

1. Ativar só depois de revisão e prova controlada: `SIAA_RECONEXAO_WINDOWS_APP=1` no Environment
   do serviço `siaa-executor-linux` e reimplantar.
2. Rollback: apagar a variável (ou deixar vazia) e reimplantar. O código volta ao comportamento do #103.
   Nenhum estado persistente é criado.

## Revisão de 23/12 (Codex): problemas reproduzidos e corrigidos

Cada ponto foi reproduzido antes da correção por testes que falhavam no #118 inicial (10 falhas).

1. **Canvas preto ou uniforme.**
   - `refresh` aceita qualquer imagem. A proteção que já existia vem depois: o laço remoto só age em
     estados reconhecidos pelo OCR, e `perform` captura de novo e confirma antes de cada clique ou
     credencial. Uma tela preta virava "desconhecida" e parava em cerca de 20 s, sem ação.
   - Agora, com a opção ligada, `open_resource` não entrega canvas uniforme (≥ 99 % no mesmo tom e
     desvio < 6). Espera até 45 s e para com `canvas nao ficou pronto uniforme_<cor>`.
   - Testado com preto, branco, cor única, carregando (real), parcialmente renderizado (real, logon),
     Edge em branco (real, 94,8 %) e utilizável (real), além de preto que vira utilizável.
2. **Canvas ambíguo.**
   - Só `utilizavel` chama `refresh`. `visivel` (mais de um canvas de sessão, ou `unused`) espera e
     para com `canvas nao ficou pronto visivel`.
   - Depois do `refresh`, o canvas escolhido é conferido: marca-d'água ou `unused` não passam
     (`escolhido invalido`). O teste reproduz o `refresh` escolhendo a marca-d'água que está no topo.
3. **Reconnect em inglês.**
   - `clicar_reconectar` aceita "Reconectar" e "Reconnect", com nome exato.
   - Exige um único botão, visível, habilitado e dentro do diálogo de desconexão (ancestral com o
     aviso). O detector conta botões com a mesma regra.
   - Recusa dois botões, botão fora do diálogo, invisível, desabilitado e "Reconectar agora".
4. **Estabilidade depois do clique.**
   - O diálogo ainda visível até 15 s depois do clique não conta como nova desconexão. Só conta se
     sumir e voltar, ou se ficar além de 15 s (`persistente apos reconectar`).
   - Testado com o diálogo sumindo em 1, 3, 5 e 10 s: sempre um clique só.
5. **Prazos.** Proposta separada (`ops/PROPOSTA-PRAZOS-ABERTURA.md`, branch `proposta/prazos-abertura`). Este PR não altera prazos.
6. **Execução inteira.**
   - A reconexão única e a credencial do recurso ficam no estado do processo, ou seja, da execução.
   - Uma segunda chamada de `open_resource` na mesma prova (retomada depois do login local) não
     reconecta. Uma credencial do recurso enviada numa chamada anterior também impede a reconexão.
   - Nova autenticação local depois da reconexão continua barrada pelo chamador (`login_actions`:
     "autenticacao do windows app local repetida" quando já há credencial local).

## Revisão de 23/12, segunda rodada: diálogo e clique

Reproduzido num Chromium real (Playwright local, HTML sintético do diálogo observado em 23/12) antes
da correção (`test_reconexao_navegador`: 4 falhas e 1 erro no código anterior).

1. **Botão fora do diálogo.**
   - `NO_DIALOGO` subia 8 ancestrais e aceitava qualquer um cujo texto tivesse o aviso. Um botão
     "Reconectar" fora do cartão, inclusive filho direto do `body`, compartilhava com o aviso um
     ancestral e era clicado.
   - Agora o diálogo é o **menor** recipiente comum ao botão e a um aviso visível. Ele só vale se não
     for `body`/`html` e se o botão for o **único** controle interativo visível dentro dele.
   - Um cartão com outro controle ao lado do botão é recusado: parada segura, sem clique.
2. **Clique por posição.**
   - O botão era guardado como `nth(i)`. Com reordenação do DOM entre a identificação e o clique, o
     clique caía em outro elemento: o teste mostra `Configurações` sendo clicado.
   - Agora a identificação guarda o próprio nó (`ElementHandle`) e o confere de novo logo antes do
     clique: conectado, visível, habilitado, nome exato e ainda no diálogo.
   - O que pode acontecer depois de reordenação, troca, remoção ou cobertura:
     - o clique vai ao mesmo nó;
     - ou não há clique: o Playwright exige que o ponto do clique alcance o próprio elemento, e a
       falha vira `reconectar nao clicado <tipo>`.
   - **Nunca** há clique em outro elemento.

A estrutura exata do DOM do Windows App não foi capturada. Por isso, a regra é recusar o que não
reconhece com certeza.

## Revisão de 23/12, terceira rodada: superfície do diálogo e fixture do incidente

- **O que o incidente preservou:**
  - texto visível, canvases, elemento no centro e a imagem;
  - **não** foi preservada a árvore do DOM; não havia `role=dialog`.
- **Fixture:** `canvas_remote/fixtures/desconectado_20261223.html` é uma **reconstrução** sanitizada
  com esses fatos. O cabeçalho separa o que é fato do que é inferido.
- **Brecha reproduzida:** um "Reconectar" fora do cartão, dividindo com o aviso um contêiner
  intermediário sem outros controles, era aceito pelo "menor recipiente comum".
- **Correção:**
  - o diálogo passa a ser a **superfície pintada** do aviso: o ancestral mais próximo com fundo
    opaco, que não seja `body`/`html` e ocupe menos de 60 % da tela;
  - o botão tem de estar dentro dela e ser o único controle visível nela;
  - na captura, essa superfície é o cartão escuro, e "Capturar logs" e o minimizar ficam fora.
- **Risco assumido, em favor da segurança:** se o fundo real estiver numa camada irmã, o botão é
  recusado. A recusa não clica e registra `observado reconectar nao localizado candidatos=N
  validos=0 [sup=n/ctl=…]`, só estrutura, para corrigir a regra na primeira ocorrência real.
