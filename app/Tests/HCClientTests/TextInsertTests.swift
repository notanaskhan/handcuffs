import Foundation
import HCAccess
import HCClient
import HCProtocol
import Testing

/// F058: an `ActRig` whose target (node 3, fingerprint `…0c`, focused) is a `FakeTextModel` element.
final class TextBench: @unchecked Sendable {
    static let target = "fp_000000000000000c"
    let rig = ActRig()
    let model: FakeTextModel

    init(
        _ runs: [(String, Bool)], caret: Int, length: Int = 0, role: String = "AXTextArea",
        secure: Bool = false
    ) {
        model = FakeTextModel(runs, caret: caret, length: length)
        rig.fake.rows = [
            ActWorld.WalkedRow(
                node: node(1), fingerprint: "fp_000000000000000a", role: "AXButton", secure: false),
            ActWorld.WalkedRow(node: node(3), fingerprint: Self.target, role: role, secure: secure),
        ]
        rig.fake.editOverride = model.edit
    }

    convenience init(_ text: String, caret: Int, length: Int = 0, role: String = "AXTextArea") {
        self.init([(text, false)], caret: caret, length: length, role: role)
    }

    func message(_ text: String, _ at: InsertPosition) throws -> HCMessage {
        try rig.act(.insert(text: text, at: at), target: Self.target)
    }

    func run(_ text: String, _ at: InsertPosition) throws -> ActExecutor.Outcome {
        rig.answer(try message(text, at))
    }

    /// R7: at most one text write, and no range write after a failure (or before the text write's end).
    func noRetries() {
        let calls = model.calls
        #expect(model.textWrites <= 1)
        if let text = calls.firstIndex(where: { $0.hasPrefix("text-set") }) {
            #expect(calls[..<text].filter { $0.hasPrefix("range-set") }.count == 1)
        } else {
            #expect(model.rangeWrites.count <= 1)
        }
    }

    /// R7 after a failed outcome: nothing written after the failing call.
    func noRangeWriteAfterText() -> Bool {
        let calls = model.calls
        guard let text = calls.firstIndex(where: { $0.hasPrefix("text-set") }) else { return true }
        return !calls[(text + 1)...].contains { $0.hasPrefix("range-set") }
    }
}

@Suite struct TextInsertTests {
    // MARK: test steps 1 and 2

    /// Test step 1 (T1): rich text, insert at end; the bold run is untouched and the call order is fixed.
    @Test func insertAtEndKeepsTheBoldRun() throws {
        let bench = TextBench([("Title\n", true), ("body", false)], caret: 2)
        let outcome = try bench.run(" more", .end)
        #expect(outcome.status == .verified && outcome.reason == nil)
        #expect(bench.model.value == "Title\nbody more")
        #expect(bench.model.boldFlags(of: "Title\n") == Array(repeating: true, count: 6))
        #expect(bench.model.boldFlags(of: " more") == Array(repeating: false, count: 5))
        #expect(bench.model.boldText == "Title\n")
        let calls = bench.model.calls.filter { $0.hasPrefix("range-set") || $0.hasPrefix("text-set") }
        // M1/M37: the insertion point (length 0) first, then the text, then the user's caret back.
        #expect(calls == ["range-set(10,0)", "text-set( more)", "range-set(2,0)"])
        #expect(bench.rig.sink.attempts == 0)  // never keys
        #expect(outcome.actUs != nil && outcome.verifyUs != nil)
    }

    /// Test step 2 (T2): at start.
    @Test func insertAtStartShiftsTheBoldRun() throws {
        let bench = TextBench([("Title\n", true), ("body", false)], caret: 10)
        let outcome = try bench.run("Note: ", .start)
        #expect(outcome.status == .verified)
        #expect(bench.model.value == "Note: Title\nbody")
        #expect(bench.model.boldFlags(of: "Title\n") == Array(repeating: true, count: 6))
        #expect(bench.model.rangeWrites.first == "range-set(0,0)")
        // The caret, shifted past the insert.
        #expect(bench.model.selection.location == 16 && bench.model.selection.length == 0)
    }

    /// Test step 2 (T3): at selection (empty caret); a non-empty selection is refused before any write.
    @Test func insertAtSelectionUsesTheCaret() throws {
        let bench = TextBench("Title\nbody", caret: 5)
        #expect(try bench.run(" x", .selection).status == .verified)
        #expect(bench.model.value == "Title x\nbody")
        #expect(bench.model.rangeWrites == ["range-set(5,0)"])  // no restore at selection (M35)
        let selected = TextBench("Title\nbody", caret: 0, length: 5)
        let outcome = try selected.run("x", .selection)
        #expect(outcome.status == .failed && outcome.reason == .unsupported)  // M14
        #expect(selected.model.rangeWrites.isEmpty && selected.model.textWrites == 0)
        #expect(selected.model.value == "Title\nbody")
    }

    // MARK: test step 3: read-back verdicts (T4, T4b)

    @Test func readBackUnchangedIsTypedInsteadWithAnActTime() throws {
        let bench = TextBench("ab", caret: 2, role: "AXTextField")
        bench.model.lyingText = true
        let outcome = try bench.run("cd", .end)
        // F184 (keystroke-typing): typed instead; this fake ignores keys too, so "may have acted".
        #expect(outcome.status == .unverifiable && outcome.reason == nil)
        #expect(outcome.actUs != nil && bench.rig.sink.attempts == 2)
        bench.noRetries()
        #expect(bench.noRangeWriteAfterText())
    }

    @Test(
        arguments: [
            ("wrong place", { @Sendable (m: FakeTextModel) in m.writesAt = 0 }),
            ("extra text", { @Sendable (m: FakeTextModel) in m.appendsExtra = "!" }),
        ] as [(String, @Sendable (FakeTextModel) -> Void)])
    func readBackChangedButWrongIsMismatch(_ name: String, _ change: @Sendable (FakeTextModel) -> Void) throws
    {
        let bench = TextBench("ab", caret: 2, role: "AXTextField")
        bench.model.update(change)
        let outcome = try bench.run("cd", .end)
        #expect(outcome.status == .failed && outcome.reason == .mismatch, "\(name)")  // M10, M11
        bench.noRetries()
        #expect(bench.noRangeWriteAfterText())
    }

    @Test func anUnreadableValueAfterTheWriteIsUnverifiable() throws {
        let bench = TextBench("ab", caret: 2, role: "AXTextField")
        let model = bench.model
        model.after["text-set"] = { model.update { $0.valueReadable = false } }
        let outcome = try bench.run("cd", .end)
        #expect(outcome.status == .unverifiable && outcome.reason == nil)
        bench.noRetries()
    }

    /// T4b (R4): an erroring text write is read back. Unchanged: ax_error (failed) / unverifiable (timed out).
    @Test func anErroringTextWriteIsReadBack() throws {
        typealias Case = (ActEdit.Write, Bool, String?, ActStatus, ActReason?)
        let cases: [Case] = [
            (.failed, false, nil, .unverifiable, nil),  // F184: typed instead (this fake ignores keys)
            (.failed, true, nil, .verified, nil),  // M30: the app wrote and reported an error
            (.failed, true, "!", .failed, .mismatch),
            (.timedOut, false, nil, .unverifiable, nil),
            (.timedOut, true, nil, .verified, nil),
            (.timedOut, true, "!", .failed, .mismatch),
        ]
        for (result, lands, extra, status, reason) in cases {
            let bench = TextBench("ab", caret: 2, role: "AXTextField")
            bench.model.update {
                $0.textResult = result
                $0.writesDespiteError = lands
                $0.appendsExtra = extra
            }
            let outcome = try bench.run("cd", .end)
            #expect(outcome.status == status && outcome.reason == reason, "\(result) \(lands) \(extra ?? "")")
            #expect(bench.model.textWrites == 1)  // M32: never retried
            #expect(bench.noRangeWriteAfterText() || status == .verified)
        }
    }

    // MARK: step 5 and 6 (T5, T6, T7)

    @Test func anIgnoredRangeWriteIsNoEffectWithNoTextWrite() throws {
        let bench = TextBench("ab", caret: 1, role: "AXTextField")
        bench.model.ignoresRange = true
        let outcome = try bench.run("cd", .end)
        #expect(outcome.status == .failed && outcome.reason == .noEffect)  // M4
        #expect(outcome.actUs == nil)  // no text write: not F184's trigger
        #expect(bench.model.textWrites == 0 && bench.model.rangeWrites.count == 1)
    }

    @Test(
        arguments: [
            ("user typed", { @Sendable (m: FakeTextModel) in m.type("x") }),
            ("app selected text", { @Sendable (m: FakeTextModel) in m.select(0, 3) }),
            ("equivalent form", { @Sendable (m: FakeTextModel) in m.replaceValue("cafe\u{301}") }),
            ("range unreadable", { @Sendable (m: FakeTextModel) in m.update { $0.rangeReadable = false } }),
            ("value unreadable", { @Sendable (m: FakeTextModel) in m.update { $0.valueReadable = false } }),
        ] as [(String, @Sendable (FakeTextModel) -> Void)])
    func aChangeOrFailedReadBeforeTheTextWriteIsStale(
        _ name: String, _ change: @escaping @Sendable (FakeTextModel) -> Void
    )
        throws
    {
        let bench = TextBench("caf\u{E9}", caret: 4, role: "AXTextField")
        let model = bench.model
        model.after["range-set"] = { change(model) }
        let outcome = try bench.run("s", .end)
        #expect(outcome.status == .failed && outcome.reason == .stale, "\(name)")  // M5, M11, M28, M39
        #expect(outcome.actUs == nil, "\(name)")
        #expect(bench.model.textWrites == 0 && bench.model.rangeWrites.count == 1, "\(name)")
    }

    @Test func aRangeWriteThatErrorsWritesNoText() throws {
        for (result, reason) in [(ActEdit.Write.timedOut, ActReason.timeout), (.failed, .axError)] {
            let bench = TextBench("ab", caret: 2, role: "AXTextField")
            bench.model.rangeResult = result
            let outcome = try bench.run("cd", .end)
            #expect(outcome.status == .failed && outcome.reason == reason)  // M13
            #expect(bench.model.textWrites == 0 && bench.model.rangeWrites.count == 1)  // M32
        }
    }

    // MARK: refusals before any write (T9, T11, T12)

    @Test(arguments: ["AXButton", "AXStaticText", "AXSecureTextField", "AXWebArea"])
    func aNonTextRoleGetsNoWriteEvenWhenSettable(_ role: String) throws {
        let bench = TextBench("ab", caret: 2, role: role)
        let outcome = try bench.run("cd", .end)
        #expect(outcome.status == .failed && outcome.reason == .unsupported)  // M16
        #expect(bench.model.rangeWrites.isEmpty && bench.model.textWrites == 0)
        #expect(bench.rig.sink.attempts == 0)  // M23: never keys
    }

    @Test func aSecureRowOrSecureInputIsRefused() throws {
        let bench = TextBench([("ab", false)], caret: 2, role: "AXTextField", secure: true)
        #expect(bench.rig.refused(try bench.message("cd", .end)) == .secureField)
        let input = TextBench("ab", caret: 2, role: "AXTextField")
        input.rig.fake.secureInput = true
        #expect(input.rig.refused(try input.message("cd", .start)) == .secureField)
        #expect(bench.model.calls.isEmpty && input.model.rangeWrites.isEmpty)
    }

    @Test(arguments: ["AXTextField", "AXSearchField", "AXComboBox"])
    func aLineBreakIntoASingleLineFieldIsUnsupported(_ role: String) throws {
        for text in ["a\nb", "a\rb", "a\u{2028}b", "a\u{2029}b"] {
            let bench = TextBench("ab", caret: 2, role: role)
            let outcome = try bench.run(text, .end)
            #expect(outcome.status == .failed && outcome.reason == .unsupported)  // M15
            #expect(bench.model.rangeWrites.isEmpty && bench.model.textWrites == 0)
        }
    }

    @Test func aLineBreakIntoATextAreaIsInserted() throws {
        let bench = TextBench("ab", caret: 2)
        #expect(try bench.run("\nnext", .end).status == .verified)
        #expect(bench.model.value == "ab\nnext")
    }

    @Test(
        arguments: [
            ("range not settable", { @Sendable (m: FakeTextModel) in m.rangeSettable = false }),  // M25
            ("no selected range", { @Sendable (m: FakeTextModel) in m.rangeReadable = false }),
            ("value unreadable", { @Sendable (m: FakeTextModel) in m.valueReadable = false }),
            ("range outside the value", { @Sendable (m: FakeTextModel) in m.selection = (9, 0) }),  // M38
        ] as [(String, @Sendable (FakeTextModel) -> Void)])
    func aFieldThatCantBePlannedGetsNoWrite(_ name: String, _ change: @Sendable (FakeTextModel) -> Void)
        throws
    {
        let bench = TextBench("abc", caret: 3, role: "AXTextField")
        bench.model.update(change)
        let outcome = try bench.run("d", .end)
        #expect(outcome.status == .failed && outcome.reason == .unsupported, "\(name)")
        #expect(bench.model.rangeWrites.isEmpty && bench.model.textWrites == 0, "\(name)")
    }

    /// Security review L1: a hostile app's CFRange (location Int.max) is refused, never an overflow trap.
    @Test func aHostileRangeIsRefusedWithoutOverflow() throws {
        for (location, length) in [(Int.max, 1), (Int.max, Int.max), (1, Int.max), (Int.max - 1, 2)] {
            for at in [InsertPosition.end, .start, .selection] {
                let bench = TextBench("abc", caret: 0, role: "AXTextField")
                bench.model.update { $0.selection = (location, length) }
                let outcome = try bench.run("d", at)
                #expect(
                    outcome.status == .failed && outcome.reason == .unsupported, "\(location) \(length) \(at)"
                )
                #expect(bench.model.rangeWrites.isEmpty && bench.model.textWrites == 0)
            }
        }
    }

    @Test func aValueOverTheBoundOrEmptyTextGetsNoWrite() throws {
        let long = TextBench(String(repeating: "a", count: ActExecutor.readBackMax + 1), caret: 0)
        #expect(try long.run("b", .end).reason == .unsupported)  // M21
        #expect(long.model.rangeWrites.isEmpty && long.model.textWrites == 0)
        let empty = TextBench("ab", caret: 2)
        #expect(try empty.run("", .end).reason == .unsupported)
        #expect(empty.model.calls.filter { $0.contains("-set") }.isEmpty)
    }

    // MARK: UTF-16 (T13, R2, R3)

    @Test func offsetsAreUTF16Units() throws {
        let end = TextBench("\u{E9}\u{1F600}", caret: 0)  // é😀: 3 units, 2 characters
        #expect(try end.run("x", .end).status == .verified)
        #expect(end.model.rangeWrites.first == "range-set(3,0)")  // M3
        let start = TextBench("\u{E9}\u{1F600}", caret: 3)
        #expect(try start.run("\u{1F44D}\u{1F3FD}", .start).status == .verified)
        #expect(start.model.value == "\u{1F44D}\u{1F3FD}\u{E9}\u{1F600}")
    }

    @Test func anEquivalentFormAfterTheWriteIsAMismatch() throws {
        // M27: Swift String == would call é and e+◌́ equal.
        let bench = TextBench("caf\u{E9}", caret: 4)
        let model = bench.model
        model.after["text-set"] = { model.replaceValue("cafe\u{301}s") }
        #expect(try bench.run("s", .end).reason == .mismatch)
        let unchanged = TextBench("caf\u{E9}", caret: 4)
        let other = unchanged.model
        other.lyingText = true
        other.after["text-set"] = { other.replaceValue("cafe\u{301}") }
        #expect(try unchanged.run("s", .end).reason == .mismatch)  // not no_effect: the bytes changed
    }

    @Test func aCaretInsideASurrogatePairIsUnsupported() throws {
        let split = TextBench("a\u{1F600}b", caret: 2)  // between U+D83D and U+DE00
        let outcome = try split.run("x", .selection)
        #expect(outcome.status == .failed && outcome.reason == .unsupported)  // M29
        #expect(split.model.rangeWrites.isEmpty && split.model.textWrites == 0)
        let after = TextBench("a\u{1F600}b", caret: 3)
        #expect(try after.run("x", .selection).status == .verified)
        #expect(after.model.value == "a\u{1F600}xb")
    }

    // MARK: the F062 seam (T14, R6)

    @Test func thePlanIsMadeBeforeTheFirstWriteWithTheActsIdentity() throws {
        let bench = TextBench("ab", caret: 2, role: "AXTextField")
        let rig = bench.rig
        let model = bench.model
        let seen = Box<[(InsertPlan, [String])]>([])
        rig.onPlan = { plan in seen.update { $0.append((plan, model.calls)) } }
        rig.fake.focus = .element(node(3), owner: 5151)
        rig.steps.note(pid: 5151, StepRecords.Entry(frontmostPID: 100, bounds: rig.fake.bounds), gen: 41)
        var message = try bench.message("cd", .end)
        message.agent = "agt_agentb"
        var body = rig.body(message)
        body.app.pid = 5151
        body.app.bundleId = "dev.hcfixture.FixtureApp"
        message.body = .act(body)
        #expect(rig.answer(message).status == .verified)
        let (plan, before) = try #require(seen.get.first)
        #expect(seen.get.count == 1)
        #expect(!before.contains { $0.hasSuffix("-set") || $0.contains("-set(") })  // M20
        #expect(before.last == "can-text")
        // M31
        #expect(plan.agent == "agt_agentb" && plan.pid == 5151 && plan.bundleID == "dev.hcfixture.FixtureApp")
        #expect(plan.actionID == body.actionId && plan.fingerprint == TextBench.target)
        #expect(plan.location == 2 && plan.length == 0 && plan.oldText == "" && plan.newText == "cd")
    }

    // MARK: re-verify (T16)

    @Test func aTwinFingerprintIsStaleForARangeInsert() throws {
        let bench = TextBench("ab", caret: 2, role: "AXTextField")
        bench.rig.fake.rows?.append(
            ActWorld.WalkedRow(
                node: node(7), fingerprint: TextBench.target, role: "AXTextField", secure: false))
        #expect(bench.rig.refused(try bench.message("cd", .end)) == .stale)
        #expect(bench.model.calls.isEmpty)
    }

    // MARK: wire (T19/T20 client side)

    @Test func everyInsertReplyCarriesANullReadback() throws {
        let verified = TextBench("ab", caret: 2)
        let message = try verified.message("cd", .end)
        let body = verified.rig.body(message)
        let outcomes: [ActExecutor.Outcome] = [
            verified.rig.answer(message),
            ActExecutor.Outcome(status: .failed, reason: .mismatch, actUs: 1, verifyUs: 1),
            ActExecutor.Outcome(status: .failed, reason: .stale),
            ActExecutor.Outcome(status: .unverifiable, reason: nil, actUs: 1),
        ]
        for outcome in outcomes {
            let reply = ActPath.reply(message, body, outcome, tsNs: 1)
            guard case .actResult(let result) = reply.body else { throw LiveRigError.noAct }
            #expect(result.readback == nil)
            #expect(try reply.encodeCanonical().count > 0)  // schema-valid on the client (v1.6 reasons)
        }
    }
}
