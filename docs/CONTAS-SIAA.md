# Uma ou mais contas do SIAA

30/12/2026. **Nada disto está em produção.** Hoje existe só a conta principal, e tudo funciona como antes sem configurar nada.
A segunda conta será disponibilizada no futuro. **Não crie os serviços dela antes disso.**

## 1. Como funciona
Cada conta tem um conjunto completo e separado. A principal não muda.

```
conta principal -> executor ----------> session-api + keepalive + alertas ---\
                                                                              gestor (na API principal) -> consumidor
segunda conta   -> executor da conta -> session-api + keepalive + alertas ---/
```

| Item | Principal | Conta adicional |
|---|---|---|
| API | `docker-compose.yml` | `docker-compose.conta.yml`, um serviço por conta |
| Executor | `linux/executor/compose.yml` | `linux/executor/compose.conta.yml` (branch do executor) |
| Cookies, histórico, agenda, limites de login | volume `cookies` | volume próprio |
| Token | o atual | outro, nunca o mesmo |
| Navegador, perfil, senha e TOTP | os atuais | próprios, em `/var/lib/siaa-contas/<id>/segredos` |
| Horário de abertura | 07:30 | 07:40 |

**Duas sessões na mesma conta não são aceitas.** O executor recusa a conta principal, e o gestor ignora uma instância que informe a mesma conta da principal (`SIAA_GRUPO_CONTA`).

### Sem a segunda conta
Sem `COMPOSE_PROFILES=conta`, os dois Compose adicionais não criam nenhum contêiner. Sem `cookies/contas.json`, o gestor conhece só a principal: nenhuma chamada de rede, aviso, erro ou tentativa de login.

## 2. O que há de novo na API
| Rota | Padrão | Para quê |
|---|---|---|
| `GET /sessao/estado` | ligada | estado desta conta, só leitura |
| `/contas...` | **desligada** (404); `SIAA_GESTOR_CONTAS=1` liga | reserva exclusiva de uma conta |

### Uso do gestor
| Passo | Chamada |
|---|---|
| Reservar | `POST /contas/reservas` `{"modulos": ["academico","financeiro"], "segundos": 90}` |
| Cookie | `GET /contas/reservas/<id>/cookie/<modulo>` |
| Antes de **cada** pedido ao SIAA | `POST …/pedido` `{"limite_s": 20}`, com o tempo máximo dele. Devolve `{"pedido": "<número>"}` |
| O SIAA respondeu | `POST …/resposta` `{"pedido": "<número>", "resultado": "ok"}`, `"erro"` ou `"login"` |
| Antes de mostrar o resultado | `POST …/entregar`; recusou, descarte |
| Fim | `DELETE /contas/reservas/<id>` |
| Situação das contas | `GET /contas` |

- Uma consulta por conta de cada vez. Acadêmico e Financeiro juntos na mesma conta é outra investigação e não está liberado aqui.
- A reserva é recusada se a sessão cair, renovar, ficar sem confirmação ou a API dela sair do ar. Ela não volta a valer, mesmo que a sessão volte.
- **Cada pedido tem um número, e a resposta só encerra o dela.** Repetir a mesma resposta não muda nada (`"repetida": true`). Número desconhecido é recusado. O mesmo pedido com dois resultados diferentes encerra a reserva.
- Se a devolução do número se perder, **não faça o pedido**: libere a reserva. O `limite_s` conta desde a saída dessa chamada.
- Resposta que chega depois de liberar ou vencer não encerra a quarentena.
- **Tempo esgotado não é resposta.** Nesse caso não chame `resposta`: ao liberar, a conta fica 180 s em quarentena, porque o SIAA pode ainda estar processando o pedido. Os 180 s são suposição, não medição.
- As reservas ficam em arquivo e sobrevivem ao reinício. Com o arquivo ilegível, todas as contas esperam 8 min.
- Um processo só: durante uma troca de versão, o segundo gestor recusa com 503 (`outro_gestor_ativo`) até o primeiro sair.

### Limites
- **Ninguém usa o gestor ainda.** O painel lê o cookie direto e tem a trava dele. Se um consumidor usar o gestor e outro não, a exclusividade não vale.
- O GET de confirmação do keepalive não passa pela reserva, como hoje.
- O gestor roda na API principal: se ela ou a VPS dela parar, ele para junto.

### Quando uma conta tem problema
| Conta | O gestor |
|---|---|
| ausente | não sabe dela |
| desativada | não chama |
| expirada ou renovando | usa a outra |
| bloqueada | mostra `bloqueada`; usa a sessão enquanto ela ainda valer |
| API fora ou lenta | desiste em até 3 s e só tenta de novo 30 s depois |

## 3. Cadastrar uma conta
Exemplo com `conta2`. O nome é curto e **nunca** o e-mail.

1. **Autorização** da instituição para a conta, só com Consulta Acadêmica e Tesouraria.
2. **API:** novo serviço Compose com `docker-compose.conta.yml` e, no Environment, `COMPOSE_PROFILES=conta`, `SIAA_CONTA_ID=conta2` e um `SIAA_SESSION_TOKEN` novo. Crie um domínio HTTPS só para ela: o executor não publica em HTTP.
3. **Agenda:** abertura às 07:40, pela rota `/conexao/agenda` **desta** API.
4. **Executor:** siga `linux/executor/CONTAS.md`. Ele nasce dormente.
5. **Cadastro**, no contêiner `session-api` da principal. O token entra pela entrada padrão, não pela linha de comando:
   ```
   python -m src.contas cadastrar conta2 http://siaa-conta2-session-api:5056
   python -m src.contas conferir conta2
   ```
   A conta entra **desativada**.

## 4. Ativar
0. O executor da principal precisa estar na versão com revezamento e com `SIAA_VEZ_DIR=/vez`. Sem isso a adicional não renova.
1. `SIAA_CONTA_ATIVA=1` nos dois serviços, API e executor. Antes disso o keepalive e os alertas dela também ficam dormentes. Primeiro login **supervisionado**, com a renovação automática ainda desligada.
2. Confira a principal por 60 min. Qualquer pedido novo de MFA nela: desative.
3. Cinco dias úteis só observando.
4. `python -m src.contas ativar conta2`. O comando recusa se a API não responder ou se for a mesma conta da principal. Não exige reinício.

## 5. Desativar
1. `python -m src.contas desativar conta2`. Vale na próxima reserva; quem está lendo termina.
2. `SIAA_CONTA_ATIVA=0` nos dois serviços e reimplantar: sem login, ping ou alerta dela. `SIAA_RENOVACAO` vazio no executor.
3. Para não gastar recursos, retire `COMPOSE_PROFILES` dos dois serviços e remova os contêineres. Os volumes ficam.

A principal não é tocada em nenhum passo.

## 6. Substituir
A conta nova é **outra conta**, com outro nome (`conta3`). Não troque a senha ou o e-mail dentro da antiga: perfil, cookies e limites de login são de quem os criou.
1. Desative a antiga (seção 5).
2. Cadastre e ative a nova (seções 3 e 4).
3. `python -m src.contas remover conta2`, que apaga também o token guardado.
4. Apague volumes e segredos da antiga só depois de a nova funcionar, com confirmação de quem opera.

## 7. Mudar o segundo conjunto para outra VPS
Nada muda no código.
1. Desative a conta e pare os dois serviços dela na VPS atual. **O mesmo conjunto nunca pode rodar nas duas ao mesmo tempo.**
2. Na VPS nova, crie os serviços com o mesmo `SIAA_CONTA_ID`, token e segredos **daquela conta**. Nunca leve segredo da principal.
3. No executor, defina `SIAA_VEZ_DIR` **vazio**: não há outra conta com quem revezar. Sem isso ele não renova, porque espera a principal participar.
4. Aponte o domínio para a VPS nova. Troque o endereço no cadastro: `remover` e `cadastrar` com `https://…`.
5. Perfil novo significa um login novo, supervisionado.

## 8. Recursos na mesma VPS
4 núcleos, 15,6 GB de memória e 10,1 GB disponíveis em 30/12.

| Situação | Memória | CPU |
|---|---|---|
| Um conjunto parado | 0,8 GB | quase nada |
| Um executor renovando | até 2,06 GB | 0,98 núcleo em média, pico 1,77 |
| Os dois renovando juntos | +3,6 GB sobre um parado | média 2,0, pico 3,5 de 4 |

A memória basta. A CPU não tem folga com as duas renovações juntas, por isso só uma roda de cada vez, com preferência para a principal. Os tempos de espera estão em `linux/executor/CONTAS.md`. O executor adicional é limitado a 2 núcleos e 3 GB.

## 9. Voltar atrás
`SIAA_GESTOR_CONTAS=0` remove as rotas `/contas`. `desativar` tira só a segunda conta. As rotas antigas não mudaram.
