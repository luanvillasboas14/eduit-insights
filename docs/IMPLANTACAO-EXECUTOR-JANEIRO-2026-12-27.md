# Executor de janeiro em produção (27/12/2026, horários de Brasília)

`feat/executor-linux` = `194b072`, merge do #135 (`a6254b2`), árvore igual à autorizada (`8b36042f`) e código igual aos 219 arquivos da prova de 282 s. API, agenda e demais serviços não mudaram.

| Hora | Passo | Resultado |
|---|---|---|
| 12:18 | Conferência | API saudável, sem execução, trava livre; Ficha 360° pausada a pedido |
| 12:19 | Backup | `/var/lib/siaa-retencao/pre-exec-janeiro`: imagem `pre-janeiro`, configuração, volumes, estado, hashes; volta simulada |
| 12:21 | Ensaio da imagem, sem trocar o serviço | Código igual; 263 testes na imagem nova |
| 12:24 | Suspensão, merge, quatro opções | Nenhuma execução; variáveis anteriores intactas |
| 12:24:45 a 12:25:52 | Um deploy | Só o contêiner do executor mudou |
| 12:28 a 12:41 | Estabilidade | 28 leituras iguais: um processo de cada, CDP 200, sem reinício. No ar desde 12:25:52, 15 min até religar |
| 12:41 | Renovação religada (versão 91) | Agenda igual byte a byte. Em cópia do estado: domingo 22:00 e segunda 07:29, nada; 07:30:20, `renovar` os dois módulos |

## Validação

- **Imagem:** `49485ccb`, código conferido arquivo a arquivo. Chromium 158.0.8127.18 (Playwright 1.65.1), Tesseract 5.3.0, OpenCV 5.1.0.95, NumPy 2.5.5: iguais aos anteriores.
- **Diferenças da reconstrução:** `python-dotenv` 1.2.4 → 1.2.5 (não é chamado no executor: não há `/app/.env`) e atualizações de pacotes do Debian 12 (libc, pam, zlib, util-linux e afins), que não foram analisadas uma a uma; os 263 testes passaram e os processos subiram com elas. `4-conferir.sh` acusa "versões iguais: FALHA" só por causa do `python-dotenv`.
- **Opções efetivas no código:** reconexão, confirmação lenta, classificação técnica e uma thread. C e F vazias. Publicação 0 no serviço.
- **Forma:** mesmos volumes, porta só local, permissões, rede, memória compartilhada e política de reinício.
- **Processos:** um de cada (Xvfb, VNC, noVNC, Chrome, renovador). CDP 200. API responde ao renovador.

Não houve renovação, prova, Liberar, logout nem consulta. **O renovador novo ainda não executou nenhuma renovação real.**

## Segunda, 28/12, 07:30

O navegador foi reiniciado no deploy: espere **login completo**. A prova levou 282 s; as anteriores, de 401 a 478 s.

| Se acontecer | O que o sistema faz sozinho | Precisa de pessoa |
|---|---|---|
| Abertura normal | Publica os dois módulos | não |
| Desconexão do Windows App | Clica em Reconectar uma vez; se não resolver, tenta de novo no mesmo dia, uma vez | só se as duas falharem |
| Falha de coleta | Repete no mesmo dia, dentro do limite | só se repetir |
| Recusa ou dúvida de credencial | Para, sem reenviar | sim |
| **Servidor reiniciar** | A API volta; **o executor não** (#132 fora do pacote) | **sim** |

## Observador

`siaa-observador.timer`, no servidor, 07:24; registra de 07:25 a 08:45 e encerra sozinho. Lê só arquivos dos volumes, cgroups e `/proc`: sem rede, sem Docker, sem chamar a API, com 20 % de um núcleo e prioridade mínima.
Testado com quatro logs reais e uma execução curta pelo próprio systemd.
Relatório: `/var/lib/siaa-retencao/abertura-20261228/relatorio.md`, atualizado a cada minuto.
Remover depois: `systemctl disable siaa-observador.timer siaa-observador.service`.

## Voltar o executor

Motivos: contêiner parado ou reiniciando; navegador sem responder; relato recusado pela API; nova tentativa depois de recusa ou resultado incerto; duas aberturas seguidas com uma parada que não existia antes.
Em `/root/implantacao-executor-janeiro`: `/root/renov.py suspender`, `5-voltar.sh`, `5-voltar.sh --aplicar`, `/root/renov.py retomar`; reverter o merge. É manual.
