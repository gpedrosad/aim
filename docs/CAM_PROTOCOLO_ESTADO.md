# Protocolo CAM — qué está confirmado y qué no

Estado del parseo en el macro (mayo 2026), basado en `test1.cam` y sesiones reales.

## Confirmado (funciona bien)

### HP / mana / nivel (`0xA0` entrante)

| Aspecto | Estado |
|---------|--------|
| Parseo de HP, mana, nivel, exp, ML | **Confirmado** — layout de 29+ bytes |
| Resync desde archivo | **Confirmado** — escaneo hasta 32 MiB hacia atrás |
| UI del macro | **Confirmado** — se actualiza ~cada 1 s aunque el `.cam` no crezca |
| Keepalive en historial | **Confirmado** — snapshot periódico en `cam_history/stats-*.jsonl` |

El macro **no depende** de tráfico nuevo para mostrar HP/mana: relee el último `0xA0` válido del archivo en cada poll.

### Formato del archivo `.cam`

| Aspecto | Estado |
|---------|--------|
| Líneas `< ts hex` / `> ts hex` | **Confirmado** |
| Primer byte = opcode | **Confirmado** |
| Timestamp interno en ms | **Confirmado** (relativo al cliente) |

### Uso de items / runas (`0x45` saliente)

| Aspecto | Estado |
|---------|--------|
| Layout 18 bytes (destino x,y,z + firma item) | **Confirmado** en capturas |
| Hotkey pre/post `0xC0` 06/07 | **Confirmado** |

Ver [CAM_PROTOCOLO_UHR.md](CAM_PROTOCOLO_UHR.md).

### Battle sync (`0xC0` saliente)

| Aspecto | Estado |
|---------|--------|
| Sub `03` battle add, `01` hover, `02` target | **Confirmado** (ids u32) |
| Resolución id → nombre | **No** — ids no correlacionan con `0x6A` |

---

## Parcialmente confirmado (con limitaciones)

### Posición propia (`0x6D` entrante)

| Aspecto | Estado |
|---------|--------|
| Opcode y coords x,y (u16 LE) + z (u8) | **Confirmado** |
| Paquete típico **14 bytes** (no 6) | **Confirmado** en `test1.cam` |
| Actualización en vivo | **Parcial** — solo si el `.cam` **crece** con nuevos `0x6D` |
| Resync desde archivo | **Parcial** — escaneo amplio + filtro de pasos plausibles |
| Valores z alternantes (4/6/7) en el mismo xy | **No resuelto** — el CAM mezcla pisos; el macro filtra saltos imposibles |

**Comportamiento actual del macro:**

1. En **vivo** (archivo creciendo): aplica `0x6D` solo si el paquete empieza en `0x6D` y el paso es plausible (≤2 tiles, mismo piso o ±1 piso con 1 tile).
2. En **cada poll**: relee posición coherente del archivo (`last_self_pos_from_cam_file`), similar a stats. **~1 s** en la app general; **~0,25 s** con ventana Jugadores abierta (ver [CAM_PROTOCOLO_JUGADORES.md](CAM_PROTOCOLO_JUGADORES.md) § “Actualización en vivo”).
3. Si el `.cam` **no crece**, igual re-sincroniza posición desde el tail (no solo cuando `self_pos` es `None`).
4. **No** parsea `0x6D` embebido dentro de `0xA0`, `0x6A`, etc.

**Requisito operativo:** grabación CAM **en vivo** (no replay). Si `Live: no` y `stale_seconds` alto, la posición puede quedar desactualizada hasta que vuelvas a moverte y el `.cam` registre `0x6D`.

### Jugadores visibles (`0x6A` byte 7 = `0x61`)

| Aspecto | Estado |
|---------|--------|
| Identificación player vs monstruo (`0x61` vs `0x62`) | **Confirmado** |
| Nombre ASCII en offset ~19 | **Confirmado** (con heurísticas) |
| Movimiento `0x6C` corto (7 bytes) | **Parcial** — solo actualiza players ya conocidos |
| `0x6C` + `0x6A` embebido | **Confirmado** — crea/actualiza player si byte 7 = `0x61` |
| Lista “En pantalla ahora” | **Parcial** — requiere `0x6A`/`0x6C` **recientes** (≤12 s) |

**Por qué puede mostrar 0 players:**

1. El tail del `.cam` solo trae monstruos (`0x62`) — normal en zona de hunt.
2. Nadie entró al viewport recientemente (sin `0x6A` player nuevo).
3. `self_pos` en piso distinto — filtro ±1 piso; si la posición propia es incorrecta, se ocultan players.
4. CAM sin tráfico nuevo — nombres viejos expiran por `last_seen`.

### Criaturas / monstruos (`0x6A` byte 7 = `0x62`, `0x6C`)

| Aspecto | Estado |
|---------|--------|
| Aparición en log como `criatura` | **Confirmado** |
| Tracking en “Jugadores” | **No aplica** — solo players |

---

## No confirmado / investigación abierta

| Tema | Notas |
|------|-------|
| Significado exacto de bytes 6–13 del `0x6D` de 14 bytes | Posición vieja + stack/speed inferidos, no verificados en cliente |
| Por qué el CAM alterna z=4, z=6, z=7 en la misma zona xy | Puede ser ruido de protocolo, no posición real |
| Correlación `0xC0` entity id ↔ `0x6A` | No encontrada en capturas |
| Opcode de desaparición de criatura del mapa | Desconocido |
| Texto de item en `0x83` (IHR/UHR) | Parcial — aparece en texto, no siempre parseado |
| `0x6D` embebido en paquetes compuestos que **no** empiezan en `0x6D` | Ignorado a propósito (evita falsos positivos) |

---

## Señales en el Log general

| Mensaje | Significado |
|---------|-------------|
| `Live: no · stale_seconds=N` | El `.cam` no creció hace N segundos |
| `CAM sin tráfico nuevo` | Stats pueden estar desactualizados respecto al juego; posición y players **sí** dependen de tráfico nuevo |
| `0xA0 OK · paquetes: 1` | Solo se procesó 1 stats en sesión — normal si el archivo no crece |
| `Tu posición: … (hace Ns)` | Último `0x6D` aceptado hace N segundos |
| `Esperando 0x6A entrantes` | Sin players recientes en el tracker |

---

## Requisitos para tracking en vivo

1. **CAM activo** en el cliente Ramonia (modo grabación, no replay).
2. **Archivo `.cam` creciendo** — comprobar que `Offset actual` sube en Stats .cam.
3. **Movimiento** — para posición: caminar genera `0x6D`; quieto = posición envejece.
4. **Players cerca** — otro jugador debe aparecer en mapa (`0x6A` con `0x61`) o moverse (`0x6C`).

---

## Debug en vivo (posición / CAM)

### Modo verbose de posición

**Siempre activo** por defecto: cada movimiento aceptado, rechazado o resync se escribe en `macro/debug.log`.

Para silenciarlo: `CAM_DEBUG_POS=0` al arrancar el macro.

En otra terminal:

```bash
tail -f /Users/gonzalo/Downloads/RamoniaSpring26/macro/debug.log | rg 'cam pos|cam grow|cam status'
```

| Línea en debug.log | Significado |
|--------------------|-------------|
| `cam grow … bytes=N lines=M` | El `.cam` creció; se leyeron N bytes |
| `cam pos ok (x,y,zZ) prev=…` | Movimiento `0x6D` aceptado |
| `cam pos skip … same_tile z_jump` | Paquete con piso espurio (mismo xy, z distinto) |
| `cam pos skip … far_jump` | Salto demasiado grande |
| `cam pos sync file …` | Posición restaurada desde escaneo del archivo (CAM quieto) |
| `cam pos after grow pos=…` | Posición tras leer bytes nuevos |

### Checklist rápido en la UI

1. **Tarjeta Stats** — línea `Posición: … · en vivo` (debe decir *en vivo* al caminar).
2. **Log general** (menú o botón) — `Live: si`, `Offset actual` subiendo, `stale_seconds` bajo.
3. **Log protocolo** — buscar `movimiento 0x6d: pos (x,y,zZ)`.
4. **Stats .cam** (reporte técnico) — confirma archivo y offset.

### Terminal: ¿el `.cam` crece?

```bash
watch -n 1 'ls -la "/Users/gonzalo/Downloads/RamoniaSpring26 2/records/"*.cam | tail -3'
```

Si el tamaño no cambia al caminar, el cliente no está grabando CAM en vivo.

### Terminal: ¿llegan `0x6D`?

```bash
tail -f "/Users/gonzalo/Downloads/RamoniaSpring26 2/records/test1.cam" | rg '^<.*6d'
```

Deberías ver líneas `< … 6d…` cada vez que te movés.

### Estudio CAM (aislar un paseo)

1. En el macro: **Grabar** (estudio CAM) → caminá 3–4 tiles → **Parar**.
2. Revisá `macro/cam_history/studies/*.json` y el `.camslice` asociado.
3. Compará con el log del estudio.

---

## Índice

- [CAM_PROTOCOLO_GENERAL.md](CAM_PROTOCOLO_GENERAL.md) — referencia de opcodes
- [CAM_PROTOCOLO_JUGADORES.md](CAM_PROTOCOLO_JUGADORES.md) — detalle jugadores
- [CAM_PROTOCOLO_UHR.md](CAM_PROTOCOLO_UHR.md) — runas
- [README.md](README.md) — índice general
