# Frida + Porting Kit en macOS — bloqueo confirmado

## Qué probamos

Con Ramonia abierto en **Porting Kit**, `tools/frida_probe.sh` probó:

| PID   | Proceso            | Resultado                              |
|-------|--------------------|----------------------------------------|
| 71237 | `ramonia_gl.exe`   | `unable to read from process memory`   |
| 71043 | `wineskinlauncher` | idem                                   |
| 71064 | `wineserver`       | idem                                   |
| 71072/78 | `winedevice.exe`| idem                                   |

**Conclusión:** no es un PID mal elegido. macOS no deja a Frida leer memoria de **ningún** proceso del wrapper Wine de Porting Kit (ni siquiera el launcher nativo Mach-O).

La vía **C2 con Frida en Mac + Porting Kit no es viable** sin cambiar el entorno (permisos extremos, SIP, otra plataforma).

---

## Últimos intentos en Mac (opcional)

### A) Terminal.app + permisos

1. Abrí **Terminal.app** (no Cursor).
2. Ajustes del sistema → Privacidad → **Acceso total al disco** → activar Terminal.
3. Reiniciá el juego y corré:

```bash
cd ~/Downloads/RamoniaSpring26
tools/frida_probe.sh
```

### B) sudo (a veces desbloquea task_for_pid)

```bash
cd ~/Downloads/RamoniaSpring26/macro
sudo .venv/bin/frida -p 71043 -l ../tools/frida_probe.js -q
```

### C) Workaround lldb → Frida

Terminal A:

```bash
lldb -p 71237
(lldb) process attach --pid 71237
```

Terminal B (sin cerrar lldb):

```bash
cd ~/Downloads/RamoniaSpring26/macro
.venv/bin/frida -p 71237 -l ../tools/frida_probe.js -q
```

Si sigue fallando en los tres casos, descartá Frida en este Mac.

---

## Alternativas que sí funcionan para inyectar protocolo

### 1) Linux + Wine + Frida (recomendado si tenés VM)

Frida engancha procesos Wine en Linux con menos bloqueos que en macOS.

- Misma carpeta del juego (`RamoniaSpring26 2/`)
- Mismos scripts: `tools/run_inject_hook.sh`, macro modo **Inyectar (.cam)**
- El macro puede seguir en Mac leyendo `.cam`; Frida corre en la VM Linux

### 2) Windows nativo

`ramonia_gl.exe` directo → Frida PE32 sin capa Wine → hook `Protocol::send` (RVA en `tools/ramonia_hook_addrs.json`).

### 3) winedbg (experimental en Mac)

Debugger incluido en el Wine del wrapper:

```bash
# Ruta típica (ajustá el Untitled.app de tu /var/folders/.../T/)
WINEDBG="/var/folders/.../Untitled.app/Contents/SharedSupport/wine/bin/winedbg"
"$WINEDBG" --pid 71237
```

En winedbg: breakpoint en RVA `0x19d740` + base del módulo. Más manual que Frida; puede tener los mismos límites de permisos en Mac.

### 4) Seguir en Mac sin hook (ya disponible)

| Modo macro              | Qué hace                          |
|-------------------------|-----------------------------------|
| Auto ataque (.cam)      | Lee protocolo del `.cam`, simula teclas |
| **Inyectar (.cam)**     | Arma bytes + escribe cola; **requiere hook** (bloqueado en Mac) |

El macro ya construye los paquetes correctos (`protocol_outbound.py`, `inject_queue.jsonl`). Solo falta el hook dentro del cliente.

### 5) C1 RAMO / C3 proxy XTEA

Rutas más largas; ver `macro/docs/CAM_INYECCION_C.md`.

---

## Resumen

```
Mac + Porting Kit + Frida  →  bloqueado (confirmado)
Macro + .cam + cola inject →  listo
Hook pre-XTEA              →  necesitás Linux/Windows o permisos especiales en Mac
```

Próximo paso práctico: **VM Linux con Wine** o **PC Windows** para correr `run_inject_hook.sh` mientras el macro en Mac escribe `inject_pending.hex` en `records/` compartido (carpeta sincronizada o misma ruta en VM).
