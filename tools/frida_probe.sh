#!/usr/bin/env bash
# Prueba attach Frida en varios PIDs del stack Porting Kit / Wine.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MACRO="$ROOT"
TOOLS="$ROOT/tools"
PID_MANUAL="${1:-}"

FRIDA=""
if command -v frida >/dev/null 2>&1; then
  FRIDA="frida"
elif [[ -x "$MACRO/.venv/bin/frida" ]]; then
  FRIDA="$MACRO/.venv/bin/frida"
else
  echo "Frida no encontrado. cd macro && .venv/bin/pip install frida-tools" >&2
  exit 1
fi

if [[ -n "$PID_MANUAL" ]]; then
  CANDIDATES="$PID_MANUAL"
else
  CANDIDATES="$(
    cd "$MACRO" && .venv/bin/python - <<'PY'
from wine_game import find_frida_attach_candidates
for pid in find_frida_attach_candidates():
    print(pid)
PY
  )"
fi

if [[ -z "$CANDIDATES" ]]; then
  echo "No hay candidatos Wine. Abrí Ramonia en Porting Kit." >&2
  exit 1
fi

echo "Probando attach Frida (Wine/macOS puede fallar en algunos PIDs)..."
while IFS= read -r pid; do
  [[ -z "$pid" ]] && continue
  cmd="$(ps -p "$pid" -o command= 2>/dev/null || true)"
  echo ""
  echo "=== PID $pid ==="
  echo "  $cmd"
  if out="$("$FRIDA" -p "$pid" -l "$TOOLS/frida_probe.js" -q 2>&1)"; then
    echo "$out"
    echo "OK — usar: tools/run_inject_hook.sh [records] calibrate $pid"
    exit 0
  else
    echo "FALLO: $out"
  fi
done <<< "$CANDIDATES"

echo ""
echo "Ningún PID aceptó attach con memoria legible." >&2
echo "En macOS + Wine esto es frecuente. Probá:" >&2
echo "  1. Terminal.app (no Cursor) con Acceso total al disco" >&2
echo "  2. lldb -p <pid>  →  en otra terminal, frida -p <pid>" >&2
echo "  3. Reiniciar el juego y repetir frida_probe.sh" >&2
exit 1
