import Foundation
import HCAccess
import HCClient
import HCInput
import HCInputTestSupport
import HCProtocol
import HCStop
import Testing

/// F064 (docs/sprints/F064.md § 3, Rev 2 R6–R8): key shortcuts to the target pid only, through the held
/// ledger, every up posted, the task-bar shortcuts refused, focus before every down, no up to a reused pid.
@Suite(.serialized) struct ActKeysTests {
    static let reused: Int64 = FakeProcessStarts.defaultStart + 7_000
    static let cmdShiftN: [HeldInput] = [.modifier(.command), .modifier(.shift), .key(45)]

    /// Per (input, pid): how many downs and ups the sink saw, and whether every up came after a down.
    static func paired(_ events: [InputEvent]) -> Bool {
        var open: [String: Int] = [:]
        for event in events {
            let key = "\(event.input)@\(event.pid)"
            if event.down {
                open[key, default: 0] += 1
            } else {
                guard let count = open[key], count > 0 else { return false }
                open[key] = count - 1
            }
        }
        return open.values.allSatisfy { $0 == 0 }
    }

    // MARK: T1 (step 1)

    @Test func downsAndUpsGoToTheTargetPidOnly() throws {
        let rig = ActRig()
        #expect(rig.fake.frontmost == ActRig.otherPid)
        let seen = Box<[HeldEntry]>([])
        let ledger = rig.ledger
        rig.between = { _ in seen.update { $0 += ledger.held } }
        let message = try rig.act(.keys(combo: "cmd+shift+n"))
        let outcome = rig.answer(message)
        #expect(outcome.status == .verified)
        #expect(rig.sink.events.count == 6 && rig.sink.events.allSatisfy { $0.pid == ActRig.pid })
        #expect(!seen.get.isEmpty)
        #expect(seen.get.allSatisfy { $0.pid == ActRig.pid && $0.agent == message.agent })
        #expect(seen.get.allSatisfy { $0.startMs == FakeProcessStarts.defaultStart })
    }

    @Test func aFocusedElementOwnedByAnotherPidIsWrongApp() throws {
        let rig = ActRig()
        rig.fake.focus = .element(node(3), owner: ActRig.otherPid)
        #expect(rig.answer(try rig.act(.keys(combo: "cmd+shift+n"))).reason == .wrongApp)
        #expect(rig.sink.attempts == 0)
    }

    // MARK: T2 (step 2)

    static let twenty = [
        "cmd+t", "cmd+n", "cmd+shift+n", "cmd+w", "cmd+a", "cmd+c", "cmd+v", "cmd+z", "cmd+shift+z", "cmd+l",
        "cmd+f", "cmd+opt+left", "cmd+opt+right", "shift+tab", "tab", "return", "space", "left",
        "cmd+shift+left", "delete",
    ]

    @Test func theLedgerIsEmptyAfterEveryCombo() throws {
        let rig = ActRig()
        #expect(Set(Self.twenty).count == 20)
        for text in Self.twenty {
            let combo = try #require(KeyCombo.parse(text), "\(text)")
            #expect(!SystemCombos.isSystem(combo), "\(text)")
            let code = try KeyLayout.keycode(for: combo, source: FakeLayout()).get()
            #expect(!ReservedShortcuts.isReserved(combo, keycode: code), "\(text)")
        }
        for (index, text) in Self.twenty.enumerated() {
            let before = rig.sink.events.filter { $0.down }.count
            let id = "act_rig" + String(format: "%06d", 100 + index)
            let outcome = rig.answer(try rig.act(.keys(combo: text), id: id))
            #expect(outcome.status == .verified, "\(text): \(String(describing: outcome.reason))")
            #expect(rig.sink.events.filter { $0.down }.count > before, "\(text)")
            #expect(rig.ledger.held.isEmpty, "\(text)")
            rig.fake.lock.withLock { rig.fake.now += 1_000_000 }
        }
        #expect(Self.paired(rig.sink.events))
        #expect(rig.sink.events.allSatisfy { $0.pid == ActRig.pid })
    }

    // MARK: T3 (step 3)

    func stopHandler(_ rig: ActRig, log: Box<[String]>, acks: Box<Int>) -> @Sendable (StopReason) -> Void {
        StopRelease.handler(
            ledger: rig.ledger, log: { line in log.update { $0.append(line) } },
            acknowledge: { _ in acks.update { $0 += 1 } })
    }

    @Test(arguments: 1...6)
    func aStopAtEveryStepPostsEveryUp(_ step: Int) throws {
        let rig = ActRig()
        let (log, acks) = (Box<[String]>([]), Box(0))
        let latch = rig.latch
        let handler = stopHandler(rig, log: log, acks: acks)
        rig.between = { at in
            if at == step {
                latch.trigger(reason: .doubleEsc)
                handler(.doubleEsc)
            }
        }
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+shift+n")))
        if step >= 3 {  // F061 § 11.1 (T25): the key down went out, so the answer is "may have acted"
            #expect(outcome.status == .unverifiable && outcome.reason == nil && outcome.actUs != nil)
        } else {
            #expect(outcome.status == .refused && outcome.reason == .stopped && outcome.actUs == nil)
        }
        let downs = rig.sink.events.filter { $0.down }.map(\.input)
        #expect(downs == Array(Self.cmdShiftN.prefix(min(step, 3))))
        #expect(Self.paired(rig.sink.events) && rig.sink.events.allSatisfy { $0.pid == ActRig.pid })
        #expect(rig.ledger.held.isEmpty && rig.endedLive == 0 && log.get.isEmpty && acks.get == 1)
    }

    @Test func aStopDuringAnUpRetry() throws {
        let rig = ActRig()
        rig.sink.fail(.init(.modifier(.shift), down: false))
        let (log, acks) = (Box<[String]>([]), Box(0))
        let latch = rig.latch
        let handler = stopHandler(rig, log: log, acks: acks)
        rig.between = { at in
            if at == 5 {  // right after the failed shift up, before the executor's retry
                latch.trigger(reason: .manual)
                handler(.manual)
            }
        }
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+shift+n")))
        #expect(outcome.status == .unverifiable && outcome.actUs != nil)  // F061 § 11.1: the key went out
        let ups = rig.sink.events.filter { !$0.down }.map(\.input)
        #expect(ups == [.key(45), .modifier(.shift), .modifier(.command)])
        #expect(rig.endedLive == 0 && rig.ledger.held.isEmpty && log.get.isEmpty)
    }

    @Test func aReleaseThatOnlySkipsLogsNothing() {  // K24
        let rig = ActRig()
        rig.ledger.down(.modifier(.command), pid: ActRig.pid, agent: "agt_session")
        rig.ledger.down(.modifier(.shift), pid: ActRig.pid, agent: "agt_session")
        rig.starts.set(ActRig.pid, .started(Self.reused))
        let (log, acks) = (Box<[String]>([]), Box(0))
        stopHandler(rig, log: log, acks: acks)(.manual)
        #expect(log.get.isEmpty && acks.get == 1 && rig.ledger.held.isEmpty)
        #expect(rig.sink.events.allSatisfy { $0.down })
        let other = ActRig()
        other.ledger.down(.modifier(.command), pid: ActRig.pid, agent: "agt_session")
        other.ledger.down(.modifier(.shift), pid: ActRig.pid, agent: "agt_session")
        other.starts.set(ActRig.pid, .noProcess)
        let report = other.ledger.releaseAll()
        #expect(report.skipped.count == 2 && report.failed.isEmpty && report.released.isEmpty)
    }

    // MARK: H3

    @Test func focusIsRecheckedBeforeEveryDown() throws {  // K13
        let rig = ActRig()
        let fake = rig.fake
        rig.between = { step in
            if step == 1 { fake.lock.withLock { fake.focus = .element(node(1), owner: ActRig.pid) } }
        }
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+shift+n")))
        #expect(outcome.status == .refused && outcome.reason == .focusChanged)
        #expect(rig.sink.events.filter { $0.down }.map(\.input) == [.modifier(.command)])
        #expect(Self.paired(rig.sink.events) && rig.ledger.held.isEmpty)
    }

    /// F186 step 13: a search Return judged on the search field is refused when the focus has moved (to a chat
    /// input, say) by the time the client acts; nothing is posted.
    @Test func aReturnIsRefusedWhenFocusMovedAfterTheGate() throws {
        let rig = ActRig()
        let message = try rig.act(.keys(combo: "return"))
        let fake = rig.fake
        fake.lock.withLock { fake.focus = .element(node(1), owner: ActRig.pid) }
        let outcome = rig.answer(message)
        #expect(outcome.status == .refused && outcome.reason == .focusChanged)
        #expect(rig.sink.attempts == 0 && rig.ledger.held.isEmpty)
    }

    @Test func upsAreNeverGated() throws {  // K14
        let rig = ActRig()
        let (fake, arming) = (rig.fake, rig.arming)
        rig.between = { step in
            if step == 3 {
                fake.lock.withLock {
                    fake.focus = .element(node(1), owner: ActRig.otherPid)
                    fake.secureInput = true
                }
                _ = arming.end()
            }
        }
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+shift+n")))
        // F061 § 11.1: the disarm landed after the key down, so the key may have acted (was refused/not_armed)
        #expect(outcome.status == .unverifiable && outcome.reason == nil && outcome.actUs != nil)
        #expect(rig.sink.events.filter { !$0.down }.count == 3 && Self.paired(rig.sink.events))
        #expect(rig.ledger.held.isEmpty && rig.endedLive == 0)
    }

    // MARK: H2

    @Test(arguments: ["ctrl+opt+space", "ctrl+opt+cmd+space", "ctrl+opt+cmd+t", "shift+ctrl+opt+cmd+t"])
    func theTaskBarShortcutsAreRefused(_ combo: String) throws {
        let rig = ActRig()
        let outcome = rig.answer(try rig.act(.keys(combo: combo)))
        #expect(outcome.status == .refused && outcome.reason == .wrongApp)
        #expect(rig.sink.attempts == 0)
    }

    @Test func theShortcutIsMatchedByKeycodeOnAnyLayout() throws {  // K10
        let rig = ActRig()
        var table = TestLayouts.ansi
        table[17] = "y"
        table[16] = "t"
        var world = rig.fake.world
        world.layout = FakeLayout(plain: table)
        let checks = ActChecks(
            latch: rig.latch, arming: rig.arming, armTag: rig.armTag, replay: rig.replay, steps: rig.steps,
            world: world)
        let reserved = try rig.act(.keys(combo: "ctrl+opt+cmd+y"))
        guard case .refused(let reason) = checks.run(reserved, rig.body(reserved)) else {
            Issue.record("expected refused/wrong_app")
            return
        }
        #expect(reason == .wrongApp)
        let fine = try rig.act(.keys(combo: "ctrl+opt+cmd+t"), id: "act_rig000002")
        guard case .passed = checks.run(fine, rig.body(fine)) else {
            Issue.record("t sits on keycode 16 here: not the hot key")
            return
        }
    }

    // MARK: H1 in the executor (Rev 2 R8 reporting order)

    @Test func aReusedPidBeforeTheKeyDownIsUnreachable() throws {  // K21, K22
        let rig = ActRig()
        let starts = rig.starts
        rig.between = { step in if step == 1 { starts.set(ActRig.pid, .started(Self.reused)) } }
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+shift+n")))
        #expect(outcome.status == .refused && outcome.reason == .unreachable)
        // No shift down, and no up to the new process.
        #expect(rig.sink.events.map(\.input) == [.modifier(.command)])
        #expect(rig.ledger.held.isEmpty && rig.endedLive == 0)
    }

    @Test func aReusedPidAfterTheKeyDownIsUnverifiable() throws {  // K23
        let rig = ActRig()
        let starts = rig.starts
        rig.between = { step in if step == 3 { starts.set(ActRig.pid, .noProcess) } }
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+shift+n")))
        #expect(outcome.status == .unverifiable && outcome.actUs != nil)
        #expect(rig.sink.events.allSatisfy { $0.down } && rig.sink.events.count == 3)
        #expect(rig.ledger.held.isEmpty && rig.endedLive == 0)
    }

    @Test func aStopAndAReusedPidAtTheSameStepAnswersStopped() throws {
        let rig = ActRig()
        let (starts, latch) = (rig.starts, rig.latch)
        rig.between = { step in
            if step == 1 {
                starts.set(ActRig.pid, .started(Self.reused))
                latch.trigger(reason: .doubleEsc)
            }
        }
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+shift+n")))
        #expect(outcome.status == .refused && outcome.reason == .stopped)
        #expect(rig.sink.events.map(\.input) == [.modifier(.command)] && rig.ledger.held.isEmpty)
    }

    /// Security review f: a stop that lands during the keycode lookup answers `stopped`, not `wrong_app`.
    @Test func aStopDuringTheLookupOfAReservedComboIsStopped() throws {
        let rig = ActRig()
        let latch = rig.latch
        rig.fake.layout.onRead = { latch.trigger(reason: .doubleEsc) }
        let outcome = rig.answer(try rig.act(.keys(combo: "ctrl+opt+cmd+t")))
        #expect(outcome.status == .refused && outcome.reason == .stopped)
        #expect(rig.sink.attempts == 0)
    }

    /// K21: a first down whose start can't be read holds nothing, so no up follows it.
    @Test func aFirstDownWithAnUnknownStartPostsNothing() throws {
        let rig = ActRig()
        rig.starts.set(ActRig.pid, .unknown)
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+shift+n")))
        #expect(outcome.status == .refused && outcome.reason == .unreachable)
        #expect(rig.sink.attempts == 0 && rig.ledger.held.isEmpty && rig.endedLive == 0)
    }

    /// K23 variant: the pid is reused (a known other start) after the key down.
    @Test func aPidReusedAfterTheKeyDownIsUnverifiable() throws {
        let rig = ActRig()
        let starts = rig.starts
        rig.between = { step in if step == 3 { starts.set(ActRig.pid, .started(Self.reused)) } }
        let outcome = rig.answer(try rig.act(.keys(combo: "cmd+shift+n")))
        #expect(outcome.status == .unverifiable && outcome.actUs != nil)
        #expect(rig.sink.events.allSatisfy { $0.down } && rig.sink.events.count == 3)
        #expect(rig.ledger.held.isEmpty && rig.endedLive == 0)
    }
}
