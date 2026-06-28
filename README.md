# Eduit Insights

Consulta online de dados acadêmicos e financeiros de alunos via SIAA (Cruzeiro do Sul).

Funcionalidades:
- Busca direta no SIAA por RGM via HTTP (sem extensão de navegador)
- Extração de dados acadêmicos: curso, situação, documentos pendentes
- Extração de títulos financeiros vencidos
- Interface web executiva com cards de status, risco e próxima ação
- API para integração com outros sistemas

---

## Pré-requisitos

- Python 3.11+
- Variáveis de ambiente: `SUPABASE_URL` e `SUPABASE_KEY` (ver `.env.example`)

```bash
python -m venv .venv
.venv\Scripts\activate        # Windows
# source .venv/bin/activate   # Linux/macOS
pip install -r requirements.txt
```

Crie um arquivo `.env` na raiz com:

```env
SUPABASE_URL=https://<projeto>.supabase.co
SUPABASE_KEY=<anon-key>
```

---

## Como rodar o servidor

```bash
python eduit_insights/demo.py --serve
```

Acesse: [http://127.0.0.1:5055/eduit-insights](http://127.0.0.1:5055/eduit-insights)

---

## Como atualizar a sessão SIAA

O SIAA exige cookies de sessão ativos para consultas HTTP.
O servidor expõe uma tela de atualização via snippet de navegador.

1. Suba o servidor (`--serve`)
2. Acesse [http://127.0.0.1:5055/siaa-session](http://127.0.0.1:5055/siaa-session)
3. **Sessão Acadêmica:** abra o SIAA Acadêmico no navegador, faça login, vá até a tela de Consulta de Aluno, pressione F12 → Console e execute o snippet exibido
4. **Sessão Financeira:** ainda logado, navegue até a tela de Tesouraria/Financeiro e execute o snippet financeiro

Os cookies são salvos em:
- `siaa_academico_cookies.txt` — módulo acadêmico
- `siaa_financeiro_cookies.txt` — módulo financeiro

> **Atenção:** se `JSESSIONID` não aparecer em `document.cookie` (cookie HttpOnly), copie o valor do cabeçalho `Cookie` manualmente pelo DevTools → Network → qualquer request → cabeçalho `Cookie` e cole diretamente no arquivo `.txt`.

---

## Como consultar um RGM

### Via interface web (recomendado)

```
http://127.0.0.1:5055/eduit-insights?rgm=47546751&refresh=1
```

O parâmetro `refresh=1` dispara uma nova consulta online ao SIAA.
Sem `refresh=1`, exibe a última captura salva no Supabase.

### Via linha de comando

```bash
# Consulta completa (SIAA HTTP + salva no Supabase)
python eduit_insights/demo.py --rgm 47546751 --from-siaa-http

# Com saída de debug (salva arquivos em capturas_siaa/)
python eduit_insights/demo.py --rgm 47546751 --from-siaa-http --debug

# Ver última captura salva no Supabase
python eduit_insights/demo.py latest 47546751

# Sem salvar no Supabase
python eduit_insights/demo.py --rgm 47546751 --from-siaa-http --no-supabase
```

---

## Estrutura do projeto

```
eduit-insights/
├── eduit_insights/
│   ├── __init__.py
│   ├── demo.py             # Servidor Flask + CLI
│   ├── parser.py           # Extração e persistência de dados
│   └── siaa_http_client.py # Cliente HTTP do SIAA (JSF/PrimeFaces)
├── .gitignore
├── requirements.txt
└── README.md
```

Arquivos gerados localmente (ignorados pelo git):
```
siaa_academico_cookies.txt   # cookies do módulo acadêmico
siaa_financeiro_cookies.txt  # cookies do módulo financeiro
capturas_siaa/               # debug de requisições HTTP
data/                        # capturas locais em JSON
```

---

## Variáveis de ambiente

| Variável | Descrição |
|---|---|
| `SUPABASE_URL` | URL do projeto Supabase |
| `SUPABASE_KEY` | Chave anon do Supabase |
| `SIAA_ACADEMICO_COOKIE` | Cookie do módulo acadêmico (alternativa ao arquivo) |
| `SIAA_FINANCEIRO_COOKIE` | Cookie do módulo financeiro (alternativa ao arquivo) |
| `SIAA_COOKIE` | Fallback geral se os específicos não estiverem definidos |
