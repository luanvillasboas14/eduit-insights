# Eduit Insights

Consulta inteligente ao SIAA — documentação, financeiro e próxima ação em um único painel.

---

## Estrutura do projeto

```
eduit-insights/
│
├── run.py                    ← único ponto de entrada
├── .env                      ← variáveis de ambiente (não commitar)
├── requirements.txt
├── README.md
├── .gitignore
│
├── src/
│   ├── __init__.py
│   ├── demo.py               ← servidor Flask + lógica de insights
│   ├── parser.py             ← parser de capturas SIAA → Supabase
│   └── siaa_http_client.py   ← client HTTP JSF/PrimeFaces para o SIAA
│
├── cookies/                  ← cookies de sessão SIAA (não commitar)
│   ├── academico.txt
│   └── financeiro.txt
│
├── capturas_siaa/            ← capturas brutas e arquivos de debug
├── data/                     ← JSONs temporários
└── logs/                     ← logs de execução
```

---

## Configuração inicial

### 1. Instalar dependências

```bash
pip install -r requirements.txt
```

### 2. Criar o arquivo `.env`

Crie `.env` na raiz do projeto com:

```
SUPABASE_URL=https://<seu-projeto>.supabase.co
SUPABASE_KEY=<sua-anon-key>
```

---

## Como iniciar o servidor

```bash
python run.py --serve
```

Acesse: [http://127.0.0.1:5055/eduit-insights](http://127.0.0.1:5055/eduit-insights)

Para mudar a porta, defina `EDUIT_INSIGHTS_PORT` no `.env`:

```
EDUIT_INSIGHTS_PORT=8080
```

---

## Como consultar um RGM

### Via interface web

Com o servidor rodando, acesse `/eduit-insights`, informe o RGM e clique em **Buscar**.

### Via linha de comando (SIAA HTTP direto)

```bash
python run.py --rgm 47546751 --from-siaa-http --debug
```

### Via arquivo de captura em disco

```bash
python run.py process 47546751
python run.py process data/47546751.json
```

### Resumo da última captura no Supabase

```bash
python run.py latest 47546751
```

---

## Como atualizar cookies do SIAA

Os cookies são necessários para a consulta direta ao SIAA (`--from-siaa-http` ou botão **Consultar SIAA agora**).

### Opção 1 — Snippet no console do navegador

Com o servidor rodando, acesse:

```
http://127.0.0.1:5055/siaa-session
```

Siga as instruções para executar o snippet no console do navegador enquanto estiver logado no SIAA.

### Opção 2 — Manual

1. Abra o SIAA no navegador e faça login
2. Abra o DevTools (F12) → aba **Network**
3. Clique em qualquer requisição para o SIAA → copie o cabeçalho **Cookie**
4. Cole o conteúdo em:
   - `cookies/academico.txt` — para o módulo acadêmico
   - `cookies/financeiro.txt` — para o módulo financeiro

### Opção 3 — Variáveis de ambiente

```
SIAA_ACADEMICO_COOKIE=JSESSIONID=abc123; ...
SIAA_FINANCEIRO_COOKIE=JSESSIONID=xyz456; ...
```

### Opção 4 — Coletor automático de sessão (Playwright)

Mantém um navegador logado no SIAA e renova os cookies sozinho, sem cópia manual.
Indicado para rodar no servidor.

Setup local:

```bash
pip install playwright
playwright install chromium
```

Primeiro login (interativo — Entra ID + MFA). Abre o navegador e aguarda você logar:

```bash
python -m src.session_collector validate
```

Depois de logado, o perfil fica salvo (em `SIAA_PROFILE_DIR`, padrão `.siaa_profile/`).
Para renovar os cookies continuamente:

```bash
python -m src.session_collector watch --interval 300
```

Quando a sessão Entra expira de vez, refaça apenas o `validate` (re-MFA).

---

## Servidor de sessão 24/7

Para manter a sessão SIAA ativa sem depender da máquina local, use dois servidores:

**Servidor de sessão** (novo — IP onde o SIAA aceita cookies):

```bash
# Preencha .env com SIAA_SESSION_TOKEN=<segredo-forte>
docker compose up -d
```

Isso sobe dois contêineres:
- `keepalive` — renova os cookies a cada 3 minutos.
- `session-api` — expõe a API REST na porta `5056`.

**Modo JSF do keepalive (opcional, desligado).** Por padrão o keepalive faz um
GET de página por módulo. Com `--modo jsf` (ou `SIAA_KEEPALIVE_MODO=jsf`) ele
faz um GET inicial que abre a visão JSF e, nos ciclos seguintes, só um POST
AJAX `execute=@none` com o ViewState mais recente (detalhes em `AGENTS.md`,
2026-11-16). Validação mínima ao vivo:

1. Trocar só o comando do serviço `keepalive` para
   `["python", "-m", "src.session_keepalive", "--interval", "180", "--modo", "jsf"]`
   e implantar (com sessão válida publicada).
2. Nos logs, por módulo: primeiro ciclo `jsf=get_inicial:visao_aberta`, depois
   `jsf=ping:ping_ok`. `formulario_ausente`, `visao_expirada` repetida,
   `inconclusivo` ou `sessao_expirada` logo após um GET válido indicam
   incompatibilidade: voltar ao GET.
3. `GET /session/<mod>` deve seguir `consistente=true` com o mesmo
   `publicacao_id` depois de uma publicação.

Voltar ao GET: remover `--modo jsf` (ou a variável) e implantar. Os arquivos
`.<mod>.jsf_view.json` são ignorados no modo GET e podem ficar.

**Agenda e pausa manual do keepalive.** O keepalive relê a cada ≤10 s a agenda
(`cookies/conexao_agenda.json`) e a pausa manual (`cookies/conexao_pausa.json`),
gravadas pela session-api (`PUT /conexao/agenda`, `POST /conexao/pausa-manual`).
Sem agenda (padrão) nada muda. Fora da janela ou em pausa manual o keepalive
não faz requisição ao SIAA; ao reabrir faz uma verificação imediata. Status e
histórico: `GET /conexao/status` e `GET /conexao/historico` (não consultam o
SIAA). Contrato: `docs/CONTRATO-CONEXAO-SIAA.md`. A agenda **não** cobre a
sonda da publicação, o teste manual, o `insights-api` nem o painel (ver
`AGENTS.md`, "Agenda e status da conexão SIAA").

**Intervalo aleatório (opcional) e exportação de diagnóstico.** Na agenda,
`intervalo_modo` pode ser `fixo` (padrão; usa `intervalo_s` ou o `--interval`
do comando, como sempre) ou `aleatorio`, com `intervalo_min_min` e
`intervalo_max_min` (1..30 minutos). No aleatório, ao fim de cada ciclo o
keepalive sorteia uma única vez o próximo intervalo dentro da faixa e mostra a
próxima execução agendada em `GET /conexao/status`; fora da janela ou em pausa
nada é agendado. A aleatoriedade só distribui as verificações no tempo: não há
garantia de que evite detecção nem de que a sessão dure mais. `GET
/conexao/diagnostico?desde=…&ate=…` (mesmo token; padrão 24 h, máximo 7 dias)
devolve um JSON só com campos de lista branca (agenda, intervalos, estado dos
módulos, sondas, renovações), lido dos arquivos locais, sem consultar o SIAA e
sem cookies, tokens, hashes ou ids. Contrato:
`docs/CONTRATO-INTERVALO-DIAGNOSTICO.md`.

**Renovação automática (desligada por padrão).** A session-api decide quando
renovar as sessões e guarda o estado em `cookies/renovacao_estado.json` e
`cookies/renovacao_execucoes.jsonl`; o executor Linux só busca trabalho
(`POST /renovacao/executor/sondar`) e informa progresso e resultado. O
automático só dispara com `config.ativa`, sem suspensão, com a agenda aberta,
sem pausa manual e com evidência fresca de `sessao_expirada` registrada pelo
keepalive — uma tentativa por episódio; falha, resultado incerto ou interrupção
bloqueiam até "Liberar nova tentativa". O painel lê `GET /renovacao/status` e
`GET /renovacao/execucoes` (não consultam o SIAA) e controla por
`PUT /renovacao/config`, `POST /renovacao/suspensao`, `POST /renovacao/solicitar`
e `POST /renovacao/liberar`. Contrato: `docs/CONTRATO-RENOVACAO-SIAA.md`.

**Semeadura inicial** (antes do keep-alive funcionar, faça login manual):

Acesse `http://<servidor-de-sessao>:5056/?token=<seu-token>`, escolha o módulo,
cole o cabeçalho Cookie copiado do DevTools e clique em **Salvar sessão**.

Alternativamente, via `curl`:

```bash
curl -X POST "http://<servidor>:5056/session/academico?token=SEU_TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"cookie":"JSESSIONID=abc; TS01x=..."}'
```

**Servidor do painel** (antigo): adicione ao `.env`:

```
SIAA_SESSION_URL=https://sessao.seudominio.com
SIAA_SESSION_TOKEN=<o-mesmo-segredo>
```

O cliente HTTP passará a puxar os cookies do servidor de sessão antes de usar
os arquivos locais como fallback.

> **HTTPS obrigatório em produção** — o cabeçalho Cookie é sensível; exponha
> o `session-api` exclusivamente por HTTPS (ex.: Nginx/Caddy na frente da porta 5056).

---

## Implantação no servidor (Docker)

A aplicação roda em servidor com a sessão hospedada via Playwright + noVNC.

> Pré-requisito: a sessão do SIAA **não é amarrada ao IP** (validado), então o
> servidor pode consultar o SIAA com cookies coletados nele mesmo.

1. Configure o `.env` (inclua `SIAA_SESSION_TOKEN` — obrigatório quando exposto):

```
SUPABASE_URL=...
SUPABASE_KEY=...
SIAA_SESSION_TOKEN=<um-segredo-forte>
SIAA_PROFILE_DIR=/data/siaa_profile
```

2. Primeiro login (uma vez por ciclo de sessão), via noVNC:

```bash
docker compose run --rm -p 6080:6080 login
```

Acesse `http://<servidor>:6080/vnc.html` e conclua o login + MFA na janela do navegador.

3. Suba os serviços (painel + coletor):

```bash
docker compose up -d
```

- `app` — servidor Flask na porta `5055`.
- `collector` — renova os cookies periodicamente (`COLLECT_INTERVAL`).

HTTPS: configure o domínio/SSL no proxy reverso do seu painel apontando para a porta `5055`.

> Validação da Fase 0: se o login Entra falhar a partir do IP do servidor
> (Conditional Access), rode o coletor em uma máquina/VM de IP permitido e deixe o
> servidor apenas consumir os cookies via `POST /siaa-session/update` (com token).

---

## Checklist para Demonstração

Siga esta sequência antes de iniciar a demonstração.

### 1. Iniciar o servidor

```bash
python run.py --serve
```

Você verá:

```
[OK] Eduit Insights iniciando em http://127.0.0.1:5055/eduit-insights
[OK] Captura API: http://127.0.0.1:5055/api/capturar-aluno
[OK] Atualizar sessão: http://127.0.0.1:5055/siaa-session
```

Acesse [http://127.0.0.1:5055/eduit-insights](http://127.0.0.1:5055/eduit-insights) para confirmar que o painel carrega.

---

### 2. Atualizar cookies do SIAA

> Necessário para o botão **Consultar SIAA agora** funcionar.

1. Abra [http://127.0.0.1:5055/siaa-session](http://127.0.0.1:5055/siaa-session)
2. Faça login no SIAA no navegador
3. Execute o **snippet Acadêmico** no console (F12) enquanto estiver na tela `consultaAcademico.jsf`
4. Execute o **snippet Financeiro** no console enquanto estiver em `consultaTesouraria.jsf`
5. Confirme o alerta de sucesso para cada módulo

Os cookies ficam em `cookies/academico.txt` e `cookies/financeiro.txt`.

---

### 3. Consultar um RGM

**Via interface web:**

1. Acesse `/eduit-insights`
2. Digite o RGM e clique **Buscar** — exibe a última captura do Supabase
3. Clique **Consultar SIAA agora** — faz consulta online e atualiza

**Via CLI (mais rápido para validar):**

```bash
# Consulta direta ao SIAA com saída de log detalhada
python run.py --rgm 47546751 --from-siaa-http --debug

# Ver última captura salva no Supabase
python run.py latest 47546751
```

Os logs exibem:

```
[...] Buscando RGM 47546751 no SIAA via HTTP...
[OK] Consulta SIAA realizada — RGM 47546751 encontrado
[OK] Financeiro carregado — N iframe(s) prontos para o parser
[OK] Parser concluído — rgm=47546751 docs=3 títulos=5
[OK] Supabase atualizado — captura_id=... rgm=47546751
[OK] Documentos salvos: 3 | Títulos salvos: 5
```

---

### 4. Validar a resposta

| Verificação | Como checar |
|---|---|
| Dados do aluno preenchidos (nome, curso, situação) | Painel web → card **Dados do Aluno** |
| Documentos carregados | Card **Documentação** mostra contagem |
| Títulos financeiros carregados | Card **Financeiro** mostra contagem |
| Supabase atualizado | `python run.py latest <RGM>` mostra `[OK] status_geral : OK` |
| Cookies válidos | Sem mensagem `[AVISO] Cookies ... não encontrados` no log |

---

## Comandos disponíveis

| Comando | Descrição |
|---|---|
| `python run.py --serve` | Sobe o servidor Flask |
| `python run.py --rgm <RGM> --from-siaa-http` | Consulta o SIAA diretamente |
| `python run.py --rgm <RGM> --from-siaa-http --debug` | Consulta com logs detalhados |
| `python run.py --rgm <RGM> --from-siaa-http --no-supabase` | Consulta sem persistir |
| `python run.py process <RGM\|arquivo>` | Processa captura JSON em disco |
| `python run.py latest <RGM>` | Mostra última captura do Supabase |
| `python -m src.session_collector validate` | Login interativo no SIAA (Entra + MFA) |
| `python -m src.session_collector collect` | Coleta cookies uma vez do perfil logado |
| `python -m src.session_collector watch` | Renova cookies periodicamente |

---

## Variáveis de ambiente (.env)

| Variável | Obrigatória | Descrição |
|---|---|---|
| `SUPABASE_URL` | Sim | URL do projeto Supabase |
| `SUPABASE_KEY` | Sim | Chave anon do Supabase |
| `EDUIT_INSIGHTS_PORT` | Não | Porta do servidor (padrão: 5055) |
| `EDUIT_INSIGHTS_PUBLIC_URL` | Não | URL pública (para proxies reversos) |
| `FLASK_DEBUG` | Não | `1` habilita debug do Flask (padrão: desligado) |
| `SIAA_ACADEMICO_COOKIE` | Não | Cookie do módulo acadêmico |
| `SIAA_FINANCEIRO_COOKIE` | Não | Cookie do módulo financeiro |
| `SIAA_COOKIE` | Não | Cookie geral (fallback) |
| `SIAA_SESSION_TOKEN` | Não* | Token do endpoint `/siaa-session/update`. *Obrigatório quando exposto na internet |
| `SIAA_PROFILE_DIR` | Não | Diretório do perfil do navegador do coletor (padrão: `.siaa_profile/`) |
