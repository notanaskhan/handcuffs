import Foundation
import HCAccess
import HCProtocol
import Testing

/// F065 classification (contract "Classification"): exact thresholds, pure.
extension HCAccessWalkTests {
    @Test(arguments: [
        (40, 10, 10, ObservationCapability.axRich),
        (39, 10, 10, .axPartial),
        (40, 9, 10, .axPartial),
        (40, 10, 9, .axPartial),  // 9/40 < 1/4
        (39, 9, 39, .opaque),
        (0, 0, 0, .opaque),
        (24, 6, 4, .opaque),  // Cursor before the flag
        (13, 3, 2, .opaque),  // Granola
        (500, 179, 155, .axRich),  // Cursor after the flag
    ])
    func shapeThresholds(_ rows: Int, _ actionable: Int, _ named: Int, _ expected: ObservationCapability) {
        #expect(
            ElectronShape.classify(ShapeMeasure(rows: rows, actionable: actionable, named: named)) == expected
        )
    }

    @Test func blindEditorsAndDegradedWalksAreNeverRich() {
        let rich = ShapeMeasure(rows: 60, actionable: 30, named: 30)
        #expect(ElectronShape.classify(rich) == .axRich)
        var blind = rich
        blind.blindEditor = true
        #expect(ElectronShape.classify(blind) == .axPartial)
        var degraded = rich
        degraded.degraded = true
        #expect(ElectronShape.classify(degraded) == .axPartial)
    }

    @Test(arguments: [
        (24, 47, false), (24, 48, true), (5, 24, false), (5, 25, true), (0, 19, false), (0, 20, true),
    ])
    func growthNeedsDoubleAndTwentyMore(_ baseline: Int, _ rows: Int, _ grew: Bool) {
        #expect(ElectronShape.grew(baselineRows: baseline, rows: rows) == grew)
    }

    @Test func measureCountsTheWalksRows() {
        func row(
            _ role: String, label: String? = nil, editable: Bool = false, value: String? = nil, w: Int = 10,
            h: Int = 10
        )
            -> WalkRow
        {
            var row = WalkRow(
                role: role, label: label, value: value, frame: WalkFrame(x: 0, y: 0, w: w, h: h))
            if editable { row.flags = [.editable] }
            return row
        }
        let walk = WalkResult(rows: [
            row("AXWindow", label: "Main"), row("AXButton", label: "Go"), row("AXButton"),
            row("AXTextField", editable: true), row("AXTextField"),
            row("AXTextArea", editable: true, value: "", w: 200, h: 100),
        ])
        let measure = ElectronShape.measure(walk)
        #expect(measure.rows == 6)
        #expect(measure.actionable == 4)
        #expect(measure.named == 2)
        #expect(measure.blindEditor)
        #expect(!measure.degraded)
        var secure = row("AXTextArea", label: "P", editable: true, w: 800, h: 600)
        secure.secure = true
        let sealed = ElectronShape.measure(WalkResult(rows: [secure]))
        #expect(!sealed.blindEditor && sealed.named == 0)
        #expect(ElectronShape.measure(WalkResult(rows: [], truncated: true, reason: .budget)).degraded)
        #expect(ElectronShape.measure(WalkResult(rows: [], truncated: true, reason: .timeout)).degraded)
        #expect(!ElectronShape.measure(WalkResult(rows: [], truncated: true, reason: .cap)).degraded)
        #expect(ElectronShape.measure(WalkResult(rows: [], errors: 1)).degraded)
    }

    @Test func axFlagResultsMapFromAXErrors() {
        #expect(AXFlagResult.from(code: 0) == .ok)
        #expect(AXFlagResult.from(code: -25_211) == .untrusted)
        #expect(AXFlagResult.from(code: -25_208) == .unsupported(-25_208))
        #expect(AXFlagResult.from(code: -25_205) == .unsupported(-25_205))
        #expect(AXFlagResult.from(code: -25_204) == .maybeApplied)
        #expect(AXFlagResult.from(code: -25_200) == .failed(-25_200))
    }
}
