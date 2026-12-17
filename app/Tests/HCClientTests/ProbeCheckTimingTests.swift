import Foundation
import HCAccess
import HCAccessTestSupport
import HCProtocol
import Testing

@testable import HCClient

/// The F065 batch A deviations (2026-12-17, ElectronLike fixture, loaded machine), replayed over fakes.
/// Root cause: `hc-ax-probe-check` timed its observes at 0 / 2.5 / 6.0 s from its own start, but the probe
/// counts 2.5 s / 6.0 s from the set, which lands at the end of the first observe (after its walk, the
/// bundle check, the crash record and the write). On a loaded machine that slipped the set past t = 0, so the
/// "2.5 s" observe was < 2.5 s after the set (no sample yet, `ax_partial`) and the "6.0 s" one < 6.0 s (no
/// verdict, no `false`). The probe follows the contract; `ProbeCheckSampler` now times from the set.
extension TreeSpec {
    /// The fixture before its reveal: 5 rows (window + 4 controls), nothing to act on by our thresholds.
    static let fixtureHidden = TreeSpec(buttons: 4, named: 0, statics: 0)
    /// The fixture after its reveal: 49 rows, 20 pressable, 21 named, no editor.
    static let fixtureShown = TreeSpec(buttons: 20, named: 20, statics: 28)
}

/// How long the first observe's walk + bundle check + record + write took live (any value > 0 shows it).
private let setSlip = 0.4

private func seconds(_ duration: Duration) -> Double {
    Double(duration.components.seconds) + Double(duration.components.attoseconds) / 1e18
}

private func rows(_ result: ObserveResult) -> Int? {
    guard case .observed(let body) = result else { return nil }
    return body.elements.count
}

private func capability(_ result: ObserveResult) -> ObservationCapability? {
    guard case .observed(let body) = result else { return nil }
    return body.capability
}

/// A rig on the fixture's shapes whose `true` takes `setSlip` seconds; responsive swaps in the 49-row tree.
private func fixtureRig(responsive: Bool) -> ProbeRig {
    let rig = ProbeRig(.fixtureHidden, grows: responsive ? .fixtureShown : nil)
    let fake = Unchecked(value: rig.fake)
    let second = rig.second
    let clock = rig.clock
    rig.flags.onSet = { write in
        guard write.on else { return }
        if let second { fake.value.windows = [second] }
        clock.advance(setSlip)
    }
    return rig
}

/// The sampler over the rig: sleeping moves the manual clock, observing reads it where it is.
private func sampled(_ rig: ProbeRig) throws -> [ProbeCheckSampler.Sample] {
    let body = try observeBody(bundle: editorID)
    return ProbeCheckSampler.run(
        now: rig.clock.now,
        sleep: { rig.clock.advance(seconds($0)) },
        observe: { rig.service.queue.sync { rig.service.observe(body, agent: "agt_probe_check") } })
}

extension HCClientTests {
    // MARK: - The live sequences, as the old tool timed them (characterisation of the cause)

    @Test func liveResponsiveSequenceWithTheOldScheduleIsPartialAtTwoPointFive() throws {
        let rig = fixtureRig(responsive: true)
        let first = try rig.result(at: 0)
        #expect(rows(first) == 5)
        #expect(capability(first) == .axPartial)
        #expect(rig.flags.writes == [.init(pid: editorPID, on: true)])
        guard case .pending(let setAt, let baseline) = rig.probe.state(editorKey) else {
            Issue.record("not pending")
            return
        }
        #expect(setAt == .milliseconds(400))
        #expect(baseline == 5)
        let mid = try rig.result(at: 2.5)  // 2.1 s after the set: no sample yet
        #expect(rows(mid) == 49)
        #expect(capability(mid) == .axPartial)
        let late = try rig.result(at: 6.0)
        #expect(rows(late) == 49)
        #expect(capability(late) == .axRich)
        #expect(rig.lease.heldKeys.count == 1)
        rig.lease.releaseAll(.manual)
        #expect(rig.flags.falses() == 1)
        #expect(rig.lease.heldKeys.isEmpty && rig.lease.keptKeys.isEmpty)
        #expect(rig.flags.balanced)
    }

    @Test func liveInertSequenceWithTheOldScheduleHasNoVerdictAtSix() throws {
        let rig = fixtureRig(responsive: false)
        for time in [0, 2.5, 6.0] {
            let result = try rig.result(at: time)
            #expect(rows(result) == 5)
            #expect(capability(result) == .axPartial)  // 6.0 is 5.6 s after the set
        }
        #expect(rig.flags.falses() == 0)
        rig.lease.releaseAll(.manual)
        #expect(rig.flags.falses() == 1)
        #expect(rig.lease.heldKeys.isEmpty && rig.lease.keptKeys.isEmpty)
        #expect(rig.flags.balanced)
    }

    // MARK: - The fix: samples timed from the end of the first observe (after the set)

    @Test func samplerOffsetsAreTheProbesSampleTimes() {
        #expect(ProbeCheckSampler.offsets == [.zero, ElectronProbe.settle, ElectronProbe.verdictAfter])
    }

    @Test func samplerMakesTheResponsiveFixtureRichAtTwoPointFive() throws {
        let rig = fixtureRig(responsive: true)
        let samples = try sampled(rig)
        #expect(samples.map(\.offset) == ProbeCheckSampler.offsets)
        #expect(samples.map { rows($0.result) } == [5, 49, 49])
        #expect(samples.map { capability($0.result) } == [.axPartial, .axRich, .axRich])
        #expect(samples.map(\.sinceFirst) == [.zero, .milliseconds(2500), .milliseconds(6000)])
        #expect(rig.probe.state(editorKey) == .responsive)
        #expect(rig.flags.writes == [.init(pid: editorPID, on: true)])
        #expect(rig.lease.heldKeys.count == 1 && rig.lease.keptKeys.isEmpty)
        rig.lease.releaseAll(.manual)
        #expect(rig.flags.writes.last == .init(pid: editorPID, on: false))
        #expect(rig.lease.heldKeys.isEmpty && rig.lease.keptKeys.isEmpty)
        #expect(rig.flags.balanced)
    }

    @Test func samplerMakesTheInertFixtureOpaqueAtSixWithTheFalseAtTheVerdict() throws {
        let rig = fixtureRig(responsive: false)
        let samples = try sampled(rig)
        #expect(samples.map { rows($0.result) } == [5, 5, 5])
        #expect(samples.map { capability($0.result) } == [.axPartial, .axPartial, .opaque])
        #expect(rig.flags.writes == [.init(pid: editorPID, on: true), .init(pid: editorPID, on: false)])
        #expect(rig.probe.state(editorKey) == .unresponsive)
        #expect(rig.lease.heldKeys.isEmpty && rig.lease.keptKeys.isEmpty)
        #expect(rig.journalBytes == nil)
        rig.lease.releaseAll(.manual)
        #expect(rig.flags.writes.count == 2)  // nothing left to release
        #expect(rig.flags.balanced)
    }

    @Test func samplerNeverSleepsWhenAnObserveRanLate() {
        let clock = ManualNow()
        var sleeps: [Duration] = []
        let samples = ProbeCheckSampler.run(
            now: clock.now,
            sleep: {
                sleeps.append($0)
                clock.advance(seconds($0))
            },
            observe: {
                clock.advance(4)  // each observe takes 4 s
                return .stopped
            })
        // First ends at 4; sleeps to 6.5; that observe ends at 10.5, already past 4 + 6.0: no second sleep.
        #expect(sleeps == [.milliseconds(2500)])
        #expect(samples.map(\.sinceFirst) == [.zero, .milliseconds(2500), .milliseconds(6500)])
    }
}
