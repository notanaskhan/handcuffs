import FixtureKit
import Foundation
import Testing

// F186 Rev 3 (security review MEDIUM): AppKit fires a window's default button (key equivalent Return) before
// the focused field sees the key. `--pay-window` opens a second standard window holding an NSSearchField and a
// default "Pay" button, so batch B can check that Return there stays a send, while the main window keeps
// `fx.search` without a default button.

@Test func payWindowElementsAreInTheCatalog() {
    let byId = Dictionary(uniqueKeysWithValues: FixtureCatalog.elements.map { ($0.id, $0) })
    #expect(byId["fx.pay.search"]?.role == "AXTextField")
    #expect(byId["fx.pay.search"]?.subrole == "AXSearchField")
    #expect(byId["fx.pay.search"]?.kind == .searchField)
    #expect(byId["fx.pay.button"]?.role == "AXButton")
    #expect(byId["fx.pay.button"]?.label == "Pay")
}

@Test func payWindowHasASearchFieldAndADefaultPayButton() throws {
    let source = try SourcePaths.read(fixtureFile: "PayWindow.swift")
    #expect(source.contains("FixtureSearchField()"))
    #expect(source.contains("keyEquivalent = \"\\r\""))
    #expect(source.contains("FixtureCatalog.payButton.id"))
    #expect(source.contains("FixtureCatalog.paySearch.id"))
    #expect(source.contains("styleMask: [.titled, .closable]"))
}

@Test func payWindowOpensOnlyWithItsFlag() throws {
    let source = try SourcePaths.read(fixtureFile: "FixtureApp.swift")
    #expect(source.contains("if LaunchOptions.current.payWindow, !LaunchOptions.current.opaque"))
}

@Test func mainWindowHasNoDefaultButton() throws {
    // fx.search must stay a qualifying search field: nothing in the main window takes Return.
    for file in ["FixtureView.swift", "Controls.swift", "NotesView.swift", "AppKitControls.swift"] {
        let source = try SourcePaths.read(fixtureFile: file)
        #expect(!source.contains("keyEquivalent"), "\(file)")
        #expect(!source.contains(".defaultAction"), "\(file)")
    }
}
