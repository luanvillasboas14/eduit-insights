param(
    [ValidateSet("prova", "ambiente", "falha")]
    [string]$Modo = "prova",
    [string]$Python = ""
)

$ErrorActionPreference = "Stop"
$producao = "https://siaa-session-prod.6tqx2r.easypanel.host"
$envFile = Join-Path $PSScriptRoot ".env"
$token = ""
if (Test-Path -LiteralPath $envFile) {
    foreach ($linha in [System.IO.File]::ReadAllLines($envFile)) {
        if ($linha.StartsWith("SIAA_SESSION_PROD_TOKEN=")) {
            $token = $linha.Substring($linha.IndexOf("=") + 1).Trim().Trim('"').Trim("'")
        }
    }
}
if (-not $token) {
    throw "token ausente"
}

. (Join-Path $PSScriptRoot "restaurar_processo.ps1")
$script:ProvaNomes = @("SIAA_SESSION_PUBLISH", "SIAA_SESSION_URL", "SIAA_SESSION_TOKEN", "PYTHONPATH")
$script:ProvaAnterior = @{}
foreach ($nome in $script:ProvaNomes) {
    $script:ProvaAnterior[$nome] = [Environment]::GetEnvironmentVariable($nome, "Process")
}

$codigo = 0
try {
    Set-Item -Path Env:SIAA_SESSION_PUBLISH -Value "1"
    Set-Item -Path Env:SIAA_SESSION_URL -Value $producao
    Set-Item -Path Env:SIAA_SESSION_TOKEN -Value $token
    if ($Modo -eq "ambiente") {
        $global:ProdAmbienteOk = [pscustomobject]@{
            Publish = ($env:SIAA_SESSION_PUBLISH -eq "1")
            Url     = ($env:SIAA_SESSION_URL -eq $producao)
            Https   = $env:SIAA_SESSION_URL.StartsWith("https://")
            Token   = [bool]$env:SIAA_SESSION_TOKEN
        }
    } elseif ($Modo -eq "falha") {
        throw "falha simulada"
    } else {
        $raiz = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
        if ($Python) {
            $python = $Python
        } else {
            $python = Join-Path $raiz "mfa_totp_test\.venv\Scripts\python.exe"
        }
        Push-Location (Join-Path $raiz "mfa_totp_test")
        try {
            $env:PYTHONPATH = ".;.."
            & $python -m canvas_remote.prova_sessao 360
            $codigo = $LASTEXITCODE
        } finally {
            Pop-Location
        }
    }
} finally {
    foreach ($nome in $script:ProvaNomes) {
        Restore-VariavelProcesso -Nome $nome -Anterior $script:ProvaAnterior[$nome]
    }
}

$global:LASTEXITCODE = $codigo
if ($codigo -ne 0 -and $MyInvocation.InvocationName -ne ".") {
    exit $codigo
}
