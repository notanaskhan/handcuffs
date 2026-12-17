import Foundation
import HCProtocol
import HCReach
import Testing

/// F023 Rev 2 item 4 (F026 LOW follow-up): `WindowStateReads.collect` checks its budget before every
/// attribute read and stops at the first AX timeout. Fake clock and fake hung windows only.
extension HCReachTests {
    /// A fake clock in seconds; each read advances it by `cost(window, attr, now)`.
    private final class Clock {
        var now = 0.0
        var starts: [Double] = []
    }

    private func run(
        _ windows: [Int], budget: Double = 0.300, clock: Clock,
        cost: @escaping (Int, WindowAttr, Double) -> Double,
        result: @escaping (Int, WindowAttr) -> WindowRead = { _, attr in
            attr == .position ? .point(1, 2) : attr == .size ? .size(30, 40) : .flag(false)
        }
    ) -> [AXWindowState] {
        WindowStateReads.collect(
            windows, timeout: 0.150, budget: budget, start: 0, now: { clock.now },
            setTimeout: { _, _ in true },
            read: { window, attr in
                clock.starts.append(clock.now)
                clock.now += cost(window, attr, clock.now)
                return result(window, attr)
            })
    }

    @Test func collectChecksTheBudgetBeforeEveryAttributeRead() {
        let clock = Clock()
        let states = run([1, 2, 3], clock: clock) { _, _, _ in 0.1 }
        // Reads start at 0, 0.1, 0.2; the check at 0.3 stops before window 1's fourth read.
        #expect(clock.starts == [0, 0.1, 0.2])
        #expect(states.count == 1)
        #expect(states[0].bounds == Rect(x: 1, y: 2, w: 30, h: 40))
        #expect(states[0].minimized == false)
        #expect(states[0].fullscreen == nil)
    }

    /// A hung window whose read takes the full 150 ms timeout just before the deadline → the whole
    /// collect ends by budget + 150 ms.
    @Test func hungWindowWorstCaseIsTheBudgetPlusOneTimeout() {
        let clock = Clock()
        _ = run([1, 2, 3, 4, 5], clock: clock) { window, _, now in
            window == 3 && now >= 0.29 ? 0.150 : 0.01
        }
        #expect(clock.now <= 0.300 + 0.150 + 1e-9)
        #expect(clock.starts.allSatisfy { $0 < 0.300 })
    }

    @Test func collectStopsAfterTheFirstTimeout() {
        let clock = Clock()
        var reads: [String] = []
        let states = run(
            [1, 2, 3], clock: clock, cost: { _, _, _ in 0.150 },
            result: { window, attr in
                reads.append("\(window) \(attr)")
                return window == 1 && attr == .size ? .timedOut : .point(5, 5)
            })
        #expect(reads == ["1 position", "1 size"])
        #expect(states.count == 1)
        #expect(states[0].bounds == nil)
        #expect(states[0].minimized == nil)
        #expect(clock.now <= 0.300 + 0.150)
    }

    @Test func badBoundsAreUnknownNeverATrap() {
        let clock = Clock()
        for (position, size) in [
            (WindowRead.point(.nan, 0), WindowRead.size(10, 10)),
            (.point(0, 0), .size(.infinity, 10)),
            (.point(1e300, 0), .size(10, 10)),
            (.point(0, 0), .size(-5, 10)),
            (.flag(true), .size(10, 10)),
        ] {
            let states = run(
                [1], clock: clock, cost: { _, _, _ in 0 },
                result: { _, attr in attr == .position ? position : attr == .size ? size : .unknown })
            #expect(states.count == 1)
            #expect(states.first?.bounds == nil, "\(position) \(size)")
        }
    }

    @Test func realWorkspaceReadsEachAttributeThroughCollect() throws {
        let name = "Real" + "Workspace"
        let text = try ReachPaths.read(ReachPaths.sources.appendingPathComponent("\(name).swift"))
        #expect(text.contains("kAXErrorCannotComplete") || text.contains(".cannotComplete"))
        #expect(text.contains("read: { window, attr in"))
    }
}
