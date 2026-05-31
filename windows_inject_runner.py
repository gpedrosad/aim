#!/usr/bin/env python3
"""CLI: delega en WindowsInjectService (misma lógica que la app gráfica)."""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

from windows_inject_service import BotState, WindowsInjectService, resolve_records


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Auto ataque inject — CLI (preferí Ramonia Bot.bat)",
    )
    parser.add_argument("--records", help="Carpeta records/ (default: auto)")
    parser.add_argument("--cooldown-ms", type=int, default=400)
    parser.add_argument("--poll-ms", type=int, default=100)
    parser.add_argument("--mobs-only", action="store_true", default=True)
    parser.add_argument("--include-players", action="store_true")
    args = parser.parse_args()

    records = resolve_records(args.records)
    os.environ["RAMONIA_RECORDS"] = str(records)

    service = WindowsInjectService(
        on_status=lambda msg: print(msg, flush=True),
        on_log=lambda line: print(f"  {line}", flush=True),
    )
    service.calibrar_y_atacar(
        records=records,
        mobs_only=args.mobs_only and not args.include_players,
        cooldown_ms=args.cooldown_ms,
        poll_ms=args.poll_ms,
    )

    try:
        while True:
            st = service.status
            if st.state == BotState.ERROR:
                return 1
            if not service.active and st.state == BotState.IDLE:
                break
            time.sleep(0.2)
    except KeyboardInterrupt:
        service.detener()
    return 0


if __name__ == "__main__":
    sys.exit(main())
