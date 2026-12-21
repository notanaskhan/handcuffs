import AppKit
import Combine
import FixtureKit
import SwiftUI

/// F186 Rev 4 (`--buy-window`): a SwiftUI-hosted window with a search field (an AppKit NSSearchField inside
/// SwiftUI) and a SwiftUI `.defaultAction` "Buy" button. SwiftUI may run that shortcut from its hosting view's
/// key-equivalent path without setting the window's default button cell, so this is the case the read-only
/// probe and batch B check. Buy only writes "Bought (stub)" into this window; nothing is bought.
@MainActor final class BuyWindow: NSObject {
    private let window: NSWindow
    private let log = BuyLog()

    override init() {
        window = NSWindow(
            contentRect: NSRect(x: 260, y: 260, width: 380, height: 120),
            styleMask: [.titled, .closable], backing: .buffered, defer: false)
        super.init()
        window.title = "handcuffs fixture buy"
        window.isReleasedWhenClosed = false
        window.contentView = NSHostingView(rootView: BuyView(log: log))
        window.makeKeyAndOrderFront(nil)
    }
}

/// What Buy wrote; a plain ObservableObject (no macros: the Command Line Tools ship no SwiftUI macro plugins).
final class BuyLog: ObservableObject {
    @Published var text = ""
}

struct BuyView: View {
    @ObservedObject var log: BuyLog

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 12) {
                BuySearchField().frame(width: 200, height: 24)
                Button(FixtureCatalog.buyButton.label) { log.text = "Bought (stub)" }
                    .keyboardShortcut(.defaultAction)
                    .accessibilityIdentifier(FixtureCatalog.buyButton.id)
                    .accessibilityLabel(FixtureCatalog.buyButton.label)
            }
            Text(log.text)
        }
        .padding(20)
        .frame(width: 380, height: 120, alignment: .topLeading)
    }
}

/// The search field, focused when the window opens so the probe reads it.
struct BuySearchField: NSViewRepresentable {
    func makeNSView(context: Context) -> FixtureSearchField {
        let field = FixtureSearchField()
        field.placeholderString = FixtureCatalog.buySearch.label
        field.setAccessibilityIdentifier(FixtureCatalog.buySearch.id)
        field.setAccessibilityLabel(FixtureCatalog.buySearch.label)
        DispatchQueue.main.async { field.window?.makeFirstResponder(field) }
        return field
    }

    func updateNSView(_ field: FixtureSearchField, context: Context) {}
}
