# Protocolo CAM — jugadores visibles en pantalla

Cómo el macro detecta **otros players** (y entidades battle) desde el archivo `.cam`, sin captura de pantalla.

Análisis basado en `test1.cam` (Ramonia / OTClient, mayo 2026).

## Resumen

| Pregunta | Respuesta |
|----------|-----------|
| ¿Identifica players por CAM? | **Sí**, si llegan paquetes entrantes **`0x6A`** con marcador de player |
| ¿Identifica solo con `0xC0`? | **No** — `0xC0` sub `03` da ids de battle list **sin nombre** |
| ¿Reemplaza al panel Battle? | **No** — Battle sigue siendo captura de pantalla para monstruos |
| ¿Dónde se ve? | Log CAM → sección **“Jugadores visibles (CAM)”** |

## Fuentes de datos

### 1. Entrante `0x6A` — aparición en mapa (principal)

Cuando el servidor envía una criatura/player al viewport, el cliente graba un paquete `< … 6a …`.

**Layout inferido** (cabecera fija; el resto es outfit/metadata):

| Offset | Tipo | Campo |
|--------|------|-------|
| 0 | u8 | Opcode `0x6A` |
| 1–2 | u16 LE | X |
| 3–4 | u16 LE | Y |
| 5 | u8 | Z (piso) |
| 6 | u8 | Stackpos en el tile |
| 7 | u8 | **Tipo:** `0x61` = **player**, `0x62` = criatura/monstruo |
| 8+ | … | Outfit, ids internos |
| ~11–50 | u16 + ASCII | **Nombre** (longitud u16 LE + string) |

Ejemplo real (nombre “Last Dance”):

```
6a d6 04 02 05 07 03 61 00 … 0a 00 4c 61 73 74 20 44 61 6e 63 65 …
         ↑x=1238  ↑y=1282 z=7      ↑0x61=player      ↑len=10 "Last Dance"
```

En `test1.cam` todos los nombres legibles con byte 7 = `0x61` son players (`Astorianczyk`, `Last Dance`, `Brutus`, etc.). Monstruos usan otros valores (p. ej. `0x62`) y a menudo no traen nombre ASCII en el mismo sitio.

### 2. Entrante `0x6B` — giro

Misma cabecera pos + stack; el tracker lo trata como aparición/actualización si hay nombre parseable.

### 3. Entrante `0x6C` — movimiento

**Forma corta (7 bytes):**

```
6c  [x u16]  [y u16]  [z u8]  [stack u8]
```

Actualiza posición de un player ya conocido (match por `stack` + flag player).

**Forma larga:** prefijo `0x6C` + **`0x6A` embebido** con la nueva posición y datos completos. El parser busca el byte `6A` dentro del payload y reutiliza `parse_creature_appear()`.

### 4. Saliente `0xC0` — battle list (sin nombres)

Burst típico al mover cámara o sincronizar battle:

```
>> c0 03 f5 04 5b 16
>> c0 01 5a 04 59 20 01
>> c0 02 5a 04 59 20 01
```

| Sub | Significado inferido | Bytes útiles |
|-----|----------------------|--------------|
| `0x01` | Hover battle | `c0 01 [id u32 LE] [flag?]` |
| `0x02` | Target battle | `c0 02 [id u32 LE] [flag?]` |
| `0x03` | Add/sync battle | `c0 03 [id u32 LE]` |
| `0x06` | Pre-hotkey | `c0 06 [slot] 00` — ver [UHR](CAM_PROTOCOLO_UHR.md) |
| `0x07` | Post-hotkey | `c0 07 [slot] 00` |

El **id u32** (bytes 2–5, little-endian) **no coincide** con ids vistos en `0x6A` en las capturas analizadas. Sirve para contar entidades en battle, no para resolver nombres.

## Criterio “visible en pantalla”

Implementado en `VisibleCreatureTracker` (`client_cam_creatures.py`):

1. Es **player** (`payload[7] == 0x61`).
2. Tiene **nombre** parseado (no `criatura#N`).
3. Mismo **piso Z** que tu última posición (`0x6D`).
4. Distancia **Manhattan** ≤ **22 tiles** desde tu posición.

Constante: `VIEWPORT_PRUNE_TILES = 22`.

Players fuera de ese radio o en otro piso siguen en memoria (`by_name`) pero no se listan como visibles.

## Salida en el log CAM

Sección añadida por `format_verbose()`:

```
Jugadores visibles (CAM): 3
  · Last Dance @ (1234,1275,z7)
  · Brutus @ (1238,1282,z7)
  · Norf @ (1265,1277,z7)
Battle sync (0xC0 sub 03): 68 paquetes, 66 ids únicos, target=0x224e0d10
Tu posición (0x6D): ~1230,1279,z7
```

Eventos en tiempo real:

```
[13:14:55] << jugador 0x6a: Last Dance @ (1234,1275,z7)
[13:14:56] << jugador 0x6a: ↻ Last Dance @ (1235,1275,z7)
```

## Caso real: ventana sin `0x6A`

En el tramo `2636588`–`2646153` de `test1.cam` (UHR + movimiento):

| Opcode | Cantidad | Efecto |
|--------|----------|--------|
| `0xC0` | 74 | Battle sync (ids only) |
| `0x6D` | 20 | Tu movimiento |
| `0x45` | 1 | Uso UHR |
| `0x6A` | **0** | **Sin nombres de players** |

Mensaje esperado:

```
Jugadores visibles (CAM): 0
  · [sin 0x6A en esta ventana; battle list reporta 66 ids via 0xC0]
```

**Conclusión:** muchos `0xC0` no implican lista de nombres; hace falta tráfico `0x6A` en esa ventana o antes (bootstrap del `.cam`).

## Implementación en código

| Componente | Archivo |
|------------|---------|
| Parser `0x6A` / `0x6C` / `0xC0` | `client_cam_creatures.py` |
| Integración log + eventos `jugador` | `client_cam_log.py` |
| Posición propia | `_parse_self_move()` ← `0x6D` |

API útil:

```python
from client_cam_creatures import VisibleCreatureTracker, parse_creature_appear

tracker = VisibleCreatureTracker()
tracker.ingest_packet("in", payload_bytes)
tracker.set_self_pos(x, y, z)
tracker.players()           # list[MapCreature] visibles ahora
tracker.format_players_section()  # líneas para UI
```

## CAM vs Battle (recordatorio)

| | CAM (`0x6A`) | Battle (pantalla) |
|--|--------------|-------------------|
| Players con nombre | Sí | No |
| Monstruos en lista | No | Sí |
| Permiso pantalla | No | Sí |
| Módulo | `client_cam_creatures.py` | `battle_retaliate.py` |

## Limitaciones y trabajo futuro

- **Sin `0x6A` en el tail del `.cam`:** lista vacía aunque el juego muestre players (datos aún no grabados en ese tramo).
- **Ids `0xC0` ≠ ids `0x6A`:** no se puede enlazar target battle con nombre todavía.
- **Desaparición:** no hay opcode de “remove creature” claramente parseado; players lejanos dejan de listarse por distancia, no por baja explícita.
- **Monstruos nombrados:** si byte 7 ≠ `0x61`, se registran como `criatura`, no como `jugador`.

## Dónde verlo en la app

- Botón **Jugadores** en la tarjeta “Log protocolo (.cam)” → ventana **Ramonia — Jugadores y posición** (actualización en vivo).
  - Arriba: **Tu personaje** — coordenadas `X, Y, zZ` desde `0x6D`, estado en vivo / CAM quieto.
  - Abajo: **Jugadores cerca** — otros players con nombre y distancia en tiles.
- **Log protocolo** (mismo panel): tail de eventos recientes (incluye bloque de posición + jugadores).
- **Eventos**: ventana verbose completa del protocolo.

## Actualización en vivo (ventana Jugadores)

Mayo 2026 — la ventana **Jugadores y posición** refresca más rápido que el poll general del CAM.

### Intervalos

| Contexto | Constante | Intervalo | Archivo |
|----------|-----------|-----------|---------|
| Ventana Jugadores abierta | `PLAYERS_LIVE_INTERVAL` | **0,25 s** | `macro_native.py` |
| Resto de la app (stats HP/mana) | `CAM_STATS_POLL_INTERVAL` | **1,0 s** | `macro_native.py` |

### Flujo

```
NSTimer (0,25 s)  →  playersLiveTick_
                         │
                         ├─ _refresh_cam_stats(force=True)   ← ignora throttle de 1 s
                         │       └─ CamHpWatcher.poll()
                         │              ├─ tail incremental si el .cam creció
                         │              └─ _sync_latest_position_from_file si NO creció
                         └─ _update_players_window()
                                └─ format_players_live(poll_interval=0.25)
```

Con la ventana Jugadores **cerrada**, `_cam_poll_interval()` vuelve a 1 s.

### Re-sincronización de posición (CAM quieto)

Antes, si el `.cam` dejaba de crecer pero ya había una posición en memoria, el macro **no** releía el tail del archivo → coordenadas viejas (p. ej. `z4` fantasma).

Ahora, en cada `poll()`:

1. Si el archivo **crece** → procesa líneas nuevas (`0x6D`, `0x6A`, …).
2. Si **no crece** → igual llama `_sync_latest_position_from_file()` y aplica `last_self_pos_from_cam_file()` con `resolve_self_pos_from_moves()` (filtra saltos de piso imposibles).

Esto no sustituye tráfico CAM en vivo: si Ramonia no graba al `.cam` hace 60 s, verás **“CAM quieto”** y **“(hace Ns)”** aunque el poll sea rápido.

### Señales en la ventana

| Texto | Significado |
|-------|-------------|
| `Actualizado: HH:MM:SS · poll ~0.25s` | Último redibujado de la ventana |
| `CAM vivo` | El `.cam` creció recientemente |
| `CAM quieto` | Sin bytes nuevos — posición/jugadores pueden estar desfasados |
| `CAM sin tráfico nuevo (Ns)` | Mismo criterio que `stale_seconds` |
| `Refrescar` | Fuerza un poll manual (`force=True`) |

### Código relacionado

| Pieza | Archivo |
|-------|---------|
| Timer + ventana UI | `macro_native.py` — `_start_players_live_timer`, `playersLiveTick_`, `_cam_poll_interval` |
| Poll + sync posición | `client_cam_hp.py` — `CamHpWatcher.poll`, `_sync_latest_position_from_file` |
| Texto de la ventana | `client_cam_log.py` — `format_players_live` |
| Posición coherente desde tail | `client_cam_log.py` — `last_self_pos_from_cam_lines` → `resolve_self_pos_from_moves` |
| Bloques Tu personaje / Jugadores cerca | `client_cam_creatures.py` — `format_self_pos_section`, `format_on_screen_live` |

## Referencias

- [Índice de documentación](README.md)
- [Referencia general CAM](CAM_PROTOCOLO_GENERAL.md)
- [Protocolo UHR / `0x45`](CAM_PROTOCOLO_UHR.md)
