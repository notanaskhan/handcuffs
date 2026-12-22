import Foundation
import HCAccess
import HCClient
import HCProtocol
import Testing

/// F062 (docs/sprints/F062.md § 2, Rev 2 R6/R10): after a byte-exact read-back the client reads the caret once
/// and reports the inserted range only when the caret sits right after the insert. Never for any other
/// outcome, never past Int32, never on a non-insert reply. `InsertPlan` never shows its text.
@Suite struct TextInsertRangeTests {
    /// The calls after the text write, up to (not including) the restore's own range write.
    static func afterWrite(_ calls: [String]) -> [String] {
        guard let text = calls.firstIndex(where: { $0.hasPrefix("text-set") }) else { return [] }
        return Array(calls[(text + 1)...])
    }

    // MARK: T19: verified -> the proven range

    @Test(
        arguments: [
            (InsertPosition.end, 4, " more", 10),  // caret elsewhere: the restore runs after the range read
            (.start, 4, "Note: ", 0),
            (.selection, 4, "xy", 4),
        ] as [(InsertPosition, Int, String, Int)])
    func verifiedInsertsReportTheirRange(_ at: InsertPosition, _ caret: Int, _ text: String, _ location: Int)
        throws
    {
        let bench = TextBench([("Title\n", true), ("body", false)], caret: caret)
        let outcome = try bench.run(text, at)
        #expect(outcome.status == .verified)
        #expect(outcome.range == InsertedRange(location: location, length: text.utf16.count))
        let after = Self.afterWrite(bench.model.calls)
        // The order: the read-back value, then our one caret read, then (end/start) the restore's reads.
        #expect(after.first == "value" && after.dropFirst().first == "range-get")  // M16
        if at != .selection {
            let restore = try #require(after.firstIndex { $0.hasPrefix("range-set") })
            #expect(restore > 1)
        }
    }

    @Test func aSurrogatePairCountsTwoUnits() throws {
        let bench = TextBench("ab", caret: 2)
        let outcome = try bench.run("m\u{E1}s \u{1F600}", .end)
        #expect(outcome.status == .verified && outcome.range == InsertedRange(location: 2, length: 6))
    }

    // MARK: T20: verified, but where can't be proven -> nil, still verified

    @Test(
        arguments: [
            ("caret elsewhere", { @Sendable (m: FakeTextModel) in m.select(0, 0) }),
            ("selection", { @Sendable (m: FakeTextModel) in m.select(3, 1) }),
            ("caret unreadable", { @Sendable (m: FakeTextModel) in m.update { $0.rangeReadable = false } }),
        ] as [(String, @Sendable (FakeTextModel) -> Void)])
    func anUnprovenCaretGivesNoRange(_ name: String, _ change: @escaping @Sendable (FakeTextModel) -> Void)
        throws
    {
        let bench = TextBench("ab", caret: 2)
        let model = bench.model
        model.after["text-set"] = { change(model) }
        let outcome = try bench.run("cd", .end)
        #expect(outcome.status == .verified, "\(name)")
        #expect(outcome.range == nil, "\(name)")  // M14
    }

    // MARK: T21: never for any other outcome

    @Test func aMismatchGivesNoRange() throws {
        let bench = TextBench("ab", caret: 2, role: "AXTextField")
        bench.model.appendsExtra = "!"
        let outcome = try bench.run("cd", .end)
        #expect(outcome.reason == .mismatch && outcome.range == nil)  // M15
    }

    @Test func aReplacedUserSelectionIsAMismatchWithNoRange() throws {
        // The user selected "a" between the re-read and the write: the write replaced it.
        let bench = TextBench("ab", caret: 2)
        let model = bench.model
        let reads = Box(0)
        model.after["value"] = {
            reads.update { $0 += 1 }
            if reads.get == 2 { model.select(0, 1) }  // right after the re-read's value read
        }
        let outcome = try bench.run("cd", .end)
        #expect(outcome.status == .failed && outcome.reason == .mismatch && outcome.range == nil)
    }

    @Test func anUnreadableReadBackGivesNoRange() throws {
        let bench = TextBench("ab", caret: 2)
        let model = bench.model
        model.after["text-set"] = { model.update { $0.valueReadable = false } }
        let outcome = try bench.run("cd", .end)
        #expect(outcome.status == .unverifiable && outcome.range == nil)
    }

    // MARK: T37: act_us is set on a failed insert iff the text write was attempted (Rev 2 R6)

    @Test func actUsMarksAnAttemptedTextWrite() throws {
        func run(_ role: String = "AXTextArea", _ text: String = "cd", _ setup: (FakeTextModel) -> Void)
            throws
            -> ActExecutor.Outcome
        {
            let bench = TextBench("ab", caret: 2, role: role)
            setup(bench.model)
            let outcome = try bench.run(text, .end)
            #expect(outcome.range == nil)
            return outcome
        }
        let unsupported = try run("AXTextField", "c\nd") { _ in }  // a line break into a single-line field
        #expect(unsupported.reason == .unsupported && unsupported.actUs == nil)
        let stale = try run { m in m.after["range-set"] = { m.replaceValue("zz") } }
        #expect(stale.reason == .stale && stale.actUs == nil)
        let rereadNoEffect = try run { m in
            m.ignoresRange = true
            m.select(0, 0)
        }
        #expect(rereadNoEffect.reason == .noEffect && rereadNoEffect.actUs == nil)
        let rangeError = try run { $0.rangeResult = .failed }
        #expect(rangeError.reason == .axError && rangeError.actUs == nil)
        let rangeTimeout = try run { $0.rangeResult = .timedOut }
        #expect(rangeTimeout.reason == .timeout && rangeTimeout.actUs == nil)
        // F184 (keystroke-typing): an ignored write is typed instead; this fake app ignores the keys too.
        let readBackNoEffect = try run { $0.lyingText = true }
        #expect(readBackNoEffect.status == .unverifiable && readBackNoEffect.actUs != nil)
        let readBackError = try run { $0.textResult = .failed }
        #expect(readBackError.status == .unverifiable && readBackError.actUs != nil)
        let mismatch = try run { $0.appendsExtra = "!" }
        #expect(mismatch.reason == .mismatch && mismatch.actUs != nil)
    }

    // MARK: T40: the Int32 bound (Rev 2 R10)

    @Test func theRangeNeverPassesInt32() {
        let max = Int(Int32.max)
        #expect(
            ActExecutor.provenRange(location: 5, count: 2, caret: (7, 0))
                == InsertedRange(location: 5, length: 2))
        #expect(ActExecutor.provenRange(location: max - 2, count: 2, caret: (max, 0)) != nil)
        #expect(ActExecutor.provenRange(location: max - 1, count: 2, caret: (max + 1, 0)) == nil)  // M28
        #expect(ActExecutor.provenRange(location: 5, count: 2, caret: (6, 0)) == nil)
        #expect(ActExecutor.provenRange(location: 5, count: 2, caret: (7, 1)) == nil)
        #expect(ActExecutor.provenRange(location: 5, count: 2, caret: nil) == nil)
    }

    // MARK: T41: only an insert reply carries a range on the wire

    @Test func onlyAnInsertReplyCarriesTheRange() throws {
        let bench = TextBench("ab", caret: 2)
        let insert = try bench.message("cd", .end)
        let withRange = ActExecutor.Outcome(
            status: .verified, reason: nil, actUs: 1, verifyUs: 1,
            range: InsertedRange(location: 2, length: 2))
        let insertReply = ActPath.reply(insert, bench.rig.body(insert), withRange, tsNs: 1)
        guard case .actResult(let insertResult) = insertReply.body else { throw LiveRigError.noAct }
        #expect(insertResult.range == InsertedRange(location: 2, length: 2))
        #expect(try insertReply.encodeCanonical().count > 0)
        let press = try bench.rig.act(.press, target: TextBench.target)
        let pressReply = ActPath.reply(press, bench.rig.body(press), withRange, tsNs: 1)
        guard case .actResult(let pressResult) = pressReply.body else { throw LiveRigError.noAct }
        #expect(pressResult.range == nil)
        let failed = ActExecutor.Outcome(
            status: .failed, reason: .mismatch, actUs: 1, verifyUs: 1,
            range: InsertedRange(location: 2, length: 2))
        let failedReply = ActPath.reply(insert, bench.rig.body(insert), failed, tsNs: 1)
        guard case .actResult(let failedResult) = failedReply.body else { throw LiveRigError.noAct }
        #expect(failedResult.range == nil)  // never on anything but verified
    }

    // MARK: T22: InsertPlan never shows its text (I8)

    @Test func anInsertPlanNeverShowsItsText() throws {
        let canary = "swift-plan-canary-7f3a"
        let bench = TextBench("ab", caret: 2)
        let seen = Box<[InsertPlan]>([])
        bench.rig.onPlan = { plan in seen.update { $0.append(plan) } }
        #expect(try bench.run(canary, .end).status == .verified)
        let plan = try #require(seen.get.first)
        #expect(plan.newText == canary)  // the value is there for F062's seam, only never shown
        var dumped = ""
        dump(plan, to: &dumped)
        let shown = ["\(plan)", String(describing: plan), String(reflecting: plan), dumped]
        for text in shown {
            #expect(!text.contains(canary) && !text.contains("newText") && !text.contains("oldText"))
            #expect(text.contains(plan.actionID))
        }
        let labels = Mirror(reflecting: plan).children.compactMap(\.label)
        #expect(!labels.contains("newText") && !labels.contains("oldText"))  // M17
    }
}
