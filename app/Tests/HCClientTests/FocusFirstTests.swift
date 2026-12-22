import Foundation
import HCAccess
import HCClient
import HCInput
import HCProtocol
import HCStop
import Testing

/// F060 focus-first (keystroke-typing, human 2026-12-22): a put whose target isn't focused yet focuses it with
/// one `kAXFocused` write behind the effect gate, then writes (or types) only once the focus is the target.
@Suite struct FocusFirstTests {
    /// YouTube's search box before anything clicked it: the focus is another row (the one the gate judged).
    func unfocused(role: String = "AXSearchField", ignoresAX: Bool = false) -> TypeBench {
        let bench = TypeBench("", role: role, ignoresAX: ignoresAX)
        bench.rig.fake.focus = .element(node(1), owner: ActRig.pid)
        return bench
    }

    @Test func anUnfocusedFieldIsFocusedThenWritten() throws {
        let bench = unfocused()
        let outcome = try bench.insert("cats", focusFp: TypeBench.button)
        #expect(outcome.status == .verified)
        #expect(bench.model.value == "cats" && bench.rig.sink.attempts == 0)
        #expect(bench.rig.fake.calls.filter { $0 == "setFocused" }.count == 1)
    }

    @Test func anUnfocusedFieldThatIgnoresAXIsFocusedThenTyped() throws {
        let bench = unfocused(ignoresAX: true)
        #expect(try bench.set("lofi beats", focusFp: TypeBench.button).status == .verified)
        #expect(bench.model.value == "lofi beats" && bench.typedStream == "lofi beats")
    }

    @Test func noJudgedFocusAndNoFocusAtAllStillFocusesFirst() throws {
        let bench = unfocused()
        bench.rig.fake.focus = .none
        #expect(try bench.insert("cats", focusFp: nil).status == .verified)
    }

    @Test func aFieldThatWontTakeFocusIsNoEffectAndNothingIsWritten() throws {
        let bench = unfocused()
        bench.app.takesFocus = false
        let outcome = try bench.insert("cats", focusFp: TypeBench.button)
        #expect(outcome.status == .failed && outcome.reason == .noEffect)
        #expect(bench.model.textWrites == 0 && bench.rig.sink.attempts == 0)
    }

    @Test func aFocusOtherThanTheJudgedOneIsRefused() throws {
        let bench = unfocused()
        let outcome = try bench.insert("cats", focusFp: "fp_00000000000000ff")
        #expect(outcome.status == .refused && outcome.reason == .focusChanged)
        #expect(!bench.rig.fake.calls.contains("setFocused"))
    }

    @Test func aSecureTargetOrAFocusedSecureRowIsNeverFocused() throws {
        let secure = unfocused()
        secure.rig.fake.rows?[1].secure = true
        #expect(try secure.insert("cats", focusFp: TypeBench.button).reason == .secureField)
        #expect(!secure.rig.fake.calls.contains("setFocused"))
        let focusedSecure = unfocused()
        focusedSecure.rig.fake.rows?[0].secure = true
        #expect(try focusedSecure.insert("cats", focusFp: TypeBench.button).reason == .secureField)
        #expect(!focusedSecure.rig.fake.calls.contains("setFocused"))
    }

    @Test func aNonTextTargetIsNeverFocused() throws {
        let bench = unfocused(role: "AXButton")
        #expect(try bench.insert("cats", focusFp: TypeBench.button).reason == .focusChanged)
        #expect(!bench.rig.fake.calls.contains("setFocused"))
    }

    @Test func anotherAppsFocusIsRefused() throws {
        let bench = unfocused()
        bench.rig.fake.focus = .element(node(1), owner: 999)
        #expect(try bench.insert("cats", focusFp: TypeBench.button).reason == .wrongApp)
    }

    @Test func aStopWhileFocusingWritesNothing() throws {
        let bench = unfocused()
        let latch = bench.rig.latch
        bench.rig.fake.hooks["setFocused"] = { _ = latch.trigger(reason: .doubleEsc) }
        let outcome = try bench.insert("cats", focusFp: TypeBench.button)
        #expect(outcome.status == .refused && outcome.reason == .stopped)
        #expect(bench.model.textWrites == 0 && bench.rig.sink.attempts == 0)
    }

    @Test func theUndoRestoreStillNeedsTheFocus() throws {
        let bench = unfocused()
        bench.model.replaceValue("cats")
        let args = ActArgs.replaceRange(text: "", location: 0, length: 4, expect: "cats")
        let outcome = bench.rig.answer(
            try bench.rig.act(args, target: TypeBench.target, focusFp: TypeBench.button))
        #expect(outcome.status == .refused && outcome.reason == .focusChanged)
        #expect(!bench.rig.fake.calls.contains("setFocused"))
    }
}

/// keystroke-typing security pass (MEDIUM, LOW): focus-first never takes a focus the gate didn't judge.
@Suite struct FocusFirstReviewTests {
    @Test func noJudgedFocusButAFocusNowIsTheUsersAndIsRefused() throws {
        let bench = TypeBench("", ignoresAX: false)
        bench.rig.fake.focus = .element(node(1), owner: ActRig.pid)
        #expect(try bench.insert("cats", focusFp: nil).reason == .focusChanged)
        #expect(!bench.rig.fake.calls.contains("setFocused"))
    }

    @Test func anUnwalkedFocusIsNeverMovedAway() throws {
        let bench = TypeBench("", ignoresAX: false)
        bench.rig.fake.focus = .element(node(9), owner: ActRig.pid)  // not in the walk
        #expect(try bench.insert("cats", focusFp: TypeBench.button).reason == .focusChanged)
        #expect(!bench.rig.fake.calls.contains("setFocused"))
    }
}
