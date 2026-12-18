import CoreGraphics
import Foundation
import HCProtocol
import Testing

@testable import HCOverlay

/// F069 § 2.3, R2.11, R2.12: the model (no AppKit), the coalescing and the geometry.
@Suite struct OverlayModelTests {
    static let blue = OverlayColour(hex: "#5b8def")!

    @Test func theFirstMessageForAnAgentCreatesItsPanelHidden() {
        var model = OverlayModel()
        #expect(
            model.apply(cursor: nil, colour: "#5b8def", agent: "agt_nova") == [
                .create(agent: "agt_nova"), .hide(agent: "agt_nova"),
            ])
        #expect(
            model.apply(cursor: point(10, 20), colour: "#5b8def", agent: "agt_nova") == [
                .place(agent: "agt_nova", x: 10, y: 20, colour: Self.blue)
            ])
    }

    @Test func panelsAreKeyedByAgent() {
        var model = OverlayModel()
        _ = model.apply(cursor: point(1, 1), colour: "#5b8def", agent: "agt_a")
        let other = model.apply(cursor: point(2, 2), colour: "#5b8def", agent: "agt_b")
        #expect(other.first == .create(agent: "agt_b"))
        #expect(model.agents == ["agt_a", "agt_b"])
    }

    @Test func theSessionAgentClearsEverythingAndNeverGetsAPanel() throws {
        var model = OverlayModel()
        _ = model.apply(cursor: point(1, 1), colour: "#5b8def", agent: "agt_a")
        let cleared = try WireFixtureLine.message("overlay--cleared")
        guard case .overlay(let body) = cleared.body else {
            Issue.record("not an overlay")
            return
        }
        #expect(model.apply(cursor: body.cursor, colour: body.colour, agent: cleared.agent) == [.hideAll])
        #expect(model.apply(cursor: point(1, 1), colour: "#5b8def", agent: OverlayModel.sessionAgent) == [])
        #expect(model.agents == ["agt_a"])
    }

    @Test func capsAtEight() {
        var model = OverlayModel()
        for index in 0..<8 {
            _ = model.apply(cursor: point(index, 0), colour: "#5b8def", agent: "agt_\(index)")
        }
        #expect(!model.overflowed)
        #expect(model.apply(cursor: point(9, 0), colour: "#5b8def", agent: "agt_9") == [])
        #expect(model.overflowed)
        #expect(model.agents.count == 8)
        #expect(model.stopAll() == [.hideAll])
    }

    @Test func afterAStopNothingShowsAgain() {
        var model = OverlayModel()
        _ = model.apply(cursor: point(1, 1), colour: "#5b8def", agent: "agt_a")
        #expect(model.stopAll() == [.hideAll])
        #expect(model.isLatched)
        #expect(model.apply(cursor: point(1, 1), colour: "#5b8def", agent: "agt_a") == [])
        #expect(model.apply(cursor: point(1, 1), colour: "#5b8def", agent: "agt_new") == [])
    }

    @Test func compactKeepsCreatesAndOnlyTheNewestPerAgent() {
        let commands: [OverlayCommand] = [
            .create(agent: "a"), .place(agent: "a", x: 1, y: 1, colour: .fallback),
            .create(agent: "b"), .place(agent: "b", x: 5, y: 5, colour: .fallback),
            .place(agent: "a", x: 2, y: 2, colour: .fallback), .hide(agent: "b"),
        ]
        #expect(
            OverlayCommand.compact(commands) == [
                .create(agent: "a"), .create(agent: "b"), .place(agent: "a", x: 2, y: 2, colour: .fallback),
                .hide(agent: "b"),
            ])
        #expect(
            OverlayCommand.compact(commands + [.hideAll]) == [
                .create(agent: "a"), .create(agent: "b"), .hideAll,
            ])
    }

    @Test(arguments: ["#5b8def", "#000000", "#ffffff"])
    func validColours(_ hex: String) {
        #expect(OverlayColour(hex: hex) != nil)
    }

    @Test(arguments: ["#5B8DEF", "5b8def", "#5b8de", "#5b8deff", "#5b8deg", "", "#5b8de\n"])
    func invalidColoursFallBack(_ hex: String) {
        #expect(OverlayColour(hex: hex) == nil)
        #expect(OverlayColour.parse(hex) == .fallback)
    }
}

@Suite struct OverlayGeometryTests {
    static let size = CGSize(width: 28, height: 28)
    static let primary = CGRect(x: 0, y: 0, width: 1440, height: 900)

    @Test func flipsYOnThePrimaryAndCentresOnTheHotSpot() {
        let frame = OverlayGeometry.frame(x: 100, y: 200, size: Self.size, screens: [Self.primary])
        #expect(frame == CGRect(x: 86, y: 686, width: 28, height: 28))
    }

    @Test func aSecondaryDisplayAboveTheLeftAndBelow() {
        let above = CGRect(x: 0, y: 900, width: 1920, height: 1080)  // AX y is negative there
        let left = CGRect(x: -1280, y: 0, width: 1280, height: 800)
        let below = CGRect(x: 0, y: -1080, width: 1920, height: 1080)
        let screens = [Self.primary, above, left, below]
        #expect(OverlayGeometry.frame(x: 500, y: -500, size: Self.size, screens: screens)?.midY == 1400)
        #expect(OverlayGeometry.frame(x: -640, y: 400, size: Self.size, screens: screens)?.midX == -640)
        #expect(OverlayGeometry.frame(x: 500, y: 1500, size: Self.size, screens: screens)?.midY == -600)
    }

    @Test func offEveryScreenIsHidden() {
        #expect(OverlayGeometry.frame(x: 5000, y: 10, size: Self.size, screens: [Self.primary]) == nil)
        #expect(OverlayGeometry.frame(x: 10, y: -10, size: Self.size, screens: [Self.primary]) == nil)
        #expect(OverlayGeometry.frame(x: 10, y: 10, size: Self.size, screens: []) == nil)
        #expect(OverlayGeometry.frame(x: 10, y: 10, size: .zero, screens: [Self.primary]) == nil)
    }

    @Test func theTopLeftEdgeIsOnScreen() {
        #expect(OverlayGeometry.frame(x: 0, y: 1, size: Self.size, screens: [Self.primary]) != nil)
    }
}

enum WireFixtureLine {
    static func message(_ name: String) throws -> HCMessage {
        let url = OverlayPaths.app.deletingLastPathComponent()
            .appendingPathComponent("protocol/fixtures/valid/\(name).json")
        let text = try String(contentsOf: url, encoding: .utf8).trimmingCharacters(
            in: .whitespacesAndNewlines)
        return try HCMessage.decode(line: Data(text.utf8))
    }
}
