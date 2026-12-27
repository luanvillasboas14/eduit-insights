# Classificação técnica das paradas do recurso (`SIAA_RENOVACAO_CLASSIFICACAO_TECNICA`)

Opção **desligada por padrão**, nos dois lados (executor e session-api). Desligada, o relato é idêntico
ao do #125.

## Defeito (reproduzido em `test_classificacao_tecnica_recurso` e `ops/replay_classificacao_tecnica.py`)

Com o #125, quando o Reconectar não resolve depois do login Microsoft local (senha e TOTP locais
enviados **e aceitos**), a prova para com `parado desconectado …`:

1. O renovador relata `login_falhou` com `credencial_na_etapa=sim` e `etapa=login_local`. A etapa do
   recurso conta como `login_local`, e o trecho avaliado começa no login local.
2. A API não repete no mesmo dia, porque a repetição exige `nao`.
3. A API também marca **autenticação em aberto** (`login_falhou` está em `ERROS_LOGIN`) e **nega a
   reavaliação da abertura seguinte**. Só uma pessoa (`Liberar`) destrava.

Na produção, o mesmo incidente (22, 23 e 25/12) terminou em `saida_inesperada` e foi reavaliado no dia
seguinte. Sem esta correção, o #125 pioraria esse caso.

## Categorias

| Situação | Como é reconhecida | Resultado |
|---|---|---|
| Autenticação recusada | frases de recusa (`credencial rejeitada`, `conta bloqueada`, MFA antigo…) | **igual**: intervenção |
| Autenticação incerta | intenção sem envio, prova incompleta, prazo duro, resultado `incerta` | **igual**: bloqueia e espera uma pessoa |
| Login local concluído + falha técnica | todo `intencao credencial … local` seguido do envio, `observado retorno ao windows app` depois do último envio, parada no recurso, nenhuma credencial do recurso ou do remoto | ver as quatro linhas abaixo |
| Desconexão antes da senha do recurso | `parado desconectado…` | `canvas_indisponivel` (era `login_falhou`); `falha_tecnica=desconectado` |
| Canvas indisponível | `parado canvas nao ficou pronto` | `canvas_indisponivel` (igual); `falha_tecnica=canvas_indisponivel` |
| VM inicializando | `parado tempo esgotado inicializando_vm` | `prazo_excedido` (igual); `falha_tecnica=vm_inicializando` |
| Conexão parada | `parado tempo esgotado conectando` ou `abrindo_porta` | `prazo_excedido` (igual); `falha_tecnica=conectando` |
| Diálogo desconhecido do Windows App | `parado windows_app estado=dialogo:outro` ou `desconhecido` | **igual** (`tela_desconhecida`): pode ser tela de autenticação |

A evidência do contrato atual **não muda**: `credencial_na_etapa=sim`, `etapa=login_local`.

## Dois níveis

1. **Só o executor ligado** (API implantada): a desconexão vira `canvas_indisponivel`.
   - Não há repetição no mesmo dia.
   - A abertura seguinte volta a ser reavaliada, como na produção hoje.
   - Usa apenas classes que a API implantada já conhece.
2. **Os dois ligados.**
   - A atribuição traz `classificacao_tecnica: true`, gravado na execução quando ela é criada.
   - Só então o executor acrescenta `autenticacao_local=concluida` e `falha_tecnica=<tipo>`.
   - A API aceita os dois campos só em execução com oferta; nos outros casos responde o mesmo 400 da
     API anterior.
   - Classe nova `tecnica_recurso`: uma repetição por episódio (`LIMITE_TECNICA_RECURSO = 1`), dentro
     do orçamento de 3 e com as esperas de sempre (300/900 s).

## O que não muda

- limites de credenciais e de tentativas;
- esperas, agenda e pings;
- `ERROS_LOGIN` e `ERROS_INTERVENCAO`;
- a reavaliação da abertura, `MAX_SEM_SUCESSO` e `LIMITE_HERDADO`.

## Ordem segura e rollback

1. Implantar os dois com a opção desligada.
2. Ligar o executor: fecha o bloqueio entre dias, sem dependência da API.
3. Ligar a API: acrescenta a repetição no mesmo dia.

**Rollback:** desligar a API e depois o executor.
- Uma execução em andamento mantém a oferta que recebeu.
- A API anterior lê o estado gravado pela nova: o validador só confere `credencial_na_etapa` e `etapa`.
