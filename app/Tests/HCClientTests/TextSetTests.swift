import Foundation
import HCAccess
import HCClient
import HCProtocol
import Testing

/// chrome-typing: `set` (the planner's `put … replace`) on a focused single-line field. Live evidence: Chrome's
/// "Address and search bar" (an `AXTextField`, value, selected text and range all settable, read-only check on
/// the human's Chrome 159) got three `put … replace` lines and the client answered each `failed/unsupported`.
@Suite struct TextSetTests {
    func bench(_ text: String, caret: Int = 0, length: Int = 0, role: String = "AXTextField") -> TextBench {
        TextBench([(text, false)], caret: caret, length: length, role: role)
    }

    func run(_ bench: TextBench, _ text: String) throws -> ActExecutor.Outcome {
        bench.rig.answer(try bench.rig.act(.set(text: text), target: TextBench.target))
    }

    @Test func anEmptyAddressBarTakesTheText() throws {
        let bench = bench("")
        let outcome = try run(bench, "youtube.com")
        #expect(outcome.status == .verified && outcome.reason == nil)
        #expect(bench.model.value == "youtube.com")
        let writes = bench.model.calls.filter { $0.hasPrefix("range-set") || $0.hasPrefix("text-set") }
        #expect(writes == ["range-set(0,0)", "text-set(youtube.com)"])
        #expect(bench.rig.sink.attempts == 0)  // never keys
        #expect(outcome.actUs != nil && outcome.verifyUs != nil)
    }

    @Test func theWholeValueIsReplaced() throws {
        let bench = bench("google.com/search?q=old", caret: 3)
        let outcome = try run(bench, "youtube.com")
        #expect(outcome.status == .verified)
        #expect(bench.model.value == "youtube.com")
        #expect(bench.model.rangeWrites == ["range-set(0,23)"])
        bench.noRetries()
    }

    @Test func anInlineCompletionSelectedAfterTheTextIsVerified() throws {
        let bench = bench("")
        bench.model.after["text-set"] = { [model = bench.model] in
            model.type("/feed")
            model.select(11, 5)
        }
        let outcome = try run(bench, "youtube.com")
        #expect(outcome.status == .verified)
        #expect(bench.model.value == "youtube.com/feed")
    }

    @Test func extraTextThatIsNotTheSelectionIsAMismatch() throws {
        let bench = bench("")
        bench.model.appendsExtra = "/feed"  // the caret lands after it: nothing is selected
        let outcome = try run(bench, "youtube.com")
        #expect(outcome.status == .failed && outcome.reason == .mismatch)
    }

    /// F184 (keystroke-typing): a lying write is typed instead; this fake app ignores the keys too, so the one
    /// typed chunk's probe fails and the answer is "may have acted".
    @Test func aLyingWriteIsTypedInstead() throws {
        let bench = bench("old")
        bench.model.lyingText = true
        let outcome = try run(bench, "youtube.com")
        #expect(outcome.status == .unverifiable && outcome.reason == nil)
        #expect(bench.rig.sink.attempts == 2 && bench.rig.ledger.held.isEmpty)
    }

    @Test func anIgnoredRangeWriteWritesNoText() throws {
        let bench = bench("old", caret: 3)
        bench.model.ignoresRange = true
        let outcome = try run(bench, "youtube.com")
        #expect(outcome.status == .failed && outcome.reason == .noEffect)
        #expect(bench.model.textWrites == 0 && bench.model.value == "old")
    }

    @Test(arguments: ["AXTextArea", "AXButton"])
    func aMultiLineFieldWithTextOrANonTextRoleIsRefused(_ role: String) throws {
        let bench = bench("old", role: role)
        let outcome = try run(bench, "youtube.com")
        #expect(outcome.status == .failed && outcome.reason == .unsupported)
        #expect(bench.model.textWrites == 0 && bench.model.rangeWrites.isEmpty)
    }

    @Test func aTokenFieldIsNeverReplaced() throws {
        let bench = bench("\u{FFFC}\u{FFFC}")  // two recipients in a To field
        let outcome = try run(bench, "someone@example.com")
        #expect(outcome.status == .failed && outcome.reason == .unsupported)
        #expect(bench.model.textWrites == 0 && bench.model.rangeWrites.isEmpty)
    }

    @Test func anEmptyNewNoteTakesTheTextLinesAndAll() throws {
        let bench = bench("", role: "AXTextArea")
        let outcome = try run(bench, "Shopping\nbuy eggs and milk")
        #expect(outcome.status == .verified)
        #expect(bench.model.value == "Shopping\nbuy eggs and milk")
    }

    @Test(arguments: ["", "a\nb", "a\u{2028}b"])
    func noEmptyTextAndNoLineBreak(_ text: String) throws {
        let bench = bench("old")
        let outcome = try run(bench, text)
        #expect(outcome.status == .failed && outcome.reason == .unsupported)
        #expect(bench.model.textWrites == 0 && bench.model.rangeWrites.isEmpty)
    }

    @Test func theFieldMustBeTheJudgedFocus() throws {
        let bench = bench("old")
        bench.rig.fake.focus = .element(node(1), owner: ActRig.pid)  // the focus is another row
        let outcome = try run(bench, "youtube.com")
        #expect(outcome.status == .refused && outcome.reason == .focusChanged)
        #expect(bench.model.textWrites == 0 && bench.model.rangeWrites.isEmpty)
    }

    @Test func aFieldEditedBetweenTheRangeAndTheTextIsStale() throws {
        let bench = bench("old")
        bench.model.after["range-set"] = { [model = bench.model] in model.replaceValue("user typed") }
        let outcome = try run(bench, "youtube.com")
        #expect(outcome.status == .failed && outcome.reason == .stale)
        #expect(bench.model.textWrites == 0 && bench.model.value == "user typed")
    }
}
