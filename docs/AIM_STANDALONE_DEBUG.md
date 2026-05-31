# AIM standalone - debug paso a paso

Esta guia cubre solo la ventana separada **Ramonia AIM.app** (`aim_standalone.py`).

## Arranque

```bash
./run_aim.command
```

Si queres correrlo sin abrir la app empaquetada:

```bash
./build_aim_app.sh
open "Ramonia AIM.app"
```

## Orden de lectura

1. `aim_history/latest-debug-summary.md`
2. `aim_history/latest-report.txt`
3. `aim_history/latest-status.json`
4. `aim_standalone.log`
5. Capturas dentro de `aim_history/`

El resumen Markdown se regenera en cada refresh de AIM. Si la app no esta abierta, podes regenerarlo desde el ultimo JSON:

```bash
.venv/bin/python aim_debug_report.py --print
```

## Checklist minimo

1. La ventana del juego esta fijada desde el macro principal.
2. macOS tiene permisos de Screen Capture y Accesibilidad.
3. La zona `Target pantalla` cubre el viewport donde aparece el marco rojo.
4. La zona `Item/runa` cubre el item o runa que se va a usar.
5. Si falta Accesibilidad, la tecla `5` solo entra con la ventana AIM al frente. Si Accesibilidad ya esta OK, tambien puede entrar con el juego al frente.
6. Si el rojo no se detecta, el fallback `.cam` todavia puede resolver el target.

## Controles importantes en AIM

- `Editar target` / `Mouse->Target`: ajustan la zona donde AIM busca el marco rojo. `Mouse->Target` ahora intenta sembrar el viewport jugable grande, no un recorte chico del centro.
- `Editar item` / `Mouse->Item` / `Set item`: el item/runa usa un cuadrado fijo `36x36`. `Mouse->Item` lo siembra cerca del cursor, lo arrastras si hace falta y `Set item` lo guarda. Despues de guardar, el cuadrado se oculta; solo se vuelve a ver al editar.
- `Copiar debug`: copia reporte visible + JSON + tail del log.
- `Hotkey: ... monitor ...`: te dice si AIM esta escuchando la tecla `5` en modo global o solo local.

## Como interpretar bloqueos

- `Screen Capture disponible`: revisar permisos de grabacion de pantalla de macOS.
- `Accesibilidad disponible`: revisar permisos de Accesibilidad de macOS.
- `Monitor hotkey: Sin Accesibilidad...`: en ese caso la tecla `5` solo funciona cuando AIM esta al frente; al disparar, AIM intenta traer el juego al frente antes de clicar.
- `Juego al frente`: traer la ventana del juego al frente antes de probar.
- `Zona target configurada`: resembrar con `Mouse->Target` o ajustar con overlay.
- `Zona item/runa configurada`: por defecto usa el slot fijo actual de runa. Si queres corregirlo, resembrar con `Mouse->Item` o ajustar arrastrando el cuadrado `36x36`, y confirmar con `Set item`. En los logs queda el centro local y el centro en pantalla del slot elegido.
- `Target rojo visible`: si el rojo no se detecta, revisar la zona target o usar el fallback `.cam`.

## Archivos que deja AIM

- `aim_history/latest-debug-summary.md`: resumen corto para saber que arreglar ahora.
- `aim_history/latest-report.txt`: lo mismo que ves en la ventana AIM.
- `aim_history/latest-status.json`: payload estructurado completo.
- `aim_history/status-YYYY-MM-DD-HH.jsonl`: historial de snapshots.
- `aim_history/events-YYYY-MM-DD-HH.jsonl`: clicks, pruebas, cambios de overlay y errores.
- `aim_standalone.log`: refreshes, errores de escritura y eventos internos.
- `aim_history/latest-selected-screen-target-zone.png`: foto manual de target.
- `aim_history/latest-selected-rune-item-zone.png`: foto manual de item/runa.
