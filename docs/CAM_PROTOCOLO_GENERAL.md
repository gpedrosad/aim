# Protocolo CAM — referencia general

Documento de referencia para archivos `.cam` de Ramonia / OTClient y su uso en el macro.

## Formato del archivo `.cam`

Cada línea es un paquete de protocolo grabado por el cliente:

```
< 2637288 6dd40400050402d404ff0404e803
> 2637309 c00309068e1f
```

| Parte | Significado |
|-------|-------------|
| `<` / `>` | Entrante (servidor → cliente) / Saliente (cliente → servidor) |
| Número | Timestamp interno del cliente (ms aprox.) |
| Hex | Payload del paquete (primer byte = opcode) |

El macro parsea el hex con `parse_cam_payload()` en `client_cam_hp.py`.

## Tabla de opcodes (implementados en el macro)

| Opcode | Dir | Etiqueta en log | Qué hace el macro |
|--------|-----|-----------------|-------------------|
| `0x1E` | ↔ | ping | Ignorado (ruido) |
| `0x32` | `>` | json | JSON saliente del cliente |
| `0x45` | `>` | use_item | Destino tile + firma del item |
| `0x6A` | `<` | criatura / **jugador** | Nombre + posición si byte 7 = `0x61` |
| `0x6B` | `<` | criatura | Giro de criatura |
| `0x6C` | `<` | criatura | Movimiento (7 bytes o paquete largo con `0x6A` embebido) |
| `0x6D` | `<` | movimiento | Posición del personaje (~x,y) |
| `0x83` | `<` | mapa | Descripción de tile / item usado |
| `0x84` | `<` | cap | Texto de capacidad |
| `0xA0` | `<` | stats | HP, mana, nivel (entrante) |
| `0xA0` | `>` | peticion | Cliente pide stats (saliente, ≤6 bytes) |
| `0xAA` | `<` | texto | Mensajes de chat |
| `0xB4` | `<` | servidor | Mensajes del servidor |
| `0xC0` | `>` | battle_sync / saliente | Extendido: hotkey o battle list |
| Otros | | paquete / hex | Vista previa hex si no hay texto ASCII |

Documentación detallada de jugadores: [CAM_PROTOCOLO_JUGADORES.md](CAM_PROTOCOLO_JUGADORES.md).  
Documentación de runas UHR: [CAM_PROTOCOLO_UHR.md](CAM_PROTOCOLO_UHR.md).

## Stats del personaje (`0xA0`) — **confirmado**

Paquete entrante típico (29+ bytes). Campos usados por el macro:

| Offset | Campo |
|--------|-------|
| 1–2 | HP actual (u16 LE) |
| 3–4 | HP máximo (u16 LE) |
| 5–6 | Capacidad |
| 7–10 | Experiencia (u32 LE) |
| 11–12 | Nivel |
| 13 | % al siguiente nivel |
| 14–15 | Mana actual (u16 LE) |
| 16–17 | Mana máximo (u16 LE) |
| 18 | Magic level (ML) |

- **Módulo:** `client_cam_hp.py`
- **Resync:** cada poll relee el último `0xA0` del archivo (hasta 32 MiB) — **no requiere tráfico nuevo**
- **UI:** etiqueta de mana / bloqueo de entrenamiento si no hay `0xA0`
- **Log:** `[HH:MM:SS] << stats 0xa0: HP 215/215, mana 167/215, nv 14`

Estado detallado: [CAM_PROTOCOLO_ESTADO.md](CAM_PROTOCOLO_ESTADO.md).

## Movimiento (`0x6D`) — **parcial**

Layout confirmado (14 bytes típico en Ramonia):

```
6d  [x u16 LE]  [y u16 LE]  [z u8]  [byte6]  [old x/y/z …]  [stack/speed u16]
```

Mínimo legible: 6 bytes (x, y, z).

- Actualiza **tu posición** en el tracker (filtro de distancia para jugadores).
- Solo se parsea si el paquete **empieza** en `0x6D` (no bytes embebidos en otros opcodes).
- Se filtran pasos implausibles (saltos de piso / teletransporte espurio).
- **Requiere tráfico nuevo** en el `.cam` para actualización en vivo; resync periódico desde archivo en poll.
- Log: `pos (1231,1279,z7)`

Ver limitaciones en [CAM_PROTOCOLO_ESTADO.md](CAM_PROTOCOLO_ESTADO.md).

## CAM vs panel Battle (captura de pantalla)

| Pregunta | CAM | Battle (pantalla) |
|----------|-----|-------------------|
| ¿Monstruos en lista Battle? | No (salvo inferir por `0xC0`) | Sí |
| ¿Nombres de otros players? | Sí, con `0x6A` | No |
| ¿HP/mana propios? | Sí (`0xA0`) | Opcional por OCR |
| ¿Requiere permiso pantalla? | No | Sí |
| ¿Funciona minimizado? | Sí (lee archivo) | Depende de la ventana |

**Ataque Battle** (`macro_native.py` + `battle_retaliate.py`) usa píxeles del panel Battle.  
**Jugadores visibles** usan protocolo (`client_cam_creatures.py`).

## Eventos en el log CAM

Tipos destacados (`kind`):

| kind | Ejemplo |
|------|---------|
| `stats` | `HP 215/215, mana 133/215, nv 14` |
| `movimiento` | `pos (1230,1279,z7)` |
| `jugador` | `Last Dance @ (1234,1275,z7)` |
| `use_item` | `use → (1235,1274,z7) · item 06010100` |
| `battle_sync` | `battle_target: id 0x224e0d10` |
| `saliente` | hex genérico de paquetes `0xC0` no clasificados |

Vista verbose (`format_verbose`): archivo CAM, opcodes frecuentes, **jugadores visibles**, eventos parseados, líneas raw.

## Historial persistido

Eventos relevantes se guardan en:

```
macro/cam_history/events-YYYY-MM-DD.jsonl
```

Cada línea JSON incluye: timestamp, opcode, direction, kind, summary, session_id, cam_path.

## Limitaciones conocidas

Ver [CAM_PROTOCOLO_ESTADO.md](CAM_PROTOCOLO_ESTADO.md) para el detalle actualizado.

1. **CAM en vivo:** posición y jugadores requieren que el `.cam` **crezca**; HP/mana no.
2. **Ventana temporal:** si en un tramo del `.cam` no hay `0x6A` con `0x61`, no habrá nombres de players.
3. **Piso:** jugadores a más de ±1 piso Z no aparecen en “visibles”.
4. **Distancia:** solo entidades a ≤22 tiles (Manhattan) de tu posición `0x6D`.
5. **Monstruos (`0x62`):** aparecen como `criatura` en el log, no en la lista de players.
6. **El macro no modifica el `.cam`:** solo lectura incremental del archivo en disco.
7. **Posición z:** el CAM puede emitir valores z espurios (4/6/7); el macro filtra heurísticamente.

## Pendiente / investigación

Ver [CAM_PROTOCOLO_ESTADO.md](CAM_PROTOCOLO_ESTADO.md).
