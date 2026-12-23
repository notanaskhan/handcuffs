import CoreGraphics
import Foundation
import HCProtocol
import Testing

@testable import HCOverlay

/// vision-p2 (ADR 0076): the overlay notice is drawn as a short label beside the cursor ("Atlas · Clicking").
@Suite struct OverlayLabelTests {
    @Test func aPlaceCarriesTheNoticeAsItsLabel() {
        var model = OverlayModel()
        _ = model.apply(cursor: nil, colour: "#5b8def", agent: "agt_nova")
        let got = model.apply(
            cursor: Point(x: 10, y: 20), colour: "#5b8def", agent: "agt_nova", notice: "Atlas · Clicking")
        #expect(
            got == [
                .place(
                    agent: "agt_nova", x: 10, y: 20, colour: OverlayModelTests.blue, label: "Atlas · Clicking"
                )
            ])
    }

    @Test func labelsAreCleanedAndCapped() {
        #expect(OverlayModel.label(nil) == nil)
        #expect(OverlayModel.label("  \u{202E}\n ") == nil)
        #expect(OverlayModel.label("Atlas\u{202E} · Typing\n") == "Atlas · Typing")
        let long = String(repeating: "x", count: 60)
        let capped = OverlayModel.label(long)
        #expect(capped?.count == OverlayModel.labelMax && capped?.hasSuffix("…") == true)
    }

    @Test func theNewestPlaceWinsWithItsLabel() {
        let a = OverlayCommand.place(agent: "a", x: 1, y: 1, colour: .fallback, label: "Atlas · Clicking")
        let b = OverlayCommand.place(agent: "a", x: 2, y: 2, colour: .fallback, label: "Atlas · Typing")
        #expect(OverlayCommand.compact([.create(agent: "a"), a, b]) == [.create(agent: "a"), b])
    }
}
