# Teste integrado da renovação seletiva (manual, sem rede)

API nova (processo local em 127.0.0.1) → renovador real (cliente HTTP real) → prova com `collect_flow.run`
real sobre tela, consulta e publicação simuladas → resultado → status/execuções → lista branca e JS do painel.
Dados fictícios; nenhum SIAA. Não roda no `discover` (precisa da imagem do executor: cv2/tesseract).

1. Monte `stage/` com `exec/` (git archive do executor: `mfa_totp_test src`), `api/` (este repo: `src`),
   `api_old/` (`origin/main`: `src`) e `integracao_seletiva.py`.
2. Na imagem do executor, rede desligada:
   `python integracao_seletiva.py /w/api novo so_academico so_financeiro ambos parcial executor_antigo`,
   `python integracao_seletiva.py /w/api_old antiga ambos` e `python integracao_seletiva.py migracao /w/api_old /w/api`.
3. Copie `/out` e rode, no checkout do painel, `python painel_passo.py <out> <painel>` e
   `node painel_render.js static/js/conexao_siaa.js <painel>`.
