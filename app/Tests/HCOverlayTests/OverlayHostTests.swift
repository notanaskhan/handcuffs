import AppKit
import Dispatch
import Foundation
import HCProtocol
import Testing

@testable import HCOverlay

/// F069 § 2.4, R2.3-R2.5, R2.18, Rev 2.1 R2.1.2: the host's start-up, its main-thread hand-off and the quit
/// delegate, through a recording shell (no application, no loop, no window).
@Suite struct OverlayHostTests {
    @Test func prepareMakesAnAccessoryAppAndHoldsAnIdleSleepFriendlyActivity() throws {
        let rig = HostRig()
        #expect(rig.host.started)
        #expect(rig.shell.calls.values == ["session", "accessory", "activity"])
        let options = try #require(rig.shell.activityOptions)
        #expect(options == [.userInitiatedAllowingIdleSystemSleep, .latencyCritical])
        #expect(!options.contains(.idleSystemSleepDisabled))
        #expect(options != [.userInitiated, .latencyCritical])
    }

    @Test func noSessionNeverTouchesAppKit() {
        let rig = HostRig(start: false)
        rig.shell.session = false
        let prepared = rig.host.prepare(environment: [:], onQuit: {})
        #expect(!prepared)
        #expect(!rig.host.started)
        #expect(rig.shell.calls.values == ["session"])
    }

    @Test func aRefusedPolicyIsNotStarted() {
        let rig = HostRig(start: false)
        rig.shell.policyAccepted = false
        let prepared = rig.host.prepare(environment: [:], onQuit: {})
        #expect(!prepared)
        #expect(!rig.host.started)
        #expect(!rig.shell.calls.values.contains("activity"))
    }

    @Test func theOffSwitchNeverTouchesAppKit() {
        let rig = HostRig(start: false)
        let prepared = rig.host.prepare(environment: ["HC_OVERLAY": "off"], onQuit: {})
        #expect(!prepared)
        #expect(!rig.shell.calls.values.contains("accessory"))
    }

    /// R2.18 (M29): only the exact value `off` disables; every near-miss keeps the disclosure on.
    @Test(arguments: ["OFF", "Off", " off", "off ", "off\n", "0", "false", "no", "", "on", "offf"])
    func nearMissesKeepItOn(_ value: String) {
        #expect(OverlayHost.enabled(environment: ["HC_OVERLAY": value], session: true))
        #expect(!OverlayHost.enabled(environment: ["HC_OVERLAY": value], session: false))
    }

    @Test func onlyExactOffDisables() {
        #expect(!OverlayHost.enabled(environment: ["HC_OVERLAY": "off"], session: true))
        #expect(OverlayHost.enabled(environment: [:], session: true))
        #expect(!OverlayHost.enabled(environment: [:], session: false))
    }

    @Test func handleNeverDrawsOnTheCallersThread() throws {
        let rig = HostRig()
        rig.host.handle(try overlayMessage(agent: "agt_nova", cursor: (10, 20)))
        #expect(rig.renderer.drawn.isEmpty)
        #expect(rig.main.count == 1)
        rig.main.drain()
        let expected: [OverlayCommand] = [
            .create(agent: "agt_nova"),
            .place(agent: "agt_nova", x: 10, y: 20, colour: OverlayModelTests.blue),
        ]
        #expect(rig.renderer.drawn == [expected])
    }

    @Test func aBurstIsOneMainTurnWithOnlyTheNewestState() throws {
        let rig = HostRig()
        let messages = try (0..<1000).map { try overlayMessage(agent: "agt_nova", cursor: ($0, $0)) }
        DispatchQueue.concurrentPerform(iterations: 4) { part in
            for index in stride(from: part, to: 1000, by: 4) { rig.host.handle(messages[index]) }
        }
        #expect(rig.main.count == 1)
        rig.main.drain()
        let drawn = rig.renderer.all
        #expect(drawn.filter(isPlace).count == 1)
        #expect(drawn.first == .create(agent: "agt_nova"))
    }

    /// I-6: `handle` never blocks its caller. Each call is timed on one thread; a lock and an append take
    /// microseconds, so the 90th percentile stays far under 5 ms even on a loaded machine (a few preempted calls
    /// can't move it), while any per-call wait of milliseconds turns it red.
    @Test func eachHandleReturnsAtOnce() throws {
        let rig = HostRig()
        let messages = try (0..<1000).map { try overlayMessage(agent: "agt_nova", cursor: ($0, $0)) }
        var times: [UInt64] = []
        times.reserveCapacity(messages.count)
        for message in messages {
            let start = DispatchTime.now().uptimeNanoseconds
            rig.host.handle(message)
            times.append(DispatchTime.now().uptimeNanoseconds - start)
        }
        let sorted = times.sorted()
        let median = sorted[sorted.count / 2]
        let p90 = sorted[sorted.count * 9 / 10]
        #expect(median < 1_000_000, "median \(median) ns")
        #expect(p90 < 5_000_000, "p90 \(p90) ns")
    }

    @Test func hideAllLatchesSoLaterShowsAreIgnored() throws {
        let rig = HostRig()
        rig.host.handle(try overlayMessage(agent: "agt_nova", cursor: (10, 20)))
        rig.main.drain()
        rig.host.hideAll()
        rig.host.handle(try overlayMessage(agent: "agt_nova", cursor: (30, 40)))
        rig.main.drain()
        #expect(rig.renderer.drawn.last == [.hideAll])
    }

    @Test func aStopBeforeAnyOverlayStillLatches() throws {
        let rig = HostRig()
        rig.host.hideAll()
        rig.host.handle(try overlayMessage(agent: "agt_nova", cursor: (10, 20)))
        rig.main.drain()
        #expect(!rig.renderer.all.contains(where: isPlace))
    }

    @Test func aDisabledHostIgnoresEverything() throws {
        let rig = HostRig(start: false)
        rig.host.handle(try overlayMessage(agent: "agt_nova", cursor: (10, 20)))
        rig.host.hideAll()
        #expect(rig.main.count == 0)
        #expect(rig.renderer.drawn.isEmpty)
    }

    @Test func nonOverlayMessagesAreIgnored() throws {
        let rig = HostRig()
        rig.host.handle(HCMessage.heartbeat(tsNs: 1, seq: 1, tap: nil))
        #expect(rig.main.count == 0)
    }

    @Test func oneAgentTooManyIsLoggedOnce() throws {
        let rig = HostRig()
        for index in 0..<10 { rig.host.handle(try overlayMessage(agent: "agt_\(index)", cursor: (1, 1))) }
        #expect(rig.logs.values == [OverlayHost.overflowLine])
    }

    /// R2.3 (M23): a quit Apple Event goes to the guard once and AppKit is told to cancel.
    @MainActor
    @Test func quitRoutesToTheGuardAndCancels() {
        let calls = Calls()
        let delegate = OverlayAppDelegate(onQuit: { calls.add("quit") })
        #expect(delegate.quitRequested(reason: nil) == .terminateCancel)
        #expect(delegate.quitRequested(reason: nil) == .terminateCancel)
        #expect(calls.values == ["quit"])
    }

    @Test func prepareHandsTheQuitHookToTheShell() throws {
        let rig = HostRig(start: false)
        let calls = Calls()
        let prepared = rig.host.prepare(environment: [:], onQuit: { calls.add("quit") })
        #expect(prepared)
        let quit = try #require(rig.shell.onQuit)
        quit()
        #expect(calls.values == ["quit"])
    }
}

func isPlace(_ command: OverlayCommand) -> Bool {
    if case .place = command { return true }
    return false
}

/// Security review L1 and L2 (F069): pending work stays bounded while main is stalled, a stop drops it, and a
/// logout, restart or shutdown quit is answered "later" (the guard's exit ends the process) so the session
/// end is never interrupted.
@Suite struct OverlayReviewTests {
    @Test func aStalledMainKeepsPendingBounded() throws {
        let rig = HostRig()
        let agents = ["agt_a", "agt_b", "agt_c"]
        for index in 0..<10_000 {
            rig.host.handle(try overlayMessage(agent: agents[index % 3], cursor: (index, index)))
        }
        #expect(rig.main.count == 1)  // one main turn queued, however long main stalls
        #expect(rig.host.pendingCount <= 2 * agents.count)
        rig.host.hideAll()
        #expect(rig.host.pendingCount == 1)
        rig.main.drain()
        #expect(rig.renderer.drawn == [[.hideAll]])
    }

    @MainActor
    @Test(arguments: ["shut", "rest", "rlgo", "quia"])
    func aSessionEndQuitIsAnsweredLater(_ code: String) {
        let calls = Calls()
        let delegate = OverlayAppDelegate(onQuit: { calls.add("quit") })
        #expect(delegate.quitRequested(reason: OverlayAppDelegate.fourCC(code)) == .terminateLater)
        #expect(calls.values == ["quit"])
    }

    @MainActor
    @Test func anyOtherQuitIsCancelled() {
        let calls = Calls()
        let delegate = OverlayAppDelegate(onQuit: { calls.add("quit") })
        #expect(delegate.quitRequested(reason: nil) == .terminateCancel)
        #expect(delegate.quitRequested(reason: OverlayAppDelegate.fourCC("logo")) == .terminateCancel)
        #expect(calls.values == ["quit"])
    }
}

/// Evaluator FAIL items 3-5 (M7, M23, M23b, park): the real paths behind the seams.
@Suite struct OverlayRealPathTests {
    static let shell = OverlayPaths.code(OverlayPaths.sources.appendingPathComponent("AppShell.swift"))
    static var squeezed: String { shell.filter { !$0.isWhitespace } }

    @Test func parkRunsAppKitExactlyWhenStarted() {
        #expect(OverlayHost.parkChoice(started: true) == .appKit)
        #expect(OverlayHost.parkChoice(started: false) == .mainQueue)
        #expect(HostRig().host.parkChoice == .appKit)
        #expect(HostRig(start: false).host.parkChoice == .mainQueue)
    }

    @Test func parkFollowsTheChoice() {
        let host = OverlayPaths.code(OverlayPaths.sources.appendingPathComponent("OverlayHost.swift"))
            .filter { !$0.isWhitespace }
        #expect(
            host.contains(
                "switchparkChoice{case.appKit:shell.run" + "()case.mainQueue:shell.parkWithoutAppKit()}")
        )
    }

    @Test func theDelegateIsInstalledAndRetained() {
        #expect(Self.squeezed.contains("guardapp.setActivationPolicy(.accessory)else{returnfalse}"))
        #expect(Self.squeezed.contains("self.delegate=delegate"))
        #expect(Self.squeezed.contains("app.delegate=delegate"))
        #expect(Self.squeezed.contains("privatevardelegate:OverlayAppDelegate?"))
        #expect(!Self.squeezed.contains(".regular"))
    }

    @Test func shouldTerminateDelegatesToQuitRequested() {
        #expect(
            Self.squeezed.contains(
                "funcapplicationShouldTerminate(_sender:NSApplication)->NSApplication.TerminateReply{"
                    + "quitRequested(reason:Self.quitReason(from:NSAppleEventManager.shared().currentAppleEvent))}"
            ))
    }

    static func quitEvent() -> NSAppleEventDescriptor {
        NSAppleEventDescriptor(
            eventClass: AEEventClass(OverlayAppDelegate.fourCC("aevt")),
            eventID: AEEventID(OverlayAppDelegate.fourCC("quit")), targetDescriptor: nil,
            returnID: AEReturnID(kAutoGenerateReturnID), transactionID: AETransactionID(kAnyTransactionID))
    }

    @Test func theQuitReasonComesFromTheAppleEvent() {
        let why = AEKeyword(OverlayAppDelegate.fourCC("why?"))
        let asParam = Self.quitEvent()
        asParam.setParam(NSAppleEventDescriptor(enumCode: OverlayAppDelegate.fourCC("rlgo")), forKeyword: why)
        #expect(OverlayAppDelegate.quitReason(from: asParam) == OverlayAppDelegate.fourCC("rlgo"))
        let asAttribute = Self.quitEvent()
        asAttribute.setAttribute(
            NSAppleEventDescriptor(enumCode: OverlayAppDelegate.fourCC("shut")), forKeyword: why)
        #expect(OverlayAppDelegate.quitReason(from: asAttribute) == OverlayAppDelegate.fourCC("shut"))
        #expect(OverlayAppDelegate.quitReason(from: Self.quitEvent()) == nil)
        #expect(OverlayAppDelegate.quitReason(from: nil) == nil)
    }
}
