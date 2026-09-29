# macOS Full-Screen Spaces & Always-on-Top Floating Windows

When developing macOS floating windows, HUDs, or desktop widgets that need to remain visible across all virtual desktops (Spaces) and on top of native Full-Screen applications (e.g., full-screen Chrome, TradingView, Terminal):

## 1. Application Type: Must be an Accessory / Agent (`LSUIElement`)
* macOS strictly isolates regular applications (`NSApplicationActivationPolicyRegular`) to their originating Space. When switching to another application's native full-screen Space, standard apps are automatically hidden by WindowServer.
* **Requirements**:
  - In `Info.plist`: Set `<key>LSUIElement</key><string>1</string>` (or `true`).
  - Programmatically before window creation: Call `NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)`.
  - Re-sign bundle if modified post-build: `codesign --force --deep --sign - "MyApp.app"`.

## 2. Window Class: Use `NSPanel` instead of `NSWindow`
* Standard `NSWindow` instances do not behave reliably with auxiliary full-screen behaviors.
* In PyQt / PySide: Always include `Qt.WindowType.Tool` in window flags (`FramelessWindowHint | WindowStaysOnTopHint | Tool`). This causes Qt to instantiate a Cocoa native `QNSPanel` (subclass of `NSPanel`).

## 3. Cocoa Window Collection Behaviors
* **Allowed & Required**:
  ```python
  behavior = (
      NSWindowCollectionBehaviorCanJoinAllSpaces | 
      NSWindowCollectionBehaviorFullScreenAuxiliary
  )
  ns_window.setCollectionBehavior_(behavior)
  ```
* **CRITICAL FORBIDDEN COMBINATION**:
  - **NEVER** combine `NSWindowCollectionBehaviorCanJoinAllSpaces` with `NSWindowCollectionBehaviorMoveToActiveSpace`.
  - These two flags are mutually exclusive in AppKit. Setting both throws an unhandled `NSInternalInconsistencyException`, breaking all subsequent level and ordering calls.

## 4. Window Level & Floating Settings
* Use `NSStatusWindowLevel + 2` (Layer 27, exactly what production macOS accessories like Doubao use):
  ```python
  if hasattr(ns_window, 'setFloatingPanel_'):
      ns_window.setFloatingPanel_(True)
  ns_window.setLevel_(NSStatusWindowLevel + 2)
  ns_window.setHidesOnDeactivate_(False)
  ns_window.orderFrontRegardless()
  ```
* Note: Set `setLevel_` *after* `setFloatingPanel_(True)`, because `setFloatingPanel:` implicitly resets the level to `NSFloatingWindowLevel` (3).
