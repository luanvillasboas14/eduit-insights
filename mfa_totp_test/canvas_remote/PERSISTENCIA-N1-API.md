# Recuperação seletiva: persistência necessária na API (revisão, 17/12/2026)

Hoje a máquina de estados (`recuperacao_seletiva.py`, #92 + #97) recebe um `RegistroN1` simulado. Ela
**não está ligada** a nada: nenhum módulo do executor a importa (guarda em
`test_recuperacao_seletiva_desligada.py`). Para ligá-la, a garantia "no máximo uma autenticação (N1) por
queda" tem de morar **na API**. O executor é efêmero: o contêiner é recriado a cada deploy, e os logs e a
memória se perdem.

## Identidade da queda

- **Chave:** `(módulo, hash da versão publicada que caiu)`.
- **Por que ela é estável:** a API já valida a evidência pelo `hash_versao` sondado ser igual ao hash da versão atual do arquivo do módulo (`_evidencia_valida`). Uma nova publicação gera um hash novo, portanto uma queda nova. Reentrega, reinício e outra execução sobre a mesma sessão caída repetem a mesma chave.
- **Como a API entrega:** no `renovar`, a evidência vai por módulo como hash curto, por exemplo os 16 primeiros caracteres do sha256 do hash da versão. Nunca o cookie.
- **Sem hash, sem N1:** módulo sem hash conhecido (sem publicação) fica sem N1 (`n1_negado_sem_identidade_da_queda`), que é o comportamento do #97.

## Onde e como persistir

- `renovacao_estado.json` ganha a seção `quedas_n1`, um mapa `"<modulo>|<hash>"` → `{estado, execucao_id, reservada_em, desfecho_em}`.
  - Estados: `reservada`, `concluida`, `falhou`, `sem_progresso`.
  - Ela é gravada sob a mesma trava (`_renovacao_lock`) e pela mesma gravação atômica do estado, de modo que reserva e estado não se separam.
- **Rota nova `POST /renovacao/executor/<id>/n1/reservar`**, com o corpo `{"quedas": [{"modulo", "evidencia"}]}`, como compara-e-reserva numa transação:
  - `200` só se nenhuma chave existir;
  - `409 ja_tentada` se alguma existir, de qualquer execução;
  - `503` se a gravação falhar.
  - O executor só envia credencial depois do `200`. Qualquer outra resposta, e qualquer erro de rede, nega o N1. É o `RegistroIndisponivel` do #97.
- **Desfecho:** `concluir` passa a trazer `n1_desfecho` por queda. Se ele não chegar (reinício ou relato perdido), a reserva continua valendo, como no #97.
- **Soltar a reserva:** `POST …/n1/soltar` só aceita a própria execução, só com `credenciais_enviadas = false` e só em reserva ainda `reservada`. Se a gravação falhar, a reserva fica.
- **Pedido:** `renovar` passa a enviar `n1_ja_tentados`, com as chaves existentes para os módulos do pedido. Isso evita uma ida à API quando a queda já foi tentada.
- **Liberação humana:** `sem_progresso` só volta a permitir N1 por ação humana no painel (`POST /renovacao/n1/liberar`, com token e confirmação), registrada no histórico como as liberações do orçamento.

## Interação com o que já existe

- **Orçamento e teto:** o limite por queda soma-se a eles, não os substitui. A reserva é negada se `credencial_permitida` for falsa.
- **Encerramento do episódio:** não apaga `quedas_n1`; a chave é a versão publicada, não o episódio.
- **Poda:** apagar chaves cuja versão já não é a atual do módulo há mais de 7 dias. Uma versão substituída não pode voltar a cair.
- **Execução fantasma** (409 `execucao_encerrada` no progresso): se a reserva já foi feita e a credencial não saiu, o executor solta a reserva; se a credencial saiu, nada é solto.
- **Diagnóstico:** a exportação (#95) pode expor por módulo apenas `n1_tentado: bool` e o estado. Nunca o hash.

## Testes exigidos antes de ligar

1. Os 18 cenários de `test_recuperacao_seletiva_queda.py` repetidos contra a API real (`tests/test_renovacao*`), com a rota de reserva:
   - reinício entre a reserva e a credencial;
   - reentrega do mesmo `execucao_id`;
   - pedido concorrente;
   - disco cheio na reserva, no desfecho e ao soltar.
2. A propriedade aleatória (5.000 sequências) contra a API real: no máximo uma credencial por chave sem liberação humana.
3. Uma prova supervisionada com publicação 0 e uma queda real, sem autenticação automática ligada, comparando a decisão registrada com a esperada.
