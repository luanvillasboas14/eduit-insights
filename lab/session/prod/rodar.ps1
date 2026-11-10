$ErrorActionPreference = "Stop"
$copia = "C:\Users\Fabio Villas Boas\DEV\eduit-insights-publicacao-producao"
$python = "C:\Users\Fabio Villas Boas\DEV\eduit-insights-mfa-teste\mfa_totp_test\.venv\Scripts\python.exe"
$origem = "C:\Users\Fabio Villas Boas\DEV\eduit-insights-mfa-teste\.env"
$chaves = @("SIAA_AVD_URL", "SIAA_LOGIN_ACCOUNT")
$lidas = @{}
foreach ($linha in [System.IO.File]::ReadAllLines($origem)) {
    $texto = $linha.Trim()
    if (-not $texto -or $texto.StartsWith("#") -or -not $texto.Contains("=")) { continue }
    $partes = $texto.Split("=", 2)
    $nome = $partes[0].Trim()
    if ($chaves -contains $nome) {
        $lidas[$nome] = $partes[1].Trim().Trim([char]34).Trim([char]39)
    }
}
. (Join-Path $copia "lab\session\prod\restaurar_processo.ps1")
$script:EntradaNomes = @($chaves)
$script:EntradaAnterior = @{}
$script:PythonPathAnterior = [Environment]::GetEnvironmentVariable("PYTHONPATH", "Process")
$codigo = 1
try {
    foreach ($nome in $script:EntradaNomes) {
        $script:EntradaAnterior[$nome] = [Environment]::GetEnvironmentVariable($nome, "Process")
        if (-not $lidas.ContainsKey($nome) -or -not $lidas[$nome]) { throw "entrada ausente" }
        Set-Item -Path ("Env:" + $nome) -Value $lidas[$nome]
    }
    . (Join-Path $copia "lab\session\prod\prova.ps1") -Python $python
    $codigo = $LASTEXITCODE
} finally {
    foreach ($nome in $script:EntradaNomes) {
        Restore-VariavelProcesso -Nome $nome -Anterior $script:EntradaAnterior[$nome]
    }
    Restore-VariavelProcesso -Nome "PYTHONPATH" -Anterior $script:PythonPathAnterior
    Write-Output ("entrada_url_depois=" + [bool]$env:SIAA_AVD_URL)
    Write-Output ("entrada_conta_depois=" + [bool]$env:SIAA_LOGIN_ACCOUNT)
    Write-Output ("publish_depois=" + [string]$env:SIAA_SESSION_PUBLISH)
    Write-Output ("url_publicacao_depois=" + [bool]$env:SIAA_SESSION_URL)
    Write-Output ("token_depois=" + [bool](Get-Item Env:SIAA_SESSION_TOKEN -ErrorAction SilentlyContinue))
    Write-Output ("pythonpath_depois=" + [bool]$env:PYTHONPATH)
}
exit $codigo
