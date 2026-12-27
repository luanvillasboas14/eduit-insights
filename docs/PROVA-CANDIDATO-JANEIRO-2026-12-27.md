# Prova supervisionada do candidato de janeiro (27/12/2026)

Execução única, autorizada: #128 + #130 (`18842ad`) + #110 (`fae0cd0`), domingo, 10:05:04 a 10:09:47 (Brasília).
**Resultado: `rc=0` em 282,4 s.** Login completo, Acadêmico e depois Financeiro, HTTP 200 nos dois. Publicação 0, prazos C e extensão F desligados.

## Antes

- Pacote igual ao Git (árvores de `mfa_totp_test` e `src`): 219 arquivos; `cand.tar` `4be58a47…ef59`, manifesto `88d6733d…50db8`.
- 42 de 42 imports na imagem de produção e no contêiner em execução.
- Executor sem reinício desde 08:17, carga 0,25, 9,8 GB livres; sem execução, pendência ou trava. Agenda fechada (domingo).
- Frente da Ficha 360° ociosa e avisada antes e depois.

## Tempos

| Etapa | Prova | 24/12 | 23/12 | 21/12 | 18/12 |
|---|---|---|---|---|---|
| Login local | 27,4 | 15,4 | — | 12,9 | 13,0 |
| Recurso do Windows App | 19,5 | 22,3 | — | 22,0 | 10,0 |
| Login no SIAA | 43,9 | 52,5 | 79,4 | 67,4 | 77,6 |
| **Login, total** | **90,8** | 90,2 | 120,7 | 102,3 | 100,6 |
| Menus (2) | 64,2 | 99,1 | 105,3 | 93,8 | 104,8 |
| Rede: abrir e filtrar (2) | 25,9 | 44,2 | 57,6 | 40,8 | 33,0 |
| Rede: limpar (2) | 28,0 | 46,0 | 69,3 | 42,3 | 61,9 |
| Buscar e confirmar a resposta (2) | 29,5 | 57,4 | 50,5 | 49,6 | 47,4 |
| Copiar (2) | 21,6 | 30,4 | 42,0 | 36,1 | 50,4 |
| Consultas HTTP (2) | 4,7 | 8,8 | 7,8 | 6,8 | 4,2 |
| **Total** | **282,4** | 401,0 | 477,9 | 404,2 | 437,3 |

- As quatro são as execuções completas mais recentes com login e os dois módulos. Mediana 420,8 s: a prova foi **33 % mais curta**. Sem o login: 191,6 s contra 324 s.
- Restante da prova: abertura 6,6 s, confirmação do módulo 6,3 s, formulário 4,3 s. Em 23/12 a sessão local já existia (sem senha e TOTP locais).
- 28 s da prova foram espera por um código TOTP novo: 14 s no login local e 14 s no remoto.
- **Ressalva:** uma amostra, num domingo com pouca carga. O ganho não pode ser atribuído só ao #110.

## OCR

| Leituras | Prova: quantidade, soma, mediana, máximo | Execuções reais |
|---|---|---|
| Tela do login | 21, 12,7 s, 0,60 s, **0,9 s** | 20 a 25, 29 a 37 s, 0,8 a 1,05 s, 4,6 a 7,1 s |
| Rede, total | 14, 40,2 s, 2,2 s, **4,2 s** | 12 a 14, 68 a 84 s, 4,2 a 5,2 s, 8,8 a 14,7 s |
| … limpeza | 4, 8,5 s | 10 a 15 s |
| … antes do Buscar | 4, 8,1 s | 16 a 28 s |
| … depois do Buscar | 6, 23,6 s | 38 a 43 s |

As leituras de menu, filtro e cópia não são cronometradas uma a uma no log; só o tempo da etapa é conhecido.

**Confirmação das respostas:** três leituras por módulo; a segunda e a terceira concordaram. Do Buscar à confirmação: 12,9 s no Acadêmico e 12,7 s no Financeiro.
A primeira leitura veio incompleta nos dois (uma linha; status ainda ausente) e foi recusada, como deve ser.

## CPU e memória (amostras a cada 2 s)

| Trecho | CPU média / pico | Memória do contêiner |
|---|---|---|
| Login local | 0,49 / 1,40 | 1,2 GB |
| Recurso | 1,43 / 1,77 | 2,0 GB |
| Login no SIAA | 0,84 / 1,59 | 2,1 GB |
| Coleta | ~1,0 / 1,44 | 1,9 GB |
| **Total** | **0,98 / 1,77 de 4** | **2,06 GB**, 0,87 GB sem cache |

Servidor: 35 % em média, 8,7 GB livres no pior momento, carga até 1,97. Roubo de CPU: 4,8 % em média, com pico de 48 %.
A CPU perto de 1 núcleo na coleta condiz com uma thread. Não há medição equivalente das execuções antigas.

## Margens

| Prazo | Limite | Usado | Sobra |
|---|---|---|---|
| Login | 180 s | 90,8 s | 89 s |
| Prova | 480 s | 282,4 s | **198 s** |

Em 23/12 a execução real terminou a **2 s** do limite de 480 s; em 24/12, a 79 s.

## O que foi e o que não foi exercitado

| Correção | Situação |
|---|---|
| OCR com uma thread (#110) | ativa em toda a prova |
| Leitura nova do estado da conexão | exercitada em `abrindo_porta` |
| Retorno comprovado do login local (#130) | exercitada, uma vez |
| Clique em Reconectar | **não**: não houve desconexão |
| Confirmação lenta | **não**: ligada, mas nenhuma leitura tomou a janela inteira |
| Classificação técnica e regra do progresso remoto (#130) | **não**: só atua em falha e no renovador; a prova roda sem ele |
| Renovador novo, publicação, API nova (#129, #131, #133, #134), #132 | **não** |

## Credenciais

Um envio de cada, sem repetição: senha local, TOTP local, senha do recurso, senha remota e TOTP remoto. Conta confirmada; nenhuma recusa.

## Sessão remota e restauração

- Às 10:10 e 10:11, duas leituras sem clique: Windows App com sessão ativa e SIAA autenticado, sem aviso de expiração.
- **Reaproveitável agora: sim.** Outras execuções reaproveitaram a sessão até cerca de 1h50 depois. **Segunda às 07:30, 21 h depois, provavelmente não**: espere login completo.
- Mesmo contêiner, imagem, início e zero reinícios; cookies de produção com os mesmos hashes; estado da API sem execução; trava livre; CDP e renovador ativos.
- Código, log e duas imagens de diagnóstico da prova retirados do executor, com as imagens anteriores repostas. Fica, por natureza, a sessão autenticada no perfil.
- Evidências no servidor: `/var/lib/siaa-retencao/prova-cand130`, 168 arquivos com hash.

## Recomendação

**O candidato do executor está aprovado para seguir ao passo 2 do plano**, sem mudar a ordem: API primeiro, com a classificação técnica ligada, e depois o executor com #132.
A prova não cobre a API, o renovador nem a publicação: a primeira abertura com cada peça nova precisa ser acompanhada.

Riscos que ficam: reconexão e confirmação lenta sem prova real; ganho medido em servidor calmo; picos de roubo de CPU; causa da queda de 26/12 desconhecida.
Até a implantação, a produção segue com o código atual, inclusive na segunda às 07:30.

## Depois: renovação oficial com a mesma sessão

Autorizada para liberar a Ficha 360°, com o código em produção (`9039eae`), publicação real e uma única tentativa: `rn-55e0f09a…`.

- 10:48:25 pedido; 10:52 fim, `rc=0`, 205 s. API: `concluida`, sem erro.
- **Sessão da prova reaproveitada 39 minutos depois:** `login nao reiniciado`, nenhuma credencial enviada.
- Publicados Acadêmico (10:50:31) e Financeiro (10:51:58). Teste oficial dos dois gravados: HTTP 200. Painel: `disponivel`, consulta online `completa`.
- Uma guarda (`ops/guarda_sem_login.py`) encerraria a prova antes de senha ou código local ou do SIAA. Não foi acionada.
- Com a agenda fechada não há ping: quanto a sessão dura parada não foi medido.
- A frente da Ficha 360° informou a homologação concluída com essa sessão.

Pacote da API: [`ops/implantacao-api-janeiro`](../ops/implantacao-api-janeiro/LEIAME.md).
