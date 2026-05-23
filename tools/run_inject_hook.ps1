# Lanza Frida sobre ramonia_gl.exe (Windows nativo) para inject_pending.hex
param(
    [string]$Records = "",
    [ValidateSet("inject", "calibrate")]
    [string]$Mode = "inject",
    [int]$Pid = 0
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Macro = $Root
$Tools = Join-Path $Root "tools"

if (-not $Records) {
    if ($env:RAMONIA_RECORDS) {
        $Records = $env:RAMONIA_RECORDS
    } else {
        $Records = Join-Path $env:USERPROFILE "AppData\Roaming\Ramonia\RamoniaSpring26\records"
    }
}

if (-not (Test-Path -LiteralPath $Records -PathType Container)) {
    Write-Error "No existe records/: $Records`nUso: .\run_inject_hook.ps1 -Records C:\...\records [-Mode calibrate] [-Pid 1234]"
}

$Frida = $null
if (Get-Command frida -ErrorAction SilentlyContinue) { $Frida = "frida" }
elseif (Test-Path (Join-Path $Macro ".venv\Scripts\frida.exe")) {
    $Frida = Join-Path $Macro ".venv\Scripts\frida.exe"
}

if (-not $Frida) {
    Write-Error "Frida no encontrado. Instalá: cd macro; .\.venv\Scripts\pip install frida-tools"
}

# Resolver PID
$Candidates = @()
if ($Pid -gt 0) {
    Push-Location $Macro
    $Candidates = python -c "from win_game import find_frida_attach_candidates; print('\n'.join(str(p) for p in find_frida_attach_candidates(preferred_pid=$Pid)))"
    Pop-Location
} else {
    Push-Location $Macro
    $Candidates = python -c "from win_game import find_frida_attach_candidates; print('\n'.join(str(p) for p in find_frida_attach_candidates()))"
    Pop-Location
}
$Candidates = $Candidates -split "`n" | Where-Object { $_ -match '^\d+$' }

if (-not $Candidates) {
    Write-Error "No hay ramonia_gl.exe corriendo. Abrí el juego y logueate."
}

$Probe = Join-Path $Tools "frida_probe.js"
$AttachedPid = 0
foreach ($tryPid in $Candidates) {
    Write-Host "Probando PID=$tryPid ..."
    & $Frida -p $tryPid -l $Probe -q 2>$null
    if ($LASTEXITCODE -eq 0) {
        $AttachedPid = [int]$tryPid
        break
    }
}

if ($AttachedPid -eq 0) {
    Write-Error "Frida no pudo enganchar. Probá como Administrador: frida_probe.ps1"
}

Write-Host "PID=$AttachedPid records=$Records (attach OK)"
$env:RAMONIA_RECORDS = $Records
$env:RAMONIA_TOOLS = $Tools

if ($Mode -eq "calibrate") {
    Write-Host "Modo calibración — atacá/targeteá manualmente; log en records\inject_calibrate.log"
    & $Frida -p $AttachedPid -e "globalThis.RAMONIA_RECORDS='$Records'" -l (Join-Path $Tools "frida_calibrate.js")
    exit $LASTEXITCODE
}

Write-Host "Modo inject — worker escribe inject_pending.hex; hook Protocol::send pre-XTEA"
& $Frida -p $AttachedPid -e "globalThis.RAMONIA_RECORDS='$Records'; globalThis.RAMONIA_TOOLS='$Tools';" -l (Join-Path $Tools "frida_inject_hook.js")
