import Foundation
import HCAccess
import HCAccessTestSupport
import HCClient
import HCProtocol
import HCStop
import Testing

/// F057 (docs/sprints/F057.md § 4.2 T10–T14, § 14.2–14.5): stop and the effect gate around the press, fake-clock
/// timing, the reply, the messaging timeouts, and a slow effect.
@Suite(.serialized) struct ActPressGateTests {
    // T10 (§ 14.2, M26): a stop landing during S0 wins over the P-row's own answer.
    static let rows: [(String, @Sendable (PressScene) -> Void)] = [
        ("disabled", { s in s.backend.update(s.target) { $0.enabled = false } }),
        ("no AXPress", { s in s.backend.update(s.target) { $0.actions = ["AXShowMenu"] } }),
        ("role changed", { s in s.backend.update(s.target) { $0.raw[.role] = .string("AXLink") } }),
        ("secure", { s in s.backend.update(s.target) { $0.subrole = "AXSecureTextField" } }),
        ("window control", { s in s.backend.update(s.target) { $0.subrole = "AXCloseButton" } }),
        ("core read fails", { s in s.backend.inject(.throw, .enabled, at: s.target) }),
    ]

    @Test(arguments: rows.indices) func aStopDuringS0WinsOverEveryPreCheck(_ at: Int) throws {
        let (name, change) = Self.rows[at]
        let bench = PressBench()
        let scene = bench.scene
        let latch = bench.rig.latch
        bench.beforeSnapshot = { k in if k == 0 { change(scene) } }
        // The parent's identifier is read by S0 only (never by the ladder's walk or a later snapshot), after
        // every read `judge` uses: the row's own reason is real when the stop lands.
        let group = scene.group
        scene.backend.onCall = { call in
            if call == .identifier(group) { _ = latch.trigger(reason: .manual) }
        }
        let outcome = try bench.press()
        #expect(bench.snapshots == 1, "\(name): the press code must run (S0 taken)")
        #expect(outcome.status == .refused && outcome.reason == .stopped, "\(name): \(outcome.label)")
        #expect(bench.backend.presses.isEmpty)
    }

    @Test func liveEndingDuringS0IsNotArmed() throws {
        let bench = PressBench()
        let arming = bench.rig.arming
        bench.beforeSnapshot = { k in if k == 0 { _ = arming.end() } }
        let outcome = try bench.press()
        #expect(outcome.status == .refused && outcome.reason == .notArmed && bench.backend.presses.isEmpty)
    }

    /// M4: the effect gate sits right before the press.
    @Test func theTicketExpiringDuringS0IsRefused() throws {
        let bench = PressBench()
        let fake = bench.rig.fake
        bench.beforeSnapshot = { k in if k == 0 { fake.lock.withLock { fake.now += 1_500_000_000 } } }
        let outcome = try bench.press()
        #expect(outcome.status == .refused && outcome.reason == .expired && bench.backend.presses.isEmpty)
    }

    @Test func aSleepDuringS0StopsBeforeThePress() throws {
        let bench = PressBench()
        let cont = bench.rig.gapContinuous
        _ = bench.rig.sleepGap
        bench.beforeSnapshot = { k in if k == 0 { cont.withLock { $0 += 600_000_000 } } }
        let outcome = try bench.press()
        #expect(outcome.status == .refused && outcome.reason == .stopped && bench.backend.presses.isEmpty)
    }

    /// M13: a stop inside the press call ends reading: unverifiable, no read after the press.
    @Test func aStopDuringThePressIsUnverifiableWithNoReadBack() throws {
        let bench = PressBench()
        let latch = bench.rig.latch
        bench.backend.onPress = { _, _ in _ = latch.trigger(reason: .manual) }
        let outcome = try bench.press()
        #expect(outcome.status == .unverifiable && bench.backend.presses.count == 1, "\(outcome.label)")
        #expect(!bench.afterPress.contains { !$0.isSetTimeout })
    }

    @Test func aStopBetweenS1AndS2IsUnverifiableWithoutS2() throws {
        let bench = PressBench()
        let latch = bench.rig.latch
        bench.rig.fake.hooks["sleep"] = { _ = latch.trigger(reason: .manual) }
        let outcome = try bench.press()
        #expect(outcome.status == .unverifiable && bench.snapshots == 2, "\(outcome.label)")
    }

    // T11 (S3): 200 µs per IPC call on the fake clock.
    @Test func theVerifiedReadBackTakesAtMost30Ms() throws {
        let bench = PressBench(callNs: 200_000)
        bench.scene.pressIncrements()
        let outcome = try bench.press()
        #expect(outcome.status == .verified)
        #expect(try #require(outcome.verifyUs) <= 30_000)
    }

    /// § 14.5: the no-change path is bounded separately (S1, S2 at 8 ms, S3 at 55 ms): ≤ 70 ms.
    @Test func theNoChangeReadBackIsBounded() throws {
        let bench = PressBench(callNs: 200_000)
        let outcome = try bench.press()
        #expect(outcome.status == .failed && outcome.reason == .noEffect)
        let verify = try #require(outcome.verifyUs)
        #expect(verify >= 55_000 && verify <= 70_000, "\(verify)")
    }

    // T12 (M20): nothing read from the app reaches the reply.
    @Test func theReplyCarriesNoScreenText() throws {
        let canary = "CANARY-press-91c"
        let scene = PressScene(title: canary)
        scene.backend.update(scene.counter) { $0.value = .string(canary) }
        scene.pressIncrements()
        let bench = PressBench(scene)
        let message = try bench.act()
        let outcome = bench.rig.answer(message)
        let reply = ActPath.reply(message, bench.rig.body(message), outcome, tsNs: 1)
        let bytes = try reply.encodeCanonical()
        #expect(!String(decoding: bytes, as: UTF8.self).contains(canary))
        #expect(!String(decoding: bytes, as: UTF8.self).contains("CANARY"))
    }

    // T13 (§ 14.3, M25): the press runs at 0.5 s, every read at 0.15 s, and the timeout is reset after.
    @Test func thePressAndTheReadsUseTheirOwnTimeouts() throws {
        let bench = PressBench()
        bench.scene.pressIncrements()
        #expect(try bench.press().status == .verified)
        let calls = bench.backend.calls
        let timeouts = bench.backend.callTimeouts
        let target = bench.scene.target
        let pressAt = try #require(calls.firstIndex(of: .press(target)))
        #expect(timeouts[pressAt] == 0.5)
        #expect(calls[pressAt - 1] == .setTimeout(target, 0.5))
        #expect(calls[pressAt + 1] == .setTimeout(target, 0.15))
        for (call, timeout) in zip(calls, timeouts) where !call.isSetTimeout && call != .press(target) {
            #expect(timeout == 0.15, "\(call)")
        }
    }

    // T14 (§ 14.5, M29): an effect 20 ms after the press is caught by the final read.
    @Test func aSlowEffectIsVerifiedAtTheFinalRead() throws {
        let bench = PressBench(callNs: 200_000)
        let scene = bench.scene
        let fake = bench.rig.fake
        var applied = false
        let tick = scene.backend.onCall
        scene.backend.onCall = { [unowned bench] call in
            tick?(call)
            guard !applied, let at = bench.pressedAt, fake.lock.withLock({ fake.now }) - at >= 20_000_000
            else {
                return
            }
            applied = true
            scene.backend.update(scene.counter) { $0.value = .string("1") }
        }
        let outcome = try bench.press()
        #expect(outcome.status == .verified && bench.snapshots == 4, "\(outcome.label) \(bench.snapshots)")
    }
}
