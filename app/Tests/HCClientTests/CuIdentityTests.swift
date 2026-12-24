import Foundation
import HCAccess
import HCCapture
import HCInput
import HCProtocol
import Testing

@testable import HCClient

/// click-identity (ADR 0082): the pre-post check finds the judged element by identity. Every rule runs on three
/// different apps / sites (a Chromium browser on a travel site, Safari on an assistant site, a native app).
struct IdNode: AXNodeHandle {
    let id: Int
}

func axn(_ id: Int) -> AXNode { AXNode(IdNode(id: id)) }

struct IdentityCase: Sendable, CustomStringConvertible {
    let bundle: String
    let site: String?
    let role: String
    let label: String
    var description: String { bundle }

    static let all: [IdentityCase] = [
        IdentityCase(
            bundle: "com.google.Chrome", site: "www.skyscanner.net", role: "AXLink", label: "Select"),
        IdentityCase(bundle: "com.apple.Safari", site: "claude.ai", role: "AXButton", label: "Send message"),
        IdentityCase(bundle: "com.apple.mail", site: nil, role: "AXButton", label: "Reply"),
    ]
}

/// The shot point every test clicks (shot pixels) and where it lands on screen.
let shotPoint = (x: 80, y: 75)
func screenPoint() -> InputPoint {
    let frame = ShotFrame(
        displayID: 1, frame: CaptureRect(x: 0, y: 0, w: 1512, h: 982), width: 1024, height: 665)
    let mapped = ScreenMap.toScreen(x: shotPoint.x, y: shotPoint.y, in: frame)!
    return InputPoint(x: mapped.x, y: mapped.y)
}

extension CuRig {
    /// A rig on `c`'s app with the judged element J (node 1, window 100) registered as a hit-test would.
    static func judged(_ c: IdentityCase, frameDx: Double = 0) -> (CuRig, CuElement, String) {
        let rig = CuRig()
        let app = CuApp(pid: CuRig.pid, bundleID: c.bundle, name: nil)
        rig.front = app
        rig.under = app
        let p = screenPoint()
        let judged = CuElement(
            role: c.role, subrole: nil, label: c.label, inWeb: c.site != nil,
            frame: AXRect(x: p.x - 20, y: p.y - 10, width: 40, height: 20), site: c.site, node: axn(1),
            window: axn(100), parent: axn(50))
        let fp = judged.fingerprint(owner: c.bundle)
        rig.shots.judged.add(fp, CuJudged.Entry(pid: CuRig.pid, owner: c.bundle, element: judged))
        // the hit now: an inner span of the control after a hover effect: the exact fingerprint no longer matches
        rig.element = CuElement(
            role: "AXStaticText", subrole: nil, label: nil, inWeb: c.site != nil,
            frame: AXRect(x: p.x - 18, y: p.y - 8, width: 30, height: 14), site: c.site, node: axn(7))
        rig.linkRoles[axn(7)] = "AXStaticText"
        return (rig, judged, fp)
    }

    func click(_ fp: String, member: String = "left_click", bundle: String) throws -> Result<
        Void, InputReason
    > {
        run(
            try message(
                member, args: ["point": ["x": shotPoint.x, "y": shotPoint.y]], fingerprint: fp, bundle: bundle
            ))
    }
}

func moved(_ e: CuElement, dx: Double = 0, dy: Double = 0, node id: Int? = nil) -> CuElement {
    var copy = e
    if let f = e.frame { copy.frame = AXRect(x: f.x + dx, y: f.y + dy, width: f.width, height: f.height) }
    if let id { copy.node = axn(id) }
    return copy
}

struct CuIdentityTests {
    @Test(arguments: IdentityCase.all)
    func theSameElementAfterAHoverStillClicks(_ c: IdentityCase) throws {
        let (rig, judged, fp) = CuRig.judged(c)
        rig.found = [moved(judged, dy: 1)]
        rig.chainAt = { _ in [axn(7), axn(1), axn(100)] }  // an inner span, then the judged control
        #expect((try? rig.click(fp, bundle: c.bundle).get()) != nil)
        #expect(rig.sink.events.map(\.down) == [true, false])
        let x = try #require(rig.sink.events.first?.location?.x)
        #expect(abs(x - screenPoint().x) < 0.001)
    }

    @Test(arguments: IdentityCase.all)
    func aReRenderedTwinUnderThePointClicks(_ c: IdentityCase) throws {
        let (rig, judged, fp) = CuRig.judged(c)
        rig.found = [moved(judged, dy: 2, node: 2)]  // the judged node is gone; the page made a new one
        rig.chainAt = { _ in [axn(2)] }
        #expect((try? rig.click(fp, bundle: c.bundle).get()) != nil)
    }

    @Test(arguments: IdentityCase.all)
    func aMovedElementIsClickedAtItsCurrentCentre(_ c: IdentityCase) throws {
        let (rig, judged, fp) = CuRig.judged(c)
        let now = moved(judged, dx: 18, dy: 15)
        rig.found = [now]
        let centre = InputPoint(x: now.frame!.x + 20, y: now.frame!.y + 10)
        rig.chainAt = { p in p == centre ? [axn(1)] : [axn(9)] }
        #expect((try? rig.click(fp, bundle: c.bundle).get()) != nil)
        let at = try #require(rig.sink.events.first?.location)
        #expect(abs(at.x - centre.x) < 0.001 && abs(at.y - centre.y) < 0.001)
    }

    @Test(arguments: IdentityCase.all)
    func movedTooFarIsStale(_ c: IdentityCase) throws {
        let (rig, judged, fp) = CuRig.judged(c)
        rig.found = [moved(judged, dy: 30)]
        rig.chainAt = { _ in [axn(1)] }
        rig.element = moved(judged, dy: 30, node: 9)
        rig.chainAt = { p in abs(p.y - screenPoint().y) < 1 ? [axn(9)] : [axn(1)] }
        #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale)
        #expect(rig.sink.events.isEmpty)
    }

    @Test(arguments: IdentityCase.all)
    func aDragNeverFollowsAMovedElement(_ c: IdentityCase) throws {
        let (rig, judged, fp) = CuRig.judged(c)
        rig.found = [moved(judged, dx: 18, dy: 15)]
        rig.chainAt = { p in abs(p.y - screenPoint().y) < 1 ? [axn(9)] : [axn(1)] }
        let got = rig.run(
            try rig.message(
                "left_click_drag",
                args: [
                    "point": ["x": shotPoint.x, "y": shotPoint.y],
                    "to": ["x": shotPoint.x + 50, "y": shotPoint.y],
                ],
                fingerprint: fp, bundle: c.bundle))
        #expect(got.failureValue == .stale)
        #expect(rig.sink.events.isEmpty)
    }

    /// Coordinator 2026-12-24: a move or a scroll acts on the place; only the app under it (and our own windows)
    /// are checked, never the element, so a changed element under the pointer never makes them stale.
    @Test(arguments: IdentityCase.all)
    func aMoveOrScrollNeedsNoElementIdentity(_ c: IdentityCase) throws {
        let (rig, _, fp) = CuRig.judged(c)
        let at: [String: Any] = ["x": shotPoint.x, "y": shotPoint.y]
        #expect(
            (try? rig.run(
                try rig.message("mouse_move", args: ["point": at], fingerprint: fp, bundle: c.bundle)
            ).get()) != nil)
        let scroll = rig.run(
            try rig.message(
                "scroll", args: ["point": at, "direction": "down", "amount": 1],
                fingerprint: "fp_0000000000000000",
                bundle: c.bundle))
        #expect((try? scroll.get()) != nil)
        rig.under = CuApp(pid: 7, bundleID: "com.other.app", name: nil)
        #expect(
            rig.run(
                try rig.message(
                    "scroll", args: ["point": at, "direction": "up", "amount": 1], bundle: c.bundle)
            ).failureValue == .stale)
        rig.under = CuApp(pid: CuRig.pid, bundleID: c.bundle, name: nil)
        rig.cover = .blocking
        #expect(
            rig.run(try rig.message("mouse_move", args: ["point": at], bundle: c.bundle)).failureValue
                == .busy)
    }

    /// Coordinator 2026-12-24: a Send button that became enabled once the field had text, or gained a short
    /// suffix, is still the judged control (same window, site, role, frame within 20 pt).
    @Test(arguments: IdentityCase.all)
    func aButtonThatGainedAShortSuffixWhenEnabledStillMatches(_ c: IdentityCase) throws {
        for (was, now) in [("Send", "Send message"), ("Send", "send"), ("Reply", "Reply email")] {
            let (rig, judged0, _) = CuRig.judged(c)
            var judged = judged0
            judged.label = was
            let fp = judged.fingerprint(owner: c.bundle)
            rig.shots.judged.add(fp, CuJudged.Entry(pid: CuRig.pid, owner: c.bundle, element: judged))
            var enabled = moved(judged, dy: 3, node: 2)  // re-rendered when it became enabled
            enabled.label = now
            rig.found = [enabled]
            rig.chainAt = { _ in [axn(2)] }
            #expect((try? rig.click(fp, bundle: c.bundle).get()) != nil, "\(was) → \(now)")
            var same = judged  // the same element, relabelled in place
            same.label = now
            let again = CuRig.judged(c).0
            again.shots.judged.add(fp, CuJudged.Entry(pid: CuRig.pid, owner: c.bundle, element: judged))
            again.found = [same]
            again.chainAt = { _ in [axn(1)] }
            #expect((try? again.click(fp, bundle: c.bundle).get()) != nil, "\(was) → \(now) in place")
        }
    }

    @Test(arguments: IdentityCase.all)
    func aLabelThatNowNamesAnotherActionNeverMatches(_ c: IdentityCase) throws {
        let cases = [
            ("Send", "Delete"), ("Send", "Send and delete"), ("Reply", "Reply all"), ("Send", "Sending"),
            ("Send", "Unsend"), ("Save", "Save, then close"),
            // security pass HIGH 4: money, audiences, other languages, prices, and losing a word
            ("Send", "Send $5"), ("Send", "Send 1,000 USD"), ("Send", "Send to everyone"),
            ("Send", "Send anyway"),
            ("Senden", "Senden und löschen"), ("Envoyer", "Envoyer à tous"), ("Enviar", "Enviar a todos"),
            ("Continue", "Continue to payment"), ("Continue", "Continue — $1,249"),
            ("Delete", "Delete forever"),
            ("Reply", "Reply to everyone"), ("Select", "Select — $412"), ("Send test email", "Send"),
            ("Send later", "Send"), ("Save draft", "Save"), ("Send message", "Send"),
        ]
        for (was, now) in cases {
            let (rig, judged0, _) = CuRig.judged(c)
            var judged = judged0
            judged.label = was
            let fp = judged.fingerprint(owner: c.bundle)
            rig.shots.judged.add(fp, CuJudged.Entry(pid: CuRig.pid, owner: c.bundle, element: judged))
            var other = moved(judged, node: 2)
            other.label = now
            var relabelled = judged
            relabelled.label = now
            for found in [other, relabelled] {
                rig.found = [found]
                rig.chainAt = { _ in [found.node!] }
                #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale, "\(was) → \(now)")
            }
            #expect(rig.sink.events.isEmpty)
        }
    }

    @Test(arguments: IdentityCase.all)
    func anElementThatAppearsWithinTheWaitIsClicked(_ c: IdentityCase) throws {
        let (rig, judged, fp) = CuRig.judged(c)
        rig.found = [moved(judged, node: 3)]
        rig.foundAfterMs = 200
        rig.chainAt = { _ in [axn(3)] }
        #expect((try? rig.click(fp, bundle: c.bundle).get()) != nil)
        #expect(rig.slept.reduce(0, +) >= 200)
    }

    @Test(arguments: IdentityCase.all)
    func nothingFoundWithinTheWaitIsStale(_ c: IdentityCase) throws {
        let (rig, _, fp) = CuRig.judged(c)
        #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale)
        let waited = rig.slept.filter { $0 == CuIdentity.stepMs }.reduce(0, +)
        #expect(waited >= CuIdentity.waitMs && waited <= CuIdentity.waitMs + CuIdentity.stepMs)
        #expect(rig.sink.events.isEmpty)
    }

    // MARK: security floor mutants

    @Test(arguments: IdentityCase.all)
    func anotherLabelWithTheSameRoleUnderThePointRefuses(_ c: IdentityCase) throws {
        let (rig, judged, fp) = CuRig.judged(c)
        var other = moved(judged, node: 2)
        other.label = "Delete"
        rig.found = [other]  // even if the read returned it, the check filters it
        rig.element = other
        rig.chainAt = { _ in [axn(2)] }
        #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale)
        #expect(rig.sink.events.isEmpty)
    }

    @Test(arguments: IdentityCase.all)
    func theSameElementWithANewLabelRefuses(_ c: IdentityCase) throws {
        let (rig, judged, fp) = CuRig.judged(c)
        var relabelled = judged
        relabelled.label = "Stop"  // a send arrow that became a stop button
        rig.found = [relabelled]
        rig.chainAt = { _ in [axn(1)] }
        #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale)
        #expect(rig.sink.events.isEmpty)
    }

    @Test(arguments: IdentityCase.all)
    func theSameLabelInAnotherWindowRefuses(_ c: IdentityCase) throws {
        let (rig, judged, fp) = CuRig.judged(c)
        var other = moved(judged, node: 2)
        other.window = axn(200)
        rig.found = [other]
        rig.chainAt = { _ in [axn(2)] }
        #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale)
        #expect(rig.sink.events.isEmpty)
    }

    @Test(arguments: IdentityCase.all)
    func theSameLabelOnAnotherSiteRefuses(_ c: IdentityCase) throws {
        let (rig, judged, fp) = CuRig.judged(c)
        var other = moved(judged, node: 2)
        other.site = "evil.example"
        rig.found = [other]
        rig.chainAt = { _ in [axn(2)] }
        #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale)
    }

    @Test(arguments: IdentityCase.all)
    func aDialogThatNowHoldsTheElementRefuses(_ c: IdentityCase) throws {
        let (rig, judged, fp) = CuRig.judged(c)
        var other = moved(judged, node: 2)
        other.ancestry = HitAncestryFacts(
            inWeb: nil, container: .sheet, inSearch: nil, inToolbar: nil, defaultButton: nil,
            autocomplete: nil)
        rig.found = [other]
        rig.chainAt = { _ in [axn(2)] }
        #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale)
    }

    @Test(arguments: IdentityCase.all)
    func twoSameLabelCandidatesAreAmbiguous(_ c: IdentityCase) throws {
        let (rig, judged, fp) = CuRig.judged(c)
        rig.found = [moved(judged, dy: 2, node: 2), moved(judged, dy: -2, node: 3)]
        rig.chainAt = { _ in [axn(2)] }
        #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale)
        #expect(rig.slept.filter { $0 == CuIdentity.stepMs }.isEmpty)  // refused at once, no waiting
        #expect(rig.sink.events.isEmpty)
    }

    @Test(arguments: IdentityCase.all)
    func theJudgedElementCoveredByAnotherRefuses(_ c: IdentityCase) throws {
        let (rig, judged, fp) = CuRig.judged(c)
        rig.found = [judged, moved(judged, node: 2)]  // a twin under the point never stands in for it
        rig.chainAt = { _ in [axn(2)] }
        #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale)
    }

    @Test(arguments: IdentityCase.all)
    func anUnlabelledTwinNeverStandsIn(_ c: IdentityCase) throws {
        let (rig, judged, fp) = CuRig.judged(c)
        var blank = judged
        blank.label = nil
        let fpBlank = blank.fingerprint(owner: c.bundle)
        rig.shots.judged.add(fpBlank, CuJudged.Entry(pid: CuRig.pid, owner: c.bundle, element: blank))
        rig.found = [moved(blank, node: 2)]
        rig.chainAt = { _ in [axn(2)] }
        #expect(try rig.click(fpBlank, bundle: c.bundle).failureValue == .stale)
        _ = fp
    }

    @Test func aJudgedEntryOfAnotherAppNeverMatches() throws {
        let c = IdentityCase.all[0]
        let (rig, judged, fp) = CuRig.judged(c)
        rig.found = [judged]
        rig.chainAt = { _ in [axn(1)] }
        rig.under = CuApp(pid: CuRig.pid, bundleID: "com.other.app", name: nil)
        #expect(try rig.click(fp, bundle: c.bundle).failureValue == .stale)
    }

    // MARK: security pass 2026-12-24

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
        let (ok, judged2, fp2) = CuRig.judged(c)  // text, an image and an unlabelled group pass
        ok.found = [judged2]
        ok.linkRoles[axn(7)] = "AXStaticText"
        ok.linkRoles[axn(8)] = "AXImage"
        ok.linkRoles[axn(9)] = "AXGroup"
        ok.chainAt = { _ in [axn(7), axn(8), axn(9), axn(1)] }
        #expect((try? ok.click(fp2, bundle: c.bundle).get()) != nil)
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
