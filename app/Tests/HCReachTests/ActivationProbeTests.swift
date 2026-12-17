import Foundation
import HCReach
import HCReachTestSupport
import Testing

/// F052 slice 1: the batch A activation probe (contract "Manual check, part A" and Rev 2). Fakes only.
extension HCReachTests {
    static let homePID: Int32 = 100
    static let targetPID: Int32 = 501
    static let safariPID: Int32 = 300
    static let accessoryPID: Int32 = 400

    static func facts(
        _ pid: Int32, _ bundleID: String, regular: Bool = true, hidden: Bool = false, terminated: Bool = false
    ) -> ActivationFacts {
        ActivationFacts(
            pid: pid, bundleID: bundleID,
            launchDate: Date(timeIntervalSince1970: 1_800_000_000 + Double(pid)),
            terminated: terminated, hidden: hidden, regular: regular)
    }

    static let standardApps = [
        facts(homePID, "com.apple.Terminal"), facts(targetPID, "dev.hcfixture.FixtureApp"),
        facts(safariPID, "com.apple.Safari"), facts(accessoryPID, "com.example.MenuExtra", regular: false),
    ]

    /// Home frontmost; both rungs land after 20 ms; restoring home lands after 30 ms.
    static func probeFixture() -> (ManualReachClock, FakeActivator) {
        let clock = ManualReachClock()
        let fake = FakeActivator(clock: clock, front: homePID, apps: standardApps)
        fake.probeLanding = [.fromSource: .milliseconds(20), .plain: .milliseconds(20)]
        fake.landing = [homePID: .milliseconds(30)]
        return (clock, fake)
    }

    static func probe(_ clock: ManualReachClock, _ fake: FakeActivator) -> ProbeRun {
        ActivationProbe(backend: fake, clock: clock, pause: { clock.advance(by: $0) }).run(target: targetPID)
    }

    @Test func bothRungsLandAndHomeIsRestoredEachTime() {
        let (clock, fake) = Self.probeFixture()
        let run = Self.probe(clock, fake)
        #expect(run.stop == nil)
        #expect(run.attempts.map(\.rung) == [.fromSource, .fromSource, .fromSource, .plain, .plain, .plain])
        for attempt in run.attempts {
            #expect(attempt.returned)
            #expect(attempt.frontUs == 20_000)
            #expect(attempt.restored)
            #expect(attempt.returnUs == 30_000)
            #expect(!attempt.late)
            #expect(attempt.home.agree == 3 && attempt.atFront.agree == 3 && attempt.after.agree == 3)
        }
        #expect(run.verdict == "both work")
        #expect(fake.probeCalls.count == 6)
        #expect(
            fake.activateCalls == Array(repeating: .activate(Self.homePID, from: Self.targetPID), count: 6))
        // Every probe call is made from home, for the target, and nothing else is ever activated.
        for call in fake.probeCalls {
            guard case .probe(let pid, let from, _) = call else { continue }
            #expect(pid == Self.targetPID && from == Self.homePID)
        }
    }

    @Test func onlyThePlainRungLands() {
        let (clock, fake) = Self.probeFixture()
        fake.probeLanding = [.plain: .milliseconds(25)]
        fake.probeReturns = [.fromSource: false]
        let run = Self.probe(clock, fake)
        let source = run.attempts.filter { $0.rung == .fromSource }
        #expect(source.count == 3)
        #expect(source.allSatisfy { !$0.returned && $0.frontUs == nil && $0.restored && $0.returnUs == 0 })
        #expect(run.attempts.filter { $0.rung == .plain }.allSatisfy { $0.frontUs == 25_000 })
        #expect(run.verdict == "plain works")
    }

    @Test func neitherRungLandsSoNothingNeedsRestoring() {
        let (clock, fake) = Self.probeFixture()
        fake.probeLanding = [:]
        let run = Self.probe(clock, fake)
        #expect(run.attempts.count == 6)
        #expect(run.attempts.allSatisfy { $0.frontUs == nil && $0.restored && $0.returnUs == 0 })
        #expect(fake.activateCalls.isEmpty)
        #expect(run.verdict == "neither works")
    }

    @Test func theFrontWaitIsBoundedByThreeHundredMilliseconds() {
        let (clock, fake) = Self.probeFixture()
        fake.probeLanding = [.fromSource: .milliseconds(305), .plain: .milliseconds(300)]
        let run = Self.probe(clock, fake)
        // A landing at exactly 300 ms counts; one at 305 ms is after the wait...
        let source = run.attempts.filter { $0.rung == .fromSource }
        #expect(source.allSatisfy { $0.frontUs == nil && $0.restored && $0.returnUs == 0 && $0.late })
        // ...so it lands during settle and home is re-activated once per attempt.
        #expect(source.allSatisfy { $0.after.ax == Self.homePID })
        let plain = run.attempts.filter { $0.rung == .plain }
        #expect(plain.allSatisfy { $0.frontUs == 300_000 && $0.returnUs == 30_000 && !$0.late })
        #expect(run.verdict == "plain works")
        #expect(fake.activateCalls.count == 6)
    }

    @Test func aHomeThatNeverComesBackStopsTheRun() {
        let (clock, fake) = Self.probeFixture()
        fake.landing = [:]
        let run = Self.probe(clock, fake)
        #expect(run.attempts.count == 1)
        #expect(run.attempts[0].frontUs == 20_000)
        #expect(!run.attempts[0].restored && run.attempts[0].returnUs == nil)
        #expect(run.stop == .homeNotRestored)
        #expect(run.verdict == "incomplete (home_not_restored); so far: from_source works")
        #expect(fake.activateCalls.count == 1)
    }

    @Test func aRegularThirdAppStopsTheRunWithoutSnappingBack() {
        let (clock, fake) = Self.probeFixture()
        fake.probeLanding = [:]
        fake.schedule(front: Self.safariPID, at: .milliseconds(80))
        let run = Self.probe(clock, fake)
        #expect(run.stop == .userSwitched)
        #expect(run.attempts.count == 1)
        #expect(fake.activateCalls.isEmpty)
        #expect(run.verdict.hasPrefix("incomplete (user_switched)"))
    }

    @Test func transientAccessoryOrUnknownFrontmostKeepsPolling() {
        let (clock, fake) = Self.probeFixture()
        fake.probeLanding = [.plain: .milliseconds(150)]
        fake.schedule(front: Self.accessoryPID, at: .milliseconds(40))
        fake.schedule(front: nil, at: .milliseconds(60))
        fake.schedule(front: 9_999, at: .milliseconds(70))  // no facts: unknown
        fake.schedule(front: Self.homePID, at: .milliseconds(90))
        let run = Self.probe(clock, fake)
        #expect(run.stop == nil)
        #expect(run.attempts.count == 6)
        #expect(run.attempts[0].frontUs == nil)  // home came back in the first attempt; nothing landed
        #expect(run.attempts.filter { $0.rung == .plain }.allSatisfy { $0.frontUs == 150_000 })
    }

    @Test func aLateLandingDuringSettleReactivatesHomeOnce() {
        let (clock, fake) = Self.probeFixture()
        fake.probeLanding = [.fromSource: .milliseconds(340)]  // after the 300 ms wait, inside settle
        fake.landing = [Self.homePID: .milliseconds(10)]
        let run = Self.probe(clock, fake)
        let first = run.attempts[0]
        #expect(first.frontUs == nil)
        #expect(first.restored && first.returnUs == 0)
        #expect(first.late)
        #expect(first.after.ax == Self.homePID)
        let lateCalls = fake.activateCalls.count
        #expect(lateCalls == 3)  // one re-activation per from_source attempt, none for plain
    }

    @Test func preflightRefusalsCallNothing() {
        let cases: [(ProbeStop, (FakeActivator) -> Void)] = [
            (.targetGone, { $0.apps[Self.targetPID] = nil }),
            (.targetGone, { $0.apps[Self.targetPID]?.terminated = true }),
            (.targetHidden, { $0.apps[Self.targetPID]?.hidden = true }),
            (.targetNotRegular, { $0.apps[Self.targetPID]?.regular = false }),
            (.noHome, { $0.schedule(front: nil, at: .zero) }),
            (.homeNotRegular, { $0.schedule(front: Self.accessoryPID, at: .zero) }),
            (.noHome, { $0.apps[Self.homePID] = nil }),
            (.targetFrontmost, { $0.schedule(front: Self.targetPID, at: .zero) }),
        ]
        for (stop, setUp) in cases {
            let (clock, fake) = Self.probeFixture()
            setUp(fake)
            let run = Self.probe(clock, fake)
            #expect(run.stop == stop, "\(stop)")
            #expect(run.attempts.isEmpty)
            #expect(fake.probeCalls.isEmpty && fake.activateCalls.isEmpty)
            #expect(run.verdict == "incomplete (\(stop.rawValue)); so far: neither works")
        }
    }

    @Test func aTargetThatQuitsBetweenAttemptsStopsTheRun() {
        let (clock, fake) = Self.probeFixture()
        let probe = ActivationProbe(
            backend: fake, clock: clock,
            pause: { step in
                clock.advance(by: step)
                if clock.elapsed > .seconds(2) { fake.apps[Self.targetPID] = nil }
            })
        let run = probe.run(target: Self.targetPID)
        #expect(run.attempts.count == 1)
        #expect(run.stop == .targetGone)
    }

    @Test func sourcesThatDisagreeAreCountedAndLabelled() {
        let (clock, fake) = Self.probeFixture()
        fake.workspaceFront = .some(Self.homePID)  // a stale NSWorkspace answer
        fake.windowFront = .some(nil)
        let run = Self.probe(clock, fake)
        let first = run.attempts[0]
        #expect(first.home.agree == 2)  // ax and workspace both home; window unknown
        #expect(first.atFront.agree == 1)
        #expect(
            ActivationProbe<FakeActivator, ManualReachClock>.line(
                first, index: 1, home: Self.homePID, target: Self.targetPID)
                == "probe rung=from_source n=1 returned=true became_front=true front_ms=20 restored=true "
                + "return_ms=30 late=false home=[ax=H ws=H win=-] front=[ax=T ws=H win=-] "
                + "after=[ax=H ws=H win=-]")
    }

    @Test func linesUseDashesForMissingTimes() {
        let (clock, fake) = Self.probeFixture()
        fake.probeLanding = [:]
        fake.schedule(front: Self.safariPID, at: .milliseconds(50))
        let run = Self.probe(clock, fake)
        #expect(
            ActivationProbe<FakeActivator, ManualReachClock>.line(
                run.attempts[0], index: 1, home: Self.homePID, target: Self.targetPID)
                == "probe rung=from_source n=1 returned=true became_front=false front_ms=- restored=false "
                + "return_ms=- late=false home=[ax=H ws=H win=H] front=[ax=O ws=O win=O] "
                + "after=[ax=O ws=O win=O]")
    }

    @Test func probeLimitsRejectNonsense() {
        #expect(ProbeLimits.valid(ProbeLimits()))
        var limits = ProbeLimits()
        limits.frontWait = .milliseconds(301)
        #expect(!ProbeLimits.valid(limits))
        limits = ProbeLimits()
        limits.poll = .zero
        #expect(!ProbeLimits.valid(limits))
        limits = ProbeLimits()
        limits.attemptsPerRung = 6
        #expect(!ProbeLimits.valid(limits))
    }
}
