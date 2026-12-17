import Foundation
import HCClient
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// F051 Rev 2 (docs/sprints/F050.md § 11.3, protocol v1.4 `observe.step`): the brain's per-step observe never
/// replaces what the turn's observation recorded for the act ladder. Row 11 (frontmost unchanged) and row 12
/// (the verified launch) keep comparing against the turn, so a step observe can't launder an app switch or a
/// relaunch that happened between the turn and the step.
@Suite(.serialized) struct StepObserveTests {
    /// A Scene app with a known launch, observed by a service that records into `rig.steps`, with the rig's
    /// fake frontmost pid and bounds as the step facts.
    static func bench() -> (Scene, ObserveService, ActRig) {
        let scene = HCClientTests.launchedScene()
        let rig = ActRig()
        let service = HCClientTests.preActService(scene, spans: HCClientTests.Spans())
        service.steps = rig.steps
        let fake = rig.fake
        service.stepFacts = (
            frontmost: { fake.read("frontmost-at-observe") { fake.frontmost } },
            bounds: { _ in fake.read("bounds-at-observe") { fake.bounds } }
        )
        return (scene, service, rig)
    }

    /// C6: the user switched apps between the turn's observation and the step's; the target is still
    /// reachable. The step observe leaves the turn's record alone, so the act is `focus_changed` and nothing is
    /// posted (mutant M30: a step observe that writes the entry lets the act through).
    @Test func aFrontmostSwitchBetweenTheTurnAndTheStepIsFocusChanged() throws {
        let (_, service, rig) = Self.bench()
        #expect(observeNow(service, try observeBody(pid: Int(appPID)))?.reach == .ok)
        #expect(rig.steps.entry(pid: appPID)?.frontmostPID == 100)
        rig.fake.frontmost = 200
        let step = try #require(observeNow(service, try observeBody(pid: Int(appPID), step: true)))
        #expect(step.reach == .ok)
        #expect(rig.steps.entry(pid: appPID)?.frontmostPID == 100)
        #expect(rig.refused(try rig.act()) == .focusChanged)
        #expect(rig.sink.attempts == 0 && rig.fake.writes.isEmpty)
    }

    /// The control: the same switch before the turn's own observation is the step start, so the act passes.
    @Test func aSwitchBeforeTheTurnObservationIsTheStepStart() throws {
        let (_, service, rig) = Self.bench()
        rig.fake.frontmost = 200
        #expect(observeNow(service, try observeBody(pid: Int(appPID)))?.reach == .ok)
        #expect(observeNow(service, try observeBody(pid: Int(appPID), step: true))?.reach == .ok)
        #expect(rig.refused(try rig.act()) == nil)
    }

    /// C7: a relaunch under the same pid between the turn and the step: the step observe doesn't adopt the new
    /// launch, so the pre-act check still says `pid_reused`.
    @Test func aRelaunchBetweenTheTurnAndTheStepIsUnreachable() throws {
        let (scene, service, _) = Self.bench()
        #expect(observeNow(service, try observeBody())?.reach == .ok)
        let turnVerified = service.queue.sync { service.verified }
        scene.workspace.apps = [
            RunningApp(
                pid: appPID, bundleID: appID, name: "Sample", launchDate: Date(timeIntervalSince1970: 9))
        ]
        #expect(observeNow(service, try observeBody(step: true))?.reach == .ok)
        #expect(service.queue.sync { service.verified } == turnVerified)
        let act = try HCClientTests.sceneAct()
        #expect(service.queue.sync { service.preAct(act) } == .unreachable("pid_reused"))
    }

    /// C8: a step observe with no turn record creates none (the act is then `unreachable` at row 10), but its
    /// gen still counts toward the highest gen issued (row 13).
    @Test func aStepObserveWithNoTurnRecordCreatesNone() throws {
        let scene = HCClientTests.launchedScene()
        let steps = StepRecords()
        let service = HCClientTests.preActService(scene, spans: HCClientTests.Spans())
        service.steps = steps
        service.stepFacts = (frontmost: { 100 }, bounds: { _ in [] })
        let step = try #require(observeNow(service, try observeBody(step: true)))
        #expect(step.reach == .ok)
        #expect(steps.entry(pid: appPID) == nil)
        #expect(steps.highestGen == step.gen)
        #expect(service.queue.sync { service.verified } == nil)
    }
}
