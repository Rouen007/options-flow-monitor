# Project Guidelines: Options Flow Monitor

## macOS Full-Screen Overlay Architecture
When modifying UI or packaging on macOS:
1. Keep `LSUIElement = 1` in `Info.plist` and `NSApplicationActivationPolicyAccessory` before `QApplication`.
2. Windows/overlays must use `Qt.WindowType.Tool` (`NSPanel`).
3. Never mix `NSWindowCollectionBehaviorCanJoinAllSpaces` with `NSWindowCollectionBehaviorMoveToActiveSpace`.
4. Layer must be `NSStatusWindowLevel + 2` (Layer 27) with `setHidesOnDeactivate_(False)`.
5. Post-build in `build_app.sh`, ensure `Info.plist` has `LSUIElement = 1` and bundle is re-signed with `codesign --force --deep --sign -`.
