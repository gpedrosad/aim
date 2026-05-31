# Bot Ramonia — macro + inject protocolo

Repo del macro `.cam` y pipeline de **auto ataque por protocolo** (Frida pre-XTEA).

## Windows (recomendado para inject)

1. Cloná este repo en el PC Windows.
2. Seguí **[WINDOWS_PLAYBOOK_AUTO_ATAQUE.md](WINDOWS_PLAYBOOK_AUTO_ATAQUE.md)** paso a paso.

```powershell
git clone https://github.com/gpedrosad/botramo.git
cd botramo
# Ver playbook → A0 Setup … A6 Validate
.\tools\frida_probe.ps1
```

## macOS

- UI nativa: `build_app.sh` → Macro Ramonia.app
- AIM standalone: `run_aim.command` o `build_aim_app.sh` → Ramonia AIM.app
- Auto ataque por `.cam` (teclado): funciona.
- **Inyectar (.cam) + Frida:** bloqueado en Porting Kit → ver `tools/MACOS_PORTING_KIT.md`

## Estructura

```
botramo/                 ← este repo (abrís acá en Cursor)
├── tools/               Frida + scripts inject
├── docs/                Protocolo CAM
├── windows_inject_worker.py
├── win_game.py
└── protocol_outbound.py
```

El juego (`ramonia_gl.exe` + `data/`) **no** va en el repo — lo instalás aparte en Windows.

## Windows — despliegue CAM + calibración (multi-agente)

Guía ultra detallada: **[WINDOWS_CAM_INJECT_AGENTES.md](../WINDOWS_CAM_INJECT_AGENTES.md)**  
App usuario: doble clic **`Ramonia Bot.bat`** → **Calibrar y atacar**.  
Auditoría agentes: `python windows_calibrate_check.py`
