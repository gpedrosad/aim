# Documentación del macro Ramonia

Referencia del protocolo `.cam`, parseo en el macro y comportamiento de cada módulo.

## Índice

| Documento | Contenido |
|-----------|-----------|
| [CAM_IDENTIFICAR.md](CAM_IDENTIFICAR.md) | **Guía para identificar** opcodes, logs, debug y decodificar líneas |
| [AIM_STANDALONE_DEBUG.md](AIM_STANDALONE_DEBUG.md) | Debug paso a paso de la ventana separada Ramonia AIM.app |
| [AIM_IDENTIFICAR_RUNA_PROPUESTAS.md](AIM_IDENTIFICAR_RUNA_PROPUESTAS.md) | Opciones para ubicar la runa en pantalla y elegir una estrategia estable |
| [CAM_PROTOCOLO_ESTADO.md](CAM_PROTOCOLO_ESTADO.md) | **Qué funciona vs qué está pendiente** (HP/mana OK, posición/jugadores parcial) |
| [CAM_PROTOCOLO_GENERAL.md](CAM_PROTOCOLO_GENERAL.md) | Formato `.cam`, opcodes, stats HP/mana, movimiento, CAM vs captura de pantalla |
| [jugadores.md](jugadores.md) | Identificación de players: patrones de bytes, parser, filtros de visibilidad |
| [CAM_PROTOCOLO_JUGADORES.md](CAM_PROTOCOLO_JUGADORES.md) | Jugadores visibles (`0x6A`), battle sync (`0xC0`), ventana en vivo (~0,25 s) |
| [CAM_PROTOCOLO_UHR.md](CAM_PROTOCOLO_UHR.md) | Uso de runas (`0x45`), hotkeys (`0xC0` 06/07), IHR vs UHR |

## Regla general

| Fuente | Qué detecta | Requiere |
|--------|-------------|----------|
| **Archivo `.cam`** | Protocolo de red (posición, stats, criaturas, items) | Cliente con CAM activo |
| **Captura de pantalla** | Panel Battle (monstruos), HP/mana en UI | Permiso “Grabación de pantalla” |

El macro **no envía paquetes al servidor**. Solo lee `.cam` y simula teclado/ratón.

## Archivos de código

| Archivo | Rol |
|---------|-----|
| `client_cam_log.py` | Parseo de líneas `.cam` → eventos en UI |
| `client_cam_creatures.py` | Tracker de jugadores visibles |
| `client_cam_hp.py` | HP / mana desde `0xA0` |
| `battle_retaliate.py` | Panel Battle por píxeles |
| `input_sim.py` | Clics y teclas simulados |
| `macro_native.py` | Interfaz nativa |
| `uhr_heal.py` | Config y lógica UHR |
| `cam_history/events-*.jsonl` | Historial persistido de eventos |

## Dónde verlo en la app

- **Log CAM** (panel inferior): eventos parseados, opcodes frecuentes, jugadores visibles, líneas raw.
- **Botón Players**: ventana en vivo con lista de jugadores visibles (actualiza ~cada 0,45 s mientras está abierta).
- **Mana / HP**: barra o etiqueta alimentada por `0xA0` del `.cam` activo.
- **Battle**: modo ataque usa captura del panel Battle, no el CAM.

## Rutas típicas del `.cam`

```
~/.wine/drive_c/users/<usuario>/AppData/Roaming/Ramonia/RamoniaSpring26/records/*.cam
~/Downloads/RamoniaSpring26 2/records/*.cam
```

El macro busca el `.cam` más reciente con paquetes `0xA0` en directorios configurados en `client_cam_hp.py`.
