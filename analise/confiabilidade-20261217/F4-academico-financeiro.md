# F4 — Acadêmico × Financeiro (código e registros existentes; nenhuma coleta nova)

- **Dados:** 3.890+ eventos do keepalive (Acadêmico e Financeiro), de 21/11 a 17/12 02:51 UTC (leitura final), consolidados das cópias locais já feitas e deduplicados. Ferramenta `analise_modulos.py`; as tabelas completas estão em `F4-resultado.md`.
- **O que não entra:** nenhum valor de cookie, ViewState, token ou dado de aluno, só classe, latência, etapa, motivo e status.

## Código: as mesmas regras nos dois módulos (fato)

| aspecto | Acadêmico | Financeiro |
|---|---|---|
| inicialização | GET da página protegida (`ENDPOINT` acadêmico) | GET `consultaTesouraria.jsf?init=1&…` |
| ping | POST AJAX `execute=@none` com a visão guardada (mesma função `jsf.corpo_do_ping`) | idem |
| validação da visão | `form_id_aceito` + `_action_valida` por módulo | idem, com form/ação próprios |
| escopo da sessão | `JSESSIONID` próprio do caminho `/siaa_academico` | `JSESSIONID` próprio de `/siaa_financeiro` |
| cookies do F5/APM | compartilhados | compartilhados |
| classes de queda | 302 no `get_inicial` (a maioria) ou `login_confirmado_get` | idem |

O keepalive trata os dois módulos com o **mesmo mecanismo**. As diferenças abaixo vêm do servidor de cada módulo, não do nosso código.

## Registros (fatos)

| medida | Acadêmico | Financeiro |
|---|---|---|
| quedas (disponível → expirada) | **36** | **17** |
| duração mediana do trecho vivo | **4,0 h** (p90 24,5) | **14,9 h** (p90 23,1) |
| quedas entre 10 e 19 h (horário local) | **24/36** | 4/17 |
| latência do ping, mediana depois de 01/12 | 399 ms (p95 674) | 247 ms (p95 594) |
| latência por horário | sobe de 244 ms (8 h) para 430–445 ms (12–15 h) | estável (233–286 ms) |
| indisponibilidade (5xx/0) | 8 (6× 503, 1× 502, 1× 0) | 1 |
| antes × depois de 01/12 | ping 368 → 399 ms; `get_inicial` 554 → 349 ms | ping 233 → 247 ms; `get_inicial` 656 → 666 ms |

- **Quedas simultâneas:** só **10 de 36** quedas do Acadêmico tiveram queda do Financeiro a até 15 min. A maioria das quedas do Acadêmico é **do módulo**, não do SSO/F5 comum. Isso confirma, com mais dados, a decisão de renovar só o módulo afetado (#92).
- **Origem da abertura:** todos os trechos medidos começam com origem `agendada`. Não dá para comparar origens nesta amostra.

## Hipóteses (não comprovadas)

- **H1.** O servidor do Acadêmico descarta sessões por carga ou capacidade no horário comercial. O que aponta nessa direção: latência diurna maior **só** no Acadêmico, quedas concentradas de 10 a 19 h, mais 503. O que falta para afirmar: os registros não separam expiração por limite de tempo de descarte por memória. Só a instituição pode confirmar.
- **H2.** O Financeiro tem um tempo de sessão maior, ou menos carga. Os dados são compatíveis, mas não decidem entre as duas explicações.

## Sinais antes da queda — teste fora da amostra (fato: **sem poder preditivo**)

- **Desenho:** casos são as últimas k = 3/5/10 latências de ping ok antes de uma queda. Controles são k pings ok seguidos de outro ping ok, no mesmo módulo. Também há uma versão pareada por faixa horária de 2 h.
- **Features:** média, último, máximo, desvio, inclinação e último/média. O sentido de cada uma foi escolhido **só no treino** (até 07/12); o teste é a partir de 08/12, com 8 a 12 casos.
- **Resultado:** nenhuma das 18 combinações tem AUC de teste com IC95% excluindo 0,5.
  - A melhor, máximo com k=3, deu 0,65 (IC 0,50–0,77), contra 0,63 no treino.
  - "Último" com k=3 cai de 0,68 no treino para 0,51 no teste.
  - Com 18 testes, qualquer valor isolado perto de 0,65 é compatível com acaso.
- **Conclusão:** a latência e a variabilidade dos pings **não antecipam** a queda. Não se recomenda nenhuma política preditiva baseada nelas. A detecção continua sendo pelo 302.
- **Limite:** são poucos casos (≈ 20–25 quedas com janelas completas). Um efeito pequeno não pode ser descartado.
