import Foundation
import HCAccess
import HCAccessTestSupport
import Testing

/// F034: the stop latch is checked at the budget's points, before every backend call.
@Suite struct HCAccessCancelTests {
    static func buttons(_ count: Int) -> FakeAXBackend {
        let fake = FakeAXBackend()
        let window = fake.add(element("AXWindow"))
        for index in 0..<count {
            fake.add(element("AXButton", title: "b\(index)"), under: window)
        }
        return fake
    }

    @Test(arguments: [1, 7, 40])
    func noBackendCallAfterTheLatchFlips(_ after: Int) {
        let fake = Self.buttons(50)
        var calls = 0
        var flippedAt: Int?
        fake.onCall = { _ in
            calls += 1
            if calls == after { flippedAt = calls }
        }
        let result = Walker.walk(
            pid: 4242, backend: fake, limits: WalkLimits(), clock: FakeClock(),
            isCancelled: { flippedAt != nil })
        #expect(result.cancelled)
        #expect(calls == after)  // the call that flipped it ran; nothing after it
        #expect(result.reason == nil)  // no wire truncation reason is invented for a stop
    }

    @Test func cancelledBeforeTheFirstCallReadsNothing() {
        let fake = Self.buttons(3)
        let result = Walker.walk(
            pid: 4242, backend: fake, limits: WalkLimits(), clock: FakeClock(), isCancelled: { true })
        #expect(result.cancelled && result.rows.isEmpty)
        #expect(fake.calls.isEmpty)
    }

    @Test func neverCancelledWalksAsBefore() {
        let fake = Self.buttons(3)
        let plain = Walker.walk(pid: 4242, backend: fake, limits: WalkLimits(), clock: FakeClock())
        #expect(!plain.cancelled && plain.rows.count == 4)
    }
}
