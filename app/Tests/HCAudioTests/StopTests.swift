import Foundation
import HCAudio
import HCAudioTestSupport
import HCProtocol
import Testing

/// The stop latch, stopNow, private mode, and stop/cancel/end during a pending begin (Rev 2 item 1).
extension HCAudioTests {
    @Test func latchSetBeforeBeginRefusesWithNoCalls() async {
        let rig = Rig()
        rig.latch.set()
        #expect(await rig.controller.begin() == .refused(.stopped))
        #expect(rig.log.calls.isEmpty)
    }

    @Test func latchMidUtteranceStopsEverythingAndSendsNothingMore() async throws {
        let rig = Rig()
        await rig.listen()
        let session = try #require(rig.session)
        session.yield(.fake("add", startMs: 0, endMs: 400))
        await eventually { rig.partials.count == 1 }
        rig.clock.advance(by: .milliseconds(200))
        session.yield(.fake("add milk", startMs: 0, endMs: 900))
        await eventually { rig.partials.count == 2 }
        rig.audio.deliver(ms: 100)
        let fedBefore = session.fed.count
        rig.latch.set()
        rig.audio.deliver(ms: 100)
        await eventually { rig.log.calls.contains("cancel") }
        session.yield(.fake("add milk now", startMs: 0, endMs: 1200, finalizedThroughMs: 1200))
        session.endStream()
        rig.controller.end()
        await settle()
        #expect(rig.partials.count == 2)
        #expect(rig.finals.isEmpty)
        #expect(session.fed.count == fedBefore)
        #expect(rig.log.calls.contains("stop"))
        #expect(!rig.log.calls.contains("finish"))
        #expect(rig.statuses.all.last == .stopped)
        #expect(rig.spans.all.last?.outcome == .stopped)
    }

    @Test func latchSeenByTickStopsAQuietUtterance() async {
        let rig = Rig()
        await rig.listen()
        rig.latch.set()
        rig.controller.tick()
        await eventually { rig.log.calls.contains("cancel") }
        #expect(rig.statuses.all.last == .stopped)
    }

    @Test func latchDuringFinishingDropsTheAssembledFinal() async throws {
        let rig = Rig()
        rig.speech.finishTakes = .milliseconds(50)
        await rig.listen()
        let session = try #require(rig.session)
        session.yield(.fake("add milk", startMs: 0, endMs: 900, finalizedThroughMs: 900))
        await eventually { rig.partials.count == 1 }
        rig.controller.end()
        await eventually { rig.clock.sleeping == 1 }
        rig.latch.set()
        rig.clock.advance(by: .milliseconds(50))
        await settle()
        #expect(rig.finals.isEmpty)
        #expect(rig.statuses.all.last == .stopped)
    }

    @Test func latchFlippingRightBeforeSendIsHonoured() async throws {
        let rig = Rig()
        await rig.listen()
        let session = try #require(rig.session)
        let readsSoFar = rig.latch.readCount
        // The result check reads the latch once, then the pre-send check reads it again: flip on that one.
        rig.latch.flipOnRead = readsSoFar + 2
        session.yield(.fake("add", startMs: 0, endMs: 400))
        await eventually { rig.statuses.all.last == .stopped }
        #expect(rig.sent.all.isEmpty)
    }

    @Test func stopNowIsTheLatchPath() async throws {
        let rig = Rig()
        await rig.listen()
        let session = try #require(rig.session)
        rig.controller.stopNow()
        await eventually { rig.log.calls.contains("cancel") }
        session.yield(.fake("add", startMs: 0, endMs: 400))
        await settle()
        #expect(rig.sent.all.isEmpty)
        #expect(rig.statuses.all.last == .stopped)
        #expect(!rig.audio.isRunning)
    }

    @Test func invalidPrivateModeFailsClosedAndAPrivateAppStillListens() async {
        let closed = Rig()
        closed.privacy = .invalid
        #expect(await closed.controller.begin() == .refused(.privateModeInvalid))
        #expect(closed.log.calls.isEmpty)
        let open = Rig()
        open.privacy = .app("dev.hcfixture.FixtureApp")
        #expect(await open.controller.begin() == .listening)
    }

    // MARK: - Rev 2 item 1: a pending begin

    private enum Interrupt { case latch, cancel, end, stopNow }

    private static func interruptPendingStart(_ how: Interrupt) async -> (Rig, ListenStatus) {
        let rig = Rig()
        _ = await rig.controller.begin()  // caches the probe; this utterance is then cancelled
        rig.controller.cancel()
        await eventually { rig.log.calls.last == "cancel" }
        rig.speech.startTakes = .milliseconds(80)
        let before = rig.log.calls.count
        let sentBefore = rig.sent.all.count
        let begin = Task { await rig.controller.begin() }
        await eventually { rig.clock.sleeping == 1 }
        rig.clock.advance(by: .milliseconds(40))
        switch how {
        case .latch: rig.latch.set()
        case .cancel: rig.controller.cancel()
        case .end: rig.controller.end()
        case .stopNow: rig.controller.stopNow()
        }
        rig.clock.advance(by: .milliseconds(40))
        let status = await begin.value
        await settle()
        #expect(Array(rig.log.calls.dropFirst(before)) == ["permission", "startSession", "cancel"])
        #expect(rig.sent.all.count == sentBefore)
        return (rig, status)
    }

    @Test func latchDuringAPendingStartNeverStartsTheMic() async {
        let (rig, status) = await Self.interruptPendingStart(.latch)
        #expect(status == .stopped)
        #expect(rig.log.calls.filter { $0 == "start" }.count == 1)
    }

    @Test func cancelDuringAPendingStartNeverStartsTheMic() async {
        let (_, status) = await Self.interruptPendingStart(.cancel)
        #expect(status == .cancelled)
    }

    @Test func endDuringAPendingStartNeverStartsTheMic() async {
        let (rig, status) = await Self.interruptPendingStart(.end)
        #expect(status == .cancelled)
        #expect(rig.finals.isEmpty)
    }

    @Test func stopNowDuringAPendingStartNeverStartsTheMic() async {
        let (_, status) = await Self.interruptPendingStart(.stopNow)
        #expect(status == .stopped)
    }

    @Test func theExactFirstUtteranceLogWhenTheLatchHitsAPendingStart() async {
        let rig = Rig()
        rig.speech.startTakes = .milliseconds(80)
        let begin = Task { await rig.controller.begin() }
        await eventually { rig.clock.sleeping == 1 }
        rig.clock.advance(by: .milliseconds(40))
        rig.latch.set()
        rig.clock.advance(by: .milliseconds(40))
        #expect(await begin.value == .stopped)
        await settle()
        #expect(rig.log.calls == ["permission", "probe", "startSession", "cancel"])
        #expect(rig.sent.all.isEmpty)
    }

    @Test func aSecondBeginWhileStartingIsBusyAndTheFirstThenListens() async {
        let rig = Rig()
        rig.speech.startTakes = .milliseconds(80)
        let begin = Task { await rig.controller.begin() }
        await eventually { rig.clock.sleeping == 1 }
        #expect(await rig.controller.begin() == .refused(.busy))
        rig.clock.advance(by: .milliseconds(80))
        #expect(await begin.value == .listening)
    }

    @Test func latchDuringASlowProbeNeverStartsASession() async {
        let rig = Rig()
        rig.speech.probeTakes = .milliseconds(80)
        let begin = Task { await rig.controller.begin() }
        await eventually { rig.clock.sleeping == 1 }
        rig.latch.set()
        rig.clock.advance(by: .milliseconds(80))
        #expect(await begin.value == .stopped)
        #expect(rig.log.calls == ["permission", "probe"])
    }
}
