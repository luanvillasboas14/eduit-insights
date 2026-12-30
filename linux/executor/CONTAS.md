# Executor de uma conta adicional

30/12/2026. **Não implantado.** O executor principal continua em `compose.yml`, com o mesmo comportamento.
O procedimento completo (API, cadastro, ativação, troca, mudança de VPS) está em `docs/CONTAS-SIAA.md`, na `main`. Aqui fica só a parte do executor.

## O que ele exige para sair do estado dormente
Dormente = contêiner parado em `sleep`: sem navegador, API, login ou reinício em série. O motivo aparece no log, sem a conta.

| Exigência | Onde |
|---|---|
| `COMPOSE_PROFILES=conta` | Environment; sem isso nem existe contêiner |
| `SIAA_CONTA_ID` curto, diferente de `principal` | Environment |
| `SIAA_CONTA_ATIVA=1` | Environment |
| `SIAA_AVD_URL` e `SIAA_LOGIN_ACCOUNT` **da conta adicional** | Environment |
| `conta_esperada` igual à conta configurada | segredos |
| `contas_proibidas` com ao menos a principal, e sem a conta configurada | segredos |
| `destino_publicacao`: HTTPS da API desta conta, diferente da principal | segredos |

A mesma conferência roda de novo no renovador e em toda prova. Trocar a variável por engano para a conta principal não abre o navegador.

## Preparar os segredos
Pasta `/var/lib/siaa-contas/<id>/segredos`, dono root, arquivos 600.

| Arquivo | Conteúdo |
|---|---|
| `senha`, `totp` | da conta adicional. **Nunca copiar os da principal** |
| `session_token` | o token da API desta conta |
| `destino_publicacao` | o endereço HTTPS da API desta conta |
| `conta_esperada` | impressão da conta adicional |
| `contas_proibidas` | impressões das outras contas, uma por linha |

A impressão é um sha256 do e-mail em minúsculas. Para gerar sem mostrar o e-mail, dentro do contêiner de cada conta:
```
printf %s "$SIAA_LOGIN_ACCOUNT" | tr 'A-Z' 'a-z' | sha256sum | cut -d' ' -f1
```

## Uma renovação por vez
Na mesma VPS, os dois executores montam `/var/lib/siaa-vez`, que só tem travas vazias.

| | Principal | Adicional |
|---|---|---|
| Avisa que está renovando | sim, com `SIAA_VEZ_DIR=/vez` | sim |
| Espera o outro | **nunca** | sim |
| Enquanto espera | – | continua dando sinal à API como ocupado, então não gera alerta |
| Pasta com defeito | segue normal | não renova e registra uma vez |
| Contêiner morre | a trava some sozinha | igual |

- **Limite:** se a principal precisar renovar com a adicional já no meio, as duas correm juntas. A principal não pode esperar.
- O revezamento só vale depois de a principal receber `SIAA_VEZ_DIR=/vez` e esta versão. Até lá, use só horários diferentes: 07:30 e 07:40.
- Vários adicionais também revezam entre si.

## Recursos e portas
Limite de 2 núcleos e 3 GB. Tela remota só em `127.0.0.1`, porta 6081 (`SIAA_CONTA_NOVNC` muda). O principal usa 6080.
