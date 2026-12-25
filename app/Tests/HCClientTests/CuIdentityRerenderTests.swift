import Foundation
import HCAccess
import HCInput
import HCProtocol
import Testing

@testable import HCClient

/// 2026-12-25 (live: picking a result card's "Select" on a page that re-renders its cards was refused `stale`):
/// a re-rendered replacement of the gone judged element (rule c), and the `stale` sub-cause (v1.24).
struct CuIdentityRerenderTests {
    /// The judged element with its row's name read at judge time, registered as a hit-test would.
    static func named(_ c: IdentityCase, near: String = "Flight 1 · 09:40") -> (CuRig, CuElement, String) {
        let (rig, judged, _) = CuRig.judged(c)
        var withNear = judged
        withNear.near = near
        let fp = withNear.fingerprint(owner: c.bundle)
        rig.shots.judged.add(fp, CuJudged.Entry(pid: CuRig.pid, owner: c.bundle, element: withNear))
        return (rig, withNear, fp)
    }

    /// The judged node and its parent are gone (re-rendered); the new one has another parent.
    static func rerendered(_ judged: CuElement, node: Int, dx: Double = 0, dy: Double = 0) -> CuElement {
        var now = moved(judged, dx: dx, dy: dy, node: node)
        now.parent = axn(60 + node)
        return now
    }

    @Test(arguments: IdentityCase.all)
    func aReRenderedButtonInTheSamePlaceClicks(_ c: IdentityCase) throws {
        let (rig, judged, fp) = Self.named(c)
        rig.found = [Self.rerendered(judged, node: 2, dy: 1)]
        rig.chainAt = { _ in [axn(2), axn(100)] }
        #expect((try? rig.click(fp, bundle: c.bundle).get()) != nil)
        #expect(rig.sink.events.map(\.down) == [true, false])
    }

    @Test(arguments: IdentityCase.all)
    func anotherRowsSameLabelButtonRefuses(_ c: IdentityCase) throws {
        let (rig, judged, fp) = Self.named(c)
        var other = Self.rerendered(judged, node: 2, dy: 40)  // the next row's "Select", 40 pt down
        other.near = "Flight 2 · 11:15"
        rig.found = [other]
        rig.chainAt = { _ in [axn(2)] }
        #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale)
        // a row slid into exactly the same place (row A removed): its own name differs
        let (slid, judged2, fp2) = Self.named(c)
        var b = Self.rerendered(judged2, node: 2, dy: 1)
        b.near = "Flight 2 · 11:15"
        slid.found = [b]
        slid.chainAt = { _ in [axn(2)] }
        #expect(try slid.click(fp2, bundle: c.bundle).failureValue == .stale)
        #expect([rig, slid].allSatisfy { $0.sink.events.isEmpty })
    }

    @Test(arguments: IdentityCase.all)
    func twoSamePlaceCandidatesAreAmbiguous(_ c: IdentityCase) throws {
        let (rig, judged, fp) = Self.named(c)
        rig.found = [Self.rerendered(judged, node: 2, dy: 1), Self.rerendered(judged, node: 3, dx: 1)]
        rig.chainAt = { _ in [axn(2)] }
        let got = try CuIdentityRerenderTests.located(rig, judged)
        #expect(got == .stale(.twinAmbiguous))
        #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale)
        #expect(rig.sink.events.isEmpty)
    }

    @Test(arguments: IdentityCase.all)
    func aChangedLabelRefuses(_ c: IdentityCase) throws {
        let (rig, judged, fp) = Self.named(c)
        var now = Self.rerendered(judged, node: 2, dy: 1)
        now.label = "Selected"
        rig.found = [now]
        rig.chainAt = { _ in [axn(2)] }
        #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale)
        #expect(rig.sink.events.isEmpty)
    }

    /// Unchanged rule: without a row name a re-render can't be told from a slide, so it stays stale (logged).
    @Test(arguments: IdentityCase.all)
    func withoutARowNameItStaysStaleWithItsSubCause(_ c: IdentityCase) throws {
        let (rig, judged, _) = CuRig.judged(c)
        rig.found = [Self.rerendered(judged, node: 2, dy: 1)]
        rig.chainAt = { _ in [axn(2)] }
        #expect(try Self.located(rig, judged) == .stale(.judgedGoneNoTwin))
    }

    /// A control revealed inside the replacement is still refused.
    @Test(arguments: IdentityCase.all)
    func aControlInsideTheReplacementRefuses(_ c: IdentityCase) throws {
        let (rig, judged, _) = Self.named(c)
        rig.found = [Self.rerendered(judged, node: 2, dy: 1)]
        rig.linkRoles[axn(9)] = "AXButton"
        rig.chainAt = { _ in [axn(9), axn(2)] }
        #expect(try Self.located(rig, judged) == .stale(.notUnder))
    }

    @Test(arguments: IdentityCase.all)
    func subCausesOfTheSameElement(_ c: IdentityCase) throws {
        let (rig, judged, _) = CuRig.judged(c)
        var relabelled = judged
        relabelled.label = "Remove"
        rig.found = [relabelled]
        rig.chainAt = { _ in [axn(1)] }
        #expect(try Self.located(rig, judged) == .stale(.factsChanged))
        let (other, judged2, _) = CuRig.judged(c)
        var away = judged2
        away.site = "elsewhere.example"
        other.found = [away]
        other.chainAt = { _ in [axn(1)] }
        #expect(try Self.located(other, judged2) == .stale(.siteChanged))
    }

    @Test func theServiceReportsTheSubCause() {
        let body = InputResultBody(
            actionId: "act_1", status: .refused, reason: .stale, ms: nil, staleWhy: .judgedGoneNoTwin)
        #expect(body.staleWhy == .judgedGoneNoTwin)
        let other = InputResultBody(
            actionId: "act_1", status: .refused, reason: .busy, ms: nil, staleWhy: .judgedGoneNoTwin)
        #expect(other.staleWhy == nil)
    }

    static func located(_ rig: CuRig, _ judged: CuElement) throws -> CuIdentity.Located {
        CuIdentity.locate(judged, pid: CuRig.pid, point: screenPoint(), move: true, world: rig.world)
    }
}
