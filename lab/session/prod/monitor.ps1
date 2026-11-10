param(
    [Parameter(Mandatory = $true)]
    [string]$Arquivo,
    [int]$EsperaSegundos = 450,
    [string]$Registro = ""
)

$ErrorActionPreference = "Stop"
if (-not $Registro) {
    $Registro = Join-Path $env:LOCALAPPDATA ("Eduit\ProvaProducao\" + (Get-Date -Format "yyyyMMdd-HHmmss"))
}
New-Item -ItemType Directory -Force -Path $Registro | Out-Null

function Redigir([string]$Linha) {
    if ([string]::IsNullOrEmpty($Linha)) { return "" }
    if ($Linha -match '(?i)jsession|set-cookie|bearer |authorization|ingresscookie|f5_cspm|\bTS01=|SIAA_SESSION_TOKEN\s*=|SIAA_LOGIN_ACCOUNT\s*=|SIAA_AVD_URL\s*=|@[A-Za-z0-9._%+-]+\.[A-Za-z]{2,}') {
        return "linha_sensivel_omitida"
    }
    return $Linha
}

function Gravar([string]$Caminho, [string]$Texto) {
    $linhas = New-Object System.Collections.Generic.List[string]
    foreach ($linha in ([string]$Texto -split "\r?\n")) {
        $linhas.Add((Redigir $linha))
    }
    [System.IO.File]::WriteAllLines($Caminho, $linhas)
}

$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = "powershell.exe"
$psi.Arguments = "-NoProfile -File `"$Arquivo`""
$psi.UseShellExecute = $false
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $true
$processo = New-Object System.Diagnostics.Process
$processo.StartInfo = $psi
[void]$processo.Start()
$saidaTarefa = $processo.StandardOutput.ReadToEndAsync()
$erroTarefa = $processo.StandardError.ReadToEndAsync()
$encerrou = $processo.WaitForExit($EsperaSegundos * 1000)
if (-not $encerrou) {
    try { $processo.Kill() } catch { }
    $codigo = 124
} else {
    $processo.WaitForExit()
    $codigo = $processo.ExitCode
}
$saida = ""
$erro = ""
try { $saida = $saidaTarefa.Result } catch { $erro = "stdout_indisponivel" }
try {
    $lido = $erroTarefa.Result
    if ($lido) { $erro = $lido }
} catch {
    if (-not $erro) { $erro = "stderr_indisponivel" }
}
Gravar (Join-Path $Registro "stdout.txt") $saida
Gravar (Join-Path $Registro "stderr.txt") $erro
[System.IO.File]::WriteAllText((Join-Path $Registro "codigo.txt"), [string]$codigo)
Write-Output ("registro=" + $Registro)
Write-Output ("codigo=" + $codigo)
Get-Content -LiteralPath (Join-Path $Registro "stdout.txt") | ForEach-Object { Write-Output $_ }
Get-Content -LiteralPath (Join-Path $Registro "stderr.txt") | ForEach-Object { if ($_) { Write-Output ("stderr " + $_) } }
exit $codigo
