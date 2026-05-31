#!/bin/bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
APP_NAME="Ramonia AIM"
APP_DIR="$ROOT/$APP_NAME.app"
VENV="$ROOT/.venv"
PYTHON="$VENV/bin/python"

echo "Preparando entorno AIM..."
if [[ ! -x "$PYTHON" ]]; then
  if command -v /opt/homebrew/bin/python3.12 >/dev/null 2>&1; then
    /opt/homebrew/bin/python3.12 -m venv "$VENV"
  else
    python3 -m venv "$VENV"
  fi
fi

"$PYTHON" -m pip install -q pyobjc-framework-Cocoa pyobjc-framework-Quartz pyobjc-framework-ApplicationServices

echo "Creando $APP_NAME.app ..."
rm -rf "$APP_DIR"
mkdir -p "$APP_DIR/Contents/MacOS"

cat > "$APP_DIR/Contents/MacOS/$APP_NAME" <<LAUNCHER
#!/bin/bash
APP_ROOT="\$(cd "\$(dirname "\$0")/../.." && pwd)"
MACRO_DIR="\$(dirname "\$APP_ROOT")"
exec "\$MACRO_DIR/.venv/bin/python" "\$MACRO_DIR/aim_standalone.py"
LAUNCHER

chmod +x "$APP_DIR/Contents/MacOS/$APP_NAME"

cat > "$APP_DIR/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>es</string>
    <key>CFBundleExecutable</key>
    <string>Ramonia AIM</string>
    <key>CFBundleIdentifier</key>
    <string>com.ramonia.aim</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>Ramonia AIM</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>1.0</string>
    <key>CFBundleVersion</key>
    <string>1</string>
    <key>LSMinimumSystemVersion</key>
    <string>13.0</string>
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>NSAccessibilityUsageDescription</key>
    <string>Ramonia AIM necesita Accesibilidad para probar runa target en el juego.</string>
</dict>
</plist>
PLIST

echo ""
echo "Listo: $APP_DIR"
echo "Abre con doble clic o:"
echo "  open \"$APP_DIR\""
