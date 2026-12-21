import AppKit
import FixtureKit

/// F186 Rev 4 (`--search-window`): a pure AppKit window holding only a search field, with nothing that
/// takes Return. FixtureApp's main window sits in a hosting view, whose default-button fact is unknown (a
/// send), so this is the positive path where a plain search Return is navigation. Return changes nothing.
@MainActor final class SearchWindow: NSObject {
    private let window: NSWindow

    override init() {
        window = NSWindow(
            contentRect: NSRect(x: 320, y: 320, width: 300, height: 80),
            styleMask: [.titled, .closable], backing: .buffered, defer: false)
        super.init()
        window.title = "handcuffs fixture search"
        window.isReleasedWhenClosed = false
        let search = FixtureSearchField()
        search.placeholderString = FixtureCatalog.plainSearch.label
        search.setAccessibilityIdentifier(FixtureCatalog.plainSearch.id)
        search.setAccessibilityLabel(FixtureCatalog.plainSearch.label)
        search.frame = NSRect(x: 20, y: 28, width: 260, height: 24)
        window.contentView?.addSubview(search)
        window.makeKeyAndOrderFront(nil)
        window.makeFirstResponder(search)
    }
}
