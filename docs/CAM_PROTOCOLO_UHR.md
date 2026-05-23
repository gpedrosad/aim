# Protocolo CAM: uso de runas (0x45) y UHR

Documento de referencia a partir del análisis de `test1.cam` (Ramonia / OTClient) y del historial en `cam_history/events-*.jsonl`.

**Índice:** [docs/README.md](README.md) · General: [CAM_PROTOCOLO_GENERAL.md](CAM_PROTOCOLO_GENERAL.md) · Jugadores: [CAM_PROTOCOLO_JUGADORES.md](CAM_PROTOCOLO_JUGADORES.md)

## Resumen

| Tema | Conclusión |
|------|------------|
| ¿El macro envía paquetes? | **No.** Solo lee `.cam` y simula teclado/ratón (`input_sim.py`). |
| Opcode de “usar item” | **`0x45`** (18 bytes, saliente `>`) |
| Pre/post hotkey | **`c0 06 0f 00`** → `0x45` → **`c0 07 0f 00`** |
| Slot interno visto | **`0x0f`** (15) en los paquetes `c0` |
| Firma de item (bytes 13–16) | **`05 01 01 00`** en usos sobre uno mismo |
| Respuesta servidor (IHR) | `0x83` mapa: `intense healing rune\|usedmes321` |
| Respuesta UHR en el CAM analizado | **Ninguna** (`ultimate healing rune\|` no aparece) |

## Secuencia de un uso real (13:03:14)

```
>> c0 06 0f 00
>> 0x45  45 04 00 00 00 00 00 00 00  d2 04 ff 04  05 01 01 00  07
>> c0 07 0f 00
<< movimiento pos ~1234,1279
```

### Decodificación del paquete `0x45`

Layout inferido (18 bytes):

| Offset | Bytes | Significado |
|--------|-------|-------------|
| 0 | `45` | Opcode UseItem / UseWith |
| 1 | `00` / `04` | Variante cliente (`04` en vivo, `00` en replay/bootstrap) |
| 2–8 | `00…00` | Origen: inventario / hotkey (7 bytes tras el flag) |
| 9–10 | `d2 04` | Destino X = **1234** (LE u16) |
| 11–12 | `ff 04` | Destino Y = **1279** (LE u16) |
| 13–16 | `05 01 01 00` | Firma del item / stack (misma en IHR confirmada) |
| 17 | `05` / `07` | Piso **Z** del tile destino (5 vs 7 según zona) |

El destino **(1234, 1279, z7)** coincide con la posición del personaje → **auto-cura sobre uno mismo**.

## Intense vs Ultimate Healing Rune

En el mismo archivo CAM, los usos confirmados de **Intense Healing Rune** tienen la **misma firma** de bytes 14–17:

```
IHR:  45 00 … d2 04 ff 04 05 01 01 00 05
Uso:  45 04 … d2 04 ff 04 05 01 01 00 07
      └────────── idéntico ──────────┘   └─ solo cambia Z
```

Por eso **no se puede distinguir IHR de UHR solo por el `0x45` saliente** en esta captura. La confirmación del item llega en entrantes `0x83` con texto (`intense healing rune|…`).

## Opcodes relacionados

| Opcode | Dir | Rol |
|--------|-----|-----|
| `0x45` | `>` | Usar item / use with |
| `0xc0` | `>` | Extendido: `06`/`07` hotkey, `01`–`03` battle list |
| `0x83` | `<` | Mapa / descripción de item usado |
| `0xA0` | `<` | Stats jugador (HP, mana, etc.) |
| `0x6D` | `<` | Movimiento |
| `0x6A` | `<` | Criaturas / **jugadores** en mapa (byte 7 = `0x61` → player) |
| `0x6B` / `0x6C` | `<` | Giro / movimiento de criatura |

## Cómo debe actuar el macro (UHR)

El cliente Ramonia **solo reacciona a input humano**. Uso manual = igual que vos:

1. **Clic derecho** en la runa en el backpack (cursor de mira).
2. **Clic izquierdo** en el tile donde está tu personaje.

Un solo botón **UHR en mí** en la tarjeta de stats:

| Acción | Qué hace |
|--------|----------|
| **Pulsar** | Aplica runa→personaje al instante y activa repetición cada `cooldown_ms` (default 1 s). **No mira HP.** |
| **Parar** | Vuelve a pulsar (**UHR activo (parar)**). |
| **Escape** | Cierra la app (para salir si algo se traba). |

Posiciones en `macro_config.json` → `uhr` (`rune_x/y`, `self_x/y`).

```json
"uhr": {
  "rune_x": 0,
  "rune_y": 0,
  "self_x": 0,
  "self_y": 0,
  "right_click_rune": true,
  "auto_enabled": false,
  "cooldown_ms": 1000
}
```

### Pantalla Hotkeys (modo del macro)

En el selector **Modo → Hotkeys** aparece una grilla **F1–F12**. Cada botón envía esa tecla al juego (con foco devuelto a la ventana Ramonia).

Ejemplo: asigná **Ultimate Healing Rune** a **F1** en el cliente y pulsa el botón **F1** en el macro.

No hace falta hotkey ni action bar.

## Implementado en el macro

| Función | Estado |
|---------|--------|
| Etiquetar `0x45` como `use_item` (destino + firma) | Hecho — `client_cam_log.py` |
| Jugadores visibles vía `0x6A` + battle `0xC0` | Hecho — [CAM_PROTOCOLO_JUGADORES.md](CAM_PROTOCOLO_JUGADORES.md) |
| Stats HP/mana vía `0xA0` | Hecho — `client_cam_hp.py` |

## Pendiente

- Correlacionar `0x45` + respuesta `0x83` para mostrar nombre del item en el log.
- Captura con UHR real: confirmar si la firma `05 01 01 00` difiere de IHR en el `0x83` entrante.

## Archivos relevantes

| Archivo | Función |
|---------|---------|
| `client_cam_log.py` | Parseo de eventos `.cam` |
| `client_cam_creatures.py` | Jugadores visibles (`0x6A`) y battle sync (`0xC0`) |
| `client_cam_hp.py` | Stats `0xA0` (HP/mana) |
| `input_sim.py` | Simulación de teclas |
| `macro_native.py` | UI y botón UHR |
| `uhr_heal.py` | Config y lógica de cura |
| `cam_history/events-*.jsonl` | Historial persistido |
