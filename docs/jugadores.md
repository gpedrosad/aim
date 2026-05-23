# Identificación de jugadores desde el `.cam`

Cómo el macro detecta **otros players** en pantalla leyendo el archivo `.cam` (protocolo de red grabado por el cliente Ramonia / OTClient). **No usa captura de pantalla** para esto.

**Código:** `client_cam_creatures.py` (parser + estado) · `client_cam_log.py` (eventos en UI)  
**Datos de referencia:** `test1.cam` (`~/Downloads/RamoniaSpring26 2/records/`), `cam_history/events-*.jsonl` (mayo 2026)

---

## Metodología: cómo se observa e identifica

El macro **no interpreta píxeles** ni nombres en chat. Sigue esta cadena:

1. **Leer** el `.cam` en disco (tail incremental o bootstrap de las últimas líneas).
2. **Parsear** cada línea: dirección (`<` entrante / `>` saliente), timestamp, payload hex.
3. **Clasificar** por opcode (primer byte del payload).
4. **Para opcodes de criatura** (`0x6A`, `0x6B`, `0x6C`): extraer posición, byte de tipo y nombre.
5. **Marcar como jugador** solo si `payload[7] == 0x61` **y** el nombre ASCII es válido.
6. **Actualizar estado** en `VisibleCreatureTracker.by_name` (clave = nombre en minúsculas).
7. **Filtrar visibles** con tu posición (`0x6D`): mismo piso Z + distancia Manhattan ≤ 22.
8. **Emitir evento** `kind: "jugador"` al log solo si el nombre no es `criatura#N`.

```
Paquete entrante
      │
      ├─ opcode 0x6A / 0x6B ──► parse_creature_appear()
      │                              │
      │                              ├─ byte[7] == 0x61 ? ──no──► descartado o criatura#N
      │                              │         │
      │                              │        sí
      │                              │         ▼
      │                              │    _read_name() en bytes 11–50
      │                              │         │
      │                              │    nombre válido ?
      │                              │         │
      │                              └─────────┴──► upsert by_name
      │
      ├─ opcode 0x6C ──► mover player conocido (por stack + proximidad)
      │
      ├─ opcode 0x6D ──► set_self_pos() (referencia para filtro de distancia)
      │
      └─ opcode 0xC0 (saliente) ──► battle_ids (ids sin nombre, NO jugadores)
```

**Importante:** hay nombres de personajes también embebidos en paquetes **`0x32` (blob)** al conectar o sincronizar el mapa. Esos nombres **se ven en el hex del log**, pero **el macro no los usa hoy** para la lista de jugadores. La fuente oficial del tracker es **`0x6A` / `0x6B` / `0x6C`**.

---

## Resumen en una frase

Un jugador es **player** si llega un paquete entrante **`0x6A`** (o **`0x6B`**) con el **byte 7 = `0x61`**, se extrae un **nombre ASCII** del payload, y luego se filtra por **mismo piso Z** y **distancia ≤ 22 tiles** respecto a tu posición (`0x6D`).

| Pregunta | Respuesta |
|----------|-----------|
| ¿Se identifica solo con `0xC0` (battle list)? | **No** — trae ids numéricos, sin nombre |
| ¿Reemplaza al panel Battle? | **No** — Battle sigue siendo captura de pantalla para monstruos |
| ¿Dónde se ve en la app? | Log CAM → **“Jugadores visibles (CAM)”** · botón **Jugadores** (ventana en vivo ~0,25 s) |

---

## Flujo de datos

```
Línea .cam
  < timestamp hex…     (entrante, servidor → cliente)
  > timestamp hex…     (saliente, cliente → servidor)
        │
        ▼
parse_cam_payload()          ← client_cam_hp.py
        │
        ▼
VisibleCreatureTracker       ← client_cam_creatures.py
  · ingest_packet() por opcode
  · set_self_pos() con 0x6D
  · players() / players_on_screen_now()
        │
        ▼
CamEventLog                  ← client_cam_log.py
  · kind = "jugador"
  · summary = "Nombre @ (x,y,zN)"
        │
        ▼
UI: Log CAM · ventana Jugadores (~0,25 s) · cam_history/events-*.jsonl
```

Detalle del poll rápido y re-sync de posición: [CAM_PROTOCOLO_JUGADORES.md](CAM_PROTOCOLO_JUGADORES.md) § “Actualización en vivo”.

Al abrir o refrescar un `.cam`, el macro hace **bootstrap**: relee las últimas ~N líneas y reconstruye el estado con `resync_from_lines()`.

---

## Patrón principal: entrante `0x6A` (aparición en mapa)

Cuando el servidor envía una criatura al viewport, el cliente graba:

```
< 2637288 6ad604020507036100…0a004c6173742044616e6365…
```

### Layout inferido del payload

| Offset | Tipo | Campo | Criterio |
|--------|------|-------|----------|
| 0 | u8 | Opcode | **`0x6A`** = creature appear |
| 1–2 | u16 LE | X | Coordenada mapa |
| 3–4 | u16 LE | Y | Coordenada mapa |
| 5 | u8 | Z | Piso (0–15) |
| 6 | u8 | Stackpos | Posición en el tile |
| 7 | u8 | **Tipo de entidad** | **`0x61` = player** · `0x62` = monstruo/criatura |
| 8–10 | … | Outfit / ids internos | No usados para el nombre |
| ~11–50 | u16 LE + ASCII | **Nombre** | Longitud + string |

### Ejemplo real: “Last Dance”

```
6a  d6 04  02 05  07  03  61  00 …  0a 00  4c 61 73 74 20 44 61 6e 63 65  …
    └─ x=1238 └ y=1282  z  stk  ↑player     len=10  "Last Dance"
```

Decodificación:

- X = `0x04d6` → **1238**
- Y = `0x0502` → **1282**
- Z = **7**
- Byte 7 = **`0x61`** → es **jugador**
- Bytes `0a 00` → longitud **10**
- Siguientes 10 bytes → **`Last Dance`**

En `test1.cam`, todos los nombres legibles con byte 7 = `0x61` corresponden a players humanos (`Astorianczyk`, `Brutus`, `Norf`, `Rudy Huj`, etc.). Los monstruos suelen llevar **`0x62`** y a menudo no traen nombre ASCII en la misma zona del paquete.

### Estadísticas reales en `test1.cam` (281 apariciones `0x6A` entrantes)

| Byte 7 | Significado | Cantidad |
|--------|-------------|----------|
| `0x62` | Monstruo / criatura | 238 |
| `0x61` | **Player** | **28** |
| Otros | Payloads atípicos / parseo parcial | 15 |

De esas 28 apariciones con `0x61`, el parser extrae **27 nombres únicos** (p. ej. `Brutus`, `Hemoroiid`, `Izabuki`, `Rudy Huj`, `Astorianczyk` vía movimientos posteriores).

### Trafico típico en la misma sesión

Conteos del `.cam` completo (~18 000 líneas). El log CAM de la app puede mostrar menos si solo analiza el tail en memoria:

| Dirección | Opcode | Etiqueta log | Cantidad |
|-----------|--------|--------------|----------|
| `<<` | `0x6D` | movimiento (tu posición) | ~7483 |
| `>>` | `0xC0` | battle_sync | ~6371 |
| `<<` | `0x83` | mapa (texto servidor) | ~1641 |
| `>>` | `0x45` | use_item | ~534 |
| `<<` | `0x6A` | criatura (aparición) | ~281 |
| `<<` | `0x6C` | movimiento criatura | ~346 |
| `<<` | `0x6B` | criatura (giro) | ~122 |
| `<<` / `>>` | `0x32` | blob (mapa inicial) | ~20 |

Relación clave: hay **~22× más `0xC0` battle que `0x6A` con nombre**. Por eso la battle list sola no alimenta la lista de jugadores.

---

## Cómo se extrae el nombre (`_read_name`)

El parser **no asume un offset fijo** para el nombre: escanea los bytes **11–50** del payload buscando un candidato válido.

Para cada posición `index` en ese rango:

1. Lee **u16 LE** como longitud del nombre.
2. Acepta solo si **3 ≤ longitud ≤ 30** y cabe en el payload.
3. Los bytes del nombre deben ser **ASCII imprimible** (32–126).
4. Debe tener **al menos una letra**.
5. Al menos **70%** de los caracteres deben ser alfanuméricos o `_`, espacio, `'`, `-`, `^`.

Si byte 7 = `0x61` pero no hay nombre parseable, el registro queda como `criatura#<stack>` y **no se emite evento `jugador`** (solo players con nombre legible llegan al log).

Implementación: `parse_creature_appear()` en `client_cam_creatures.py`.

---

## Patrón observado pero NO usado: `0x32` (blob de mapa)

Al inicio de sesión o al cargar tiles, el cliente graba paquetes **`0x32`** enormes (varios KB) con datos de mapa, items y **nombres de personajes embebidos**.

Ejemplo del tráfico anotado (fragmento hex decodificado):

| Nombre visto | Contexto en hex | ¿Usado por macro? |
|--------------|-----------------|-------------------|
| Donnyz | `… 06 44 6f 6e 6e 79 7a …` | No |
| Zalo Reyes | `… 0a 00 5a 61 6c 6f 20 52 65 79 65 73 …` | No |
| Astorianczyk | `… 0c 00 41 73 74 6f 72 69 61 6e 63 7a 79 6b …` | No |
| Vexis | `… 05 00 56 65 78 69 73 …` | No |
| Rastafarid | `… 09 00 52 61 73 74 61 66 61 72 69 …` | No |
| Xodet | `… 05 00 58 6f 64 65 74 …` | No |

Patrón recurrente dentro del blob:

```
… 61 00 00 00 00  [ptr/id u32]  [len u16 LE]  [nombre ASCII]  [outfit/metadata] …
                  └─ offset ~9 desde sub-bloque de entidad
```

El macro etiqueta estos paquetes como `kind: "blob"` o `json` en el log verbose, pero **`VisibleCreatureTracker` no los ingiere**. Si solo hay `0x32` al conectar y aún no llegaron `0x6A` en el tail del archivo, la ventana Players puede estar vacía aunque el blob ya contenga nombres.

**Posible mejora futura:** parsear sub-estructuras de `0x32` para bootstrap de nombres antes del primer `0x6A` — hoy no está implementado.

---

## Patrón secundario: entrante `0x6B` (giro)

Misma cabecera que `0x6A` (posición + stack + byte 7 + nombre). El tracker lo trata igual: llama a `parse_creature_appear()` y actualiza `by_name`.

---

## Patrón de movimiento: entrante `0x6C`

### Forma corta (7 bytes)

```
6c  [x u16 LE]  [y u16 LE]  [z u8]  [stack u8]
```

Actualiza la posición de un player **ya conocido**, emparejando por **`stack`** + **`is_player`**. No trae nombre; reutiliza el nombre guardado en `by_name`.

En el log aparece con prefijo **`↻`** (actualización, no aparición nueva):

```
[13:14:56] << jugador 0x6a: ↻ Last Dance @ (1235,1275,z7)
```

### Forma larga

Prefijo `0x6C` + paquete **`0x6A` embebido** con posición y datos completos. El código busca el byte `6A` dentro del payload y reutiliza `parse_creature_appear()` sobre el tramo embebido.

### Heurística de emparejamiento en movimiento corto

Cuando llega `0x6C` de 7 bytes sin `0x6A` embebido, `_move_at()` busca el player conocido más probable:

| Prioridad | Condición | Score |
|-----------|-----------|-------|
| 1 | Misma casilla exacta (x, y, z) | actualiza stack |
| 2 | Mismo piso, distancia Manhattan 1–2 | score = distancia |
| 3 | Piso ±1, distancia ≤ 1 | score = 10 + distancia |
| 4 | Bonus | −0,25 si coincide `stack` |
| 5 | Fallback | si solo un player tiene ese `stack` → score 99 |

Si no hay candidato, el movimiento se ignora (no se inventa un nombre).

---

## Posición propia: entrante `0x6D`

Tu personaje se actualiza con movimiento entrante:

| Offset | Campo |
|--------|-------|
| 0 | `0x6D` |
| 1–2 | X (u16 LE) |
| 3–4 | Y (u16 LE) |
| 5 | Z |

Ejemplo en log: `pos ~1231,1278`.

Se usa para:

1. **`VisibleCreatureTracker.set_self_pos()`**
2. Filtrar jugadores al **mismo piso Z**
3. Filtrar jugadores a **distancia Manhattan ≤ 22 tiles**

Constante: `VIEWPORT_PRUNE_TILES = 22`.

Un player lejano sigue en `by_name` (memoria), pero **no aparece** en “Jugadores visibles (CAM)” hasta que vuelve al radio.

---

## Qué NO identifica jugadores: saliente `0xC0`

El cliente envía paquetes extendidos `0xC0` al sincronizar battle list, hover o target. El macro los parsea para **contar ids**, no para resolver nombres.

| Sub-opcode | Bytes típicos | Qué guarda el tracker |
|------------|---------------|------------------------|
| `0x01` | `c0 01 [id u32 LE] [flag?]` | Hover battle → añade id |
| `0x02` | `c0 02 [id u32 LE] [flag?]` | Target battle → `battle_target_id` |
| `0x03` | `c0 03 [id u32 LE]` | Add/sync battle → `battle_ids` |
| `0x06` / `0x07` | Hotkey pre/post | **No** afecta jugadores |

Ejemplo real (battle sync, sin nombres):

```
>> c0 03 f5 04 5b 16
>> c0 01 5a 04 59 20 01
>> c0 02 5a 04 59 20 01
```

El **id u32** (bytes 2–5, little-endian) **no coincide** con ids internos vistos en `0x6A` en las capturas analizadas. Por eso hoy **no se puede enlazar** “target en battle” → “nombre de player”.

---

## Criterio “visible en pantalla”

Implementado en `VisibleCreatureTracker.players()`:

```
ES jugador visible SI:
  1. payload[7] == 0x61          (marcador player)
  2. nombre parseado válido      (no "criatura#N")
  3. creature.z == self_pos.z    (mismo piso)
  4. |x - self_x| + |y - self_y| <= 22   (Manhattan)
```

Para la ventana **Players en vivo** (`players_on_screen_now()`), además:

- `last_seen` dentro de los últimos **90 s** (`ON_SCREEN_MAX_AGE_SEC`)

Orden en UI: distancia a ti → Y → X → nombre.

---

## Eventos en el log y en `cam_history`

Por cada cambio relevante, `client_cam_log.py` emite:

| Campo | Valor |
|-------|-------|
| `kind` | `"jugador"` |
| `direction` | `"in"` |
| `opcode` | `0x6A`, `0x6B` o `0x6C` |
| `summary` | `"Nombre @ (x,y,zN)"` o `"↻ Nombre @ …"` si es movimiento |

Ejemplo persistido en `events-2026-05-22.jsonl`:

```json
{
  "kind": "jugador",
  "opcode": 106,
  "opcode_hex": "0x6a",
  "direction": "in",
  "summary": "↻ Brutus @ (1237,1278,z6)"
}
```

### Nombres vistos en la captura `test1.cam`

**Desde `0x6A` (fuente del tracker):** 27 nombres únicos, p. ej. `Brutus`, `Hemoroiid`, `Izabuki`, `Rudy Huj`, `Erica`, `Bambi`, `Damian Ratajczak`, `Astorianczyk` (cuando aparece en viewport), `Norf`, `Tibuasula`, `See You`, etc.

**Desde `cam_history` (sesión live más larga):** los más frecuentes en eventos `jugador`:

| Eventos | Nombre |
|--------:|--------|
| 382 | Rudy Huj |
| 283 | Brutus |
| 248 | Izabuki |
| 106 | Erica |
| 94 | Astorianczyk |
| 84 | Norf |
| 67 | Lamine Yamalenko |
| 58 | Tibuasula |
| 44 | See You |

En esa sesión live: **~154** apariciones nuevas vs **~836** actualizaciones de posición (`↻`).

**Prefijo `↻`:** indica movimiento (`0x6C`) o re-aparición de un player ya conocido, no un nombre nuevo.

---

## Caso límite: muchos `0xC0`, cero `0x6A`

En tramos donde solo hay battle sync y movimiento propio (p. ej. uso de runa + caminar), puede haber decenas de `0xC0` sub `03` pero **ningún `0x6A`** en esa ventana del archivo.

| Opcode | Cantidad típica | Efecto |
|--------|-----------------|--------|
| `0xC0` | 74 | Battle sync (solo ids) |
| `0x6D` | 20 | Tu movimiento |
| `0x45` | 1 | Uso de item |
| `0x6A` | **0** | **Sin nombres de players** |

Mensaje esperado en el log:

```
Jugadores visibles (CAM): 0
  · [sin 0x6A en esta ventana; battle list reporta 66 ids via 0xC0]
Tu posición (0x6D): ~1230,1279,z7
Battle sync (0xC0 sub 03): 68 paquetes, 66 ids únicos, target=0x224e0d10
```

**Conclusión:** muchos paquetes battle **no implican** lista de nombres. Hace falta tráfico `0x6A` en ese tramo del `.cam`, o datos previos en bootstrap del mismo archivo.

---

## Diferencia con el panel Battle (captura de pantalla)

| | CAM (`0x6A`) | Battle (píxeles) |
|--|--------------|------------------|
| Players con nombre | Sí | No |
| Monstruos en lista | No | Sí |
| Permiso pantalla | No | Sí |
| Módulo | `client_cam_creatures.py` | `battle_retaliate.py` |

---

## API útil (para scripts o tests)

```python
from client_cam_creatures import VisibleCreatureTracker, parse_creature_appear

tracker = VisibleCreatureTracker()
tracker.ingest_packet("in", payload_bytes, now=time.time())
tracker.set_self_pos(x, y, z)

tracker.players()                    # visibles ahora (filtrados)
tracker.players_on_screen_now()      # + filtro de 90 s
tracker.format_players_section()     # líneas para Log CAM
tracker.format_on_screen_live()      # ventana Players
```

Tests: `s/test_client_cam_creatures.py`.

---

## Limitaciones conocidas

1. **Sin `0x6A` en el tail del `.cam`:** lista vacía aunque el juego muestre players (aún no grabados en ese tramo).
2. **Nombres en `0x32` ignorados:** el blob inicial puede traer `Zalo Reyes`, `Astorianczyk`, etc., pero no alimentan el tracker.
3. **Ids `0xC0` ≠ ids `0x6A`:** no se resuelve target battle → nombre.
4. **Desaparición:** no hay opcode de “remove creature” parseado; players lejanos dejan de listarse por distancia, no por baja explícita del mapa.
5. **Monstruos:** byte 7 = `0x62` → evento `criatura`, no `jugador`; muchos no tienen nombre ASCII en el paquete.
6. **Emparejamiento en `0x6C`:** si dos players comparten stack y están cerca, el movimiento puede asignarse al candidato con menor distancia Manhattan (heurística, no id de servidor).
7. **Solo lectura:** el macro no modifica el `.cam`; lee el archivo incrementalmente en disco.

---

## Referencias

- [CAM_PROTOCOLO_JUGADORES.md](CAM_PROTOCOLO_JUGADORES.md) — versión anterior del mismo tema
- [CAM_PROTOCOLO_GENERAL.md](CAM_PROTOCOLO_GENERAL.md) — formato `.cam` y opcodes
- [README.md](README.md) — índice de documentación
