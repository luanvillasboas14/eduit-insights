# Coletor de cookies do SIAA via CDP, para rodar no ambiente REMOTO.
#
# O arquivo de cookies do Edge fica TRAVADO enquanto o Edge roda (nao da pra
# copiar sem admin). Entao este script reinicia o Edge UMA vez, ja com a porta
# de debug ligada, apontando pro SIAA. Como os cookies de sessao ficam salvos no
# perfil, ele reabre JA LOGADO (sem novo login). Depois pergunta ao Edge os
# cookies do academico e do financeiro e copia os dois headers pro clipboard.
#
# Pre-requisito: estar logado no SIAA e ter aberto Consulta Academica E
# Tesouraria pelo menos uma vez nesta sessao. NAO feche o PowerShell durante o
# processo (ele segura a sessao remota enquanto o Edge reinicia).

$ErrorActionPreference = 'Stop'
$port = 9222
$profileDir = "$env:LOCALAPPDATA\Microsoft\Edge\User Data"
$acURL = "https://siaa.cruzeirodosul.edu.br/siaa_academico/secure/academico/consulta/wacdcon18/consultaAcademico.jsf"
$fiURL = "https://siaa.cruzeirodosul.edu.br/siaa_financeiro/secure/fin/wteseve02/consultaTesouraria.jsf"

function Send-CDP($ws, $obj) {
    $bytes = [System.Text.Encoding]::UTF8.GetBytes(($obj | ConvertTo-Json -Compress -Depth 8))
    $seg = [System.ArraySegment[byte]]::new($bytes)
    $ws.SendAsync($seg, [System.Net.WebSockets.WebSocketMessageType]::Text, $true, [System.Threading.CancellationToken]::None).Wait()
}
function Recv-CDP($ws, $wantId) {
    $buf = New-Object byte[] 131072
    while ($true) {
        $sb = New-Object System.Text.StringBuilder
        do {
            $seg = [System.ArraySegment[byte]]::new($buf)
            $res = $ws.ReceiveAsync($seg, [System.Threading.CancellationToken]::None).GetAwaiter().GetResult()
            [void]$sb.Append([System.Text.Encoding]::UTF8.GetString($buf, 0, $res.Count))
        } while (-not $res.EndOfMessage)
        $json = $sb.ToString() | ConvertFrom-Json
        if ($null -ne $json.id -and $json.id -eq $wantId) { return $json }
    }
}
function Build-Header($resp) {
    if ($null -eq $resp.result.cookies) { return "" }
    ($resp.result.cookies | ForEach-Object { "$($_.name)=$($_.value)" }) -join "; "
}

# --- 1) Fecha o Edge DESTA sessao (gracioso e depois forca) ---
$sid = (Get-Process -Id $PID).SessionId
Get-Process msedge -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $sid } | ForEach-Object { $_.CloseMainWindow() | Out-Null }
Start-Sleep -Seconds 4
Get-Process msedge -ErrorAction SilentlyContinue | Where-Object { $_.SessionId -eq $sid } | Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
Write-Host "[1/4] Edge fechado."

# --- 2) Reabre o Edge (visivel) com porta de debug no MESMO perfil, no SIAA ---
$edge = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
if (-not (Test-Path $edge)) { $edge = "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe" }
if (-not (Test-Path $edge)) { $edge = "msedge.exe" }
$fiNav = "$fiURL`?init=1&cod_empr=12&cod_inst=18"
Start-Process $edge -ArgumentList @("--remote-debugging-port=$port", "--user-data-dir=$profileDir", "--no-first-run", $acURL, $fiNav)
Write-Host "[2/4] Edge reaberto com debug (academico + tesouraria). Aguardando carregar..."
Start-Sleep -Seconds 13

# --- 3) CDP: Network.getCookies por URL ---
$target = $null
for ($i = 0; $i -lt 15; $i++) {
    try {
        $list = Invoke-RestMethod "http://localhost:$port/json" -TimeoutSec 5
        $target = $list | Where-Object { $_.type -eq 'page' } | Select-Object -First 1
        if ($target) { break }
    } catch {}
    Start-Sleep -Seconds 1
}
if (-not $target) {
    Write-Host "[ERRO] A porta de debug nao respondeu (a politica corporativa pode bloquear --remote-debugging-port)."
    return
}
Write-Host "[3/4] Canal de debug do Edge obtido."

$ws = [System.Net.WebSockets.ClientWebSocket]::new()
$ws.ConnectAsync([System.Uri]$target.webSocketDebuggerUrl, [System.Threading.CancellationToken]::None).Wait()
Send-CDP $ws @{ id = 1; method = "Network.enable" }; [void](Recv-CDP $ws 1)
Send-CDP $ws @{ id = 2; method = "Network.getCookies"; params = @{ urls = @($acURL) } }; $acResp = Recv-CDP $ws 2
Send-CDP $ws @{ id = 3; method = "Network.getCookies"; params = @{ urls = @($fiURL) } }; $fiResp = Recv-CDP $ws 3
try { $ws.Dispose() } catch {}

$acHeader = Build-Header $acResp
$fiHeader = Build-Header $fiResp

# --- 4) Report + clipboard (deixa o Edge aberto no SIAA) ---
Write-Host ("ACADEMICO:  " + $(if ($acHeader -match 'JSESSIONID') { "OK (" + $acHeader.Length + " chars)" } else { "SEM JSESSIONID" }))
Write-Host ("FINANCEIRO: " + $(if ($fiHeader -match 'JSESSIONID') { "OK (" + $fiHeader.Length + " chars)" } else { "SEM JSESSIONID" }))
$out = "===ACADEMICO===`n$acHeader`n`n===FINANCEIRO===`n$fiHeader"
try {
    Set-Clipboard -Value $out
    Write-Host "[4/4] Copiado pro clipboard. Cole na sua maquina (cada bloco na caixa correspondente)."
} catch {
    Write-Host "[4/4] Clipboard falhou; copie manualmente daqui:"
    Write-Host ""
    Write-Host $out
}
