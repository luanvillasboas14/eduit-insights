# Coletor de sessao do SIAA - roda DENTRO do ambiente remoto (Windows App).
# Acionado pelo botao "Recuperar Cookie SIAA" (RecuperarCookie.bat).
#
# Fluxo (clique o botao):
#   1a vez  -> abre o Edge do SIAA (perfil dedicado com depuracao). Voce faz
#              login e abre pelo MENU a Consulta Academica E a Tesouraria.
#   2a vez  -> le os cookies via CDP (inclui HttpOnly), monta os dois headers,
#              copia para a area de transferencia (e abre no Bloco de Notas como
#              backup). A maquina local recebe via sync_sessao.py --watch.

$ErrorActionPreference = 'Stop'
$base = 'http://127.0.0.1:9222'
$edge = @(
    "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "C:\Program Files\Microsoft\Edge\Application\msedge.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
$prof = "$env:USERPROFILE\Documents\siaa\edge_auto"

function Test-CDP { try { Invoke-RestMethod "$base/json/version" -TimeoutSec 3 | Out-Null; $true } catch { $false } }

if (-not $edge) {
    Write-Host '[ERRO] Nao encontrei o msedge.exe neste ambiente.' -ForegroundColor Red
    return
}

if (-not (Test-CDP)) {
    New-Item -ItemType Directory -Force -Path $prof | Out-Null
    Start-Process $edge -ArgumentList '--remote-debugging-port=9222', "--user-data-dir=`"$prof`"", '--no-first-run', '--no-default-browser-check', 'https://siaa.cruzeirodosul.edu.br/novo-siaa/'
    Write-Host ''
    Write-Host '======================================================' -ForegroundColor Cyan
    Write-Host ' PASSO 1 de 2 - Abri o Edge do SIAA.' -ForegroundColor Cyan
    Write-Host '   1. Faca login (Office 365 + MFA).'
    Write-Host '   2. Pelo MENU, abra a Consulta Academica E a Tesouraria.'
    Write-Host '   3. Clique de novo no botao "Recuperar Cookie SIAA".' -ForegroundColor Cyan
    Write-Host '======================================================' -ForegroundColor Cyan
    return
}

function Send-CDP($wsurl, $json) {
    $ws = New-Object System.Net.WebSockets.ClientWebSocket
    $ct = [Threading.CancellationToken]::None
    $ws.ConnectAsync([Uri]$wsurl, $ct).Wait()
    $b = [Text.Encoding]::UTF8.GetBytes($json)
    $ws.SendAsync([ArraySegment[byte]]::new($b), [Net.WebSockets.WebSocketMessageType]::Text, $true, $ct).Wait()
    $buf = New-Object byte[] 262144; $sb = New-Object Text.StringBuilder
    do {
        $r = $ws.ReceiveAsync([ArraySegment[byte]]::new($buf), $ct); $r.Wait()
        [void]$sb.Append([Text.Encoding]::UTF8.GetString($buf, 0, $r.Result.Count))
    } while (-not $r.Result.EndOfMessage)
    $ws.Dispose(); return $sb.ToString()
}

function Build-Header($cookies, $prefix) {
    $byName = [ordered]@{}
    $ordered = $cookies |
        Where-Object { $_.path -eq '/' -or $_.path.StartsWith($prefix) } |
        Sort-Object @{ e = { if ($_.path.StartsWith($prefix)) { 0 } else { 1 } } }
    foreach ($c in $ordered) {
        if (-not $byName.Contains($c.name)) { $byName[$c.name] = $c.value }
    }
    ($byName.GetEnumerator() | ForEach-Object { "$($_.Key)=$($_.Value)" }) -join '; '
}

$bws = (Invoke-RestMethod "$base/json/version").webSocketDebuggerUrl
$ck = ((Send-CDP $bws '{"id":2,"method":"Storage.getCookies"}') | ConvertFrom-Json).result.cookies |
    Where-Object { $_.domain -like '*cruzeirodosul*' }
$ha = Build-Header $ck '/siaa_academico'
$hf = Build-Header $ck '/siaa_financeiro'

if (($ha -notmatch 'JSESSIONID') -or ($hf -notmatch 'JSESSIONID')) {
    Write-Host ''
    Write-Host '[FALTAM COOKIES] Os modulos ainda nao tem sessao ativa.' -ForegroundColor Yellow
    Write-Host '   Pelo MENU do SIAA, abra a Consulta Academica E a Tesouraria e clique de novo.'
    return
}

$payload = @{ academico = $ha; financeiro = $hf } | ConvertTo-Json -Compress
$txt = "$env:TEMP\siaa_sessao.txt"
Set-Content -Path $txt -Value $payload -Encoding UTF8

# --- Tenta copiar automaticamente para a area de transferencia ---
# Set-Clipboard sozinho nem sempre propaga pelo RDP; por isso abrimos o Bloco de
# Notas e simulamos Ctrl+A/Ctrl+C, que e uma copia "de verdade" da aplicacao.
$copiado = $false
try {
    Start-Process notepad $txt
    Start-Sleep -Milliseconds 900
    $wsh = New-Object -ComObject WScript.Shell
    if ($wsh.AppActivate('siaa_sessao')) {
        Start-Sleep -Milliseconds 300
        $wsh.SendKeys('^a'); Start-Sleep -Milliseconds 200
        $wsh.SendKeys('^c'); Start-Sleep -Milliseconds 200
        $copiado = $true
    }
} catch { $copiado = $false }

Write-Host ''
Write-Host '======================================================' -ForegroundColor Green
Write-Host ' PASSO 2 de 2 - Sessao coletada com sucesso!' -ForegroundColor Green
if ($copiado) {
    Write-Host '   Ja copiei para a area de transferencia automaticamente.'
    Write-Host '   Sua maquina local vai receber sozinha (sync_sessao.py --watch).'
    Write-Host '   Se nao receber, va no Bloco de Notas e faca Ctrl+A e Ctrl+C.'
} else {
    Write-Host '   No Bloco de Notas que abriu: aperte Ctrl+A e depois Ctrl+C.' -ForegroundColor Yellow
    Write-Host '   Sua maquina local recebe sozinha (sync_sessao.py --watch).'
}
Write-Host '======================================================' -ForegroundColor Green
