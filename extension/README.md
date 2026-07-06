# Extensão — Coletor de Sessão SIAA

Lê os cookies do SIAA (inclusive HttpOnly) no navegador onde você já está
logado e envia ao servidor Eduit Insights, automaticamente.

## Instalar no Microsoft Edge (ou Chrome)

1. Abra `edge://extensions` (ou `chrome://extensions`).
2. Ative o **Modo do desenvolvedor** (canto inferior esquerdo / superior direito).
3. Clique em **Carregar sem compactação** e selecione esta pasta `extension/`.
4. A extensão aparece na barra. Clique no ícone para abrir as configurações.

## Configurar

- **URL do servidor**: `http://127.0.0.1:5055` (uso local) ou a URL pública do
  seu servidor.
- **Token**: deixe vazio no uso local; no servidor, use o mesmo valor de
  `SIAA_SESSION_TOKEN`.
- **Intervalo**: de quantos em quantos minutos renovar (padrão 5).

Clique em **Salvar configuração** e depois em **Sincronizar agora**.

## Como funciona

- Lê os cookies via `chrome.cookies.getAll` (enxerga HttpOnly e de sessão).
- Envia para `POST /siaa-session/update` separando por módulo (acadêmico/financeiro).
- Renova sozinha por tempo (`alarms`) e quando os cookies do SIAA mudam
  (`cookies.onChanged`).

Requisito: estar logado no SIAA no mesmo navegador.
