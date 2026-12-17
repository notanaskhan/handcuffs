# 0015 — Window capture API

**Status:** accepted (F074, 2026-12-17)

**Context.** Phase 3 needs one window's pixels for opaque apps (spec B-6, B-9), within a privacy rule that
says nothing is captured outside the allowed app (S-13). The package floor is macOS 26. The SDK on this
machine is macOS 15.5. Plan R16 asks for the 14-compatible API as the baseline. Contract:
docs/sprints/F074.md, Rev 2 and Rev 3.

**Decision.**
- **API.**
  - `SCShareableContent.excludingDesktopWindows(true, onScreenWindowsOnly: false)` lists the windows;
  - `SCContentFilter(desktopIndependentWindow:)` filters to one window;
  - `SCStreamConfiguration` is set to the fitted pixel size, with `scalesToFit` and
    `preservesAspectRatio`, no cursor, no shadow, opaque, and child windows included;
  - `SCScreenshotManager.captureImage(contentFilter:configuration:)` returns a `CGImage`;
  - ImageIO encodes the JPEG in memory.
- **Not `captureScreenshot` + `SCScreenshotConfiguration` (macOS 26).** Its JPEG output comes as a
  `contentType` with a `fileURL`, and its docs give no quality control. We never write screen images to
  disk. It also isn't in the 15.5 SDK we build with.
- **The window filter, not a display filter.** A desktop-independent window filter "captures only the
  specified window", so our overlay and every other app's windows above it never get into the frame.
  Display filters are banned by a guardrail.
- **Permission.**
  - `CGPreflightScreenCaptureAccess()` runs before listing, because listing is what can raise the TCC
    prompt;
  - `CGRequestScreenCaptureAccess` is banned. Asking for the permission is F076's user flow.
- **Size.**
  - The long edge is at most 1280 px, and frames are never upscaled. SCK renders at the fitted size, and
    the encoder redraws anything still oversized.
  - The JPEG quality ladder is 0.6 → 0.45 → 0.3 → 0.2, under a 400 KiB cap.
  - A frame that can't fit, such as full-resolution pixel noise, is refused as `too_large` and never sent
    oversized.
- **Seam.** `HCCapture.CaptureBackend` reports facts; the pure `CapturePolicy` decides. HCCapture has no HC
  dependencies, and only `RealCaptureBackend.swift` references ScreenCaptureKit (guardrail).

**Docs, checked 2026-12-17:**
- https://developer.apple.com/documentation/screencapturekit/scscreenshotmanager
- https://developer.apple.com/documentation/screencapturekit/scscreenshotmanager/captureimage(contentfilter:configuration:completionhandler:)
- https://developer.apple.com/documentation/screencapturekit/scscreenshotconfiguration
- https://developer.apple.com/documentation/screencapturekit/sccontentfilter/init(desktopindependentwindow:)
- https://developer.apple.com/documentation/screencapturekit/scstreamconfiguration
- https://developer.apple.com/documentation/coregraphics/cgpreflightscreencaptureaccess()
- https://developer.apple.com/documentation/imageio/kcgimagedestinationlossycompressionquality

**Consequences.**
- No wire change until F075, which adds the `observation` image field in a minor bump.
- `PrivateLatch` → `CapturePrivacy` mapping and the overlay pid belong to F077.
- Open and save sheets of sandboxed apps are owned by an XPC pid, so they're refused when targeted by id.
  F077 decides how to handle them.
