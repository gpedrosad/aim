#!/usr/bin/env bash
# Lanza Frida sobre ramonia_gl.exe (Wine) para la cola inject_pending.hex
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MACRO="$ROOT"
RECORDS="${1:-}"

if [[ -z "$RECORDS" ]]; then
  RECORDS="$(
    cd "$MACRO" && .venv/bin/python - <<'PY'
from client_cam_hp import CAM_WATCH_DIRS
from pathlib import Path
for c in CAM_WATCH_DIRS:
    p = Path(c).expanduser()
    if p.is_dir():
        print(p)
        break
PY
  )"
fi

if [[ -z "$RECORDS" || ! -d "$RECORDS" ]]; then
  echo "Uso: $0 [directorio_records] [inject|calibrate] [pid_opcional]" >&2
  echo "No se encontró records/ — pasa la ruta o activa grabación CAM." >&2
  exit 1
fi

PID="${3:-${RAMONIA_PID:-}}"
CANDIDATES=""
if [[ -n "$PID" ]]; then
  CANDIDATES="$(
    cd "$MACRO" && .venv/bin/python - <<PY
from wine_game import find_frida_attach_candidates
for p in find_frida_attach_candidates(preferred_pid=int("$PID")):
    print(p)
PY
  )"
else
  CANDIDATES="$(
    cd "$MACRO" && .venv/bin/python - <<'PY'
from wine_game import find_frida_attach_candidates
for p in find_frida_attach_candidates():
    print(p)
PY
  )"
fi

if [[ -z "$CANDIDATES" ]]; then
  echo "No hay proceso ramonia_gl.exe (Porting Kit). Abrí el juego y logueate." >&2
  echo "Diagnóstico: cd macro && .venv/bin/python -c \"from wine_game import format_discovery_report; print(format_discovery_report())\"" >&2
  exit 1
fi

FRIDA=""
if command -v frida >/dev/null 2>&1; then
  FRIDA="frida"
elif [[ -x "$MACRO/.venv/bin/frida" ]]; then
  FRIDA="$MACRO/.venv/bin/frida"
fi

if [[ -z "$FRIDA" ]]; then
  echo "Frida no encontrado. Instalalo en el venv del macro:" >&2
  echo "  cd macro && .venv/bin/pip install frida-tools" >&2
  exit 1
fi

TOOLS="$ROOT/tools"
export RAMONIA_RECORDS="$RECORDS"
export RAMONIA_TOOLS="$TOOLS"
MODE="${2:-inject}"
PROBE="$TOOLS/frida_probe.js"

ATTACHED_PID=""
while IFS= read -r try_pid; do
  [[ -z "$try_pid" ]] && continue
  if ps -p "$try_pid" -o command= 2>/dev/null | grep -qiE "cursor helper|extension-host"; then
    continue
  fi
  echo "Probando PID=$try_pid ..."
  ps -p "$try_pid" -o pid=,command= 2>/dev/null | sed 's/^/  /' || true
  if "$FRIDA" -p "$try_pid" -l "$PROBE" -q >/dev/null 2>&1; then
    ATTACHED_PID="$try_pid"
    break
  fi
done <<< "$CANDIDATES"

if [[ -z "$ATTACHED_PID" ]]; then
  echo "Frida no pudo leer memoria en ningún PID Wine." >&2
  echo "Corré: tools/frida_probe.sh   (muestra el error de cada PID)" >&2
  echo "En macOS+Wine es común. Probá Terminal.app con Acceso total al disco," >&2
  echo "o lldb -p <pid> y luego frida en otra terminal." >&2
  exit 1
fi

PID="$ATTACHED_PID"
echo "PID=$PID records=$RECORDS (attach OK)"
if [[ "$MODE" == "calibrate" ]]; then
  echo "Modo calibración — atacá/targeteá manualmente; log en records/inject_calibrate.log"
  exec "$FRIDA" -p "$PID" \
    -e "globalThis.RAMONIA_RECORDS='$RECORDS'" \
    -l "$TOOLS/frida_calibrate.js"
fi

echo "Modo inject — macro escribe inject_pending.hex; hook Protocol::send pre-XTEA"
exec "$FRIDA" -p "$PID" \
  -e "globalThis.RAMONIA_RECORDS='$RECORDS'; globalThis.RAMONIA_TOOLS='$TOOLS';" \
  -l "$TOOLS/frida_inject_hook.js"
