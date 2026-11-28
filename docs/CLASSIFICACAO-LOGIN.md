# Classificação dos erros de login e evidência de credencial (PR 2)

Usa o contrato da API do PR #43. Os cliques e o fluxo de login não mudam; só param mais cedo em
telas de bloqueio/recusa explícita (antes caíam em tela desconhecida ou podiam pedir a senha de
novo). A política de repetição continua **desativada** na API até keepalive, painel e alertas.

## Classes (`renovador.resultado_da_prova`)

| Parada da prova | Classe | Antes |
|---|---|---|
| `conta bloqueada` (local: frase de bloqueio/AADSTS50053; remoto: OCR) | `conta_bloqueada` | tela desconhecida / possível novo envio |
| `credencial rejeitada` (frase de senha **e** campo de senha visível; remoto: "conta ou senha está incorreta") | `credencial_rejeitada` | `autenticacao_recusada` |
| `erro de codigo` (frase de código **e** campo de código; remoto: "código incorreto") | `codigo_rejeitado` | `autenticacao_recusada` |
| `recusa sem contexto` ("incorreto"/"não corresponde" sem frase nem campo) | `autenticacao_recusada` | `autenticacao_recusada` (como "credencial rejeitada") |
| `solicitacao negada` | `solicitacao_negada` | `autenticacao_recusada` |
| `desafio expirado`, `transacao expirada …` | `desafio_expirado` | `autenticacao_recusada` |
| `transacao de autenticacao invalida` | `transacao_invalida` | `autenticacao_recusada` |
| `estado nao suportado`, `diagnostico …`, `transicao nao ocorreu` | `tela_desconhecida` | `politica_inesperada` / `login_falhou` |
| `tempo esgotado` | `prazo_excedido` (timeout) | `login_falhou` |
| conta divergente, MFA herdado, política inesperada, canvas, coleta | sem mudança | — |

A palavra genérica nunca vira recusa de senha: no login local ela continua parando o fluxo (como
antes), com o motivo neutro `recusa sem contexto`.

## Evidência (`evidencia.credencial_na_etapa` + `evidencia.etapa`)

- **Instrumentação:** a prova imprime `instrumentacao credencial ativa` no início e registra
  `intencao credencial <tipo> <local|recurso|remoto>` **antes** de cada envio de credencial
  (senha e código locais, senha e Entrar do recurso, senha/código/Entrar remotos). Depois do envio
  continua a linha `acao …` de sempre. Nenhum clique muda; só linhas de log.
- **Etapa** (`evidencia.etapa`, vai para a API): `login_remoto` se a primeira parada veio depois da
  primeira leitura do Edge remoto; `login_local` (Microsoft local e recurso) se antes; sem parada,
  `desconhecida`.
- **`sim`:** há linha de envio (`acao …`) na etapa até a parada.
- **`desconhecido`:** há intenção sem a linha de envio (interrupção entre o envio e o registro);
  ou a prova não tem a instrumentação (logs da versão anterior); ou não terminou de forma completa
  (sem `termino_execucao`, sem código de saída, prazo estourado).
- **`nao`:** só com a instrumentação ativa, prova completa e nenhuma intenção nem envio na etapa.
  Ausência de linha, sozinha, nunca é "não enviada".
- Intenção conta como possível envio também em `credenciais_enviadas` e no progresso
  `credenciais_enviadas` (conservador).
- `relogio_verificado` e `codigo_novo` nunca são enviados: TOTP continua sem repetição.
- Nunca contém senha, código, cookie ou token (só os valores do contrato).
- Na API (#43), sem `etapa` válida (`login_local`/`login_remoto`) ou sem `nao`, nada repete.

## Executor novo com API anterior ao #43

A API anterior recusa o campo `evidencia` com **400 `evidencia: campo nao permitido`**. Só essa
resposta exata é tratada como incompatibilidade de contrato: o renovador então reenvia **uma vez**
o mesmo relato no contrato anterior. Qualquer outro 400 (erro de validação), timeout, falha de rede
ou 5xx segue o tratamento de sempre (recusado ou nova tentativa do mesmo corpo), sem mascarar. No
reenvio vai sem `evidencia` e com a classe nova trocada pela
equivalente antiga (`tela_desconhecida` → `login_falhou`; as recusas, bloqueio e vencimentos →
`autenticacao_recusada`). `prazo_excedido` já existia e vai como está. A decisão da API anterior
fica igual à de antes (bloqueio; intervenção ou revisão). Verificado contra a validação real de
`main f75da78`.

Mesmo assim, a ordem recomendada é implantar a API do #43 antes deste executor.

## Cobertura

- **Logs reais sanitizados** (`fixtures/renovador_logs`): tela desconhecida na abertura do login
  remoto (27/11 e 26/11), transição não ocorrida depois da senha local, autenticação local,
  coleta com falha e renovação concluída.
- **Só sintéticos** (sem captura nem log real): senha recusada, código recusado, conta bloqueada,
  solicitação negada, desafio expirado, transação inválida, recusa sem contexto, tempo esgotado e
  as telas de OCR de bloqueio/recusa.
- **Integração:** `test_classificacao_login` envia os corpos ao `concluir` real da API do #43
  (`SIAA_API_REPO`) e da API anterior (`SIAA_API_REPO_ANTERIOR`); sem as variáveis, esses dois
  testes são pulados.
