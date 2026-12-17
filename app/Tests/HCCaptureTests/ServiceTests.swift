import CoreGraphics
import Foundation
import HCCapture
import HCCaptureTestSupport
import Testing

/// Test step 1 (service half) and test step 2, "Capture time span recorded", on a manual clock.
extension HCCaptureTests {
    private static func timed(list: Int, capture: Int) -> (FakeCaptureBackend, ManualCaptureClock) {
        let clock = ManualCaptureClock()
        let fake = Fixture.backend()
        fake.clock = clock
        fake.listTakes = .milliseconds(list)
        fake.captureTakes = .milliseconds(capture)
        return (fake, clock)
    }

    @Test func spanRecordsEachStageFromTheInjectedClock() async throws {
        let (fake, clock) = Self.timed(list: 20, capture: 40)
        let frame = try #require(await Fixture.service(fake, clock: clock).capture(Fixture.request()).frame)
        #expect(frame.span.name == "capture")
        #expect(frame.span.agent == Fixture.agent)
        #expect(frame.span.listUs == 20_000)
        #expect(frame.span.captureUs == 40_000)
        #expect(frame.span.encodeUs == 0)
        #expect(frame.span.totalUs == 60_000)
        #expect(frame.span.stage == .done)
    }

    @Test func budgetSpentByListingSkipsTheCapture() async {
        let (fake, clock) = Self.timed(list: 300, capture: 0)
        let outcome = await Fixture.service(fake, clock: clock).capture(Fixture.request())
        #expect(outcome.refusal == .timedOut)
        #expect(outcome.frame == nil)
        #expect(outcome.span.listUs == 300_000)
        #expect(outcome.span.totalUs == 300_000)
        #expect(!fake.calls.contains { if case .capture = $0 { true } else { false } })
    }

    @Test func budgetSpentByCaptureDiscardsTheFrame() async {
        let (fake, clock) = Self.timed(list: 100, capture: 200)
        let outcome = await Fixture.service(fake, clock: clock).capture(Fixture.request())
        #expect(outcome.refusal == .timedOut)
        #expect(outcome.span.listUs == 100_000)
        #expect(outcome.span.captureUs == 200_000)
        #expect(outcome.span.stage == .capture)
    }

    @Test func captureFinishingAtTheBudgetIsReturned() async throws {
        let (fake, clock) = Self.timed(list: 100, capture: 150)
        let frame = try #require(await Fixture.service(fake, clock: clock).capture(Fixture.request()).frame)
        #expect(frame.span.totalUs == 250_000)
    }

    /// Rev 2: encoding runs after the last budget check; its time counts in `totalUs` and can't time out.
    @Test func encodeTimeIsCountedInTotalButNeverTimesOut() async throws {
        let (fake, clock) = Self.timed(list: 100, capture: 149)
        let service = CaptureService(
            backend: fake, clock: clock, privacy: .off, own: OwnProcesses(pids: [1], bundleIDs: []),
            limits: .standard,
            encode: { image, limits in
                clock.advance(by: .milliseconds(12))
                return try FrameEncoder.encode(image, limits: limits)
            })
        let frame = try #require(await service.capture(Fixture.request()).frame)
        #expect(frame.span.encodeUs == 12_000)
        #expect(frame.span.totalUs == 261_000)
    }

    @Test func refusalsCarryASpanWithTheStageReached() async {
        let fake = Fixture.backend()
        fake.granted = false
        let outcome = await Fixture.service(fake).capture(Fixture.request())
        #expect(outcome.span.name == "capture")
        #expect(outcome.span.agent == Fixture.agent)
        #expect(outcome.span.stage == .preflight)
        #expect(outcome.span.totalUs == 0)
    }

    @Test func backendAskedForTheFittedSizeAndFrameIsWithinBounds() async throws {
        let fake = Fixture.backend()
        let frame = try #require(await Fixture.service(fake).capture(Fixture.request()).frame)
        #expect(fake.calls.last == .capture(7, 1280, 800))
        let decoded = try decode(frame.jpeg)
        #expect(decoded.width == 1280 && decoded.height == 800)
        #expect(frame.pixelWidth == 1280 && frame.pixelHeight == 800)
        #expect(frame.jpeg.count <= 409_600)
        #expect(frame.quality == 0.6)
    }

    /// Defence in depth: a backend that ignores the requested size still yields a bounded frame.
    @Test func sizeIgnoringBackendIsStillDownscaled() async throws {
        let fake = Fixture.backend()
        let noise = SyntheticFrames.noise(2880, 1800)
        fake.image = { _, _, _ in noise }
        let frame = try #require(await Fixture.service(fake).capture(Fixture.request()).frame)
        let decoded = try decode(frame.jpeg)
        #expect(decoded.width == 1280 && decoded.height == 800)
        #expect(frame.jpeg.count <= 409_600)
    }

    @Test func tooLargeIsRefusedWithoutAFrame() async throws {
        let fake = Fixture.backend()
        fake.image = { _, w, h in SyntheticFrames.noise(w, h) }
        let service = Fixture.service(fake, limits: try CaptureLimits(maxBytes: 1024))
        let outcome = await service.capture(Fixture.request())
        #expect(outcome.refusal == .tooLarge)
        #expect(outcome.span.stage == .encode)
    }

    @Test func smallWindowIsNotUpscaled() async throws {
        let fake = Fixture.backend([Fixture.window(7, frame: CaptureRect(x: 0, y: 0, w: 150, h: 100))])
        fake.scales = [7: 2]
        let frame = try #require(await Fixture.service(fake).capture(Fixture.request()).frame)
        #expect(fake.calls.last == .capture(7, 300, 200))
        #expect(frame.pixelWidth == 300 && frame.pixelHeight == 200)
    }
}
