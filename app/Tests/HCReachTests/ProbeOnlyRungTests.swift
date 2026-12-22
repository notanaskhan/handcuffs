import Foundation
import HCReach
import HCReachTestSupport
import Testing

/// fix-f053-activation (contract addendum docs/sprints/F053-activation.md § 4, coordinator decision 2026-12-18):
/// the probe can force two more rungs, `ax_frontmost` and `workspace_open`, through a request closure that only
/// `hc-bring-check` supplies. They are test tooling: the production ladder (`ActivationRung`) can't express them,
/// and their API calls live in one probe-only file of the tool (static checks below).
extension HCReachTests {
    @Test func theProbeRunsTheExtraRungsThroughTheToolsClosureOnly() {
        let (clock, fake) = Self.probeFixture()
        var limits = ProbeLimits()
        limits.rungs = ProbeRung.allCases
        limits.attemptsPerRung = 1
        var asked: [ProbeRung] = []
        let probe = ActivationProbe(
            backend: fake, clock: clock, pause: { clock.advance(by: $0) }, limits: limits,
            extra: { rung, target, _ in
                asked.append(rung)
                if rung == .axFrontmost {
                    fake.schedule(front: target, at: clock.elapsed + .milliseconds(15))
                }
                return true
            })
        let run = probe.run(target: Self.targetPID)
        #expect(run.attempts.map(\.rung) == [.fromSource, .plain, .axFrontmost, .workspaceOpen])
        #expect(asked == [.axFrontmost, .workspaceOpen])  // the base rungs never reach the closure
        #expect(fake.probeCalls.count == 2)  // and the extra rungs never reach the backend
        #expect(run.attempts[2].becameFront && !run.attempts[3].becameFront)
        #expect(run.verdict == "both work; ax_frontmost works; workspace_open doesn't")
    }

    @Test func withoutTheClosureAnExtraRungIsNeverAttempted() {
        let (clock, fake) = Self.probeFixture()
        var limits = ProbeLimits()
        limits.rungs = [.plain, .axFrontmost]
        limits.attemptsPerRung = 1
        let run = ActivationProbe(
            backend: fake, clock: clock, pause: { clock.advance(by: $0) }, limits: limits
        )
        .run(target: Self.targetPID)
        #expect(run.attempts.map(\.returned) == [true, false])
        #expect(!run.attempts[1].becameFront)
    }

    @Test func theDefaultProbeIsUnchanged() {
        #expect(ProbeLimits().rungs == [.fromSource, .plain])
        #expect(ProbeLimits.valid(ProbeLimits()))
        var none = ProbeLimits()
        none.rungs = []
        #expect(!ProbeLimits.valid(none))
        var twice = ProbeLimits()
        twice.rungs = [.plain, .plain]  // each rung once: a duplicate would double its attempts
        #expect(!ProbeLimits.valid(twice))
    }

    @Test func theProductionLadderCannotExpressTheProbeOnlyRungs() {
        #expect(ProbeRung.fromSource.ladder == .fromSource && ProbeRung.plain.ladder == .plain)
        #expect(ProbeRung.axFrontmost.ladder == nil && ProbeRung.workspaceOpen.ladder == nil)
        #expect(
            Set(ActivationRung.allCases.map(\.rawValue)) == [
                "ax_frontmost", "from_source", "plain", "denied",
            ])
    }

    @Test func probeOnlyAPIsLiveInTheToolsProbeOnlyFile() throws {
        let files = try SwiftSource.files(under: Self.allSources)
        #expect(files.contains { $0.path == BringForwardScan.probeOnlyPath })
        #expect(BringForwardScan.probeOnlyHits(files) == [])
    }

    @Test func plantedProbeOnlyUsesAreCaught() {
        let name = "ProbeOnly" + "Rungs"
        let planted = [
            SourceFile(
                path: "HCClient/Sneaky.swift",
                text: "let r = \(name).request(.axFrontmost, target: 1, home: 2)"),
            SourceFile(path: "HCReach/Sneaky.swift", text: "struct X { let y = \(name).self }"),
        ]
        #expect(BringForwardScan.probeOnlyHits(planted).count == 2)
        let tokens = [
            "kAXFrontmost" + "Attribute", "AXUIElementSet" + "AttributeValue", "open" + "Application",
        ]
        for token in tokens {
            let hits = BringForwardScan.sourceHits([
                SourceFile(path: "hc-bring-check/main.swift", text: token)
            ])
            #expect(!hits.isEmpty, "\(token) outside the probe-only file")
        }
        let twice = Array(repeating: "kAXFrontmost" + "Attribute", count: 2).joined(separator: " ")
        #expect(
            !BringForwardScan.sourceHits([SourceFile(path: BringForwardScan.probeOnlyPath, text: twice)])
                .isEmpty)
    }
}
