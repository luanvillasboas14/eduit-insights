# Contrato: sessões do SIAA para o painel

Versão 1. Implementada em rascunho em [eduit-insights#139](https://github.com/luanvillasboas14/eduit-insights/pull/139); **não está em produção**. Só acrescenta: nenhuma rota atual muda.

## 1. Divisão de responsabilidades
| Infraestrutura (este repositório) | Consumidor (painel) |
|---|---|
| manter, renovar e publicar cada sessão | fila, prioridades e reaproveitamento |
| dizer o estado e se pode começar | escolher a sessão e garantir uso exclusivo |
| avisar manutenção | parar de começar e terminar o que está em curso |
| dizer quais limites estão liberados | nunca passar deles |

## 2. Como cada sessão aparece
Uma instância por sessão, com endereço e token próprios. O consumidor recebe a lista por configuração. Uma sessão nova não exige mudança no código dele.

## 3. `GET /sessao/estado`
Autenticação igual à das rotas atuais. Não consulta o SIAA.

```json
{
  "versao": 1,
  "sessao": "principal",
  "grupo_conta": "g1",
  "gerado_em": "2026-12-29T18:00:00Z",
  "valido_ate": "2026-12-29T18:00:30Z",
  "modulos": {
    "academico": {
      "estado": "valida",
      "pode_iniciar": true,
      "geracao": "3f0c…",
      "ultima_confirmacao": "2026-12-29T17:56:10Z",
      "ultima_queda": null
    },
    "financeiro": {
      "estado": "expirada",
      "pode_iniciar": false,
      "geracao": "91ab…",
      "ultima_confirmacao": "2026-12-29T17:20:41Z",
      "ultima_queda": "2026-12-29T17:28:02Z"
    }
  },
  "manutencao": {
    "fase": "nenhuma",
    "modulos": [],
    "inicio_previsto": null,
    "fim_maximo": null
  },
  "limites": {
    "por_modulo": 1,
    "modulos_em_paralelo": false,
    "operacoes_por_minuto": null
  }
}
```

| Campo | Regra |
|---|---|
| `sessao` | nome estável, sem dado da conta |
| `grupo_conta` | código opaco. Sessões com o mesmo código usam a mesma conta e podem cair juntas |
| `valido_ate` | depois disso, tratar como desconhecido e não começar |
| `estado` | os mesmos valores por módulo de `/conexao/status` |
| `pode_iniciar` | a única permissão para começar. Só é `true` com estado `valida`, confirmação recente e sem manutenção no módulo |
| `geracao` | identifica a publicação. Nula = origem indeterminada: não começar. Muda quando a sessão é trocada; **não** muda quando o keepalive só atualiza cookies |
| `ultima_queda` | hora da última vez que o SIAA mostrou o login. Se mudou durante a leitura, a sessão caiu, mesmo que a `geracao` seja a mesma |
| `por_modulo` | sempre 1 na versão 1 |
| `modulos_em_paralelo` | `false` até a [prova](PROVA-PARALELISMO.md) e a fase observada passarem |
| `operacoes_por_minuto` | `null` = sem limite definido |

Campo desconhecido deve ser ignorado. `versao` maior que 1, campo obrigatório ausente ou valor desconhecido: não começar.

## 4. Uso de uma sessão
1. Ler o estado. Seguir só com `pode_iniciar: true`.
2. Pegar a trava exclusiva: da sessão inteira, ou do módulo quando `modulos_em_paralelo` for `true`.
3. **Ler o estado de novo, já com a trava**, e guardar `geracao`.
4. Buscar o cookie em `GET /session/<modulo>`. O `publicacao_id` da resposta tem de ser igual à `geracao`.
5. Fazer a leitura inteira na mesma sessão. **Antes de cada pedido ao SIAA,** conferir se o tempo máximo dele cabe no prazo da trava. Um pedido que termina depois troca o aluno de quem pegou a vez em seguida, e a `geracao` não acusa ([COMPARACAO.md](COMPARACAO.md), seção 4).
6. Antes de cada pedido e antes de entregar, conferir `geracao`, `ultima_queda` e `pode_iniciar`. Se algo mudou, a API saiu do ar ou um pedido ficou sem resposta, **descartar**. A reserva não volta a valer se a sessão voltar.
7. Soltar a trava. **Se um pedido ficou sem resposta, a sessão espera 180 s antes do próximo uso:** o SIAA pode ainda estar processando e trocar o aluno. O valor é suposição.

O consumidor nunca grava cookie, nunca abre login e nunca guarda o cookie depois da operação. O token e o cookie não podem aparecer em log.

## 5. Manutenção
| Fase | Significa | O consumidor |
|---|---|---|
| `nenhuma` | normal | usa |
| `drenando` | (reservado: a versão em rascunho ainda não emite) vai renovar esses módulos | não começa; termina o que está em curso |
| `em_curso` | o executor está usando a sessão | não toca nos módulos listados |

- A drenagem dura no máximo **30 s**. Passado o prazo, a renovação segue: ela não pode depender do painel.
- Módulo já expirado não drena.
- `fim_maximo` é o prazo depois do qual a manutenção é considerada encerrada, mesmo sem aviso.
- Uma leitura mais longa que a drenagem é pega pelo passo 6.

Motivo: na renovação, o executor abre o módulo e faz uma busca vazia. Se a sessão ainda for usada pelo painel, isso troca o aluno aberto. O GET de confirmação do keepalive tem efeito parecido e deve respeitar uma trava curta da mesma forma; **isso ainda não está resolvido** e fica para a versão 2. Até lá, a conferência de identidade do painel continua obrigatória.

## 6. Erros
| Resposta | O consumidor |
|---|---|
| 401 | para nessa sessão e alerta; não repete |
| 404 em `/session/<modulo>` | sessão nunca publicada; usa outra |
| 5xx, sem resposta em 6 s | usa outra; tenta de novo em 30 s |
| SIAA mostra login durante a leitura | descarta, para de usar o módulo até a `geracao` mudar ou uma confirmação **posterior** à falha |
| Nenhuma sessão com `pode_iniciar` | informa indisponível. Nunca usa cookie guardado |

## 7. Garantias
**A infraestrutura garante:** sessões de instâncias diferentes não dividem cookie, token, renovação nem estado; `geracao` nova a cada publicação; limites só aumentam depois de prova registrada.

**Não garante:** que a sessão continue viva até o fim da leitura, nem que o aluno aberto seja o esperado. O consumidor continua conferindo a identidade.

## 8. Aceite antes de ligar
| Teste | Resultado exigido |
|---|---|
| Estado vencido, versão desconhecida ou campo ausente | não começa |
| Token de outra sessão | 401 |
| `geracao` muda no meio | resultado descartado |
| Drenagem com leitura curta e longa | a curta termina; a longa é descartada |
| Uma instância fora | a outra atende |
| Keepalive atualiza cookies | `geracao` igual |
| Resposta e logs | sem cookie, conta ou dado de aluno |

## 9. Entrada em uso
1. A infraestrutura publica a rota com uma sessão. Ninguém consome.
2. O painel lê e só registra o que teria feito.
3. O painel passa a obedecer, ainda com uma sessão.
4. A segunda sessão entra pela configuração.

Para voltar atrás, o painel deixa de ler a rota e usa as atuais.
