import Foundation
import HCAccess
import HCClient
import HCProtocol
import Testing

/// F063 (docs/sprints/F063.md § 2, Rev 2 V7–V10, V14): `replace_range`, the undo's restore. It writes only if
/// the field's text at the range is exactly `expect` (UTF-16 units), then reads back byte-exact.
extension TextBench {
    func restore(_ text: String, _ location: Int, _ length: Int, expect: String) throws -> ActExecutor.Outcome
    {
        rig.answer(
            try rig.act(
                .replaceRange(text: text, location: location, length: length, expect: expect),
                target: Self.target))
    }

    var noWrites: Bool { model.rangeWrites.isEmpty && model.textWrites == 0 }
}

@Suite struct TextRestoreTests {
    // MARK: S1 the undo of an insert

    @Test func theTypedTextIsRemovedAndVerified() throws {
        let bench = TextBench([("Title\n", true), ("body more", false)], caret: 15)
        let outcome = try bench.restore("", 10, 5, expect: " more")
        #expect(outcome.status == .verified && outcome.reason == nil && outcome.range == nil)
        #expect(bench.model.value == "Title\nbody")
        #expect(bench.model.boldText == "Title\n")
        #expect(bench.model.textWrites == 1 && bench.model.rangeWrites.first == "range-set(10,5)")
        #expect(outcome.actUs != nil && bench.rig.sink.attempts == 0)
    }

    // MARK: S2 the expect check: no write at all

    @Test(arguments: [" mOre", "xmore", " mor!"])
    func aDifferentTextAtTheRangeIsRefusedStale(_ found: String) throws {
        let bench = TextBench("body" + found, caret: 0)
        let outcome = try bench.restore("", 4, 5, expect: " more")
        #expect(outcome.status == .refused && outcome.reason == .stale)
        #expect(bench.noWrites && outcome.actUs == nil && bench.model.value == "body" + found)
    }

    @Test func canonicallyEquivalentTextIsNotTheSame() throws {
        let bench = TextBench("abe\u{301}", caret: 0)  // e + combining acute: 2 units
        let outcome = try bench.restore("", 2, 1, expect: "é")
        #expect(outcome.status == .refused && outcome.reason == .stale && bench.noWrites)
        let pair = TextBench("ab\u{e9}x", caret: 0)
        let precomposed = try pair.restore("", 2, 2, expect: "e\u{301}")
        #expect(precomposed.status == .refused && precomposed.reason == .stale && pair.noWrites)
    }

    /// Evaluator MEDIUM 2 (M2): same UTF-16 length, canonically equivalent, so Swift `==` calls them equal;
    /// only the byte compare refuses. U+212B ANGSTROM SIGN vs U+00C5; reordered combining marks.
    @Test(
        arguments: [
            ("x\u{00C5}", "\u{212B}"),
            ("xa\u{0323}\u{0301}", "a\u{0301}\u{0323}"),
        ] as [(String, String)])
    func sameLengthCanonicalEquivalentsAreRefused(_ field: String, _ expect: String) throws {
        #expect(String(field.dropFirst()) == expect)  // what a `==` compare would wrongly accept
        #expect(Array(field.dropFirst().utf16).count == Array(expect.utf16).count)
        let bench = TextBench(field, caret: 0)
        let outcome = try bench.restore("", 1, Array(expect.utf16).count, expect: expect)
        #expect(outcome.status == .refused && outcome.reason == .stale && bench.noWrites)
    }

    /// Evaluator MEDIUM 4: Secure Event Input turning on between the range write and the text write refuses
    /// before any text is written (the effect gate's own check), (the selection restore is then skipped).
    @Test func secureInputMidRestoreRefusesBeforeTheTextWrite() throws {
        let bench = TextBench("body more", caret: 2)
        bench.model.after["range-set"] = {
            bench.rig.fake.lock.withLock { bench.rig.fake.secureInput = true }
        }
        let outcome = try bench.restore("", 4, 5, expect: " more")
        #expect(outcome.status == .refused && outcome.reason == .secureField)
        #expect(bench.model.textWrites == 0 && bench.model.value == "body more" && outcome.actUs == nil)
    }

    /// Evaluator LOW: the app took another range than asked; the user's selection is put back.
    @Test func aRangeReReadMismatchPutsTheSelectionBack() throws {
        let bench = TextBench("body more", caret: 1, length: 1)
        bench.model.after["range-set"] = {  // once: the app takes (2, 1) instead of the asked range
            bench.model.after["range-set"] = nil
            bench.model.select(2, 1)
        }
        let outcome = try bench.restore("", 4, 5, expect: " more")
        #expect(outcome.status == .failed && outcome.reason == .noEffect && bench.model.textWrites == 0)
        #expect(bench.model.selection.location == 1 && bench.model.selection.length == 1)
    }

    // MARK: S3 a change between the reads

    @Test func aValueChangedAfterTheRangeWriteIsStaleWithNoTextWrite() throws {
        let bench = TextBench("body more", caret: 9)
        bench.model.after["range-set"] = { bench.model.replaceValue("body morex") }
        let outcome = try bench.restore("", 4, 5, expect: " more")
        #expect(outcome.status == .failed && outcome.reason == .stale)
        #expect(bench.model.textWrites == 0 && outcome.actUs == nil)
    }

    // MARK: S4 / S10 refusals with no write at all

    @Test(
        arguments: [
            (4, 6, " more"),  // past the end
            (-1, 5, " more"),  // negative location
            (4, -1, " more"),  // negative length
            (4, 0, ""),  // empty range
            (4, 4, " more"),  // expect's count ≠ length
            (Int(Int32.max), 5, " more"),  // overflow-safe bound
        ] as [(Int, Int, String)])
    func badRangesAreUnsupported(_ location: Int, _ length: Int, _ expect: String) throws {
        let bench = TextBench("body more", caret: 9)
        let outcome = try bench.restore("", location, length, expect: expect)
        #expect(outcome.status == .failed && outcome.reason == .unsupported)
        #expect(bench.noWrites && outcome.actUs == nil)
    }

    @Test func aSurrogateSplitAtEitherEndIsUnsupported() throws {
        let bench = TextBench("a😀b", caret: 0)
        let start = try bench.restore(
            "", 2, 2, expect: String(decoding: Array("😀b".utf16)[1...2], as: UTF16.self))
        #expect(start.status == .failed && bench.noWrites)
        let end = try bench.restore(
            "", 0, 2, expect: String(decoding: Array("a😀".utf16)[0...1], as: UTF16.self))
        #expect(end.status != .verified && bench.noWrites)  // no String can hold the lone half: never a write
    }

    @Test func aNonTextRoleIsUnsupported() throws {
        let bench = TextBench("body more", caret: 9, role: "AXButton")
        let outcome = try bench.restore("", 4, 5, expect: " more")
        #expect(outcome.status != .verified && bench.noWrites)
    }

    @Test func aLineBreakIntoASingleLineFieldIsUnsupported() throws {
        let bench = TextBench("body more", caret: 9, role: "AXTextField")
        let outcome = try bench.restore("a\nb", 4, 5, expect: " more")
        #expect(outcome.status == .failed && outcome.reason == .unsupported && bench.noWrites)
    }

    // MARK: S5 the effect gate

    @Test func aStopBeforeTheTextWriteRefusesAndPutsTheSelectionBack() throws {
        let bench = TextBench("body more", caret: 2)
        bench.model.after["range-set"] = { _ = bench.rig.latch.trigger(reason: .manual) }
        let outcome = try bench.restore("", 4, 5, expect: " more")
        #expect(outcome.status == .refused && bench.model.textWrites == 0 && outcome.actUs == nil)
        #expect(bench.model.value == "body more")
    }

    // MARK: S6 read-back verdicts (V7: act_us iff the text write was attempted)

    @Test func aLyingWriteIsNoEffectWithAnActTime() throws {
        let bench = TextBench("body more", caret: 9)
        bench.model.lyingText = true
        let outcome = try bench.restore("", 4, 5, expect: " more")
        #expect(outcome.status == .failed && outcome.reason == .noEffect && outcome.actUs != nil)
    }

    @Test func aWrongReadBackIsMismatch() throws {
        let bench = TextBench("body more", caret: 9)
        bench.model.appendsExtra = "!"
        let outcome = try bench.restore("", 4, 5, expect: " more")
        #expect(outcome.status == .failed && outcome.reason == .mismatch && outcome.actUs != nil)
    }

    @Test func aTimedOutWriteThatChangedNothingIsUnverifiable() throws {
        let bench = TextBench("body more", caret: 9)
        bench.model.textResult = .timedOut
        let outcome = try bench.restore("", 4, 5, expect: " more")
        #expect(outcome.status == .unverifiable && outcome.actUs != nil)
    }

    @Test func aRangeWriteTimeoutHasNoActTime() throws {
        let bench = TextBench("body more", caret: 9)
        bench.model.rangeResult = .timedOut
        let outcome = try bench.restore("", 4, 5, expect: " more")
        #expect(outcome.status == .failed && outcome.reason == .timeout && outcome.actUs == nil)
    }

    // MARK: S11 the user's selection (Rev 2 V10)

    @Test(
        arguments: [
            (1, 2, 1, 2),  // before the span: unchanged
            (12, 0, 7, 0),  // after the span: shifted by −5
            (6, 2, 4, 0),  // overlapping: a caret at the restore point
        ] as [(Int, Int, Int, Int)])
    func theSelectionIsPutBackShifted(_ loc: Int, _ len: Int, _ wantLoc: Int, _ wantLen: Int) throws {
        let bench = TextBench("body more tail", caret: loc, length: len)
        #expect(try bench.restore("", 4, 5, expect: " more").status == .verified)
        #expect(bench.model.selection.location == wantLoc && bench.model.selection.length == wantLen)
    }

    @Test func aFailureAfterTheRangeWritePutsTheOriginalSelectionBack() throws {
        let bench = TextBench("body more", caret: 1, length: 2)
        bench.model.lyingText = true
        _ = try bench.restore("", 4, 5, expect: " more")
        #expect(bench.model.selection.location == 1 && bench.model.selection.length == 2)
    }

    @Test func aMovedCaretSkipsTheRestore() throws {
        let bench = TextBench("body more", caret: 1)
        bench.model.after["text-set"] = { bench.model.select(0, 0) }
        #expect(try bench.restore("", 4, 5, expect: " more").status == .verified)
        #expect(bench.model.selection.location == 0)
        #expect(bench.model.rangeWrites.count == 1)
    }

    @Test func aStopBeforeTheRestoreSkipsIt() throws {
        let bench = TextBench("body more", caret: 1)
        bench.model.after["text-set"] = { _ = bench.rig.latch.trigger(reason: .manual) }
        let outcome = try bench.restore("", 4, 5, expect: " more")
        #expect(outcome.status == .verified || outcome.status == .unverifiable)
        #expect(bench.model.rangeWrites.count == 1)
    }

    // MARK: S7 ladder: the judged focus must be the target

    @Test func aFocusElsewhereIsRefusedBeforeAnyWrite() throws {
        let bench = TextBench("body more", caret: 9)
        let message = try bench.rig.act(
            .replaceRange(text: "", location: 4, length: 5, expect: " more"), target: TextBench.target,
            focusFp: "fp_000000000000000a")
        let outcome = bench.rig.answer(message)
        #expect(outcome.status == .refused && outcome.reason == .focusChanged && bench.noWrites)
    }

    // MARK: S12 descriptions never carry text (Rev 2 V14)

    @Test func argsDescriptionsAreRedacted() {
        let canary = "f063-restore-canary"
        for args in [
            ActArgs.replaceRange(text: canary, location: 1, length: 2, expect: canary),
            ActArgs.insert(text: canary, at: .end),
        ] {
            var dumped = ""
            dump(args, to: &dumped)
            for shown in [String(describing: args), String(reflecting: args), dumped] {
                #expect(!shown.contains(canary))
            }
        }
        #expect(
            String(describing: ActArgs.replaceRange(text: "", location: 12, length: 4, expect: "abcd"))
                == "replace_range(text: 0 chars, location: 12, length: 4, expect: 4 chars)")
    }

    @Test func textRestoreNeverNotesTextAndComparesBytes() throws {
        let files = try SwiftSource.files(under: ActGuardrailTests.sources)
        let source = try #require(files.first { $0.path == "HCClient/TextRestore.swift" }).text
        #expect(TextInsertGuardrailTests.bannedTokens.filter { SwiftSource.code(source).contains($0) } == [])
        #expect(source.contains("UTF16Bytes.same("))
        for line in source.split(separator: "\n") where line.contains("note(") {
            #expect(!line.contains("text") || line.contains("restore.skipped"))
            #expect(!line.contains("expect") && !line.contains("args"))
        }
        #expect(!source.contains("onPlan"))
        #expect(!source.contains("setValue"))
    }
}
