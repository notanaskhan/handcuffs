import FixtureKit
import Foundation
import Testing

// F186 Rev 4: SwiftUI-hosted windows count as unknown (a send), and FixtureApp's main window is SwiftUI, so the
// positive path (a search Return that is navigation) needs a pure AppKit window: `--search-window`, an
// NSSearchField and nothing that takes Return.

@Test func searchWindowElementIsInTheCatalog() {
    let byId = Dictionary(uniqueKeysWithValues: FixtureCatalog.elements.map { ($0.id, $0) })
    #expect(byId["fx.plain.search"]?.role == "AXTextField")
    #expect(byId["fx.plain.search"]?.subrole == "AXSearchField")
    #expect(byId["fx.plain.search"]?.kind == .searchField)
}

@Test func searchWindowIsPureAppKitWithNoDefaultButton() throws {
    let source = try SourcePaths.read(fixtureFile: "SearchWindow.swift")
    #expect(source.contains("FixtureSearchField()"))
    #expect(!source.contains("SwiftUI") && !source.contains("NSHostingView"))
    #expect(!source.contains("keyEquivalent") && !source.contains("NSButton"))
    #expect(source.contains("styleMask: [.titled, .closable]"))
}

@Test func searchWindowOpensOnlyWithItsFlag() throws {
    let source = try SourcePaths.read(fixtureFile: "FixtureApp.swift")
    #expect(source.contains("if LaunchOptions.current.searchWindow, !LaunchOptions.current.opaque"))
    #expect(try FixtureOptions.parse(["/path/FixtureApp", "--search-window"]).searchWindow)
}
