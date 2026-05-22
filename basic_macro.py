#!/usr/bin/env python3
"""
Macro básico para Ramonia (uso personal) — macOS.

Repite una tecla del juego a intervalos regulares.
Usa AppleScript (sin instalar librerías extra).

Controles en la terminal:
  Enter -> activar / desactivar
  Ctrl+C -> salir

Para interfaz gráfica: python3 macro_gui.py
"""

from __future__ import annotations

import sys

from macro_core import MacroConfig, MacroEngine


def print_help(config: MacroConfig) -> None:
    print("Macro básico Ramonia (macOS)")
    print("----------------------------")
    print(f"Tecla a repetir : {config.action_key}")
    print(f"Intervalo       : {config.interval_ms} ms")
    print()
    print("1. Abre Ramonia y entra al juego.")
    print("2. Enfoca la ventana del juego.")
    print("3. Vuelve a la terminal y pulsa Enter para activar/pausar.")
    print("4. Ctrl+C para salir.")
    print()
    print("Interfaz gráfica: python3 macro_gui.py")
    print()
    print("Si no funciona: Ajustes > Privacidad > Accesibilidad")
    print("  y permite Terminal (o iTerm/Cursor).")
    print()


def main() -> int:
    config = MacroConfig()

    if len(sys.argv) >= 2:
        config.action_key = sys.argv[1]
    if len(sys.argv) >= 3 and sys.argv[2].isdigit():
        config.interval_ms = int(sys.argv[2])

    print_help(config)

    engine = MacroEngine(config)
    engine.start()

    def on_toggle() -> None:
        engine.toggle()
        state = "ACTIVO" if engine.active else "PAUSADO"
        print(
            f"[macro] {state} -> {config.action_key!r} cada {config.interval_ms} ms",
            flush=True,
        )

    try:
        while engine.running:
            input("Enter = activar/pausar | Ctrl+C = salir\n")
            on_toggle()
    except KeyboardInterrupt:
        print("\n[macro] saliendo...", flush=True)

    engine.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
