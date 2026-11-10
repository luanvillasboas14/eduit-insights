$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "restaurar_processo.ps1")
$rodar = Get-Content -LiteralPath (Join-Path $PSScriptRoot "rodar.ps1") -Raw
if ($rodar -notmatch '\$script:EntradaNomes') { throw "rodar nao preserva a lista de entrada" }
if ($rodar -notmatch '\$script:PythonPathAnterior') { throw "rodar nao preserva PYTHONPATH" }
if ($rodar -match 'foreach \(\$nome in \$chaves\)') { throw "rodar ainda percorre a lista compartilhada" }

Remove-Item Env:SIAA_AVD_URL, Env:SIAA_LOGIN_ACCOUNT, Env:SIAA_SESSION_PUBLISH, Env:SIAA_SESSION_URL, Env:SIAA_SESSION_TOKEN, Env:PYTHONPATH -ErrorAction SilentlyContinue
$chaves = @("SIAA_AVD_URL", "SIAA_LOGIN_ACCOUNT")
$script:EntradaNomes = @($chaves)
$script:EntradaAnterior = @{}
foreach ($nome in $script:EntradaNomes) {
    $script:EntradaAnterior[$nome] = [Environment]::GetEnvironmentVariable($nome, "Process")
    Set-Item -Path "Env:$nome" -Value "valor-temporario"
}
$chaves = @("SIAA_SESSION_PUBLISH", "SIAA_SESSION_URL", "SIAA_SESSION_TOKEN", "PYTHONPATH")
$anteriores = @{}
foreach ($chave in $chaves) {
    $anteriores[$chave] = [Environment]::GetEnvironmentVariable($chave, "Process")
    Set-Item -Path "Env:$chave" -Value "temporario"
}
foreach ($chave in $chaves) {
    Restore-VariavelProcesso -Nome $chave -Anterior $anteriores[$chave]
}
foreach ($nome in $script:EntradaNomes) {
    Restore-VariavelProcesso -Nome $nome -Anterior $script:EntradaAnterior[$nome]
}
foreach ($nome in @("SIAA_AVD_URL", "SIAA_LOGIN_ACCOUNT", "SIAA_SESSION_PUBLISH", "SIAA_SESSION_TOKEN", "PYTHONPATH")) {
    if ($null -ne [Environment]::GetEnvironmentVariable($nome, "Process")) { throw "ausencia nao preservada $nome" }
}

Set-Item Env:SIAA_AVD_URL -Value "valor-anterior"
$script:EntradaAnterior = @{ SIAA_AVD_URL = [Environment]::GetEnvironmentVariable("SIAA_AVD_URL", "Process") }
Set-Item Env:SIAA_AVD_URL -Value "valor-temporario"
$anteriores = @{}
$chaves = @("PYTHONPATH")
Restore-VariavelProcesso -Nome "SIAA_AVD_URL" -Anterior $script:EntradaAnterior["SIAA_AVD_URL"]
if ([Environment]::GetEnvironmentVariable("SIAA_AVD_URL", "Process") -ne "valor-anterior") {
    throw "valor anterior nao preservado"
}
Remove-Item Env:SIAA_AVD_URL -ErrorAction SilentlyContinue

Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
$script:PythonPathAnterior = [Environment]::GetEnvironmentVariable("PYTHONPATH", "Process")
$env:PYTHONPATH = ".;.."
$anteriores = @{}
Restore-VariavelProcesso -Nome "PYTHONPATH" -Anterior $script:PythonPathAnterior
if ($null -ne [Environment]::GetEnvironmentVariable("PYTHONPATH", "Process")) {
    throw "pythonpath ausente nao preservado"
}

$script:PythonPathAnterior = "caminho-anterior"
$env:PYTHONPATH = ".;.."
$anteriores = @{ PYTHONPATH = $null }
Restore-VariavelProcesso -Nome "PYTHONPATH" -Anterior $script:PythonPathAnterior
if ([Environment]::GetEnvironmentVariable("PYTHONPATH", "Process") -ne "caminho-anterior") {
    throw "pythonpath anterior nao preservado"
}
Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
Write-Output "restaura=ok"
