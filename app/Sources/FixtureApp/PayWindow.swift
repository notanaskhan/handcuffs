import AppKit
import FixtureKit

/// F186 Rev 3 (`--pay-window`): a standard window with a search field and a default "Pay" button. The button's
/// key equivalent is Return, so AppKit fires it on Return before the focused search field sees the key; the
/// walker reports the window's `kAXDefaultButtonAttribute` and the gate keeps that Return a send. Pay only
/// writes "Paid (stub)" into this window; nothing is paid.
@MainActor final class PayWindow: NSObject {
    private let window: NSWindow
    private let status = NSTextField(labelWithString: "")

    override init() {
        window = NSWindow(
            contentRect: NSRect(x: 200, y: 200, width: 360, height: 120),
            styleMask: [.titled, .closable], backing: .buffered, defer: false)
        super.init()
        window.title = "handcuffs fixture pay"
        window.isReleasedWhenClosed = false
        let search = FixtureSearchField()
        search.placeholderString = FixtureCatalog.paySearch.label
        search.setAccessibilityIdentifier(FixtureCatalog.paySearch.id)
        search.setAccessibilityLabel(FixtureCatalog.paySearch.label)
        search.frame = NSRect(x: 20, y: 70, width: 200, height: 24)
        let pay = NSButton(title: FixtureCatalog.payButton.label, target: self, action: #selector(paid))
        pay.keyEquivalent = "\r"
        pay.setAccessibilityIdentifier(FixtureCatalog.payButton.id)
        pay.setAccessibilityLabel(FixtureCatalog.payButton.label)
        pay.frame = NSRect(x: 240, y: 68, width: 100, height: 28)
        status.frame = NSRect(x: 20, y: 20, width: 320, height: 24)
        for view in [search, pay, status] { window.contentView?.addSubview(view) }
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(search)
    }

    @objc private func paid() { status.stringValue = "Paid (stub)" }
}
