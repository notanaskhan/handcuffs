import Foundation
import HCAccess
import HCInput
import HCProtocol
import Testing

@testable import HCClient

/// click-identity security pass 2026-12-24 (ADR 0082): the identity check's floor on three apps / sites.
struct CuIdentitySecurityTests {
    /// HIGH 1: a control revealed inside the judged element (a tree still building, hover buttons on a row)
    /// is never clicked through; only text, images and unlabelled groups may sit between.
    @Test(arguments: IdentityCase.all)
    func aNewControlInsideTheJudgedElementRefuses(_ c: IdentityCase) throws {
        for role in ["AXButton", "AXLink", "AXMenuItem", "AXCheckBox", "AXPopUpButton", "AXTextField"] {
            let (rig, judged, fp) = CuRig.judged(c)
            rig.found = [judged]
            rig.linkRoles[axn(9)] = role
            rig.linkLabels[axn(9)] = "Delete"
            rig.chainAt = { _ in [axn(9), axn(1), axn(100)] }
            #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale, "\(role)")
            #expect(rig.sink.events.isEmpty)
        }
        let (rig, judged, fp) = CuRig.judged(c)  // a labelled group is a control too (a web role="button")
        rig.found = [judged]
        rig.linkRoles[axn(9)] = "AXGroup"
        rig.linkLabels[axn(9)] = "Archive"
        rig.chainAt = { _ in [axn(9), axn(1)] }
        #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale)
        let (ok, judged2, fp2) = CuRig.judged(c)  // text and an image pass
        ok.found = [judged2]
        ok.linkRoles[axn(7)] = "AXStaticText"
        ok.linkRoles[axn(8)] = "AXImage"
        ok.chainAt = { _ in [axn(7), axn(8), axn(1)] }
        #expect((try? ok.click(fp2, bundle: c.bundle).get()) != nil)
        // re-check: an unlabelled group may be a clickable <div onclick> (a hover trash icon): it refuses
        let (div, judged3, fp3) = CuRig.judged(c)
        div.found = [judged3]
        div.linkRoles[axn(8)] = "AXImage"
        div.linkRoles[axn(9)] = "AXGroup"
        div.chainAt = { _ in [axn(8), axn(9), axn(1)] }
        #expect(try div.click(fp3, bundle: c.bundle).failureValue == .stale)
    }

    /// HIGH 2: an identical control of another row or pane (another parent) never stands in, even under the
    /// point; nor one whose nearby label changed.
    @Test(arguments: IdentityCase.all)
    func anIdenticalControlOfAnotherRowOrPaneRefuses(_ c: IdentityCase) throws {
        let (rig, judged, fp) = CuRig.judged(c)
        rig.found = [moved(judged, dy: 2, node: 2)]
        rig.found[0].parent = axn(51)  // row B's "Select", or pane B slid into A's place
        rig.chainAt = { _ in [axn(2)] }
        #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale)
        let (far, judgedFar, fpFar) = CuRig.judged(c)  // under the point but 30 pt from the judged frame
        var big = moved(judgedFar, node: 2)
        big.frame = AXRect(x: big.frame!.x - 30, y: big.frame!.y, width: 200, height: 20)
        far.found = [big]
        far.chainAt = { _ in [axn(2)] }
        #expect(try far.click(fpFar, bundle: c.bundle).failureValue == .stale)
        let (named, judged3, _) = CuRig.judged(c)
        var withNear = judged3
        withNear.near = "Flight 1 · 09:40"
        let fp3 = withNear.fingerprint(owner: c.bundle)
        named.shots.judged.add(fp3, CuJudged.Entry(pid: CuRig.pid, owner: c.bundle, element: withNear))
        var other = moved(withNear, dy: 1, node: 2)
        other.near = "Flight 2 · 11:15"
        named.found = [other]
        named.chainAt = { _ in [axn(2)] }
        #expect(try named.click(fp3, bundle: c.bundle).failureValue == .stale)
        #expect([rig, far, named].allSatisfy { $0.sink.events.isEmpty })
    }

    /// MEDIUM: a scroll judged on a value-bearing control keeps identity (it changes the value).
    @Test(arguments: IdentityCase.all)
    func aScrollOnASliderKeepsIdentity(_ c: IdentityCase) throws {
        let (rig, judged0, _) = CuRig.judged(c)
        var slider = judged0
        slider.role = "AXSlider"
        let fp = slider.fingerprint(owner: c.bundle)
        rig.shots.judged.add(fp, CuJudged.Entry(pid: CuRig.pid, owner: c.bundle, element: slider))
        var other = moved(slider, node: 2)
        other.label = "Balance"
        rig.found = [other]
        rig.chainAt = { _ in [axn(2)] }
        let at: [String: Any] = ["x": shotPoint.x, "y": shotPoint.y]
        let got = rig.run(
            try rig.message(
                "scroll", args: ["point": at, "direction": "up", "amount": 1], fingerprint: fp,
                bundle: c.bundle))
        #expect(got.failureValue == .stale && rig.sink.motions.isEmpty)
    }
}
