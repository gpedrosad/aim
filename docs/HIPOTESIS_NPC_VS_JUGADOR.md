# Hipótesis: diferencias entre NPCs, criaturas y jugadores

Documento de investigación basado en análisis paralelo del código (`client_cam_creatures.py`, `client_cam_log.py`), documentación existente y datos históricos en `cam_history/` (22 mayo 2026).

**Objetivo:** separar qué está **confirmado** en el protocolo CAM de lo que son **hipótesis** pendientes de validar, con foco en NPCs vs jugadores humanos.

---

## Resumen ejecutivo

| Categoría | Discriminador principal | Estado |
|-----------|-------------------------|--------|
| **Jugador humano (otro player)** | Byte 7 = `0x61` + nombre ASCII válido | **Confirmado** |
| **Monstruo / criatura hostil** | Byte 7 = `0x62`, sin nombre en `0x6A` | **Confirmado** (parcial) |
| **NPC (shopkeeper, quest, etc.)** | Mismo byte `0x62` que monstruos | **Hipótesis** — no hay tipo propio |
| **Tu personaje** | Opcodes `0x6D` + `0xA0`, no `0x6A` | **Confirmado** |

El codebase **no usa la palabra "NPC"**. Todo lo que no es jugador (`0x61`) cae en la categoría genérica **criatura** (`0x62`).

---

## 1. Diferencias confirmadas (con evidencia)

### 1.1 Byte de tipo en aparición (`0x6A` / `0x6B`)

Layout común del payload de aparición:

| Offset | Campo | Jugador | Criatura (monstruo/NPC) |
|--------|-------|---------|-------------------------|
| 0 | Opcode | `0x6A` o `0x6B` | igual |
| 1–2 | X (u16 LE) | coordenada | igual |
| 3–4 | Y (u16 LE) | coordenada | igual |
| 5 | Z | piso | igual |
| 6 | stackpos | posición en tile | igual |
| **7** | **tipo entidad** | **`0x61`** | **`0x62`** |
| 8–10 | outfit / ids | presente, no parseado | presente, no parseado |
| ~11–50 | nombre (u16 len + ASCII) | casi siempre legible | a menudo ausente o ilegible |

Constante en código:

```python
PLAYER_KIND_BYTE = 0x61  # client_cam_creatures.py
```

Estadísticas en `test1.cam` (281 apariciones `0x6A`):

| Byte 7 | Significado | Cantidad |
|--------|-------------|----------|
| `0x62` | Monstruo / criatura | 238 |
| `0x61` | Jugador | 28 |
| Otros | Payloads atípicos | 15 |

### 1.2 Modelo interno (`MapCreature`)

```python
@dataclass
class MapCreature:
    name: str
    x, y, z, stack: int
    is_player: bool   # True solo si payload[7] == 0x61
    last_seen: float
```

- Clave del tracker: **nombre en minúsculas** (`by_name`), no id numérico.
- Jugador sin nombre parseable → placeholder `criatura#<stack>` → **no cuenta como jugador**.

### 1.3 Comportamiento del parser

| Condición | Resultado |
|-----------|-----------|
| `0x62` + sin nombre | `parse_creature_appear()` → `None` (descartado) |
| `0x61` + sin nombre | `criatura#N` (no emite evento `jugador`) |
| `0x61` + nombre válido | upsert en tracker, evento `kind: "jugador"` |
| `0x62` + nombre parseable | evento `kind: "criatura"` (puede ser ruido) |

### 1.4 Movimiento (`0x6C`)

| Aspecto | Jugador | Criatura/NPC |
|---------|---------|--------------|
| Forma corta (7 bytes) | Actualiza posición de player **ya conocido** (`is_player=True`) | **Ignorado** |
| Forma larga (`0x6C` + `0x6A` embebido) | Re-parsea aparición completa | Igual layout, pero sin tracking persistente |
| Evento en log | `"↻ Nombre @ (x,y,zN)"` | Preview hex o basura ASCII |

### 1.5 Filtros de visibilidad (solo jugadores)

Un jugador aparece en la ventana "Players" solo si:

1. `payload[7] == 0x61`
2. Nombre ASCII válido (no `criatura#N`)
3. Mismo piso Z ±1 respecto a tu posición (`0x6D`)
4. Distancia Manhattan ≤ 22 tiles (`VIEWPORT_PRUNE_TILES`)
5. Visto en los últimos 12 s (`LIVE_PLAYERS_MAX_AGE_SEC`)

Las criaturas **no pasan** por estos filtros.

### 1.6 Tu personaje vs otros jugadores

| Señal | Tu personaje | Otros jugadores |
|-------|--------------|-----------------|
| Posición | `0x6D` (self move) | `0x6A` / `0x6C` |
| Stats HP/mana/nivel | `0xA0` entrante | **No disponible** en `0x6A` |
| Persistencia | `stats-*.jsonl` | `events-*.jsonl` (`kind: "jugador"`) |
| Lista Players | **No aparece** (eres la referencia) | Sí, si cumple filtros |

### 1.7 Battle list (`0xC0` saliente)

- Registra **ids u32** sin nombre ni tipo.
- ~22× más frecuente que apariciones `0x6A` con nombre legible.
- **No distingue** jugador, monstruo ni NPC.
- Los ids de battle **no correlacionan** con datos de `0x6A` (documentado en `CAM_PROTOCOLO_JUGADORES.md`).

### 1.8 Datos históricos (`events-2026-05-22.jsonl`)

| `kind` | Cantidad | Interpretación |
|--------|----------|----------------|
| `jugador` | 2 243 | Otros players confirmados |
| `criatura` | 28 770 | No-jugadores (91% ruido de parseo) |
| `battle_sync` | 44 435 | Entidades sin clasificar |
| `texto` | 3 912 | Chat + diálogos NPC |
| `use_item` | 19 991 | Clicks (objetos y NPCs) |

Jugadores: 66 nombres únicos, coords x: 1204–1299, y: 1268–2560, z: 0–8.

---

## 2. Hipótesis (pendientes de confirmar)

### H1 — NPCs y monstruos comparten el mismo byte `0x62`

**Observación:** el protocolo solo distingue `0x61` (player) vs `0x62` (todo lo demás).

**Hipótesis:** los NPCs de ciudad (shopkeepers, quest givers) usan el mismo tipo `0x62` que los monstruos hostiles. No existe un tercer byte (p. ej. `0x63`) para NPCs amigables en los paquetes analizados.

**Evidencia a favor:**
- `Xodet` (NPC conocido de Tibia) aparece en blob `0x32` con el patrón `61 00 00 00 00 [id] [len] [nombre]`, pero **nunca** como `kind: "jugador"` ni `kind: "criatura"` en el log de eventos.
- Interacciones con Xodet solo aparecen como `use_item` (opcode `0x45`) o diálogos `texto` (opcode `0xAA`).

**Evidencia en contra / lagunas:**
- Los 15 payloads con byte 7 ≠ `0x61`/`0x62` podrían ser subtipos no explorados.
- No se ha capturado un `0x6A` de Xodet con nombre legible en el tail del `.cam`.

**Validación propuesta:** grabar sesión en depot de Thais, filtrar `0x6A` con byte 7 = `0x62` cerca de tiles de NPCs conocidos, comparar bytes 8–10 (outfit) con monstruos de hunt.

---

### H2 — Los NPCs con nombre sí llevan ASCII en `0x6A`, pero el macro no los distingue de monstruos nombrados

**Observación:** algunos eventos `criatura` tienen nombres plausibles (`Gengar_`), no solo basura.

**Hipótesis:** ciertos NPCs (summons, pets, criaturas especiales) envían nombre en el payload `0x62`, igual que algunos monstruos. El macro los trata todos como `kind: "criatura"` sin subclasificar.

**Evidencia a favor:**
- ~9% de eventos `criatura` (~2 572) tienen summary con texto "plausible".
- Nombres corruptos tipo `Brutusd`, `Rudy Hujd` sugieren **parseo cruzado** (bytes de monstruo interpretados como nombre de jugador).

**Validación propuesta:** cruce manual de summaries `criatura` con lista de NPCs del servidor vs nombres de monstruos del bestiary.

---

### H3 — Los NPCs se detectan mejor por interacción que por aparición en mapa

**Observación:** Xodet, diálogos de shop y frases tipo *"Hello. How may I help you…"* aparecen en `kind: "texto"`, no en `criatura`.

**Hipótesis:** para automatizar interacción con NPCs, los opcodes **`0xAA` (texto entrante)** y **`0x45` (use_item saliente/entrante)** son señales más fiables que `0x6A` con `0x62`.

**Evidencia a favor:**
- 7+ eventos `use_item` con summary `"Xodet"` en `events-2026-05-22.jsonl`.
- Diálogos de tienda tienen patrones estables (*"Would you like to buy"*, *"Good bye"*).

**Validación propuesta:** clasificador de `summary` en eventos `texto` por regex de shopkeeper vs chat PvP.

---

### H4 — El blob `0x32` contiene NPCs y jugadores con un subtipo distinto al byte 7 de `0x6A`

**Observación:** en blobs de mapa inicial aparecen nombres de jugadores **y** NPCs (`Xodet`, `Donnyz`, `Astorianczyk`) con patrón:

```
61 00 00 00 00  [id u32]  [len u16 LE]  [nombre ASCII]  [outfit/metadata]
```

**Hipótesis:** el prefijo `61 00 00 00 00` en el blob **no** es el mismo campo que `payload[7] = 0x61` en `0x6A`. Podría ser un marcador de "entidad con nombre" genérico que incluye NPCs.

**Evidencia a favor:**
- `Xodet` solo visible en `0x32`, nunca en tracker de `0x6A`.
- El macro **no parsea** `0x32` hoy → ciego a entidades que solo aparecen en bootstrap de mapa.

**Validación propuesta:** parser de sub-estructuras en `0x32`, correlacionar ids u32 del blob con ids de `0xC0` battle.

---

### H5 — Los bytes 8–10 (outfit/looktype) distinguen NPC de monstruo dentro de `0x62`

**Observación:** el macro **no parsea** bytes 8–10 en `0x6A`.

**Hipótesis:** el looktype/outfit en esos bytes sigue rangos distintos para NPCs estáticos vs monstruos móviles (p. ej. looktypes de citizen vs demon).

**Evidencia:** ninguna en el codebase actual — campo explícitamente marcado como "no usado".

**Validación propuesta:** dump hex de `0x6A`/`0x62` agrupado por:
- entidades en battle list agresivas,
- NPCs clickeados (`use_item`),
- spawns en zona de hunt.

Comparar bytes 8–16 entre grupos.

---

### H6 — El 91% de ruido en `kind: "criatura"` es falso positivo del scanner de nombres

**Observación:** top summaries de criatura: `&'`r` (2 793), `aa^a` (928), previews hex de `0x6C`.

**Hipótesis:** `_read_name()` aplica heurística sobre bytes 11–50 que encuentra secuencias ASCII válidas en payloads binarios de monstruos **sin nombre real**. No son criaturas identificadas, sino artefactos de parseo.

**Evidencia a favor:**
- Test explícito: monstruo sin nombre → `None` (correcto).
- En producción, muchos `0x62` **sí** generan evento `criatura` con basura → la heurística es demasiado permisiva en algunos offsets.

**Validación propuesta:** endurecer `_read_name()` para `0x62` (p. ej. exigir offset fijo 17–19 como en jugadores) y medir reducción de ruido vs pérdida de nombres reales.

---

### H7 — Algunos "jugadores" en blob `0x32` nunca emiten `0x6A` en el tail

**Observación:** nombres como `Donnyz`, `Vexis` aparecen en `0x32` pero pueden no llegar al tracker si no hay `0x6A` posterior en el tail del `.cam`.

**Hipótesis:** jugadores fuera del viewport o en otros pisos existen en estado del cliente (blob) pero no generan tráfico `0x6A` hasta entrar en rango — comportamiento distinto de NPCs estáticos que sí están en el mapa cargado.

**Implicación:** la lista "Players" subestima jugadores conocidos del shard si solo se lee tail en vivo.

---

### H8 — Battle ids mezclan monstruos agresivos y posiblemente otros jugadores

**Observación:** 940 ids únicos en `battle_sync`, rango `0x01b1031a` – `0x27102710`, sin campo de tipo.

**Hipótesis:** la battle list incluye monstruos en combate; en PvP podría incluir jugadores, pero **sin nombre** no hay forma de separarlos solo con `0xC0`.

**Validación propuesta:** sesión PvP grabada, correlacionar timestamps de `battle_sync` con apariciones `0x6A`/`0x61` en la misma ventana temporal y coords.

---

### H9 — Opcodes atípicos (byte 7 ∉ {0x61, 0x62}) son subtipos de entidad no documentados

**Observación:** 15 apariciones `0x6A` en `test1.cam` con byte 7 fuera del par conocido.

**Hipótesis:** summons especiales, items animados, efectos o variantes de protocolo Ramonia/OTClient usan otros valores (`0x63`, `0x60`, etc.).

**Validación propuesta:** inventario de todos los valores únicos de `payload[7]` en `.cam` completo + contexto hex de 32 bytes posteriores.

---

## 3. Tabla comparativa consolidada

| Dimensión | Jugador | Monstruo | NPC (hipótesis) | Tu personaje |
|-----------|---------|----------|-----------------|--------------|
| Byte 7 en `0x6A` | `0x61` | `0x62` | `0x62` (?) | N/A |
| Nombre en `0x6A` | Casi siempre | Raro / basura | ¿A veces? (H2) | N/A |
| Tracking movimiento | Sí (`0x6C`) | No | No | `0x6D` |
| Stats HP/mana | No | No | No | `0xA0` |
| Evento log principal | `jugador` | `criatura` (ruido) | `texto` / `use_item` (H3) | `stats`, `movimiento` |
| Battle list `0xC0` | ¿Posible en PvP? (H8) | Sí | ¿No atacable? | N/A |
| Blob `0x32` | Sí (no usado) | ¿Sí? | Sí (`Xodet`) (H4) | Sí |
| Ventana Players UI | Sí | No | No | No (referencia) |

---

## 4. Flujo de clasificación actual

```
Paquete entrante .cam
      │
      ├─ 0x6A / 0x6B ──► payload[7]?
      │                      │
      │                 0x61 ──► nombre válido? ──► kind: "jugador"
      │                      │
      │                 0x62 ──► nombre parseable? ──► kind: "criatura" (o descarte)
      │
      ├─ 0x6C ──► solo actualiza jugadores conocidos (is_player)
      │
      ├─ 0x6D ──► posición propia (referencia viewport)
      │
      ├─ 0xA0 ──► stats propios → stats-*.jsonl
      │
      ├─ 0xAA ──► kind: "texto" (chat + diálogo NPC)
      │
      ├─ 0x45 ──► kind: "use_item" (click NPC/objeto)
      │
      └─ 0xC0 (out) ──► kind: "battle_sync" (id sin tipo)
```

**Laguna principal:** no hay rama "NPC" — todo `0x62` es criatura genérica.

---

## 5. Implicaciones para el macro

1. **Detectar jugadores:** usar `kind == "jugador"` o `payload[7] == 0x61` en parseo raw. Es el canal más fiable.
2. **Detectar monstruos para combat:** battle list (`0xC0`) + panel Battle (captura de pantalla) — no confiar en `kind: "criatura"`.
3. **Detectar NPCs para trade/quest:** priorizar `texto` + `use_item`, no `0x6A`.
4. **Separar NPC de monstruo:** hoy **imposible** solo con CAM; requiere validar H4 (blob `0x32`) o H5 (outfit bytes).
5. **Persistencia:** el byte 7 **no se guarda** en JSONL — habría que enriquecer `CamEvent` si se necesita reclasificación offline.

---

## 6. Plan de validación sugerido

| Prioridad | Hipótesis | Experimento | Éxito si… |
|-----------|-----------|-------------|-----------|
| Alta | H1, H5 | Sesión en depot, hex dump `0x6A`/`0x62` junto a NPCs conocidos | Outfit bytes distintos entre NPC y rat |
| Alta | H3 | Regex sobre `texto` + `use_item` | Clasificar shopkeepers sin falsos positivos de chat |
| Media | H4 | Parser mínimo de sub-bloques `0x32` | `Xodet` y similares con id + coords |
| Media | H6 | Endurecer `_read_name()` para `0x62` | Ruido `criatura` baja >80% sin perder casos reales |
| Baja | H8 | Sesión PvP | Correlación battle id ↔ `0x61` |
| Baja | H9 | Scan global byte 7 | Catálogo de valores raros con contexto |

---

## 7. Archivos de referencia

| Archivo | Contenido |
|---------|-----------|
| `client_cam_creatures.py` | Parser `0x6A`/`0x6B`/`0x6C`, `MapCreature`, tracker |
| `client_cam_log.py` | Eventos `jugador` / `criatura`, scanner embebido |
| `docs/jugadores.md` | Metodología y estadísticas `test1.cam` |
| `docs/CAM_PROTOCOLO_JUGADORES.md` | Layout de paquetes de jugador |
| `docs/CAM_PROTOCOLO_ESTADO.md` | Qué está confirmado vs parcial |
| `cam_history/events-2026-05-22.jsonl` | 426k eventos, 2.2k jugadores, 28k criaturas |
| `s/test_client_cam_creatures.py` | Tests `0x61` vs `0x62` |

---

## 8. Conclusión

La distinción **jugador vs no-jugador** está bien fundamentada (`0x61` vs `0x62`). La distinción **NPC vs monstruo** dentro de `0x62` **no está resuelta** en este proyecto: ambos comparten tipo de protocolo, tracker y evento de log.

Las hipótesis más prometedoras para separar NPCs son:

1. **Canal indirecto** — diálogos (`0xAA`) y clicks (`0x45`) [H3].
2. **Blob de mapa** — entidades con nombre en `0x32` incluyendo shopkeepers [H4].
3. **Outfit bytes** — diferencia estructural no explorada en `0x6A` [H5].

Hasta validar esas vías, tratar `kind: "criatura"` como "entidad no-jugador con baja confianza", no como lista de monstruos ni de NPCs.

---

*Generado: 2026-05-22 · Fuentes: análisis paralelo de código, docs y `cam_history/`.*
