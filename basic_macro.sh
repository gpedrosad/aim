#!/bin/bash
# Macro mínimo: repite F1 cada N segundos. Ctrl+C para parar.
#
# Uso:
#   ./basic_macro.sh          # F1 cada 1 segundo
#   ./basic_macro.sh f2 2     # F2 cada 2 segundos

set -euo pipefail

KEY="${1:-f1}"
INTERVAL="${2:-1}"

declare -A KEY_CODES=(
  [f1]=122 [f2]=120 [f3]=99 [f4]=118 [f5]=96 [f6]=97
  [f7]=98 [f8]=100 [f9]=101 [f10]=109 [f11]=103 [f12]=111
  [space]=49 [enter]=36 [tab]=48
)

KEY_LOWER="$(echo "$KEY" | tr '[:upper:]' '[:lower:]')"
CODE="${KEY_CODES[$KEY_LOWER]:-}"

if [[ -z "$CODE" && ${#KEY_LOWER} -eq 1 ]]; then
  echo "Repitiendo tecla '$KEY_LOWER' cada ${INTERVAL}s. Ctrl+C para parar."
  while true; do
    osascript -e "tell application \"System Events\" to keystroke \"$KEY_LOWER\""
    sleep "$INTERVAL"
  done
fi

if [[ -z "$CODE" ]]; then
  echo "Tecla no soportada: $KEY" >&2
  exit 1
fi

echo "Repitiendo $KEY_LOWER cada ${INTERVAL}s. Ctrl+C para parar."
echo "Enfoca la ventana de Ramonia antes de empezar."

while true; do
  osascript -e "tell application \"System Events\" to key code $CODE"
  sleep "$INTERVAL"
done
