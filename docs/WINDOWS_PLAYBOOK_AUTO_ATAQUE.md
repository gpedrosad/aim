# Playbook Windows — Auto ataque por protocolo (multi-agente)

Documento **listo para ejecutar** en un PC Windows. Implementa la inyección pre-XTEA que **no funcionó en Mac + Porting Kit** por bloqueo de Frida.

**Objetivo:** el juego graba `.cam` → el worker elige monstruo → escribe `inject_pending.hex` → Frida engancha `Protocol::send` → ataque real sin teclado/ratón.

---

## Arquitectura

```
┌─────────────────┐     ┌──────────────────┐     ┌─────────────────────┐
│ ramonia_gl.exe  │────▶│ records/*.cam    │────▶│ windows_inject_     │
│ (Windows nativo)│     │ (client_cam)     │     │ worker.py           │
└────────┬────────┘     └──────────────────┘     └──────────┬──────────┘
         │                                                    │
         │                    inject_pending.hex              │
         │◀───────────────────────────────────────────────────┘
         │
         ▼
┌─────────────────┐
│ Frida hook      │  Protocol::send @ RVA 0x19d740
│ frida_inject_   │  (pre-XTEA, dentro del .exe)
│ hook.js         │
└─────────────────┘
```

---

## Roles de agentes (orden estricto)

| Agente | ID | Responsabilidad | Entregable |
|--------|-----|-----------------|------------|
| **Setup** | A0 | Python, venv, Frida, copiar repo | `macro\.venv` + tests OK |
| **Paths** | A1 | Juego + `records/` + variable entorno | Ruta `records` confirmada |
| **Game** | A2 | Cliente logueado + CAM activo | `.cam` creciendo en `records/` |
| **Frida probe** | A3 | Verificar attach | `GAME ramonia_gl.exe base=...` |
| **Calibrate** | A4 | 1 ataque manual + log | `inject_calibrate.log` + `inject_hook_state.json` |
| **Worker** | A5 | Loop auto ataque inject | `inject_queue.jsonl` creciendo |
| **Validate** | A6 | Ataque automático en juego | Monstruo muere / entra combate sin clic |

Cada agente **no avanza** si el checkpoint anterior falla.

---

## Requisitos previos (A0)

### Hardware / SO
- Windows 10/11 x64
- **Misma build** de `ramonia_gl.exe` que en Mac (RVAs en `tools/ramonia_hook_addrs.json` son para ese PE32)

### Software
- [Python 3.11+](https://www.python.org/downloads/) — marcar **“Add Python to PATH”**
- Git o copia ZIP del repo desde Mac
- Cliente Ramonia instalado (carpeta con `ramonia_gl.exe` + `data/`)

### Rutas de referencia (AJUSTAR en tu PC)

| Concepto | Ejemplo Windows |
|----------|-----------------|
| Repo (clon git) | `C:\Ramonia\botramo\` |
| Juego | `C:\Games\RamoniaSpring26 2\` (aparte, no en git) |
| Records CAM | `%APPDATA%\Ramonia\RamoniaSpring26\records\` |
| Exe | `C:\Games\RamoniaSpring26 2\ramonia_gl.exe` |

---

## AGENTE A0 — Setup entorno

### A0.1 Copiar proyecto

Desde Mac o Windows, cloná el repo:

```powershell
git clone https://github.com/gpedrosad/botramo.git C:\Ramonia\botramo
cd C:\Ramonia\botramo
```

Contenido del repo:

```
botramo/
├── tools/          Frida JS + PS1
├── docs/           Protocolo + este playbook
├── windows_inject_worker.py
├── win_game.py
└── protocol_outbound.py
```

El **juego** (`ramonia_gl.exe`, `data/`) va aparte — no está en git.

### A0.2 Crear venv e instalar dependencias

**PowerShell (como usuario normal):**

```powershell
cd C:\Ramonia\botramo

python -m venv .venv
.\.venv\Scripts\Activate.ps1

pip install --upgrade pip
pip install frida-tools pytest

# Solo stdlib para el worker inject (no hace falta PyObjC en Windows)
python -c "from protocol_outbound import attack_sequence; print('OK protocol')"
python -c "from win_game import format_discovery_report; print(format_discovery_report())"
```

### A0.3 Tests mínimos

```powershell
cd C:\Ramonia\botramo
.\.venv\Scripts\python.exe -m pytest s/test_protocol_outbound.py s/test_inject_queue.py -q
```

**Checkpoint A0:** todos los tests pasan; `frida --version` responde (ej. 17.x).

---

## AGENTE A1 — Paths y configuración

### A1.1 Ubicación de `records/`

El cliente escribe `.cam` en:

```
%APPDATA%\Ramonia\RamoniaSpring26\records\
```

Equivalente típico:

```
C:\Users\<TU_USUARIO>\AppData\Roaming\Ramonia\RamoniaSpring26\records\
```

Verificá que exista (o se cree al activar CAM en el juego):

```powershell
$Records = "$env:APPDATA\Ramonia\RamoniaSpring26\records"
New-Item -ItemType Directory -Force -Path $Records
echo $Records
dir $Records
```

### A1.2 Variable de entorno persistente (recomendado)

```powershell
[System.Environment]::SetEnvironmentVariable(
    "RAMONIA_RECORDS",
    "$env:APPDATA\Ramonia\RamoniaSpring26\records",
    "User"
)
$env:RAMONIA_RECORDS = [System.Environment]::GetEnvironmentVariable("RAMONIA_RECORDS", "User")
echo $env:RAMONIA_RECORDS
```

### A1.3 (Opcional) Segunda copia del juego en Downloads

Si el juego está en `C:\Users\...\Downloads\RamoniaSpring26 2\records`, el repo ya lo detecta vía glob. Podés forzar:

```powershell
$env:RAMONIA_RECORDS = "C:\Users\TU_USUARIO\Downloads\RamoniaSpring26 2\records"
```

**Checkpoint A1:** `$env:RAMONIA_RECORDS` apunta a carpeta real; permisos de escritura OK.

---

## AGENTE A2 — Juego + grabación CAM

### A2.1 Arrancar cliente

1. Abrí `ramonia_gl.exe` (doble clic o desde Porting Kit exportado a Windows).
2. Logueate en personaje.
3. En opciones del cliente, **activá grabación CAM** (client_cam).

### A2.2 Verificar `.cam` en vivo

```powershell
$Records = $env:RAMONIA_RECORDS
Get-ChildItem $Records -Filter *.cam | Sort-Object LastWriteTime -Descending | Select-Object -First 3 Name, Length, LastWriteTime
```

Mové el personaje o mirá un monstruo; el **Length** del `.cam` más reciente debe crecer.

### A2.3 Verificar parseo de criaturas (diagnóstico)

```powershell
cd C:\Ramonia\botramo
.\.venv\Scripts\Activate.ps1
$env:RAMONIA_RECORDS = "C:\Users\TU_USUARIO\AppData\Roaming\Ramonia\RamoniaSpring26\records"

python windows_inject_worker.py --records $env:RAMONIA_RECORDS --diagnose
```

Salida esperada (con monstruo visible):

```
records=...
cam=...\algo.cam live=True
target=Dwarf cid=0x400232a8 bid=0x133d2225
```

**Checkpoint A2:** `live=True` y `target=` con `cid=0x...` (necesita paquetes `0x6B`/`0x6C` en `.cam`).

---

## AGENTE A3 — Frida probe (attach)

### A3.1 PID del juego

```powershell
tasklist /FI "IMAGENAME eq ramonia_gl.exe"
```

Anotá el **PID** (segunda columna).

### A3.2 Probe automático

```powershell
cd C:\Ramonia\botramo
.\tools\frida_probe.ps1
```

O con PID explícito:

```powershell
.\tools\frida_probe.ps1 -Pid 12345
```

**Éxito:**

```
pid=12345 arch=ia32 platform=windows
modules=...
GAME ramonia_gl.exe base=0x400000 size=...
OK — usar: .\run_inject_hook.ps1 -Pid 12345
```

**Si falla:** ejecutar PowerShell **como Administrador** y repetir.

**Checkpoint A3:** probe muestra módulo `ramonia_gl.exe` con `base=0x400000` (típico PE32).

---

## AGENTE A4 — Calibración (1 ataque manual)

Frida debe capturar `Protocol*` y layout del buffer **antes** del auto ataque.

### A4.1 Lanzar calibración

**Terminal 1 (dejar abierta):**

```powershell
cd C:\Ramonia\botramo
$Records = $env:RAMONIA_RECORDS

.\tools\run_inject_hook.ps1 -Records $Records -Mode calibrate
```

### A4.2 En el juego

1. Targeteá un monstruo (battle list o mapa).
2. Atacá **una vez** manualmente (clic o hotkey del juego).

### A4.3 Verificar logs

```powershell
Get-Content "$env:RAMONIA_RECORDS\inject_calibrate.log" -Tail 20
```

Deberías ver líneas `[calibrate]` con hex de buffers (`c001...`, `a1...`).

**Checkpoint A4:** log contiene al menos un paquete `c0` o `a1` capturado.

---

## AGENTE A5 — Hook inject + worker

### A5.1 Terminal 1 — Frida inject (permanente)

```powershell
cd C:\Ramonia\botramo
.\tools\run_inject_hook.ps1 -Records $env:RAMONIA_RECORDS -Mode inject
```

Debe quedar en `[ramonia-inject] ...` sin errores. **Primera vez:** si no calibraste en A4, hacé un ataque manual ahora.

Verificar estado:

```powershell
Get-Content "$env:RAMONIA_RECORDS\inject_hook_state.json"
```

Debe tener `"protocol": "0x..."` no null.

### A5.2 Terminal 2 — Worker auto ataque

```powershell
cd C:\Ramonia\botramo
.\.venv\Scripts\Activate.ps1
$env:RAMONIA_RECORDS = [System.Environment]::GetEnvironmentVariable("RAMONIA_RECORDS", "User")

python windows_inject_worker.py --records $env:RAMONIA_RECORDS --cooldown-ms 800
```

Salida esperada cerca de monstruos:

```
[#1] inject Dwarf cid=0x400232a8 bid=0x133d2225
[#2] inject ...
```

### A5.3 Verificar cola

```powershell
Get-Content "$env:RAMONIA_RECORDS\inject_pending.hex"
Get-Content "$env:RAMONIA_RECORDS\inject_queue.jsonl" -Tail 3
```

Ejemplo `inject_pending.hex`:

```
c00125223d1301
c00225223d1301
a1a832024040
```

**Checkpoint A5:** worker escribe hex; Frida loguea `inject` / `sent`.

---

## AGENTE A6 — Validación end-to-end

| # | Acción | Resultado esperado |
|---|--------|-------------------|
| 1 | Personaje idle cerca de monstruos | Worker elige target |
| 2 | Frida enganchado | Sin crash del cliente |
| 3 | Sin tocar mouse/teclado | Personaje **ataca solo** |
| 4 | Consola Frida | `[ramonia-inject] inject ...` |
| 5 | Juego | Combate iniciado / monstruo recibe hit |

### Test unitario de bytes (sin juego)

```powershell
cd C:\Ramonia\botramo
python -c "
from protocol_outbound import attack_sequence
cid, bid = 0x400232A8, 0x133D2225
for p in attack_sequence(creature_id=cid, battle_id=bid):
    print(p.hex)
"
```

Debe imprimir:

```
c00125223d1301
c00225223d1301
a1a832024040
```

**Checkpoint A6:** ataque automático visible en juego sin input humano.

---

## Protocolo de referencia (no modificar sin nuevo camslice)

Secuencia observada al atacar Dwarf:

| Paso | Hex | Significado |
|------|-----|-------------|
| 1 | `c00125223d1301` | battle_hover `bid=0x133D2225` |
| 2 | `c00225223d1301` | battle_target |
| 3 | `a1a832024040` | attack `cid=0x400232A8` |

- **`battle_id`** → paquetes `0xC0` (battle list)
- **`creature_id`** → paquete `0xA1` (id mapa, bytes 9–12 del `0x6B`)

RVAs (`tools/ramonia_hook_addrs.json`):

```json
{
  "pe_image_base": "0x400000",
  "rva": { "protocol_send": "0x19d740" }
}
```

Si actualizás `ramonia_gl.exe`, hay que **re-extraer RVAs** (IDA/Ghidra) y actualizar ese JSON.

---

## Troubleshooting

| Síntoma | Causa | Acción |
|---------|-------|--------|
| `sin creature_id` | Falta `0x6B`/`0x6C` en `.cam` | Acercate al monstruo; esperá appear |
| `live=False` | CAM apagado o `.cam` viejo | Activar CAM; mover personaje |
| Frida `Failed to attach` | Sin admin / AV bloqueando | PowerShell admin; excluir Frida |
| Probe sin `GAME ramonia_gl` | Exe distinto o no cargado | Verificar mismo `ramonia_gl.exe` del reverse |
| Hook no inyecta | Sin calibración | A4: ataque manual 1× |
| Bytes correctos, no pasa nada | RVA desactualizado | Re-calibrar RVAs del exe nuevo |
| Worker escribe, Frida callo | Terminal Frida cerrada | Reiniciar A5.1 |

### Comandos útiles

```powershell
# Diagnóstico proceso
cd C:\Ramonia\botramo
python -c "from win_game import format_discovery_report; print(format_discovery_report())"

# Un solo tick de ataque
python windows_inject_worker.py --records $env:RAMONIA_RECORDS --once

# Ver últimos comandos
Get-Content "$env:RAMONIA_RECORDS\inject_queue.jsonl" -Tail 5
```

---

## Archivos del repo (referencia rápida)

| Archivo | Rol |
|---------|-----|
| `macro/protocol_outbound.py` | Arma bytes `0xC0` / `0xA1` |
| `macro/inject_queue.py` | Escribe `inject_queue.jsonl` + `inject_pending.hex` |
| `macro/windows_inject_worker.py` | **Worker Windows** (sin UI Mac) |
| `macro/win_game.py` | Detecta PID `ramonia_gl.exe` |
| `macro/client_cam_creatures.py` | Parsea criaturas del `.cam` |
| `tools/frida_inject_hook.js` | Hook + poll inject |
| `tools/frida_calibrate.js` | Modo calibración |
| `tools/frida_probe.js` | Test attach |
| `tools/run_inject_hook.ps1` | Launcher Frida Windows |
| `tools/ramonia_hook_addrs.json` | RVAs del exe |

---

## Flujo dual Mac + Windows (opcional)

Podés seguir jugando en Mac y ejecutar hook en Windows **compartiendo `records/`**:

1. Sincronizá carpeta `records/` (Syncthing, OneDrive, red).
2. Mac: macro modo Inyectar escribe `inject_pending.hex`.
3. Windows: solo `run_inject_hook.ps1` leyendo la misma carpeta.

En Windows nativo también podés usar **solo** `windows_inject_worker.py` sin Mac.

---

## Checklist final (imprimible)

```
[ ] A0  Python venv + frida-tools + pytest OK
[ ] A1  RAMONIA_RECORDS configurado
[ ] A2  .cam crece + diagnose muestra cid=
[ ] A3  frida_probe → GAME ramonia_gl.exe
[ ] A4  inject_calibrate.log con c0/a1
[ ] A5  inject_hook_state.json con protocol
[ ] A5  worker imprime [#N] inject ...
[ ] A6  ataque automático visible en juego
```

---

## Orden de ejecución (una página)

```powershell
# === SETUP (una vez) ===
cd C:\Ramonia\botramo
python -m venv .venv
.\.venv\Scripts\pip install frida-tools pytest
[System.Environment]::SetEnvironmentVariable("RAMONIA_RECORDS", "$env:APPDATA\Ramonia\RamoniaSpring26\records", "User")

# === JUEGO: loguear + CAM ON ===

# === PROBE ===
cd C:\Ramonia\botramo
.\tools\frida_probe.ps1

# === CALIBRATE (Terminal 1) + 1 ataque manual ===
.\tools\run_inject_hook.ps1 -Mode calibrate

# === INJECT (Terminal 1) ===
.\tools\run_inject_hook.ps1 -Mode inject

# === WORKER (Terminal 2) ===
python windows_inject_worker.py --records $env:RAMONIA_RECORDS
```

---

*Generado para implementación multi-agente. Mac + Porting Kit: Frida bloqueado — ver `tools/MACOS_PORTING_KIT.md`.*
