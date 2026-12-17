import Foundation
import HCClient
import HCInput
import HCProtocol
import HCStop
import Testing

/// F036 § 2.2 (test steps 4 and 5, Rev 2 items 6-8): the client's answers to `arm`, `disarm` and `act`.
@Suite(.serialized) struct LiveHandlerTests {
    // MARK: - arm

    @Test func armWhenEverythingIsOkArmsAndAnswersTheArmsId() throws {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(rig.arm(id: "msg_thearmid000001")) }
        #expect(
            rig.replies.armResults == [
                ArmResultBody(replyTo: "msg_thearmid000001", status: .armed, reason: nil)
            ])
        #expect(rig.arming.isLive)
        for message in rig.replies.all { _ = try message.encodeCanonical() }  // schema-valid
    }

    static let healthCases: [(StopTapHealth, ArmRefusalReason)] = [
        (.absent(.off), .stopTapUnhealthy), (.absent(.noListenAccess), .stopTapUnhealthy),
        (.absent(.createFailed), .stopTapUnhealthy), (.unhealthy(.disabled), .stopTapUnhealthy),
        (.unhealthy(.noListenAccess), .stopTapUnhealthy), (.unhealthy(.secureInput), .secureInput),
    ]

    /// F136 review (b): `.ok` → none; `unhealthy(.secureInput)` → secure_input; any other non-ok →
    /// stop_tap_unhealthy.
    @Test(arguments: 0..<6) func armRefusalMapping(_ index: Int) {
        let (health, reason) = Self.healthCases[index]
        let rig = LiveRig()
        rig.setHealth(health)
        rig.onBridge { rig.handler.handle(rig.arm()) }
        #expect(rig.replies.armResults.map(\.reason) == [reason])
        #expect(rig.replies.armResults.map(\.status) == [.refused])
        #expect(!rig.arming.isLive && rig.arming.isIdle)
    }

    @Test func notTrustedIsRefusedBeforeTheTap() {
        let rig = LiveRig()
        rig.trusted = false
        rig.setHealth(.unhealthy(.secureInput))
        rig.onBridge { rig.handler.handle(rig.arm()) }
        #expect(rig.replies.armResults.map(\.reason) == [.notTrusted])  // mutant (j)
        #expect(!rig.arming.isLive)
    }

    @Test func stoppedComesFirst() {
        let rig = LiveRig()
        rig.trusted = false
        rig.setHealth(.absent(.off))
        rig.onBridge { rig.guardian.stop(.manual) }
        rig.onBridge { rig.handler.handle(rig.arm()) }
        #expect(rig.replies.armResults.map(\.reason) == [.stopped])  // mutant 13
    }

    @Test func aSecondArmInTheSameProcessIsUnavailable() {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(rig.arm(id: "msg_firstarm000001")) }
        rig.onBridge { rig.handler.handle(rig.arm(id: "msg_secondarm00001")) }
        #expect(rig.replies.armResults.map(\.reason) == [nil, .unavailable])
        #expect(rig.arming.isLive)  // the first period goes on
    }

    @Test func armAfterDisarmIsUnavailable() throws {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(rig.arm()) }
        let disarm = try rig.disarm()
        rig.onBridge { rig.handler.handle(disarm) }
        rig.onBridge { rig.handler.handle(rig.arm(id: "msg_rearm00000001")) }
        #expect(rig.replies.armResults.map(\.reason) == [nil, .unavailable])  // mutant 14 / (a)
        #expect(!rig.arming.isLive)
    }

    @Test func aStopRaceDuringTheArmEndsIt() {
        let rig = LiveRig()
        let latch = rig.latch
        let calls = Ledgerbook()
        rig.duringRefusal = {
            calls.add("poll")
            if calls.values.count == 2 { latch.trigger(reason: .doubleEsc) }  // lands after tryArm
        }
        rig.onBridge { rig.handler.handle(rig.arm()) }
        #expect(rig.replies.armResults.map(\.reason) == [.stopped])  // mutant 15
        #expect(!rig.arming.isLive)
    }

    @Test func aTapLossRightAfterTryArmEndsIt() {
        let rig = LiveRig()
        let calls = Ledgerbook()
        rig.duringRefusal = { [unowned rig] in
            calls.add("poll")
            if calls.values.count == 2 { rig.setHealth(.unhealthy(.secureInput)) }  // the second poll only
        }
        rig.onBridge { rig.handler.handle(rig.arm()) }
        #expect(calls.values == ["poll", "poll"])  // Rev 2 item 8: re-run after tryArm
        #expect(rig.replies.armResults.map(\.reason) == [.secureInput])
        #expect(!rig.arming.isLive)
    }

    @Test func armedOnlyAfterTryArmAndAFailedArmedSendEndsLiveAndReleases() {
        let rig = LiveRig()
        rig.replies.fail = true
        rig.onBridge { rig.handler.handle(rig.arm()) }
        #expect(rig.replies.armResults.map(\.status) == [.armed])  // attempted
        #expect(!rig.arming.isLive)
        #expect(rig.book.values.contains("log " + SessionGuard.liveEndedLine))
        #expect(!rig.latch.isStopped)
    }

    // MARK: - act (step 4)

    @Test func actWhileNotArmedIsRefusedNotArmed() throws {
        let rig = LiveRig()
        let act = try rig.act(id: "act_notarmed0001")
        rig.onBridge { rig.handler.handle(act) }
        #expect(rig.replies.actResults.map(\.actionId) == ["act_notarmed0001"])
        #expect(rig.replies.actResults.map(\.status) == [.refused])
        #expect(rig.replies.actResults.map(\.reason) == [.notArmed])
        #expect(rig.replies.all.map(\.agent) == [act.agent])
        for message in rig.replies.all { _ = try message.encodeCanonical() }
        #expect(rig.sink.attempts == 0)
    }

    @Test func actWhileArmedIsNotRunYet() throws {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(rig.arm()) }
        let act = try rig.act()
        rig.onBridge { rig.handler.handle(act) }
        #expect(rig.replies.actResults.map(\.status) == [.failed])
        #expect(rig.replies.actResults.map(\.reason) == [.unsupported])
        #expect(rig.sink.attempts == 0)  // nothing is ever posted here
        for message in rig.replies.all { _ = try message.encodeCanonical() }
    }

    @Test func actAfterDisarmIsNotArmed() throws {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(rig.arm()) }
        let disarm = try rig.disarm(.quit)
        rig.onBridge { rig.handler.handle(disarm) }
        let act = try rig.act()
        rig.onBridge { rig.handler.handle(act) }
        #expect(rig.replies.actResults.map(\.reason) == [.notArmed])
    }

    // MARK: - step 5: after a stop

    static let reasons: [StopReason] = [
        .doubleEsc, .manual, .peerLost, .heartbeatMissed, .error, .signal, .brainStopped, .exit, .tapLost,
    ]

    @Test(arguments: reasons) func afterAnyStopActsAreRefusedStoppedAndArmIsRefused(_ reason: StopReason)
        throws
    {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(rig.arm()) }
        #expect(rig.arming.isLive)
        rig.onBridge { rig.guardian.stop(reason) }
        #expect(!rig.arming.isLive)
        let act = try rig.act()
        rig.onBridge { rig.handler.handle(act) }
        rig.onBridge { rig.handler.handle(rig.arm(id: "msg_rearmafterstop")) }
        #expect(rig.replies.actResults.map(\.reason) == [.stopped])
        #expect(rig.replies.armResults.map(\.reason) == [nil, .stopped])
    }

    @Test func theGestureThroughLatchedEndsLiveToo() throws {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(rig.arm()) }
        rig.latch.trigger(reason: .doubleEsc)  // as StopController does on the tap thread
        rig.onBridge { rig.guardian.latched(.doubleEsc) }
        #expect(!rig.arming.isLive)  // mutant 16
    }

    /// "Re-armed" is a new session: a fresh assembly (new latch, ledger, guard and LiveArming, as ClientApp
    /// builds per process) arms, and an act passes the armed check.
    @Test func aNewSessionArmsAgain() throws {
        let old = LiveRig()
        old.onBridge { old.handler.handle(old.arm()) }
        old.onBridge { old.guardian.stop(.manual) }
        let fresh = LiveRig()
        fresh.onBridge { fresh.handler.handle(fresh.arm()) }
        let act = try fresh.act()
        fresh.onBridge { fresh.handler.handle(act) }
        #expect(fresh.replies.armResults.map(\.reason) == [nil])
        #expect(fresh.replies.actResults.map(\.reason) == [.unsupported])
    }

    @Test func otherMessagesAreIgnored() throws {
        let rig = LiveRig()
        let stopped = try WireFixture.message("stopped")
        rig.onBridge { rig.handler.handle(stopped) }
        #expect(rig.replies.all.isEmpty)
    }
}

/// Security review LOW (defence in depth, as the brain's Router does): `arm` and `disarm` count only from
/// the session agent.
@Suite(.serialized) struct LiveHandlerAgentTests {
    @Test func armFromAnotherAgentIsIgnored() {
        let rig = LiveRig()
        let arm = HCMessage(id: "msg_wrongagentarm1", agent: "agt_cli", tsNs: 1, body: .arm(ArmBody()))
        rig.onBridge { rig.handler.handle(arm) }
        #expect(rig.replies.all.isEmpty)
        #expect(!rig.arming.isLive && rig.arming.isIdle)
    }

    /// Evaluator LOW: ending Live is always safe, so a `disarm` from any agent is honoured.
    @Test func disarmFromAnyAgentEndsLive() throws {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(rig.arm()) }
        var wrong = try rig.disarm(.user)
        wrong.agent = "agt_cli"
        let disarm = wrong
        rig.onBridge { rig.handler.handle(disarm) }
        #expect(!rig.arming.isLive)
        #expect(rig.book.values.contains("log " + SessionGuard.liveEndedLine))
    }

    /// Swift mutant 16: `stop()` ends Live even when the latch was already set by someone else.
    @Test func stopWithTheLatchAlreadySetStillEndsLive() {
        let rig = LiveRig()
        rig.onBridge { rig.handler.handle(rig.arm()) }
        rig.latch.trigger(reason: .doubleEsc)
        #expect(rig.arming.isLive)
        rig.onBridge { rig.guardian.stop(.manual) }
        #expect(!rig.arming.isLive)
    }
}
