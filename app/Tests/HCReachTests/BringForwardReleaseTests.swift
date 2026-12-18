import Foundation
import HCProtocol
import HCReach
import HCReachTestSupport
import Testing

/// F053 (contract docs/sprints/F053.md Rev 3 § 3.1, ADR 0037): the restore step for a hold. Home is activated
/// once, only when the target is positively in front (both per-app reads and the system-wide read agree), no
/// switch away was seen, home is the same live app and Secure Event Input is off. Otherwise: left alone with a
/// closed reason, no activation. Bounded by `ReleaseLimits.cap` even when every read times out.
@Suite struct BringForwardReleaseTests {
    typealias Scenario = BringForwardScenario

    /// A scenario whose bring step held Notes in front (home = Terminal). Activations so far: Notes once.
    private func held() throws -> (Scenario, HoldRecord) {
        let s = Scenario()
        s.reachable(at: .milliseconds(145))
        let record = try #require(s.run(hold: true).hold)
        #expect(s.front == Scenario.target)
        return (s, record)
    }

    private func elapsed(_ s: Scenario, since start: Duration) -> Duration { s.clock.elapsed - start }

    @Test func releaseRestoresHomeWhenTargetStillFront() throws {
        let (s, record) = try held()
        let result = s.engine.release(record, movedAway: false)
        #expect(result == .restored(returnUs: 65_000))
        #expect(s.activations(of: Scenario.home) == 1)
        #expect(s.front == Scenario.home)
        #expect(!s.engine.inProgress)
    }

    @Test func thirdAppFrontLeftAlone() throws {
        let (s, record) = try held()
        s.activator.schedule(front: Scenario.safari, at: s.clock.elapsed)
        #expect(s.engine.release(record, movedAway: false) == .leftAlone(.userMoved))
        #expect(s.activations(of: Scenario.home) == 0)
        #expect(s.front == Scenario.safari)
    }

    @Test func aNonRegularThirdAppIsNotOverriddenEither() throws {
        let (s, record) = try held()
        s.activator.schedule(front: Scenario.accessory, at: s.clock.elapsed)  // Spotlight, an auth sheet
        #expect(s.engine.release(record, movedAway: false) == .leftAlone(.userMoved))
        #expect(s.activations(of: Scenario.home) == 0)
    }

    @Test func userBackHomeIsLeftAlone() throws {
        let (s, record) = try held()
        s.activator.schedule(front: Scenario.home, at: s.clock.elapsed)
        #expect(s.engine.release(record, movedAway: false) == .leftAlone(.userMoved))
        #expect(s.activations(of: Scenario.home) == 0)
    }

    @Test func switchAwayAndBackLeftAlone() throws {
        let (s, record) = try held()
        // The target is in front again, but a switch away was seen during the hold: sticky.
        #expect(s.engine.release(record, movedAway: true) == .leftAlone(.userMoved))
        #expect(s.activations(of: Scenario.home) == 0)
        #expect(s.front == Scenario.target)
    }

    @Test func secureInputLeftAlone() throws {
        let (s, record) = try held()
        s.secureInput = true
        #expect(s.engine.release(record, movedAway: false) == .leftAlone(.secureInput))
        #expect(s.activations(of: Scenario.home) == 0)
    }

    @Test func systemWideUnknownLeftAlone() throws {
        let (s, record) = try held()
        s.activator.systemWideUnknown = true
        #expect(s.engine.release(record, movedAway: false) == .leftAlone(.unknownFront))
        #expect(s.activations(of: Scenario.home) == 0)
    }

    @Test func perAppUnknownLeftAlone() throws {
        let (s, record) = try held()
        s.activator.perAppUnknown = true
        #expect(s.engine.release(record, movedAway: false) == .leftAlone(.unknownFront))
        #expect(s.activations(of: Scenario.home) == 0)
    }

    @Test func targetLiesViaOwnAXFrontmostLeftAlone() throws {
        // A non-regular app is really in front; the target claims AXFrontmost anyway, home says no.
        let (s, record) = try held()
        s.activator.schedule(front: Scenario.accessory, at: s.clock.elapsed)
        s.activator.appSays = [Scenario.target: true]
        #expect(s.engine.release(record, movedAway: false) == .leftAlone(.userMoved))
        // With the system-wide read unknown, the target's word alone is never enough.
        s.activator.systemWideUnknown = true
        #expect(s.engine.release(record, movedAway: false) == .leftAlone(.unknownFront))
        #expect(s.activations(of: Scenario.home) == 0)
    }

    @Test func homeRelaunchedLeftAlone() throws {
        let (s, record) = try held()
        var relaunched = Scenario.facts(Scenario.home, "com.apple.Terminal")
        relaunched.launchDate = Date(timeIntervalSince1970: 1_900_000_000)
        s.activator.apps[Scenario.home] = relaunched
        #expect(s.engine.release(record, movedAway: false) == .leftAlone(.homeGone))
        #expect(s.activations(of: Scenario.home) == 0)
    }

    @Test func homeQuitLeftAlone() throws {
        let (s, record) = try held()
        var quitting = Scenario.facts(Scenario.home, "com.apple.Terminal")
        quitting.terminated = true
        s.activator.apps[Scenario.home] = quitting
        #expect(s.engine.release(record, movedAway: false) == .leftAlone(.homeGone))
        // Gone altogether: its own front read fails first, which is never enough to activate anything.
        s.activator.apps[Scenario.home] = nil
        #expect(s.engine.release(record, movedAway: false) == .leftAlone(.unknownFront))
        #expect(s.activations(of: Scenario.home) == 0)
    }

    @Test func doubleReleaseOneActivation() throws {
        let (s, record) = try held()
        #expect(s.engine.release(record, movedAway: false) == .restored(returnUs: 65_000))
        #expect(s.engine.release(record, movedAway: false) == .leftAlone(.userMoved))
        #expect(s.activations(of: Scenario.home) == 1)
    }

    @Test func deniedActivationLeftAloneNoRetry() throws {
        let (s, record) = try held()
        s.activator.ladder[Scenario.home] = .denied
        #expect(s.engine.release(record, movedAway: false) == .leftAlone(.unknownFront))
        #expect(s.activations(of: Scenario.home) == 1)
    }

    @Test func homeThatNeverComesBackIsUnconfirmedNoRetry() throws {
        let (s, record) = try held()
        s.activator.landing[Scenario.home] = nil
        let start = s.clock.elapsed
        #expect(s.engine.release(record, movedAway: false) == .leftAlone(.unknownFront))
        #expect(s.activations(of: Scenario.home) == 1)
        #expect(elapsed(s, since: start) <= .milliseconds(205))
    }

    @Test func releaseWorksWhileStoppedOrUnarmed() throws {
        let (s, record) = try held()
        s.stopped = true
        #expect(s.engine.release(record, movedAway: false) == .restored(returnUs: 65_000))
        #expect(s.front == Scenario.home)
    }

    @Test func capHoldsWhenEveryReadTimesOut() throws {
        let (s, record) = try held()
        s.activator.readCost = .milliseconds(50)
        s.activator.systemWideUnknown = true
        s.activator.perAppUnknown = true
        let start = s.clock.elapsed
        #expect(s.engine.release(record, movedAway: false) == .leftAlone(.unknownFront))
        #expect(elapsed(s, since: start) <= ReleaseLimits.cap)
        // Every read positive but slow, and home never comes back: one activation, still under the cap.
        let (t, second) = try held()
        t.activator.readCost = .milliseconds(50)
        t.activator.landing[Scenario.home] = nil
        let begin = t.clock.elapsed
        #expect(t.engine.release(second, movedAway: false) == .leftAlone(.unknownFront))
        #expect(t.activations(of: Scenario.home) == 1)
        #expect(elapsed(t, since: begin) <= ReleaseLimits.cap)
    }

    @Test func noActivationStartsPastTheStartDeadline() throws {
        let (s, record) = try held()
        s.activator.readCost = .milliseconds(200)  // three reads: 600 ms, past the 500 ms start deadline
        #expect(s.engine.release(record, movedAway: false) == .leftAlone(.unknownFront))
        #expect(s.activations(of: Scenario.home) == 0)
    }

    @Test func inProgressDuringTheRestoreStepOnly() throws {
        let (s, record) = try held()
        var during: [Bool] = []
        s.activator.onActivate = { [unowned s] _ in during.append(s.engine.inProgress) }
        _ = s.engine.release(record, movedAway: false)
        #expect(during == [true])
        #expect(!s.engine.inProgress)
    }
}
