# Fixtures da Rede vazia e do botão Limpar (Edge 158 isolado, 25/11/2026)

Capturas **reais** de um Microsoft Edge 158.0.4370.33 (Windows, headless, `--lang=pt-BR`, perfil
próprio e descartável), com o DevTools da própria versão servido pelo Edge e controlado por CDP local.
A página é um **teste local sem credenciais** (`127.0.0.1`, formulário "Aluno" + "Buscar" que faz um
XHR `POST .../consultaTesouraria.jsf` respondido com 200). Nenhum SIAA, cookie, cURL, usuário ou aluno.

Composição como no canvas do executor (1919x838): página em (0,168) com 1344x608 e o DevTools
(575x755, mesma largura da captura real `rede_linux/rede_financeiro_com_rede_do_academico.png`)
em (1344,83); fundo escuro no resto. Filtro da Rede: `consultaTesouraria.jsf`.

- `e1_vazia_filtrada.png`: Rede filtrada, nenhuma requisição; indicador "No momento registrando a
  atividade de rede" e nenhum cabeçalho de colunas.
- `e3_duas_requisicoes.png`: dois Buscar; duas linhas `consultaTesouraria.jsf` 200 com a mesma
  assinatura (o caso que a regra antiga de posição/assinatura não distinguia).
- `e4_apos_limpar.png`: depois de **um** clique no ponto devolvido por `_botao_limpar` (1388,128 na
  tela composta): lista vazia, indicador de volta.
- `e5_nova_apos_limpar.png`: depois de mais um Buscar: exatamente uma linha 200.

Limites: Edge 158 local, não o Edge do RemoteApp (versão e escala reais não verificadas); DevTools
hospedado numa aba, não acoplado à janela; o canvas real passa pelo Windows App Web (compressão e
escala) e o ClearType pode diferir.
