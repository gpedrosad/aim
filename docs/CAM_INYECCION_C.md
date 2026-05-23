# Inyección vía C — Ramonia

Guía para atacar **por protocolo** sin macro de teclado/ratón.

## Tres sub-vías

| Sub-vía | Qué hacés | Dificultad |
|---------|-----------|------------|
| **C1 RAMO** | Descifrar `.lua` cifrados y parchear `client_cam` | Alta |
| **C2 Hook Wine** | Enganchar `send()` / `ProtocolGame::send` del `.exe` | Media-alta |
| **C3 Proxy XTEA** | MITM en el socket con claves de login | Muy alta |

Recomendación: **C2** primero (no hace falta descifrar RAMO).

---

## Lo que ya sabemos del ataque (camslice `atacando-dwarf`)

```
> c0 01 25 22 c4 1f 01     battle_hover  id 0x1fc42225
> c0 02 25 22 c4 1f 01     battle_target id 0x1fc42225
> a1 b4 e0 01 40           attack        id mapa 0x4001e0b4
```

**Importante:** id battle (`0xC0`) ≠ id criatura (`0xA1`). El id de ataque sale del `0x6B`/`0x6C` (13+ bytes):

```
6b ... b4 e0 01 40  →  id @ bytes 9-12
```

El macro construye estos paquetes en `protocol_outbound.py`.

---

## C1 — Descifrar RAMO

Archivos en `data/modules/*.lua` empiezan con `RAMO` (cifrados).

Header (24 bytes):

| Offset | Campo |
|--------|--------|
| 0 | `RAMO` |
| 12 | u32 tamaño plaintext |
| 16 | u32 tamaño ciphertext |
| 24+ | datos cifrados |

El `.exe` tiene el string `unable to decrypt file: %s` en `ResourceManager`.

### Cómo sacar la clave/algoritmo

1. Correr `ramonia_gl.exe` en Wine con debugger (`winedbg` / GDB).
2. Breakpoint cuando falle o cargue un `.lua` — en el momento del decrypt el plaintext está en memoria.
3. Volcar `clientcam.lua` descifrado → ver dónde escribe `.cam` y enganchar ahí.

Herramienta local:

```bash
cd macro
.venv/bin/python -c "from ramo_format import describe_ramo; print(describe_ramo('../data/modules/client_cam/clientcam.lua'))"
```

---

## C2 — Hook en Wine (recomendado)

> **macOS + Porting Kit:** Frida **no puede** enganchar ningún PID del stack Wine
> (`ramonia_gl.exe`, `wineskinlauncher`, `wineserver` → `unable to read from process memory`).
> Ver [`tools/MACOS_PORTING_KIT.md`](../tools/MACOS_PORTING_KIT.md).
> **Windows nativo:** seguir [`WINDOWS_PLAYBOOK_AUTO_ATAQUE.md`](WINDOWS_PLAYBOOK_AUTO_ATAQUE.md).

### Paso 1 — Encontrar PID y socket (Porting Kit)

Con el juego **logueado** en **Porting Kit** (Wineskin), los procesos relevantes son:

| Proceso | Rol |
|---------|-----|
| `ramonia_gl.exe` | **Enganchar Frida aquí** |
| `wineskinlauncher` | Launcher Porting Kit |
| `wineserver` | Wine interno — no usar para Frida |

**No** uses PIDs de Cursor, Python del macro ni procesos cuyo comando solo contenga `RamoniaSpring26` en la ruta del workspace.

```bash
cd macro
.venv/bin/python -c "from wine_game import format_discovery_report; print(format_discovery_report())"
```

Debe mostrar `PID Frida recomendado: <pid>` del `.exe`, no de Cursor.

Si la detección falla, pasá el PID manualmente:

```bash
# Ver PID del juego
ps ax | grep -i ramonia_gl

tools/run_inject_hook.sh "/Users/gonzalo/Downloads/RamoniaSpring26 2/records" calibrate 71237
# o: RAMONIA_PID=71237 tools/run_inject_hook.sh ...
```

Anotá también `IP:puerto` remoto de la conexión TCP.

### Paso 2 — Enganchar envío

Objetivo: cuando el macro decida atacar, llamar la **misma función** que usa el cliente para mandar paquetes (ya cifrados con XTEA).

Opciones:

| Herramienta | Dónde |
|-------------|--------|
| **Frida** | Script sobre `ramonia_gl.exe` en Wine — hook `ws2_32.send` o símbolo `ProtocolGame` |
| **winedbg** | Breakpoint en send, inyectar buffer armado |
| **DLL injection** | Solo Windows nativo; en Mac es Wine |

Frida (concepto):

```javascript
// hook send(fd, buf, len) — filtrar fd del juego
Interceptor.attach(Module.getExportByName("ws2_32.dll", "send"), {
  onEnter(args) { /* log / inject */ }
});
```

**No mandes raw TCP desde Python** al servidor: el tráfico va cifrado (XTEA). Tenés que inyectar **antes** del cifrado, **dentro** del proceso.

### Paso 3 — Macro → cola de paquetes

1. Macro lee `.cam`, elige dwarf, obtiene `creature_id` del `0x6B`/`0x6C`.
2. Escribe en `records/inject_queue.jsonl`:

```json
{"action":"attack","creature_id":1073811636,"battle_id":534872613}
```

3. El hook (Frida/DLL) lee la cola y llama al send interno del cliente con payloads de `protocol_outbound.attack_sequence()`.

---

## C3 — Proxy XTEA (solo si C2 falla)

1. Capturar login (RSA + XTEA keys).
2. Proxy local cliente ↔ servidor.
3. Insertar paquetes en el stream cifrado.

Mucho más trabajo; OTClient rota claves por sesión.

---

## Comandos útiles

```bash
# Armar secuencia de ataque desde Python
.venv/bin/python - <<'PY'
from protocol_outbound import attack_sequence
for p in attack_sequence(creature_id=0x4001e0b4, battle_id=0x1fc42225):
    print(p.hex)
PY

# Verificar bytes del camslice
.venv/bin/python - <<'PY'
from protocol_outbound import pack_attack_creature
print(pack_attack_creature(0x4001e0b4, chase=0x40).hex)  # comparar con a1b4e00140
PY
```

---

## Orden de implementación

1. ✅ `protocol_outbound.py` — armar bytes
2. ✅ `wine_game.py` — encontrar PID/socket
3. ✅ Parsear `creature_id` en tracker desde `0x6B`/`0x6C` (macro)
4. ✅ `inject_queue.jsonl` writer en macro (`inject_queue.py`, modo «Inyectar (.cam)»)
5. ✅ Script Frida `tools/frida_inject_hook.js` + `tools/run_inject_hook.sh`
6. ✅ Hook `Protocol::send` pre-XTEA (RVA `0x19d740` en `ramonia_gl.exe`) — requiere calibración 1×
7. ⬜ (Opcional) dump RAMO con debugger

### Modo inject en el macro

1. Activá grabación CAM en vivo (`.cam` en `records/`).
2. Elegí modo **Inyectar (.cam)** en auto ataque.
3. En otra terminal:

```bash
chmod +x tools/run_inject_hook.sh

# Hook + inyección (default)
tools/run_inject_hook.sh "/Users/gonzalo/Downloads/RamoniaSpring26 2/records"

# Solo calibrar offsets (atacá/targeteá 1 monstruo manualmente)
tools/run_inject_hook.sh "/Users/gonzalo/Downloads/RamoniaSpring26 2/records" calibrate
```

4. **Primera vez:** hacé un target/ataque manual en el juego (para que Frida capture `Protocol*` y el layout del buffer).
5. Con monstruos visibles y `creature_id` en `.cam`, el macro escribe `inject_pending.hex` → Frida llama a `Protocol::send` interno.

Archivos generados en `records/`:

| Archivo | Rol |
|---------|-----|
| `inject_queue.jsonl` | Historial de comandos (macro) |
| `inject_pending.hex` | Bytes a inyectar (macro → Frida) |
| `inject_hook_state.json` | Calibración (`Protocol*`, offsets) |
| `inject_calibrate.log` | Log modo calibrate |

RVAs del exe en `tools/ramonia_hook_addrs.json` (PE32, base `0x400000`).

Ejemplo Dwarf (tu `test1.cam`):

```
cid=0x400232A8  bid=0x133D2225
→ c00125223d1301 / c00225223d1301 / a1a832024040
```

---

## Índice

- [CAM_PROTOCOLO_GENERAL.md](CAM_PROTOCOLO_GENERAL.md)
- [CAM_PROTOCOLO_ESTADO.md](CAM_PROTOCOLO_ESTADO.md)
