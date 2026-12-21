import FixtureKit
import Foundation
import Testing

// F186 Rev 4 (security re-review MEDIUM): SwiftUI may run `.keyboardShortcut(.defaultAction)` from its hosting
// view's key-equivalent path without setting NSWindow.defaultButtonCell, so kAXDefaultButtonAttribute could be
// absent. `--buy-window` opens a SwiftUI-hosted window with a search field and a `.defaultAction` "Buy" button,
// for the read-only probe and batch B.

@Test func buyWindowElementsAreInTheCatalog() {
    let byId = Dictionary(uniqueKeysWithValues: FixtureCatalog.elements.map { ($0.id, $0) })
    #expect(byId["fx.buy.search"]?.role == "AXTextField")
    #expect(byId["fx.buy.search"]?.subrole == "AXSearchField")
    #expect(byId["fx.buy.search"]?.kind == .searchField)
    #expect(byId["fx.buy.button"]?.role == "AXButton")
    #expect(byId["fx.buy.button"]?.label == "Buy")
}

@Test func buyWindowIsSwiftUIHostedWithADefaultActionButton() throws {
    let source = try SourcePaths.read(fixtureFile: "BuyWindow.swift")
    #expect(source.contains("NSHostingView(rootView:"))
    #expect(source.contains(".keyboardShortcut(.defaultAction)"))
    #expect(source.contains("FixtureSearchField()"))
    #expect(!source.contains("keyEquivalent"), "no AppKit default button: the SwiftUI path only")
}

@Test func buyWindowOpensOnlyWithItsFlag() throws {
    let source = try SourcePaths.read(fixtureFile: "FixtureApp.swift")
    #expect(source.contains("if LaunchOptions.current.buyWindow, !LaunchOptions.current.opaque"))
}

@Test func buyWindowFlagParses() throws {
    #expect(try FixtureOptions.parse(["/path/FixtureApp", "--buy-window"]).buyWindow)
    #expect(!FixtureOptions().buyWindow)
}
