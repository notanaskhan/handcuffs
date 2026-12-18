import Dispatch
import Foundation
import HCAccess
import HCAccessTestSupport
import HCOverlay
import HCProtocol
import HCReachTestSupport
import HCStop
import Testing

@testable import HCClient
@testable import HCReach

/// Records `hideAll` into the guard rig's ordered book.
final class BookHiding: OverlayHiding, @unchecked Sendable {
    let book: Ledgerbook
    init(_ book: Ledgerbook) { self.book = book }
    func hideAll() { book.add("hide") }
}

/// F069 Rev 2 R2.1-R2.3, Rev 2.1 R2.1.1/R2.1.3: the cursor's place in the client's stop paths.
@Suite(.serialized) struct ClientWiringTests {
    /// A guard rig wired as ClientApp wires it: the lease release (afterRelease), the bring-forward abort
    /// (afterDisarm) and the overlay (`ClientWiring.overlay`). The lease release is slow (300 ms).
    static func rig() -> GuardRig {
        let rig = GuardRig()
        let book = rig.book
        rig.guardian.attach(afterRelease: { _ in
            book.add("lease start")
            Thread.sleep(forTimeInterval: 0.3)
            book.add("lease end")
        })
        rig.guardian.attach(afterDisarm: { book.add("abort") })
        ClientWiring.overlay(BookHiding(book), latch: rig.latch, sessionGuard: rig.guardian)
        return rig
    }

    static func wait(_ book: Ledgerbook, for item: String) {
        let deadline = Date().addingTimeInterval(10)  // load-tolerant: a loaded machine may be slow
        while !book.values.contains(item), Date() < deadline { Thread.sleep(forTimeInterval: 0.01) }
    }

    /// R2.1 (M22): one stop runs every hook; nothing replaced an earlier one.
    @Test func oneStopRunsEveryHook() {
        let rig = Self.rig()
        rig.guardian.stop(.manual)
        Self.wait(rig.book, for: "lease end")
        Self.wait(rig.book, for: "tell manual")
        let values = rig.book.values
        #expect(values.filter { $0 == "lease start" }.count == 1)
        #expect(values.contains("hide"))
        // The after-release hide (the backup) also ran, after the lease.
        let lastHide = values.lastIndex(of: "hide")
        #expect(lastHide.map { $0 > (values.firstIndex(of: "lease end") ?? Int.max) } == true)
    }

    /// R2.1.1 / R2.1.3 (M28): the hide comes before any release, on every path.
    @Test func hideBeforeSlowReleaseOnStop() {
        let rig = Self.rig()
        rig.guardian.stop(.manual)
        // Synchronous: recorded before `stop` returned, before the guard queue ran anything.
        #expect(rig.book.values.first == "hide")
        Self.wait(rig.book, for: "lease end")
    }

    @Test func hideBeforeSlowReleaseOnTheTapsOwnTrigger() {
        let rig = Self.rig()
        #expect(rig.latch.trigger(reason: .doubleEsc))  // the tap thread sets the latch
        #expect(rig.book.values == ["hide"])
        rig.guardian.latched(.doubleEsc)
        Self.wait(rig.book, for: "lease end")
        let values = rig.book.values
        #expect(values.firstIndex(of: "hide")! < values.firstIndex(of: "lease start")!)
    }

    @Test func hideBeforeReleaseOnDisarm() {
        let rig = Self.rig()
        rig.guardian.disarmed()
        #expect(rig.book.values.first == "hide")
        Self.wait(rig.book, for: "abort")
        let values = rig.book.values
        #expect(values.firstIndex(of: "abort")! > values.firstIndex(of: "hide")!)
        #expect(values.filter { $0 == "hide" }.count == 2)  // first, and after the disarm (backup)
    }

    @Test func hideBeforeReleaseOnLeaveAndPeerLost() {
        for leave in [true, false] {
            let rig = Self.rig()
            if leave { rig.guardian.leave(0) } else { rig.guardian.peerLost(.eof) }
            #expect(rig.waitForExit())
            let values = rig.book.values
            #expect(values.first == "hide", "\(values)")
            #expect(values.firstIndex(of: "hide")! < values.firstIndex(of: "lease start")!)
        }
    }

    /// R2.3 (M23): the delegate's quit leaves through the guard with exit 6, off the caller's thread.
    @Test func quitLeavesThroughTheGuardWithTheQuitCode() {
        let rig = GuardRig()
        ClientWiring.quit(rig.guardian, queue: DispatchQueue(label: "test.quit"))()
        #expect(rig.waitForExit())
        #expect(rig.latch.reason == .quitEvent)
        #expect(rig.book.values.contains("log hc-client: stopped: asked to quit"))
        #expect(rig.book.values.contains("tell quit_event"))  // the brain hears a stop before the close
        #expect(rig.book.values.suffix(2) == ["close", "exit \(ClientExit.quitEvent)"])
        #expect(ClientExit.quitEvent == 6)
    }
}

/// R2.1 / R2.1.1: the guard's hook lists.
@Suite(.serialized) struct SessionGuardHookTests {
    @Test func attachAppendsInOrder() {
        let rig = GuardRig()
        let book = rig.book
        rig.guardian.attach(afterRelease: { _ in book.add("one") })
        rig.guardian.attach(afterRelease: { _ in book.add("two") })
        rig.guardian.attach(afterDisarm: { book.add("d1") })
        rig.guardian.attach(afterDisarm: { book.add("d2") })
        rig.guardian.disarmed()
        ClientWiringTests.wait(book, for: "d2")
        rig.guardian.stop(.manual)
        ClientWiringTests.wait(book, for: "two")
        let values = book.values
        #expect(values.firstIndex(of: "d1")! < values.firstIndex(of: "d2")!)
        #expect(values.firstIndex(of: "one")! < values.firstIndex(of: "two")!)
    }

    /// The first hooks run outside the guard's lock: a hook that attaches and reads the latch returns.
    @Test func firstHooksRunOutsideTheLock() {
        let rig = GuardRig()
        let book = rig.book
        let guardian = rig.guardian
        let latch = rig.latch
        guardian.attach(first: {
            guardian.attach(afterDisarm: {})
            book.add("first stopped=\(latch.isStopped)")
        })
        let done = DispatchSemaphore(value: 0)
        DispatchQueue(label: "test.first").async {
            guardian.disarmed()
            done.signal()
        }
        #expect(done.wait(timeout: .now() + 1) == .success)
        #expect(book.values.first == "first stopped=false")
    }

    @Test func aDisarmMessageCallsDisarmedOnce() throws {
        let calls = Ledgerbook()
        let handler = LiveHandler(
            latch: StopLatch(), arming: LiveArming(), armRefusal: { nil }, trusted: { true },
            send: { _ in true }, disarmed: { calls.add("disarmed") }, reachable: { _ in true }, log: { _ in })
        handler.handle(try WireFixture.message("disarm"))
        #expect(calls.values == ["disarmed"])
    }
}

/// R2.10 / Rev 2.1 R2.1.4 (M18, M18b, M18c): an observe of our own process or bundle walks nothing, sends
/// nothing and prints its own fixed line (no pid, no name, not the Private-mode line).
@Suite struct ObserveOwnAppTests {
    static func service(_ reach: ReachResult, own: OwnApps, lines: Ledgerbook, sent: Ledgerbook)
        -> (ObserveService, Scene)
    {
        let scene = Scene()
        let service = ObserveService(
            workspace: scene.workspace, counter: scene.counter,
            backend: LoggingBackend(inner: scene.backend, log: scene.log), clock: ContinuousClock(),
            send: { _ in sent.add("sent") }, terminate: { _ in },
            refused: { lines.add("private") }, reachOverride: { _, _ throws(ReachError) in reach })
        service.own = own
        service.ownRefused = { lines.add(ObserveService.ownRefusedLine) }
        return (service, scene)
    }

    @Test func ourOwnPidIsRefusedAndNeverWalked() throws {
        let (lines, sent) = (Ledgerbook(), Ledgerbook())
        let reach = ReachResult(code: .ok, pid: appPID, bundleID: appID, launchDate: nil)
        let own = OwnApps(pids: [appPID], bundleIDs: [OwnApps.clientBundleID])
        let (service, scene) = Self.service(reach, own: own, lines: lines, sent: sent)
        #expect(observeResult(service, try observeBody()) == .ownApp)
        #expect(scene.backend.calls.isEmpty && !scene.log.entries.contains("ax"))
        service.handle(try observeMessage())
        service.queue.sync {}
        #expect(lines.values == [ObserveService.ownRefusedLine])
        #expect(sent.values.isEmpty)
    }

    @Test(arguments: [OwnApps.clientBundleID, "dev.handcuffs.app"])
    func ourOwnBundleWithAForeignPidIsRefused(_ bundle: String) throws {
        let (lines, sent) = (Ledgerbook(), Ledgerbook())
        let reach = ReachResult(code: .ok, pid: appPID, bundleID: bundle, launchDate: nil)
        let own = OwnApps(pids: [1], bundleIDs: [OwnApps.clientBundleID, "dev.handcuffs.app"])
        let (service, scene) = Self.service(reach, own: own, lines: lines, sent: sent)
        #expect(observeResult(service, try observeBody(bundle: bundle)) == .ownApp)
        #expect(scene.backend.calls.isEmpty)
    }

    @Test func theLineNamesNoPidAndIsNotThePrivateOne() {
        let line = ObserveService.ownRefusedLine
        #expect(line == "handcuffs client: observe refused (handcuffs's own app)")
        #expect(!line.contains(String(getpid())) && !line.lowercased().contains("private"))
    }

    @Test func anotherAppIsStillWalked() throws {
        let (lines, sent) = (Ledgerbook(), Ledgerbook())
        let reach = ReachResult(code: .ok, pid: appPID, bundleID: appID, launchDate: nil)
        let own = OwnApps(pids: [1], bundleIDs: [OwnApps.clientBundleID])
        let (service, scene) = Self.service(reach, own: own, lines: lines, sent: sent)
        let body = try #require(observeNow(service, try observeBody()))
        #expect(body.reach == .ok && !scene.backend.calls.isEmpty)
    }
}

/// R2.4 (M24): the overlay is prepared inside the handlers factory, before the bridge task exists; the hello's
/// capabilities read it; `park` runs only after.
@Suite struct OverlayStartOrderTests {
    @Test func theBridgeRunsHandlersBeforeItsTaskAndParksLast() throws {
        let url = ClientPaths.app.appendingPathComponent("Sources/HCBridge/HCClient.swift")
        let code = try String(contentsOf: url, encoding: .utf8)
        let main = try #require(code.components(separatedBy: "handlers: (_ send: @escaping Sender)").last)
        let handlers = try #require(main.range(of: "let made = handlers(send)"))
        let task = try #require(main.range(of: "Task {"))
        let park = try #require(main.range(of: "if let park = parker.withLock({ $0 }) { park() }"))
        #expect(handlers.lowerBound < task.lowerBound && task.lowerBound < park.lowerBound)
    }

    @Test func clientAppPreparesInsideTheFactoryAndAnnouncesOnlyWhenStarted() throws {
        let url = ClientPaths.app.appendingPathComponent("Sources/HCClient/ClientApp.swift")
        let code = try String(contentsOf: url, encoding: .utf8).filter { !$0.isWhitespace }
        let factory = try #require(
            code.components(separatedBy: "HCBridge.HCClient.main(handlers:{sendin").last)
        let body = try #require(factory.components(separatedBy: "returnSessionHandlers(").first)
        #expect(body.contains("overlay.prepare(environment:environment"))
        #expect(
            code.contains(
                "capabilities:{monitor.capabilities()+voice.capabilities+(overlay.started?[.overlay]:[])}"))
        let parked = try #require(code.range(of: "HCBridge.HCClient.park(with:{overlay.park()})"))
        let main = try #require(code.range(of: "HCBridge.HCClient.main(handlers:"))
        #expect(parked.lowerBound < main.lowerBound)
    }
}

/// Merge of F102 into F069: one double-Esc runs the whole composed stop as ClientApp wires it: the overlay hides
/// on the latch, the stop tap's handler closes the mic (`VoiceWiring.stopHandler`) before the key release, the
/// guard's first hook hides again, and the after-release step releases the AX flag lease and aborts the
/// bring-forward.
@Suite(.serialized) struct ComposedStopTests {
    @Test func oneStopRunsVoiceOverlayLeaseAndBringForward() async {
        let voice = VoiceWiringTests.Rig()
        voice.listen(.start)
        await VoiceWiringTests.until("mic open") { voice.audio.isRunning }
        let rig = GuardRig()
        let book = rig.book
        rig.guardian.attach(afterRelease: { _ in
            book.add("lease")
            book.add("abort")
        })
        ClientWiring.overlay(BookHiding(book), latch: rig.latch, sessionGuard: rig.guardian)
        let guardian = rig.guardian
        let release = StopRelease.handler(
            ledger: rig.ledger, log: { book.add("log \($0)") }, acknowledge: { guardian.latched($0) })
        let audio = voice.audio
        let onStop = VoiceWiring.stopHandler(voice: voice.wiring) { reason in
            book.add(audio.isRunning ? "release, mic open" : "release, mic closed")
            release(reason)
        }
        #expect(rig.latch.trigger(reason: .doubleEsc))  // the tap thread sets the latch
        onStop(.doubleEsc)  // then StopController's onStop, on its queue
        ClientWiringTests.wait(book, for: "abort")
        let values = book.values
        #expect(values.first == "hide")
        #expect(!voice.audio.isRunning)
        let closed = values.firstIndex(of: "release, mic closed")
        let lease = values.firstIndex(of: "lease")
        #expect(closed != nil && lease != nil && closed! < lease!)
        #expect(values.contains("abort"))
    }
}

/// Evaluator L-d: a quit Apple Event has its own fixed line and tells the brain a `signal` stop.
@Suite struct QuitLineTests {
    @Test func theQuitHasItsOwnLineAndASignalSource() {
        #expect(SessionGuard.line(for: .quitEvent) == "hc-client: stopped: asked to quit")
        #expect(StopRelease.source(for: .quitEvent) == .signal)
        #expect(StopReason.quitEvent.rawValue == "quit_event")
    }
}
