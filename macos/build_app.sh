#!/bin/zsh
# Construye Orbe.app y la instala en ~/Applications.
#   ./macos/build_app.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
APP="$ROOT/dist/Orbe.app"
DEST="$HOME/Applications/Orbe.app"
VERSION="$("$PY" -c 'from orbe.settings_window import VERSION; print(VERSION)')"

[[ -x "$PY" ]] || { echo "Falta el entorno: uv venv && uv pip install -e '.[voice]'"; exit 1; }

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

# 1. Lanzador nativo
clang -O2 -Wall -mmacosx-version-min=13.0 \
  -DORBE_PYTHON="\"$PY\"" -DORBE_ROOT="\"$ROOT\"" \
  -o "$APP/Contents/MacOS/Orbe" "$ROOT/macos/launcher.c"

# 2. Icono (.icns) dibujado por orbe/icon.py
ICONSET="$(mktemp -d)/Orbe.iconset"
mkdir -p "$ICONSET"
"$PY" - "$ICONSET" <<'PY'
import sys
from AppKit import (NSApplication, NSBitmapImageRep, NSCalibratedRGBColorSpace, NSGraphicsContext,
                    NSMakeRect, NSCompositingOperationSourceOver, NSPNGFileType)
from orbe.icon import draw_icon
NSApplication.sharedApplication()
out = sys.argv[1]
for base in (16, 32, 128, 256, 512):
    for scale in (1, 2):
        px = base * scale
        rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
            None, px, px, 8, 4, True, False, NSCalibratedRGBColorSpace, 0, 0)
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
        draw_icon(px).drawInRect_fromRect_operation_fraction_(
            NSMakeRect(0, 0, px, px), NSMakeRect(0, 0, 0, 0), NSCompositingOperationSourceOver, 1.0)
        NSGraphicsContext.restoreGraphicsState()
        name = f"icon_{base}x{base}{'@2x' if scale == 2 else ''}.png"
        rep.representationUsingType_properties_(NSPNGFileType, None).writeToFile_atomically_(f"{out}/{name}", True)
PY
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/Orbe.icns"

# 3. Info.plist
cat > "$APP/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>Orbe</string>
  <key>CFBundleDisplayName</key><string>Orbe</string>
  <key>CFBundleIdentifier</key><string>local.orbe.app</string>
  <key>CFBundleExecutable</key><string>Orbe</string>
  <key>CFBundleIconFile</key><string>Orbe</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>LSUIElement</key><true/>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>Orbe usa el micrófono para que puedas darle órdenes con la voz. El audio se transcribe en tu Mac.</string>
  <key>NSAppleEventsUsageDescription</key><string>Orbe muestra diálogos de confirmación antes de acciones peligrosas.</string>
</dict>
</plist>
PLIST
plutil -lint "$APP/Contents/Info.plist" >/dev/null

# 4. Firma local (ad hoc) para que macOS reconozca la app al dar permisos
codesign --force --sign - --identifier local.orbe.app "$APP"

# 5. Instalar en ~/Applications
mkdir -p "$HOME/Applications"
rm -rf "$DEST"
cp -R "$APP" "$DEST"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$DEST" >/dev/null 2>&1 || true
echo "Orbe.app $VERSION instalada en $DEST"

# 6. Modelo de voz: se descarga ahora para que la primera vez que hables no haya que esperar.
MODEL="$("$PY" -c 'from orbe.settings import Settings; print(Settings()["whisper_model"])')"
if "$PY" -c 'import mlx_whisper' 2>/dev/null; then
  "$PY" -m orbe.voice "$MODEL" || echo "No se pudo descargar el modelo de voz: Orbe lo descargará al abrirse."
else
  echo "Voz no instalada (uv pip install -e '.[voice]'): Orbe funcionará solo con texto."
fi
