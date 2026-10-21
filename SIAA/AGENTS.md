# SIAA — Apps locais de extração de dados

Ferramentas locais (Windows) que extraem dados do SIAA usando o **cookie de sessão**
copiado do navegador (cURL). Não há login automatizado: o usuário cola um cURL
qualquer do módulo correspondente e o app extrai o cookie (`JSESSIONID` + `TS01*`).
Um cookie serve para qualquer consulta dentro do mesmo módulo até a sessão expirar.

Módulos do SIAA:
- **Acadêmico** — `https://siaa.cruzeirodosul.edu.br/siaa_academico/`
- **Financeiro** — `https://siaa.cruzeirodosul.edu.br/siaa_financeiro/`

> ⚠️ Nunca commitar: `siaa_config.json` (chave do Supabase), `.env`, planilhas
> `.xlsx` com dados de alunos, pastas `build/`, `dist/`, `*.spec`.

---

## 1) RelatorioVeteranos — relatórios em Excel (porta 5099)

**Arquivos:** `app_relatorios.py`, `build_exe.py`, `Relatorio_Veteranos.bat`

App Flask que gera relatórios do SIAA em Excel, varrendo **todos os polos**
automaticamente. Servido via `waitress` (aguenta requisições longas sem resetar).

**Rodar:** `python app_relatorios.py` (ou duplo clique em `Relatorio_Veteranos.bat`)
e abrir http://127.0.0.1:5099

**Relatórios (cada um = um card na página):**

| # | Relatório | Módulo do cURL | Endpoint SIAA |
|---|---|---|---|
| 1 | Posição de Matrícula de Veteranos | Financeiro | `wtesger01/XML/XMLgridRel1.jsp` |
| 2 | Alunos Matriculados Sem Rematrícula Posterior | Acadêmico | `wacdrel89/geraExcel.jsp` |
| 3 | Inadimplentes por Polo (Pós EAD) — Analítico/Consolidado | Financeiro (empresa Pós) | `wfinrel21/report/geraExcel*.jsp` |

**Detalhes importantes:**
- **Polos:** os combos do SIAA são incompletos. Há listas-mestre hardcoded
  (`POLOS_CONHECIDOS` — Graduação, `POLOS_POS` — Pós) que são unidas ao combo ao vivo.
- **Throttle/WAF:** o F5 derruba requisições (302) com frequência. Há retry com
  backoff por polo e 2ª passada nos que falharam. Se algum polo não vier, entra na
  aba `AVISO_polos_incompletos` do Excel (nunca perde em silêncio).
- **Datas/valores:** `_extrair_planilha` converte serial Excel → `dd/mm/aaaa`
  (via `styles.xml`) e formata números sem notação científica.
- **Inadimplentes Analítico** exige `dta_inicial`/`dta_final` (dd/mm/aaaa); a
  empresa Pós EAD vem da sessão do cURL.
- **Gerar o .exe:** `python build_exe.py` → `dist/RelatorioVeteranos/`
  (versão **--onedir**; pasta completa, passa pelo SmartScreen com menos bloqueio
  que .exe único).

---

## 2) ConsultaSIAA — consultas por aluno (porta 5100)

**Arquivos:** `consulta-siaa/app.py`, `consulta-siaa/build_exe.py`,
`consulta-siaa/requirements.txt`

App Flask com consultas sob demanda. Base para novas consultas (o cabeçalho do
`app.py` explica o padrão: função backend → card na PAGE → rota → fetch no script).

**Rodar:** `python app.py` e abrir http://127.0.0.1:5100

**Consultas:**

### a) Matérias do Aluno por RGM
Fluxo (JSF/PrimeFaces, módulo Acadêmico, sem token de 30 min):
1. `GET consulta/wacdcon18/consultaAcademico.jsf?init=true` → ViewState
2. `POST` buscar (`filterAluno=RGM`, `empresas_input=12`) → aluno carregado na sessão
3. `GET historico.xhtml` → grid de disciplinas + dropdown de turmas
   (**não usar o tabChange com ids `j_idt` — é frágil; o GET direto já resolve**)
4. Para cada turma extra: `POST historico.xhtml` (`formNota:turmas`, evento `change`)
5. Parse pelos spans `nome_disciplina` (title = nome completo) e `tipo_resultado`

### b) RGMs por Data de Matrícula
Upload da planilha **"Relação de matriculados por polo.xlsx"**. Filtros fixos
(sempre aplicados): `Negócio = GRADUAÇÃO` e `Tipo Matrícula = NOVA MATRICULA`;
depois filtra pela **Data Matrícula** escolhida e devolve os RGMs distintos.
Colunas detectadas pelo nome do cabeçalho (normalizado, sem acento).

### c) Lote: matérias de vários RGMs → Supabase
Para cada RGM: executa o fluxo (a) e faz **upsert** no Supabase (PostgREST).
- Roda em background com intervalo configurável (padrão 3 s), barra de progresso,
  cancelamento e relatório de erros. Se a sessão cair, para e avisa.
- Config (URL + chave `sb_secret_`) fica em `siaa_config.json` — **local, não commitar**.

**Tabela Supabase `materias_alunos` (1 linha por aluno):**

```sql
create table public.materias_alunos (
  rgm           text primary key,
  aluno         text,
  materias      jsonb       not null default '[]'::jsonb,
  qtd_materias  integer     not null default 0,
  consultado_em timestamptz not null default now()
);
```
Upsert por `rgm` (re-rodar não duplica). A coluna `materias` é um array JSON com
os nomes completos das disciplinas.

---

## 3) relatorios_siaa.py (CLI legado)

Precursor em linha de comando do relatório de Veteranos (módulo Financeiro).
Lê sessão via `SIAA_SESSION_URL` (servidor de sessão do eduit-insights) com
fallback para `cookies/financeiro.txt`. Depende de `src.env_loader` deste repo.

```bash
python relatorios_siaa.py --polos 3135,3140 --ano 2026/2 --out veteranos.xlsx
```

Hoje o caminho principal é o app web (1); este CLI fica como referência/fallback.

---

## Erros comuns

| Sintoma | Causa | Solução |
|---|---|---|
| "Sessão expirada" / redirects 302 | Cookie morreu | Copiar cURL novo do navegador logado |
| "Não foi possível falar com o app" | App não está rodando | Abrir a janela do app (ou rodar `python app...py`) |
| SmartScreen bloqueia o .exe | .exe não assinado | Usar a versão em pasta (`--onedir`) ou `Unblock-File` |
| Polo faltando no Excel | Throttle do F5 | Ver aba `AVISO_polos_incompletos` e re-rodar |
