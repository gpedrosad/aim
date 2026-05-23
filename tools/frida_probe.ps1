# Prueba attach Frida al proceso Ramonia en Windows
param([int]$Pid = 0)

$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Macro = $Root
$Tools = Join-Path $Root "tools"

$Frida = $null
if (Get-Command frida -ErrorAction SilentlyContinue) { $Frida = "frida" }
elseif (Test-Path (Join-Path $Macro ".venv\Scripts\frida.exe")) {
    $Frida = Join-Path $Macro ".venv\Scripts\frida.exe"
}
if (-not $Frida) { Write-Error "Instalá frida-tools en macro\.venv" }

if ($Pid -gt 0) {
    $Candidates = @("$Pid")
} else {
    Push-Location $Macro
    $out = python -c "from win_game import find_frida_attach_candidates; print('\n'.join(str(p) for p in find_frida_attach_candidates()))"
    Pop-Location
    $Candidates = $out -split "`n" | Where-Object { $_ -match '^\d+$' }
}

foreach ($tryPid in $Candidates) {
    Write-Host "`n=== PID $tryPid ==="
    & $Frida -p $tryPid -l (Join-Path $Tools "frida_probe.js") -q
    if ($LASTEXITCODE -eq 0) {
        Write-Host "OK — usar: .\run_inject_hook.ps1 -Pid $tryPid"
        exit 0
    }
}
Write-Error "Ningún PID aceptó attach."
