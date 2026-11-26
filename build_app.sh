#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
./venv/bin/python -m PyInstaller --noconfirm --windowed --name 'OptionsFlowMonitor' \
  --osx-bundle-identifier com.rouen.optionsflowmonitor \
  --add-binary '/usr/local/bin/tesseract:ocr' \
  --add-data '/usr/local/share/tessdata/eng.traineddata:tessdata' \
  --add-data 'assets:assets' \
  --hidden-import Cocoa --hidden-import websockets.asyncio.client --hidden-import PyQt6.QtNetwork \
  --collect-submodules python_socks app_entry.py

# Inject LSUIElement = 1 into Info.plist to allow the window to float across all Spaces and over Full Screen apps (like Doubao)
/usr/libexec/PlistBuddy -c "Add :LSUIElement string 1" "dist/OptionsFlowMonitor.app/Contents/Info.plist" 2>/dev/null || \
/usr/libexec/PlistBuddy -c "Set :LSUIElement 1" "dist/OptionsFlowMonitor.app/Contents/Info.plist"

codesign --force --deep --sign - "dist/OptionsFlowMonitor.app"
