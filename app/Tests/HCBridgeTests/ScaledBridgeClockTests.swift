import Testing

@testable import HCBridge

/// The test-only clock used by the real-listener tests. Only lower bounds on wall time: a loaded machine
/// may run late, never early.
@Suite struct ScaledBridgeClockTests {
    @Test func nowReportsRealElapsedTimeDividedByScale() async throws {
        let real = ContinuousClock.now
        let clock = ScaledBridgeClock(scale: 4)
        try await Task.sleep(for: .milliseconds(80))
        let reported = clock.now
        let elapsed = ContinuousClock.now - real
        #expect(reported >= .milliseconds(20))
        #expect(reported <= elapsed / 4)
    }

    @Test func sleepUntilWaitsScaleTimesTheDeadlineInWallTime() async {
        let real = ContinuousClock.now
        let clock = ScaledBridgeClock(scale: 4)
        await clock.sleep(until: .milliseconds(50))
        #expect(ContinuousClock.now - real >= .milliseconds(200))
        #expect(clock.now >= .milliseconds(50))
    }

    @Test func sleepReturnsEarlyWhenCancelled() async {
        let clock = ScaledBridgeClock(scale: 4)
        let task = Task { await clock.sleep(until: .seconds(60)) }
        task.cancel()
        await task.value
        #expect(clock.now < .seconds(60))
    }
}
