function Restore-VariavelProcesso {
    param(
        [string]$Nome,
        $Anterior
    )
    if ($null -eq $Anterior) {
        [Environment]::SetEnvironmentVariable($Nome, $null, "Process")
        Remove-Item -Path "Env:$Nome" -ErrorAction SilentlyContinue
    } else {
        [Environment]::SetEnvironmentVariable($Nome, [string]$Anterior, "Process")
    }
}
