import Foundation
import HCAccess
import HCAccessTestSupport
import HCClient
import HCProtocol
import Testing

/// web-act (live 2026-12-22: "tap Address and search bar" failed `unsupported`): a tap on a text field takes
/// keyboard focus with FocusFirst's one `kAXFocused` write, behind the effect gate; verified only when the
/// app's focus is then the target. Never on a secure field; nothing else is written or posted.
@Suite(.serialized) struct FocusTapTests {
    func bench(role: String = "AXTextField", takes: Bool = true) -> PressBench {
        let bench = PressBench(PressScene(role: role))
        let fake = bench.rig.fake
        fake.focus = .none
        var edit = fake.defaultEdit
        edit.setFocused = { (target: AXNode) -> ActEdit.Write in
            fake.read("setFocused") {
                if takes { fake.focus = .element(target, owner: ActRig.pid) }
                return .written
            }
        }
        fake.editOverride = edit
        return bench
    }

    @Test(arguments: ["AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"])
    func aTapOnATextFieldFocusesIt(_ role: String) throws {
        let bench = bench(role: role)
        let outcome = try bench.press()
        #expect(outcome.status == .verified, "\(role): \(outcome.label)")
        #expect(bench.rig.fake.calls.filter { $0 == "setFocused" }.count == 1)
        #expect(bench.backend.presses.isEmpty && bench.rig.sink.attempts == 0)
    }

    @Test func aFieldThatWontTakeFocusIsNoEffect() throws {
        let outcome = try bench(takes: false).press()
        #expect(outcome.status == .failed && outcome.reason == .noEffect)
    }

    @Test func anAlreadyFocusedFieldIsVerifiedWithNoWrite() throws {
        let bench = bench()
        bench.rig.fake.focus = .element(bench.backend.node(bench.scene.target), owner: ActRig.pid)
        #expect(try bench.press().status == .verified)
        #expect(!bench.rig.fake.calls.contains("setFocused"))
    }

    @Test func aSecureFieldIsNeverFocused() throws {
        let bench = bench()
        bench.backend.update(bench.scene.target) { $0.subrole = "AXSecureTextField" }
        let outcome = try bench.press()
        #expect(outcome.status != .verified)
        #expect(!bench.rig.fake.calls.contains("setFocused"))
    }

    @Test func aDisabledFieldIsUnsupported() throws {
        let bench = bench()
        bench.backend.update(bench.scene.target) { $0.enabled = false }
        let outcome = try bench.press()
        #expect(outcome.status == .failed && outcome.reason == .unsupported)
        #expect(!bench.rig.fake.calls.contains("setFocused"))
    }
}
