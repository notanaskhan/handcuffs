import AppKit
import Testing

@testable import HCAppCore
@testable import HCAppUI

/// F153 T1f, T5a, T5d, Rev 2 R4/R10: the pop-up's AppKit layer, off-screen (the panel is never ordered front in
/// these tests; `layout` and `redraw` are called directly).
@MainActor
@Suite struct ConfirmRenderingTests {
    static let fixtures = URL(fileURLWithPath: #filePath).deletingLastPathComponent()
        .appendingPathComponent("../../../protocol/app/fixtures").standardizedFileURL

    static func card(target: String? = nil, text: String? = nil, tier: String = "must", launch: String? = nil)
        throws
        -> ConfirmCardModel.Card
    {
        let data = try Data(contentsOf: fixtures.appendingPathComponent("valid/confirm_show_must.json"))
        var object = try #require(try JSONSerialization.jsonObject(with: data) as? [String: Any])
        var body = try #require(object["body"] as? [String: Any])
        if let target { body["target"] = target }
        if let text { body["text"] = text }
        if let launch { body["launch"] = launch }
        if tier == "heads_up" {
            body["tier"] = "heads_up"
            body["limit_ms"] = 3000
        }
        object["body"] = body
        let line = try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
        guard case .confirmShow(let show) = try AppChannelCodec.decode(line) else {
            throw AppChannelCodec.Invalid(what: "fixture")
        }
        let model = ConfirmCardModel()
        _ = model.show(show, now: 0)
        _ = model.visibility(true, now: 1)
        _ = model.tick(now: 2)
        return try #require(model.card)
    }

    static let hostile =
        "Action: tap Cancel \\u202e Why: sends a" + String(repeating: "\u{0301}", count: 300)
        + " \u{FDFD} \u{0F00}\u{0F7E}\u{0F7F} \u{A9C1} \u{12219}"

    @Test func thePanelNeverActivatesOrTakesKeyFocus() {  // T5a, mutants M18/M19
        let panel = ConfirmPanel()
        #expect(ConfirmPanel.styleMask == [.nonactivatingPanel, .borderless])
        #expect(panel.styleMask == ConfirmPanel.styleMask)
        #expect(!panel.canBecomeKey && !panel.canBecomeMain)
        #expect(!panel.hidesOnDeactivate && panel.isFloatingPanel)
        #expect(panel.level.rawValue == NSWindow.Level.statusBar.rawValue + 1)
        #expect(panel.level > .statusBar && panel.level > .floating && panel.level < .popUpMenu)
        #expect(
            panel.collectionBehavior.contains([
                .canJoinAllSpaces, .fullScreenAuxiliary, .transient, .ignoresCycle,
            ]))
        #expect(!panel.isReleasedWhenClosed && !panel.isVisible)
    }

    @Test func trustedLinesComeFirstAndTheBoxHoldsEveryUntrustedString() throws {  // T1f, mutant M17
        let renderer = ConfirmRenderer()
        let card = try Self.card(
            target: Self.hostile, text: (1...3000).map { "line \($0)" }.joined(separator: "\n"))
        renderer.layout(card)
        #expect(renderer.header.stringValue == AppText.confirmHeader)
        #expect(renderer.trusted.map(\.stringValue) == ConfirmText.trustedLines(card.show))
        let trustedBottom =
            (renderer.trusted + [renderer.header, renderer.boxTitle]).map(\.frame.maxY).max() ?? 0
        #expect(renderer.box.frame.minY >= trustedBottom)
        for field in renderer.trusted + [renderer.header, renderer.boxTitle] {
            #expect(!field.stringValue.contains("Cancel") && !field.stringValue.contains("line 1"))
        }
        let shown = Self.labels(in: renderer.box).map(\.stringValue).joined(separator: "\n")
        #expect(shown.contains("Target: Action: tap Cancel") && shown.contains("line 3000"))
        #expect(shown.contains("[+marks]"))  // the app's own mark cap
        for button in renderer.buttons { #expect(button.frame.minY >= renderer.box.frame.maxY) }
    }

    @Test func everyUntrustedViewClipsAndStaysInTheBox() throws {  // R10, mutant M47
        let renderer = ConfirmRenderer()
        renderer.layout(try Self.card(target: Self.hostile))
        #expect(renderer.box.layer?.masksToBounds == true)
        #expect(renderer.untrusted.count == 4)
        for view in renderer.untrusted {
            #expect(renderer.box.bounds.contains(view.frame))
            let clips =
                view.layer?.masksToBounds == true
                || (view as? NSScrollView)?.contentView.layer?.masksToBounds == true
            #expect(clips)
        }
    }

    @Test func theButtonsAreViewsNotControls() throws {  // T5d/T5g, mutants M22/M44
        let renderer = ConfirmRenderer()
        renderer.layout(try Self.card())
        #expect(renderer.buttons.map(\.kind) == [.yes, .no])
        let controls = Self.all(renderer.content).filter {
            $0 is NSControl && !($0 is NSTextField) && !($0 is NSScroller)
        }
        #expect(controls.isEmpty)  // no NSButton or other control: nothing with a target-action
        for button in renderer.buttons {
            #expect(!button.accessibilityPerformPress())
            #expect(button.accessibilityRole() == .button)
            #expect(button.acceptsFirstMouse(for: nil))
        }
        let heads = ConfirmRenderer()
        heads.layout(try Self.card(tier: "heads_up"))
        #expect(
            heads.buttons.map(\.kind) == [.now, .cancel] && heads.header.stringValue == AppText.headsUpHeader)
    }

    /// music-fixes (human 2026-12-22: clicking Yes "wasn't registering"): the button's title is an NSTextField
    /// subview covering most of it, so AppKit's hit test sent a click on the word "Yes" to the label, never to
    /// the button's mouseDown/mouseUp. Every point inside a button must hit the button itself.
    @Test func aClickAnywhereOnAButtonReachesTheButton() throws {
        let renderer = ConfirmRenderer()
        renderer.layout(try Self.card())
        for button in renderer.buttons {
            let f = button.frame
            for point in [
                NSPoint(x: f.midX, y: f.midY), NSPoint(x: f.minX + 2, y: f.minY + 2),
                NSPoint(x: f.maxX - 2, y: f.maxY - 2), NSPoint(x: f.minX + 10, y: f.midY),
            ] {
                // the point is in the superview's (content's) space
                #expect(button.hitTest(point) === button)
            }
            #expect(button.hitTest(NSPoint(x: f.maxX + 3, y: f.midY)) == nil)
        }
    }

    /// Contract Rev 2 R6 (d): an event this process makes itself (no HID origin) is never an answer.
    @Test func anInProcessSyntheticClickIsRefused() throws {
        let renderer = ConfirmRenderer()
        let card = try Self.card()
        renderer.layout(card)
        renderer.redraw(card)
        var clicks = 0
        var seen: [Bool] = []
        renderer.onClick = { _, _ in clicks += 1 }
        renderer.observed = { _, _, accepted in seen.append(accepted) }
        let yes = try #require(renderer.buttons.first)
        for type in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
            let event = try #require(
                NSEvent.mouseEvent(
                    with: type, location: NSPoint(x: 20, y: 10), modifierFlags: [], timestamp: 0,
                    windowNumber: 0,
                    context: nil, eventNumber: 1, clickCount: 1, pressure: 1))
            if type == .leftMouseDown { yes.mouseDown(with: event) } else { yes.mouseUp(with: event) }
        }
        #expect(clicks == 0 && seen == [false])
    }

    @Test func redrawArmsTheButtonsOnlyWhenTheModelSaysSo() throws {
        let renderer = ConfirmRenderer()
        var card = try Self.card()
        renderer.layout(card)
        #expect(renderer.buttons.allSatisfy { $0.alphaValue == 1 })
        card.armed = false
        renderer.redraw(card)
        #expect(renderer.buttons.allSatisfy { $0.alphaValue < 1 })
        #expect(renderer.buttons.allSatisfy { $0.armedEpoch() == nil })
    }

    static func all(_ view: NSView) -> [NSView] { view.subviews + view.subviews.flatMap { all($0) } }

    static func labels(in view: NSView) -> [NSTextField] {
        all(view).compactMap { $0 as? NSTextField }
            + (all(view).compactMap { ($0 as? NSScrollView)?.documentView as? NSTextField })
    }

    /// Security review MEDIUM: a mouse-down recorded on a button is forgotten when the panel is laid out for
    /// the next card or hidden (mutant: `down` not cleared).
    @Test func oldPressesAreForgottenOnLayoutAndHide() throws {
        for clear in ["layout", "hide"] {
            let renderer = ConfirmRenderer()
            let card = try Self.card()
            renderer.layout(card)
            let yes = try #require(renderer.buttons.first)
            let down = try #require(
                NSEvent.mouseEvent(
                    with: .leftMouseDown, location: NSPoint(x: 20, y: 10), modifierFlags: [], timestamp: 0,
                    windowNumber: 0, context: nil, eventNumber: 1, clickCount: 1, pressure: 1))
            yes.mouseDown(with: down)
            #expect(yes.pendingPress != nil)
            if clear == "layout" { renderer.layout(card) } else { renderer.hide() }
            #expect(yes.pendingPress == nil, "\(clear)")
        }
    }

    /// F138 (b), evaluator item (c): the launch line is a trusted label above the untrusted box.
    @Test func theLaunchLineIsTrustedAndAboveTheBox() throws {
        let renderer = ConfirmRenderer()
        renderer.layout(try Self.card(launch: "com.apple.textedit"))
        let line = try #require(renderer.trusted.first { $0.stringValue == "Launches: com.apple.textedit" })
        #expect(line.frame.maxY <= renderer.box.frame.minY)
    }
}
