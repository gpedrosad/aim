# Cómo identificar cada cosa en el CAM

Guía rápida para leer `.cam`, logs del macro y `debug.log` sin adivinar.

**Herramientas:**

```bash
cd macro
# Decodificar una línea al instante
.venv/bin/python cam_decode_line.py '< 2637288 6dd40400050402d404ff0404e803'
.venv/bin/python cam_decode_line.py --tail 5   # últimas 5 líneas del .cam activo

# Analizar pasos horizontales en un estudio (.camslice o .json)
.venv/bin/python cam_study_walks.py cam_history/studies/20260522-170051_de-nuevo-caminando.camslice
.venv/bin/python cam_study_walks.py cam_history/studies/20260522-170051_de-nuevo-caminando.json --z 7
```

En el macro, el botón **3→3←** (tarjeta Log protocolo) repite la caminata del estudio mientras mantenés el mouse apretado. Ver [§9 Botón caminar 3→3←](#9-botón-caminar-33).

---

## 1. Formato de una línea `.cam`

```
< 2637288 6dd40400050402d404ff0404e803
│    │     └── payload en hex (primer par = opcode)
│    └── timestamp interno del cliente (ms)
└── < entrante (servidor→vos)   |   > saliente (vos→servidor)
```

**Regla de oro:** el **primer byte del hex** (dos caracteres) es el **opcode**.

---

## 2. Tabla de opcodes (primer byte)

| Hex | Dir | Qué es | Cómo reconocerlo | Macro lo usa para |
|-----|-----|--------|------------------|-------------------|
| `6d` | `<` | **Tu movimiento** | Línea empieza `< … 6d` · 14 bytes típico | Posición en pantalla |
| `a0` | `<` | **Stats** HP/mana/nv | `< … a0` + ~29 bytes | Barra mana/HP |
| `a0` | `>` | Pedido de stats | `> … a0` corto (≤6 bytes) | Log petición |
| `6a` | `<` | Criatura **aparece** | byte 7 = `61` player, `62` monstruo | Lista jugadores |
| `6b` | `<` | Criatura **gira** | igual layout que 6a | Log criatura |
| `6c` | `<` | Criatura **se mueve** | 7 bytes o largo con 6a embebido | Actualizar player |
| `45` | `>` | **Usar item/runa** | 18 bytes, destino x,y,z al final | Log use_item |
| `c0` | `>` | Battle / hotkey | `c0 06`/`07` hotkey · `03` battle | Battle sync |
| `83` | `<` | Mapa / texto item | a menudo ASCII legible | Log mapa |
| `1e` | `<`/`>` | Ping | 2 bytes | Ignorado |
| `32` | `>` | JSON cliente | `{` visible en hex | Log json |

---

## 3. Decodificar a mano (los más importantes)

### Tu posición — `0x6D` (14 bytes)

```
6d  c7 04  fb 04  07  ??  c7 04  fc 04  07  e8 03
│   └──x──  └──y──  z       └── pos anterior ──┘
│   1223    1275    7
└── opcode
```

- Bytes **1-2** = X (u16 little endian): `c7 04` → 0x04c7 = **1223**
- Bytes **3-4** = Y: `fb 04` → **1275**
- Byte **5** = Z: **7**
- Bytes **7-11** = posición **destino** (mismo layout)
- Bytes **12-13** = stack/velocidad (u16 LE; suele ser `e803` = 1000 en líneas sueltas)

**No hay hex fijo por dirección** — el valor cambia con la coordenada. Detectar dirección decodificando origen y destino:

| Dirección | Condición |
|-----------|-----------|
| Derecha (ESTE) | `dest.x = orig.x + 1`, misma Y, misma Z |
| Izquierda (OESTE) | `dest.x = orig.x - 1`, misma Y, misma Z |
| Abajo (SUR) | `dest.y = orig.y + 1` |
| Arriba (NORTE) | `dest.y = orig.y - 1` |

**Dos formas en el `.cam`:**

| Forma | Tamaño | Ejemplo final bytes | Cuándo |
|-------|--------|---------------------|--------|
| Línea suelta | 14 bytes | `… e8 03` | Movimiento limpio |
| Embebido en mapa | 14 B dentro de 0x83 | `… 14 01` / `… 93 01` | Paquete grande de mapa |

**Ruido frecuente:** líneas sueltas `0x6D` en **z4** (u otros pisos viejos) con coords que no coinciden con tu posición actual — resync del archivo, **ignorar** si el macro muestra otro piso.

### Ejemplo real — estudio `20260522-170051` (3→ + 3←)

Plano Y=1281, Z=7 — confirmado encadenado (vuelve al tile inicial):

```
1227,1281,z7 → 1228 → 1229 → 1230 → 1229 → 1228 → 1227
```

Hex de cada paso (embebidos en paquetes de mapa):

```
6dcb0401050701cc040105079301   → derecha
6dcc0401050702cd040105079301   → derecha
6dcd0401050702ce040105079301   → derecha
6dce0401050702cd040105079301   ← izquierda
6dcd0401050702cc040105079301   ← izquierda
6dcc0401050702cb040105079301   ← izquierda
```

Intervalo típico entre pasos: **~465–582 ms** (ritmo normal de caminar).

Regla para el bot:

```python
if opcode == 0x6D and len(payload) >= 12:
    orig = decode_tile(payload, 1)
    dest = decode_tile(payload, 7)
    if dest.x == orig.x + 1 and dest.y == orig.y and dest.z == orig.z:
        # paso a la derecha
```

### Jugador vs monstruo — `0x6A`

Mirá el **byte 7** del payload (octavo byte = chars 14-15 del hex):

| Byte 7 | Significado |
|--------|-------------|
| `61` | **Player** — debería haber nombre ASCII |
| `62` | **Monstruo** — no aparece en “Jugadores” |
| `63` | NPC |

Ejemplo player:
```
6a d1 04 fd 04 06 02 61 00 … 09 00 57 69 7a 61 72 64 …
         x    y   z stk ^^              ^^ long=9  "Wizard…"
```

### Stats — `0xA0`

```
a0  dc 00  dc 00  …  mana …  nv …
    HP    HPmax
```

El macro lee offsets fijos (ver `CAM_PROTOCOLO_GENERAL.md`).

### Usar runa — `0x45` (18 bytes)

Bytes **9-10** = destino X, **11-12** = Y, **17** = Z.  
Si destino = tu posición → auto-cura.

---

## 4. Log protocolo (UI del macro)

Formato de cada evento:

```
[16:07:18] << movimiento 0x6d: pos (1231,1279,z7)
[16:07:18] << jugador 0x6a: Wizard Knight @ (1230,1274,z7)
[16:07:18] << criatura 0x6a: 31 bytes · hex 6a d1 04 …
[16:07:18] << stats 0xa0: HP 220/220, mana 60/245, nv 15
[16:07:18] >> use_item 0x45: use → (1234,1279,z7) · item 05010100
```

| Prefijo `kind` | Qué identifica |
|----------------|----------------|
| `movimiento` | Tu posición (0x6D) |
| `jugador` | Otro player (0x6A/0x6C + nombre) |
| `criatura` | Monstruo/NPC (0x62 u otro) |
| `stats` | HP/mana |
| `use_item` | Runa/item usado |
| `battle_sync` | Battle list (0xC0) |
| `mapa` | Tile/texto (0x83) |

`<<` = entrante · `>>` = saliente

---

## 5. debug.log (siempre activo para posición)

```bash
tail -f macro/debug.log | rg 'cam pos|cam grow|cam status'
```

| Línea | Identifica |
|-------|------------|
| `cam grow file=test1.cam bytes=…` | Archivo creció (CAM vivo) |
| `cam status live=1 stale=…` | Estado poll ~1 s (general) o ~0,25 s (ventana Jugadores abierta) |
| `cam pos ok (x,y,zZ) prev=…` | Movimiento **aceptado** |
| `cam pos skip … z_jump` | 0x6D **rechazado** (piso raro) |
| `cam pos skip … far_jump` | 0x6D **rechazado** (salto lejos) |
| `cam pos sync file …` | Posición releída del tail aunque el .cam no crezca |

---

## 6. Pantalla principal del macro

| UI | Identifica |
|----|------------|
| `HP … · Mana …` | Último 0xA0 (confirmado) |
| `Posición: x,y,zZ · en vivo` | Último 0x6D aceptado (<2 s) |
| `Posición: … hace Ns` | Sin movimiento reciente |
| Mensaje bajo stats | `0xA0 OK` / `CAM sin tráfico nuevo` |
| Log protocolo (abajo) | Stream de eventos parseados |
| Botón **Jugadores** | Ventana posición + players cerca; poll ~0,25 s — ver [CAM_PROTOCOLO_JUGADORES.md](CAM_PROTOCOLO_JUGADORES.md) |

---

## 7. Cómo ayudar a identificar lo desconocido

Cuando veas algo que no entendés:

1. **Copiá la línea raw** del log protocolo o del `.cam`.
2. **Decodificá:**
   ```bash
   .venv/bin/python cam_decode_line.py 'PEGAR LINEA AQUI'
   ```
3. **Anotá:** opcode, byte 7 (si 6a), coords, si el macro generó evento.
4. **Estudio CAM:** Grabar → hacer **solo esa acción** → Parar → comparar `.camslice`.
5. **Compartí** en un issue/chat: línea hex + qué hiciste en el juego + salida de `cam_decode_line.py`.

### Preguntas que responden cada prueba

| Acción en juego | Qué deberías ver |
|-----------------|------------------|
| Caminar 1 tile | `< … 6d` + `cam pos ok` + UI “en vivo” |
| Parado | Sin nuevos `6d`; posición envejece |
| Otro player entra | `< … 6a … 61` + evento `jugador` |
| Monstruo aparece | `< … 6a … 62` + evento `criatura` |
| Usar runa | `> … 45` + `use_item` |
| Curarse / gastar mana | `< … a0` con HP/mana distinto |

---

## 8. Historial persistido

| Archivo | Contiene |
|---------|----------|
| `cam_history/events-*.jsonl` | Eventos parseados (kind, summary, opcode) |
| `cam_history/stats-*.jsonl` | Snapshots HP/mana |
| `cam_history/studies/*.camslice` | Recorte raw de un experimento |
| `cam_study_walks.py` | Lista pasos →/← encadenados en un estudio |

Cada línea JSON en `events` tiene `"kind"` y `"summary"` — mismo vocabulario que el log UI.

Analizar un estudio de caminata:

```bash
.venv/bin/python cam_study_walks.py cam_history/studies/MI-ESTUDIO.camslice
.venv/bin/python cam_study_walks.py cam_history/studies/MI-ESTUDIO.json --z 7
```

---

## 9. Botón caminar 3→3←

Automatiza la secuencia del estudio `20260522-170051`: **3 pasos a la derecha + 3 a la izquierda**, en bucle, usando **flechas** al cliente Ramonia.

### Dónde está

Tarjeta **Log protocolo (.cam)** → botón **3→3←** (esquina izquierda de la fila de controles).

### Cómo usarlo

1. **Accesibilidad** activa para Ramonia.app (Privacidad → Accesibilidad).
2. **Ventana del juego** elegida en la lista (ej. `wine64 - Ramonia - …`).
3. **CAM en vivo** (`0xA0 OK`, posición actualizándose).
4. **Movimiento con flechas** en el cliente (no WASD).
5. **Apretá y mantené el botón del mouse** en **3→3←** (aunque el juego pase al frente).
6. **Soltá el mouse** en cualquier lugar para parar (no hace falta soltar sobre el botón del macro).

### Qué hace por dentro

| Paso | Acción |
|------|--------|
| Mouse down | Activa Wine/Ramonia **sin minimizar** el macro, monitor global de mouse up |
| Por cada tile | `press_arrow` → espera confirmación `0x6D` en `.cam` (máx. 280 ms) |
| Entre pasos | Piso mínimo **300 ms** por paso (`cam_walk.py`: `HOLD_MIN_STEP_S`) |
| Bucle | Repite 3→+3← mientras el mouse sigue apretado |
| Mouse up | Para antes del siguiente paso |

Patrón fijo (no depende de coords actuales):

```
→ → → ← ← ←  (repetir)
```

### Velocidad

Basado en el estudio manual (~549 ms/paso). El botón usa **~300 ms/paso** (~1,8 s por vuelta de 6 pasos). Ajuste en `macro/cam_walk.py`:

```python
HOLD_CONFIRM_TIMEOUT_S = 0.28  # cuánto esperar confirmación CAM
HOLD_MIN_STEP_S = 0.30       # duración mínima de cada paso
```

Si va demasiado rápido y el juego se salta tiles, subí `HOLD_MIN_STEP_S` (ej. `0.38`). Si sigue lento, bajalo con cuidado (mínimo recomendado ~0.28).

### debug.log

```bash
tail -f macro/debug.log | rg 'cam walk'
```

| Línea | Significado |
|-------|-------------|
| `cam walk hold start` | Empezaste a apretar |
| `cam walk key right` / `left` | Flecha enviada |
| `cam walk loop=1 steps=6/6` | Completó una vuelta |
| `cam walk hold release loops=N` | Soltaste el mouse |
| `cam walk hold stop` | Hilo terminado |

### Problemas conocidos (ya resueltos)

- **No se movía al apretar:** al devolver foco al juego, macOS soltaba el botón al instante. Fix: no minimizar macro + monitor global de mouse up + ignorar mouseUp espurio del botón.
- **Muy lento:** esperaba hasta 900 ms por paso si CAM no confirmaba. Fix: confirmación corta + piso mínimo por paso (sin sleep extra).

### Archivos

| Archivo | Rol |
|---------|-----|
| `cam_walk.py` | Secuencia, tiempos, patrón `STUDY_WALK_3R3L` |
| `input_sim.py` | `press_arrow()` — flechas macOS |
| `macro_native.py` | Botón hold, foco al juego, hilo de bucle |
| `cam_study_walks.py` | Analizar estudios `.camslice` |

---

## Más documentación

- [CAM_PROTOCOLO_ESTADO.md](CAM_PROTOCOLO_ESTADO.md) — qué funciona / qué no
- [CAM_PROTOCOLO_GENERAL.md](CAM_PROTOCOLO_GENERAL.md) — referencia opcodes
- [CAM_PROTOCOLO_JUGADORES.md](CAM_PROTOCOLO_JUGADORES.md) — players en detalle
