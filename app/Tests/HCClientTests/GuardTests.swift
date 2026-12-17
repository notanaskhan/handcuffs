import Darwin
import Dispatch
import Foundation
import HCBridge
import HCInput
import HCInputTestSupport
import HCProtocol
import HCReach
import HCReachTestSupport
import HCStop
import Testing

@testable import HCClient

/// F033: every session end stops, releases, logs, (tells,) closes and exits, in that order, once.
@Suite(.serialized) struct GuardTests {
    static let ups = ["up shift 4242 latched=true", "up command 4242 latched=true"]

    // MARK: - Test step 1: the brain socket closes mid-session

    enum PeerSide: CaseIterable {
        case eof, framing, badLines

        func act(_ peer: TestPeer) {
            switch self {
            case .eof: peer.close()
            case .framing: peer.write(String(repeating: "x", count: 4 * 1024 * 1024 + 1))
            case .badLines: peer.write(String(repeating: "not json\n", count: 16))
            }
        }

        /// Batch A: a clean EOF is the brain's normal end of a session, so it prints no line.
        var lines: [String] {
            self == .eof ? [] : ["log hc-client: stopped: lost the brain connection"]
        }
    }

    @Test(arguments: PeerSide.allCases)
    func closingTheBrainSocketStopsReleasesAndExits(_ side: PeerSide) async throws {
        let rig = GuardRig()
        let (_, peer) = try await connectedBridge(rig)
        rig.holdCmdShift()
        #expect(rig.dir.exists(GuardRig.fileName))
        side.act(peer)
        #expect(rig.waitForExit())
        #expect(rig.latch.reason == .peerLost)
        #expect(
            rig.afterDowns == Self.ups + side.lines + ["close", "exit 0"])
        #expect(rig.ledger.held.isEmpty)
        #expect(!rig.dir.exists(GuardRig.fileName))
    }

    // MARK: - Test step 2: heartbeats suppressed

    @Test func suppressedBrainHeartbeatsStopReleaseAndExit() async throws {
        let rig = GuardRig()
        let (_, peer) = try await connectedBridge(rig, peerTimeout: .milliseconds(200))
        rig.holdCmdShift()
        #expect(rig.waitForExit())
        #expect(rig.latch.reason == .heartbeatMissed)
        #expect(
            rig.afterDowns == Self.ups + [
                "log hc-client: stopped: brain heartbeats missed", "close", "exit 0",
            ])
        #expect(peer.untilClosed() != nil)  // the bridge closed the socket: the brain sees EOF
    }

    // MARK: - Brain-initiated stopped, handler error

    @Test func aBrainInitiatedStoppedLatchesAndReleasesButStaysUp() async throws {
        let rig = GuardRig()
        let seen = Ledgerbook()
        let (bridge, peer) = try await connectedBridge(rig) { seen.add("\($0.type)") }
        rig.holdCmdShift()
        peer.write(WireFixture.line("stopped"))
        try await waitUntil { seen.values == ["stopped"] && rig.book.values.count >= 5 }
        #expect(rig.latch.reason == .brainStopped)
        #expect(rig.afterDowns == Self.ups + ["log hc-client: stopped by the brain"])
        var sent: [TestPeer.Line] = []
        while case .message(let type) = peer.next(timeout: 0.3) { sent.append(.message(type)) }
        #expect(!sent.contains(.message(.stop)))  // nothing sent back (heartbeats only)
        #expect(rig.book.count("exit") == 0)
        bridge.close()
    }

    @Test func aThrowingHandlerStopsClosesAndExits4WithoutAStopLine() async throws {
        struct Boom: Error {}
        let rig = GuardRig()
        let (_, peer) = try await connectedBridge(rig) { _ in throw Boom() }
        rig.holdCmdShift()
        peer.write(WireFixture.line("observe"))
        #expect(rig.waitForExit())
        #expect(rig.latch.reason == .error)
        #expect(rig.afterDowns == Self.ups + ["log hc-client: stopped: internal error", "close", "exit 4"])
        let types = try #require(peer.untilClosed())
        #expect(!types.contains(.stop))
    }

    // MARK: - Ordering, signals, idempotence

    @Test func aSignalReleasesLogsTellsClosesThenExits() {
        let rig = GuardRig()
        rig.holdCmdShift()
        rig.guardian.leave(ExitSignals.exitCode(SIGTERM), reason: .signal)
        #expect(
            rig.afterDowns
                == Self.ups + ["log hc-client: stopped: signal", "tell signal", "close", "exit 143"])
    }

    @Test func aDownAfterAnyTriggerIsSealed() {
        let rig = GuardRig()
        rig.guardian.stop(.peerLost)
        #expect(rig.ledger.down(.key(1), pid: 4242, agent: testAgent) == .sealed)
        #expect(rig.sink.attempts == 0)
        #expect(!rig.dir.exists(GuardRig.fileName))
    }

    @Test func everythingAtOnceReleasesOnceAndExitsOnce() throws {
        struct Boom: Error {}
        for _ in 0..<200 {
            let rig = GuardRig()
            rig.holdCmdShift()
            let message = try WireFixture.message("observe")
            let throwing = rig.guardian.dispatch { _ in throw Boom() }
            let start = DispatchGroup()
            let triggers: [@Sendable () -> Void] = [
                { rig.guardian.peerLost(.eof) },
                { rig.guardian.leave(143, reason: .signal) },
                { throwing(message) },
                {
                    if rig.latch.trigger(reason: .doubleEsc) { _ = rig.ledger.releaseAll() }
                },
            ]
            for trigger in triggers {
                DispatchQueue.global().async(group: start) { trigger() }
            }
            #expect(start.wait(timeout: .now() + 5) == .success)
            let book = rig.book.values
            #expect(book.filter { $0.hasPrefix("up") }.count == 2)
            #expect(book.filter { $0.hasPrefix("exit") }.count == 1)
            #expect(book.filter { $0.hasPrefix("log hc-client: stopped") }.count <= 1)
            #expect(book.filter { $0.hasPrefix("tell") }.count <= 1)
            #expect(rig.ledger.held.isEmpty)
        }
    }

    // MARK: - The 50 ms retry on exit

    @Test func exitRetriesAStuckUpOnceAfter50ms() {
        let rig = GuardRig()
        rig.holdCmdShift()
        rig.sink.fail(.init(.modifier(.shift), down: false), times: 4)  // stop: 2 tries, leave: 2 tries
        rig.guardian.leave(0, reason: .peerLost)
        let book = rig.afterDowns
        #expect(book.contains("pause 0.05"))
        #expect(book.last == "exit 0")
        #expect(rig.ledger.held.isEmpty)
        #expect(!rig.dir.exists(GuardRig.fileName))
    }

    @Test func whatStillFailsAfterTheRetryStaysInTheFileForTheNextStart() throws {
        let rig = GuardRig()
        rig.holdCmdShift()
        rig.sink.fail(.init(.modifier(.shift), down: false), times: 99)
        rig.guardian.leave(0, reason: .peerLost)
        #expect(rig.book.values.last == "exit 0")
        #expect(rig.book.values.contains("log hc-client: stop: 1 held key or button could not be released"))
        guard case .file(let contents) = rig.store.read(GuardRig.fileName) else {
            Issue.record("the held-input file should still hold shift")
            return
        }
        #expect(contents.records.map(\.entry.input) == [.modifier(.shift)])
    }

    // MARK: - Queue rules (Rev 3 item 3)

    @Test func leaveFromTheSignalQueue() {
        let rig = GuardRig()
        rig.holdCmdShift()
        let installer = FakeSignalInstaller()
        ExitSignals.install(installer: installer) { signal in
            rig.guardian.leave(ExitSignals.exitCode(signal), reason: .signal)
        }
        installer.fire(SIGINT)
        #expect(rig.waitForExit())
        #expect(rig.book.values.last == "exit 130")
        #expect(rig.book.count("up") == 2)
    }

    @Test func leaveFromTheBridgeCallbackQueue() {
        let rig = GuardRig()
        rig.holdCmdShift()
        DispatchQueue(label: HCBridge.HCClient.callbackQueueLabel).async { rig.guardian.peerLost(.eof) }
        #expect(rig.waitForExit())
        #expect(rig.book.values.last == "exit 0")
    }

    @Test func leaveFromTheObserveTerminatePath() throws {
        let rig = GuardRig()
        rig.holdCmdShift()
        let scene = Scene()
        let service = ObserveService(
            workspace: scene.workspace, counter: scene.counter, backend: scene.backend,
            clock: ContinuousClock(),
            send: { _ in }, terminate: { rig.guardian.leave($0) },
            reachOverride: { _, _ throws(ReachError) in throw .accessibilityNotTrusted })
        service.handle(try observeMessage())
        #expect(rig.waitForExit())
        #expect(rig.latch.reason == .exit)
        #expect(rig.afterDowns == Self.ups + ["log hc-client: stopped: exiting", "close", "exit 3"])
    }

    @Test func theGuardQueueIsDistinctFromTheOthers() {
        let labels = [
            ExitSignals.queueLabel, HCBridge.HCClient.callbackQueueLabel, ObserveService.queueLabel,
        ]
        #expect(!labels.contains(SessionGuard.queueLabel))
        #expect(Set(labels).count == 3)
    }

    /// F035: one table. Was `onlyASignalIsToldOnTheWire`; the gesture, the button and a lost tap are now
    /// told by the guard too, through the same acknowledger.
    @Test func wireSourcesAreTheAcknowledgersTable() {
        let all: [StopReason] = [
            .doubleEsc, .manual, .peerLost, .heartbeatMissed, .error, .signal, .brainStopped, .exit, .tapLost,
        ]
        for reason in all { #expect(SessionGuard.wireSource(for: reason) == StopRelease.source(for: reason)) }
        #expect(
            all.filter { SessionGuard.wireSource(for: $0) != nil } == [
                .doubleEsc, .manual, .signal, .tapLost,
            ])
        #expect(StopRelease.source(for: .tapLost) == .permissionLost)
        #expect(SessionGuard.line(for: .tapLost) == "hc-client: stopped: the stop gesture stopped working")
        #expect(SessionGuard.reason(for: .heartbeatMissed) == .heartbeatMissed)
        #expect(SessionGuard.reason(for: .backlog) == .peerLost)
    }
}

/// Polls in real time for up to 3 s.
func waitUntil(_ condition: @escaping () -> Bool) async throws {
    let end = Date().addingTimeInterval(3)
    while !condition() {
        guard Date() < end else {
            Issue.record("timed out")
            return
        }
        try await Task.sleep(for: .milliseconds(5))
    }
}

/// Records `ignore` and `watch` calls in order and fires a watched signal on its queue.
final class FakeSignalInstaller: SignalInstaller, @unchecked Sendable {
    private let lock = NSLock()
    private var log: [String] = []
    private var handlers: [Int32: (DispatchQueue, @Sendable () -> Void)] = [:]

    var calls: [String] { lock.withLock { log } }

    func ignore(_ signal: Int32) { lock.withLock { log.append("ignore \(signal)") } }

    func watch(_ signal: Int32, queue: DispatchQueue, handler: @escaping @Sendable () -> Void) -> AnyObject {
        lock.withLock {
            log.append("watch \(signal)")
            handlers[signal] = (queue, handler)
        }
        return NSObject()
    }

    func fire(_ signal: Int32) {
        guard let (queue, handler) = lock.withLock({ handlers[signal] }) else { return }
        queue.async(execute: handler)
    }
}
