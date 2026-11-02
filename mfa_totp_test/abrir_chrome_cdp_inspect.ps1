# Abre Chrome com CDP na porta 9222 (perfil separado; nao mexe no Chrome habitual).
# Login manual no Windows App Web nesta janela.
# Inspecao: python cdp_session_inspect.py --port 9222 --pick N

$ErrorActionPreference = "Stop"
$port = 9222
$cdpHost = "127.0.0.1"
$profileName = "Chrome-CdpInspect-Eduit"
$profile = Join-Path $env:LOCALAPPDATA $profileName
$startUrl = "https://windows.cloud.microsoft/"
$versionUrl = "http://${cdpHost}:$port/json/version"

$chrome = Join-Path ${env:ProgramFiles} "Google\Chrome\Application\chrome.exe"
if (-not (Test-Path -LiteralPath $chrome)) {
    $chrome = Join-Path ${env:ProgramFiles(x86)} "Google\Chrome\Application\chrome.exe"
}
if (-not (Test-Path -LiteralPath $chrome)) {
    Write-Error "Chrome nao encontrado nos caminhos padrao."
}

function Test-CdpEndpoint {
    param([string]$Url)
    try {
        Invoke-RestMethod -Uri $Url -TimeoutSec 2 | Out-Null
        return $true
    }
    catch {
        return $false
    }
}

function Get-ChromeTestProcesses {
    $procs = Get-CimInstance Win32_Process -Filter "Name = 'chrome.exe'" -ErrorAction SilentlyContinue
    if (-not $procs) {
        return @()
    }
    if ($procs -isnot [array]) {
        $procs = @($procs)
    }
    return @(
        $procs | Where-Object {
            $cmd = $_.CommandLine
            if (-not $cmd) { return $false }
            ($cmd -like "*${profileName}*") -and ($cmd -like "*remote-debugging-port=$port*")
        }
    )
}

function New-ChromeArgumentList {
    param(
        [int]$DebugPort,
        [string]$DebugAddress,
        [string]$UserDataDir,
        [string]$NavigateUrl
    )
    # Chrome no Windows exige aspas DENTRO do argumento quando o caminho tem espacos.
    # Start-Process -ArgumentList (array): cada elemento = um argv; nao usar um unico string.
    $userDataArg = '--user-data-dir="{0}"' -f $UserDataDir
    return @(
        "--remote-debugging-port=$DebugPort"
        "--remote-debugging-address=$DebugAddress"
        $userDataArg
        "--no-first-run"
        "--no-default-browser-check"
        $NavigateUrl
    )
}

function Test-UserDataDirArgument {
    param([string]$UserDataDir)
    $args = New-ChromeArgumentList -DebugPort 9222 -DebugAddress "127.0.0.1" -UserDataDir $UserDataDir -NavigateUrl "https://example.com/"
    $uda = $args | Where-Object { $_ -like "--user-data-dir=*" } | Select-Object -First 1
    if (-not $uda) {
        return $false
    }
    $expected = '--user-data-dir="{0}"' -f $UserDataDir
    if ($uda -ne $expected) {
        return $false
    }
    # Caminho com espacos nao pode gerar argv extra (ex.: Villas, Boas como URLs).
    return ($uda -match '^--user-data-dir="[^"]+"$')
}

if (-not (Test-UserDataDirArgument -UserDataDir $profile)) {
    Write-Error "Falha interna: montagem de --user-data-dir invalida para caminho com espacos."
}

if (-not (Test-Path -LiteralPath $profile)) {
    New-Item -ItemType Directory -Path $profile -Force | Out-Null
}

$chromeArgs = New-ChromeArgumentList -DebugPort $port -DebugAddress $cdpHost -UserDataDir $profile -NavigateUrl $startUrl

$testProcs = Get-ChromeTestProcesses
$cdpUp = Test-CdpEndpoint -Url $versionUrl

if ($cdpUp -and ($testProcs.Count -gt 0)) {
    Write-Host "Instancia de teste ja ativa (CDP ${cdpHost}:$port + perfil $profileName)."
    Start-Process -FilePath $chrome -ArgumentList $chromeArgs
}
elseif ($cdpUp -and ($testProcs.Count -eq 0)) {
    Write-Warning @"
CDP responde em ${cdpHost}:$port, mas nenhum chrome.exe usa o perfil de teste ($profileName).
Outro processo pode estar na porta. Nao vou declarar sucesso.
Feche o Chrome que estiver usando a porta $port ou escolha outra porta no script.
"@
    exit 1
}
else {
    Write-Host "Iniciando Chrome de teste:"
    Write-Host "  CDP: ${cdpHost}:$port"
    Write-Host "  Perfil: $profile"
    Write-Host "  URL: $startUrl"
    Write-Host "  argv user-data-dir: $($chromeArgs | Where-Object { $_ -like '--user-data-dir=*' })"
    Start-Process -FilePath $chrome -ArgumentList $chromeArgs
}

$deadline = (Get-Date).AddSeconds(20)
$ready = $false
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Milliseconds 500
    $testProcs = Get-ChromeTestProcesses
    if ((Test-CdpEndpoint -Url $versionUrl) -and ($testProcs.Count -gt 0)) {
        $ready = $true
        break
    }
}

if (-not $ready) {
    Write-Warning "CDP ou processo de teste nao confirmados apos 20s. Politica pode bloquear --remote-debugging-port."
    exit 2
}

$v = Invoke-RestMethod -Uri $versionUrl -TimeoutSec 5
Write-Host "CDP OK: $($v.Browser)"
Write-Host "Processo(s) de teste: $($testProcs.Count) (perfil $profileName, porta $port)."
Write-Host "Faca login nesta janela (nao no Chrome habitual)."
Write-Host "Inspecionar: .\.venv\Scripts\python.exe cdp_session_inspect.py --port $port"
