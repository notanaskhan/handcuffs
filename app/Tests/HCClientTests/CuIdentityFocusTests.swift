import Foundation
import HCAccess
import HCInput
import HCProtocol
import Testing

@testable import HCClient

/// click-identity (ADR 0082): typing, pasting and keys find the judged focus by identity (frame ignored).
struct CuIdentityFocusTests {
    static func rig(_ c: IdentityCase) -> (CuRig, CuElement, String) {
        let rig = CuRig()
        let app = CuApp(pid: CuRig.pid, bundleID: c.bundle, name: nil)
        rig.front = app
        rig.under = app
        let field = CuElement(
            role: "AXTextArea", subrole: nil, label: "Write a message", inWeb: c.site != nil,
            frame: AXRect(x: 100, y: 600, width: 500, height: 40), site: c.site, node: axn(1),
            window: axn(100), parent: axn(50))
        let fp = field.fingerprint(owner: c.bundle)
        rig.shots.judged.add(fp, CuJudged.Entry(pid: CuRig.pid, owner: c.bundle, element: field))
        rig.focusSet = true
        return (rig, field, fp)
    }

    func type(_ rig: CuRig, _ fp: String, _ c: IdentityCase, member: String = "type", text: String = "hello")
        throws -> Result<Void, InputReason>
    {
        rig.run(try rig.message(member, args: ["text": text], fingerprint: fp, bundle: c.bundle))
    }

    @Test(arguments: IdentityCase.all)
    func aGrownFieldIsStillTheJudgedFocus(_ c: IdentityCase) throws {
        let (rig, field, fp) = Self.rig(c)
        rig.focus = moved(field, dy: -40)  // the box grew upwards as text arrived
        rig.focus?.frame?.height = 80
        #expect((try? type(rig, fp, c).get()) != nil)
        #expect(rig.pasted == ["hello"])
    }

    @Test(arguments: IdentityCase.all)
    func aReRenderedFieldWithTheSameLabelTakesText(_ c: IdentityCase) throws {
        let (rig, field, fp) = Self.rig(c)
        rig.focus = moved(field, dy: 3, node: 2)
        #expect((try? type(rig, fp, c).get()) != nil)
    }

    /// Security pass HIGH 3: keys need the very element; a field of another pane (another parent) never takes
    /// text.
    @Test(arguments: IdentityCase.all)
    func keysNeedTheSameElementAndAnotherPaneRefuses(_ c: IdentityCase) throws {
        let (rig, field, fp) = Self.rig(c)
        rig.focus = moved(field, dy: 3, node: 2)
        #expect(try type(rig, fp, c, member: "key", text: "cmd+l").failureValue == .stale)
        rig.focus = moved(field, dy: 300)
        #expect((try? type(rig, fp, c, member: "key", text: "cmd+l").get()) != nil)
        var paneB = moved(field, node: 2)
        paneB.parent = axn(51)
        rig.focus = paneB
        #expect(try type(rig, fp, c).failureValue == .stale)
    }

    @Test(arguments: IdentityCase.all)
    func aFocusThatArrivesWithinTheWaitIsTypedInto(_ c: IdentityCase) throws {
        let (rig, field, fp) = Self.rig(c)
        rig.focus = nil
        rig.lateFocus = moved(field, dy: 2)
        rig.focusAfterMs = 150
        // judged with a focus, read now without one: the focus is waited for
        rig.focus = CuElement(role: "AXWebArea", subrole: nil, label: nil, inWeb: true, frame: nil)
        #expect((try? type(rig, fp, c).get()) != nil)
    }

    // MARK: security floor mutants

    @Test(arguments: IdentityCase.all)
    func anotherFieldWithTheSameRoleRefuses(_ c: IdentityCase) throws {
        let (rig, field, fp) = Self.rig(c)
        var other = moved(field, node: 2)
        other.label = "Search"
        rig.focus = other
        #expect(try type(rig, fp, c).failureValue == .stale)
        #expect(rig.pasted.isEmpty && rig.sink.events.isEmpty)
    }

    @Test(arguments: IdentityCase.all)
    func theSameLabelInAnotherWindowRefuses(_ c: IdentityCase) throws {
        let (rig, field, fp) = Self.rig(c)
        var other = moved(field, node: 2)
        other.window = axn(200)
        rig.focus = other
        #expect(try type(rig, fp, c).failureValue == .stale)
    }

    @Test(arguments: IdentityCase.all)
    func theSameLabelOnAnotherSiteRefuses(_ c: IdentityCase) throws {
        let (rig, field, fp) = Self.rig(c)
        var other = moved(field, node: 2)
        other.site = "evil.example"
        rig.focus = other
        #expect(try type(rig, fp, c).failureValue == .stale)
        var same = field
        same.site = "evil.example"  // even the same element: its page changed under it
        rig.focus = same
        #expect(try type(rig, fp, c).failureValue == .stale)
    }

    @Test(arguments: IdentityCase.all)
    func anUnlabelledFieldMustBeTheSameElement(_ c: IdentityCase) throws {
        let (rig, field, _) = Self.rig(c)
        var blank = field
        blank.label = nil
        let fp = blank.fingerprint(owner: c.bundle)
        rig.shots.judged.add(fp, CuJudged.Entry(pid: CuRig.pid, owner: c.bundle, element: blank))
        rig.focus = moved(blank, dy: 5, node: 2)
        #expect(try type(rig, fp, c).failureValue == .stale)
        rig.focus = moved(blank, dy: 5)
        #expect((try? type(rig, fp, c).get()) != nil)
    }

    @Test(arguments: IdentityCase.all)
    func aSecureFocusStillRefuses(_ c: IdentityCase) throws {
        let (rig, field, fp) = Self.rig(c)
        var secure = field
        secure.role = "AXSecureTextField"
        rig.focus = secure
        #expect(try type(rig, fp, c).failureValue == .secureField)
    }
}
