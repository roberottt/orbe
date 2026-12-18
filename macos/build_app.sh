#!/bin/zsh
# Construye Orbe.app.
#
#   ./macos/build_app.sh             desarrollo: usa el .venv del proyecto y la instala en
#                                    ~/Applications (y descarga el modelo de voz)
#   ./macos/build_app.sh --release   release: Python y dependencias dentro de la app;
#                                    genera dist/Orbe-<versión>-arm64.dmg para descargar
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="$ROOT/.venv/bin/python"
RELEASE=0
[[ "${1:-}" == "--release" ]] && RELEASE=1

[[ -x "$PY" ]] || { echo "Falta el entorno: uv venv && uv pip install -e '.[voice]'"; exit 1; }
VERSION="$("$PY" -c 'from orbe.settings_window import VERSION; print(VERSION)')"
APP="$ROOT/dist/Orbe.app"

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

# 1. Lanzador nativo
if (( RELEASE )); then
  clang -O2 -Wall -arch arm64 -mmacosx-version-min=15.0 -DORBE_BUNDLED \
    -o "$APP/Contents/MacOS/Orbe" "$ROOT/macos/launcher.c"
else
  clang -O2 -Wall -mmacosx-version-min=13.0 \
    -DORBE_PYTHON="\"$PY\"" -DORBE_ROOT="\"$ROOT\"" \
    -o "$APP/Contents/MacOS/Orbe" "$ROOT/macos/launcher.c"
fi

# 2. Release: un Python autónomo dentro de la app, con Orbe y sus dependencias
if (( RELEASE )); then
  BASE="$("$PY" -c 'import sys; print(sys.base_prefix)')"
  EMBED="$APP/Contents/Resources/python"
  echo "Copiando Python $("$PY" -c 'import platform; print(platform.python_version())') desde $BASE…"
  rsync -a --exclude 'lib/python3.*/test' --exclude 'lib/python3.*/idlelib' \
    --exclude 'lib/python3.*/tkinter' --exclude 'lib/python3.*/turtledemo' \
    --exclude 'lib/tcl*' --exclude 'lib/tk*' --exclude 'lib/itcl*' --exclude 'lib/thread*' \
    --exclude '__pycache__' --exclude 'share' --exclude 'include' "$BASE/" "$EMBED/"
  rm -f "$EMBED"/lib/python3.*/EXTERNALLY-MANAGED
  EPY="$EMBED/bin/python3"
  echo "Instalando Orbe y sus dependencias (versiones y hashes fijados)…"
  # macos/requirements-release.txt fija cada paquete con su hash (sin torch: solo hace falta
  # para convertir modelos, no para transcribir). Se eligen las librerías para macOS 15, no las
  # del Mac que compila. Para actualizarlo: ver el comentario al principio de ese archivo.
  export MACOSX_DEPLOYMENT_TARGET=15.0
  uv pip install -q --python "$EPY" --no-cache --require-hashes --only-binary :all: \
    --python-platform aarch64-apple-darwin --no-deps -r "$ROOT/macos/requirements-release.txt"
  uv pip install -q --python "$EPY" --no-cache --no-deps "$ROOT"
  rm -rf "$ROOT/build" "$ROOT"/*.egg-info(N)  # restos de la instalación
  # Ninguna librería puede exigir un macOS posterior al mínimo de la app.
  TOO_NEW=$(find "$EMBED" \( -name '*.so' -o -name '*.dylib' \) -print0 |
    xargs -0 -n 1 otool -l 2>/dev/null | awk '/LC_BUILD_VERSION/{b=1} b&&/minos/{split($2,v,"."); if (v[1]>15) n++; b=0} END{print n+0}')
  (( TOO_NEW == 0 )) || { echo "Hay $TOO_NEW librerías que exigen un macOS posterior a 15"; exit 1; }
  find "$EMBED" -name '__pycache__' -type d -prune -exec rm -rf {} +
  # Precompila para que arranque rápido (los .pyc van dentro de la app firmada).
  "$EPY" -m compileall -q -j 0 "$EMBED/lib" >/dev/null 2>&1 || true
  # Comprobación: todo lo que usa la app se importa con el Python de dentro.
  env -i HOME="$HOME" PATH=/usr/bin:/bin "$EPY" -I -c '
import objc, AppKit, Quartz, ApplicationServices, AVFoundation, mcp, anthropic, PIL
import numpy, mlx.core, mlx_whisper, sounddevice, huggingface_hub
import orbe.app, orbe.mcp_server, orbe.settings_window, orbe.onboarding, orbe.voice
print("  dependencias OK")'
fi

# 3. Icono (.icns) dibujado por orbe/icon.py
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

# 4. Info.plist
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
  <key>LSMinimumSystemVersion</key><string>15.0</string>
  <key>LSArchitecturePriority</key><array><string>arm64</string></array>
  <key>LSUIElement</key><true/>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSMicrophoneUsageDescription</key><string>Orbe uses the microphone so you can give it commands by voice. Audio is transcribed on your Mac.</string>
  <key>NSAppleEventsUsageDescription</key><string>Orbe shows confirmation dialogs before risky actions.</string>
</dict>
</plist>
PLIST
plutil -lint "$APP/Contents/Info.plist" >/dev/null

# 5. Firma local (ad hoc). En release se firman también las librerías de dentro.
if (( RELEASE )); then
  echo "Firmando…"
  find "$APP/Contents/Resources/python" -type f \( -name '*.so' -o -name '*.dylib' \) -print0 |
    xargs -0 -n 50 codesign --force --sign - 2>/dev/null
  codesign --force --sign - "$APP/Contents/Resources/python/bin/python3"*(N)
fi
codesign --force --sign - --identifier local.orbe.app "$APP"
codesign --verify --deep --strict "$APP"

if (( RELEASE )); then
  # 6. DMG con un acceso directo a Aplicaciones
  DMG="$ROOT/dist/Orbe-$VERSION-arm64.dmg"
  STAGE="$(mktemp -d)"
  cp -R "$APP" "$STAGE/"
  ln -s /Applications "$STAGE/Applications"
  rm -f "$DMG"
  hdiutil create -quiet -volname "Orbe $VERSION" -srcfolder "$STAGE" -fs HFS+ -format ULMO "$DMG"
  rm -rf "$STAGE"
  echo "App: $(du -sh "$APP" | cut -f1)  ·  DMG: $(du -h "$DMG" | cut -f1)  ->  $DMG"
  exit 0
fi

# 6. Desarrollo: instalar en ~/Applications
DEST="$HOME/Applications/Orbe.app"
mkdir -p "$HOME/Applications"
rm -rf "$DEST"
cp -R "$APP" "$DEST"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$DEST" >/dev/null 2>&1 || true
echo "Orbe.app $VERSION instalada en $DEST"

# 7. Modelo de voz: se descarga ahora para que la primera vez que hables no haya que esperar.
MODEL="$("$PY" -c 'from orbe.settings import Settings; print(Settings()["whisper_model"])')"
if "$PY" -c 'import mlx_whisper' 2>/dev/null; then
  "$PY" -m orbe.voice "$MODEL" || echo "No se pudo descargar el modelo de voz: Orbe lo descargará al abrirse."
else
  echo "Voz no instalada (uv pip install -e '.[voice]'): Orbe funcionará solo con texto."
fi
