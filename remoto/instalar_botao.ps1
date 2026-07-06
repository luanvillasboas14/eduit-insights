# INSTALADOR (rode UMA vez no PowerShell do ambiente remoto).
# Cria o botao "Recuperar Cookie SIAA" na Area de Trabalho e em Documentos\siaa.
# Depois disso, e so clicar no botao - nunca mais mexer em PowerShell.

$dir = "$env:USERPROFILE\Documents\siaa"
New-Item -ItemType Directory -Force -Path $dir | Out-Null

# --- 1) Grava o coletor (coletar.ps1) ---
$coletor = @'
$ErrorActionPreference = 'Stop'
$base = 'http://127.0.0.1:9222'
$edge = @("C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe","C:\Program Files\Microsoft\Edge\Application\msedge.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
$prof = "$env:USERPROFILE\Documents\siaa\edge_auto"
function Test-CDP { try { Invoke-RestMethod "$base/json/version" -TimeoutSec 3 | Out-Null; $true } catch { $false } }
if (-not $edge) { Write-Host '[ERRO] msedge.exe nao encontrado.' -ForegroundColor Red; return }
if (-not (Test-CDP)) {
    New-Item -ItemType Directory -Force -Path $prof | Out-Null
    Start-Process $edge -ArgumentList '--remote-debugging-port=9222', "--user-data-dir=`"$prof`"", '--no-first-run', '--no-default-browser-check', 'https://siaa.cruzeirodosul.edu.br/novo-siaa/'
    Write-Host ''
    Write-Host '=== PASSO 1 de 2 - Abri o Edge do SIAA ===' -ForegroundColor Cyan
    Write-Host '  1. Faca login (Office 365 + MFA).'
    Write-Host '  2. Pelo MENU, abra a Consulta Academica E a Tesouraria.'
    Write-Host '  3. Clique de novo no botao "Recuperar Cookie SIAA".' -ForegroundColor Cyan
    return
}
function Send-CDP($wsurl, $json) {
    $ws = New-Object System.Net.WebSockets.ClientWebSocket; $ct = [Threading.CancellationToken]::None
    $ws.ConnectAsync([Uri]$wsurl, $ct).Wait()
    $b = [Text.Encoding]::UTF8.GetBytes($json)
    $ws.SendAsync([ArraySegment[byte]]::new($b), [Net.WebSockets.WebSocketMessageType]::Text, $true, $ct).Wait()
    $buf = New-Object byte[] 262144; $sb = New-Object Text.StringBuilder
    do { $r = $ws.ReceiveAsync([ArraySegment[byte]]::new($buf), $ct); $r.Wait(); [void]$sb.Append([Text.Encoding]::UTF8.GetString($buf, 0, $r.Result.Count)) } while (-not $r.Result.EndOfMessage)
    $ws.Dispose(); return $sb.ToString()
}
function Build-Header($cookies, $prefix) {
    $byName = [ordered]@{}
    foreach ($c in ($cookies | Where-Object { $_.path -eq '/' -or $_.path.StartsWith($prefix) } | Sort-Object @{ e = { if ($_.path.StartsWith($prefix)) { 0 } else { 1 } } })) { if (-not $byName.Contains($c.name)) { $byName[$c.name] = $c.value } }
    ($byName.GetEnumerator() | ForEach-Object { "$($_.Key)=$($_.Value)" }) -join '; '
}
$bws = (Invoke-RestMethod "$base/json/version").webSocketDebuggerUrl
$ck = ((Send-CDP $bws '{"id":2,"method":"Storage.getCookies"}') | ConvertFrom-Json).result.cookies | Where-Object { $_.domain -like '*cruzeirodosul*' }
$ha = Build-Header $ck '/siaa_academico'; $hf = Build-Header $ck '/siaa_financeiro'
if (($ha -notmatch 'JSESSIONID') -or ($hf -notmatch 'JSESSIONID')) {
    Write-Host ''; Write-Host '[FALTAM COOKIES] Abra pelo MENU a Consulta Academica E a Tesouraria e clique de novo.' -ForegroundColor Yellow; return
}
$payload = @{ academico = $ha; financeiro = $hf } | ConvertTo-Json -Compress
$txt = "$env:TEMP\siaa_sessao.txt"
Set-Content -Path $txt -Value $payload -Encoding UTF8
$copiado = $false
try {
    Start-Process notepad $txt; Start-Sleep -Milliseconds 900
    $wsh = New-Object -ComObject WScript.Shell
    if ($wsh.AppActivate('siaa_sessao')) { Start-Sleep -Milliseconds 300; $wsh.SendKeys('^a'); Start-Sleep -Milliseconds 200; $wsh.SendKeys('^c'); Start-Sleep -Milliseconds 200; $copiado = $true }
} catch { $copiado = $false }
Write-Host ''
Write-Host '=== PASSO 2 de 2 - Sessao coletada! ===' -ForegroundColor Green
if ($copiado) { Write-Host '  Copiei automaticamente. A maquina local recebe sozinha.'; Write-Host '  Se nao receber, no Bloco de Notas faca Ctrl+A e Ctrl+C.' }
else { Write-Host '  No Bloco de Notas: aperte Ctrl+A e depois Ctrl+C.' -ForegroundColor Yellow }
'@
Set-Content -Path "$dir\coletar.ps1" -Value $coletor -Encoding UTF8

# --- 2) Grava o wrapper clicavel (.bat) ---
$bat = @'
@echo off
title Recuperar Cookie SIAA
powershell -NoProfile -Command "iex (Get-Content '%USERPROFILE%\Documents\siaa\coletar.ps1' -Raw)"
echo.
echo (Pode fechar esta janela.)
pause >nul
'@
$batPath = "$dir\RecuperarCookie.bat"
Set-Content -Path $batPath -Value $bat -Encoding ASCII

# --- 3) Cria o atalho na Area de Trabalho ---
$desktop = [Environment]::GetFolderPath('Desktop')
$wsh = New-Object -ComObject WScript.Shell
$lnk = $wsh.CreateShortcut("$desktop\Recuperar Cookie SIAA.lnk")
$lnk.TargetPath = $batPath
$lnk.WorkingDirectory = $dir
$lnk.IconLocation = "$env:SystemRoot\System32\shell32.dll,44"
$lnk.Description = 'Coleta os cookies do SIAA e envia para a maquina local'
$lnk.Save()

Write-Host ''
Write-Host 'Botao instalado!' -ForegroundColor Green
Write-Host "  Atalho: $desktop\Recuperar Cookie SIAA.lnk"
Write-Host "  Tambem em: $batPath"
Write-Host 'Use o botao "Recuperar Cookie SIAA" na Area de Trabalho a partir de agora.'
