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
