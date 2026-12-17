import AppKit

/// F065's self-made stand-in for an Electron app (contract Rev 2). It keeps Electron's contract for
/// `AXManualAccessibility` (electron/shell/browser/mac/electron_application.mm): a request counter, `true`
/// +1, `false` -1, the tree shown 2.0 s after the count turns positive, and a `false` at count 0 hides it.
/// With `--inert` it accepts the write and never changes anything (the Granola case). Test-only; it never
/// talks to another app.
final class ElectronLikeApplication: NSApplication {
    nonisolated static let attribute = NSAccessibility.Attribute(rawValue: "AXManualAccessibility")
    nonisolated static let revealDelay: TimeInterval = 2.0

    var inert = false
    /// Called on the main thread when the tree should be shown or hidden.
    var onReveal: ((Bool) -> Void)?
    private var requests = 0
    private var revealed = false
    private var pending: DispatchWorkItem?

    @available(macOS, deprecated: 10.10)
    override func accessibilityAttributeNames() -> [NSAccessibility.Attribute] {
        super.accessibilityAttributeNames() + [Self.attribute]
    }

    @available(macOS, deprecated: 10.10)
    override func accessibilityIsAttributeSettable(_ attribute: NSAccessibility.Attribute) -> Bool {
        attribute == Self.attribute || super.accessibilityIsAttributeSettable(attribute)
    }

    @available(macOS, deprecated: 10.10)
    override func accessibilityAttributeValue(_ attribute: NSAccessibility.Attribute) -> Any? {
        guard attribute == Self.attribute else { return super.accessibilityAttributeValue(attribute) }
        return MainActor.assumeIsolated { NSNumber(value: revealed) }  // AX calls arrive on the main thread
    }

    @available(macOS, deprecated: 10.10)
    override func accessibilitySetValue(_ value: Any?, forAttribute attribute: NSAccessibility.Attribute) {
        guard attribute == Self.attribute else {
            return super.accessibilitySetValue(value, forAttribute: attribute)
        }
        let enable = (value as? NSNumber)?.boolValue ?? false
        MainActor.assumeIsolated { request(enable) }
    }

    /// Electron's counter: `enableScreenReaderCompleteModeAfterDelay:`.
    private func request(_ enable: Bool) {
        if inert { return }
        if !enable, requests == 0 {
            show(false)
            return
        }
        requests += enable ? 1 : -1
        pending?.cancel()
        guard requests > 0 else { return }
        let work = DispatchWorkItem { [weak self] in self?.show(true) }
        pending = work
        DispatchQueue.main.asyncAfter(deadline: .now() + Self.revealDelay, execute: work)
    }

    private func show(_ on: Bool) {
        revealed = on
        onReveal?(on)
    }
}

/// The content view: no accessibility children until revealed.
final class GatedView: NSView {
    var revealed = false

    override func accessibilityChildren() -> [Any]? {
        revealed ? super.accessibilityChildren() : []
    }
}
