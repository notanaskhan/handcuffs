import Foundation
import HCAccess
import HCClient
import HCProtocol
import Testing

/// F058 T8 (effect gates before the range write and before the text write) and T15 (the selection restore
/// and its own gate, R8). Each injection runs inside a fake call, so it lands between two executor steps.
@Suite struct TextInsertGateTests {
    typealias Inject = @Sendable (TextBench) -> Void

    static let injections: [(String, ActReason, Inject)] = [
        ("stop", .stopped, { $0.rig.latch.trigger(reason: .manual) }),
        ("live ended", .notArmed, { $0.rig.arming.end() }),
        ("mac slept", .stopped, { bench in bench.rig.gapContinuous.withLock { $0 += 600_000_000 } }),
        (
            "expired", .expired,
            { bench in bench.rig.fake.lock.withLock { bench.rig.fake.now += 2_000_000_000 } }
        ),
        (
            "secure input", .secureField,
            { bench in bench.rig.fake.lock.withLock { bench.rig.fake.secureInput = true } }
        ),
        (
            "focus moved", .focusChanged,
            { bench in
                bench.rig.fake.lock.withLock { bench.rig.fake.focus = .element(node(1), owner: ActRig.pid) }
            }
        ),
        (
            "focus owner changed", .wrongApp,
            { bench in
                bench.rig.fake.lock.withLock { bench.rig.fake.focus = .element(node(3), owner: 999) }
            }
        ),
    ]

    static func bench() -> TextBench {
        let bench = TextBench("ab", caret: 2, role: "AXTextField")
        _ = bench.rig.sleepGap  // marked at arm
        return bench
    }

    /// (a) After the last planning read, before the range write: no write of any kind (M6, M8, M9).
    @Test func everyEffectGateFailureBeforeTheRangeWriteWritesNothing() throws {
        for (name, reason, inject) in Self.injections {
            let bench = Self.bench()
            bench.model.after["can-text"] = { inject(bench) }
            let outcome = try bench.run("cd", .end)
            #expect(outcome.status == .refused && outcome.reason == reason, "\(name)")
            #expect(bench.model.rangeWrites.isEmpty && bench.model.textWrites == 0, "\(name)")
        }
    }

    /// (b) After the range write (and its re-read), before the text write: the range only (M7, M8, M9).
    @Test func everyEffectGateFailureBeforeTheTextWriteWritesNoText() throws {
        for (name, reason, inject) in Self.injections {
            let bench = Self.bench()
            let model = bench.model
            let reads = Box(0)
            model.after["value"] = {
                reads.update { $0 += 1 }
                if reads.get == 2 { inject(bench) }  // the step 6 re-read is the second value read
            }
            let outcome = try bench.run("cd", .end)
            #expect(outcome.status == .refused && outcome.reason == reason, "\(name)")
            #expect(bench.model.rangeWrites.count == 1 && bench.model.textWrites == 0, "\(name)")
            #expect(bench.model.value == "ab", "\(name)")
        }
    }

    // MARK: T15: the restore

    @Test func theUsersSelectionIsPutBackShiftedPastTheInsert() throws {
        let end = TextBench("Hello world", caret: 0, length: 5)
        #expect(try end.run("!", .end).status == .verified)
        #expect(end.model.rangeWrites == ["range-set(11,0)", "range-set(0,5)"])
        let start = TextBench("Hello world", caret: 6, length: 2)
        #expect(try start.run("abc", .start).status == .verified)
        #expect(start.model.rangeWrites.last == "range-set(9,2)")  // M36: shifted by the insert
        #expect(start.model.value == "abcHello world")  // M37: the user's selected text is still there
    }

    @Test func aRestoreSkipKeepsVerifiedAndLogsOnlyACause() throws {
        let cases: [(String, String, Inject)] = [
            ("stop", "stopped", { $0.rig.latch.trigger(reason: .manual) }),
            ("live ended", "not_live", { $0.rig.arming.end() }),
            ("expired", "expired", { b in b.rig.fake.lock.withLock { b.rig.fake.now += 2_000_000_000 } }),
            // M34
            ("secure input", "secure", { b in b.rig.fake.lock.withLock { b.rig.fake.secureInput = true } }),
            (
                "focus moved", "focus",
                { b in  // M33
                    b.rig.fake.lock.withLock { b.rig.fake.focus = .element(node(1), owner: ActRig.pid) }
                }
            ),
            ("caret moved", "moved", { $0.model.select(0, 0) }),  // M18
            ("value changed", "value", { $0.model.replaceValue("Hello wor1d secret!") }),
        ]
        for (name, cause, inject) in cases {
            let bench = TextBench("Hello world", caret: 0, length: 5)
            let reads = Box(0)
            bench.model.after["value"] = {
                reads.update { $0 += 1 }
                if reads.get == 3 { inject(bench) }  // after the read-back
            }
            let outcome = try bench.run("secret!", .end)
            #expect(outcome.status == .verified, "\(name)")  // M19
            #expect(bench.model.rangeWrites == ["range-set(11,0)"], "\(name)")
            let notes = bench.rig.notes.get
            #expect(notes.count == 1, "\(name)")
            let line = try #require(notes.first)
            #expect(
                line
                    == "insert.restore_skipped \(bench.rig.body(try bench.message("x", .end)).actionId) \(cause)"
            )
            #expect(!line.contains("secret") && !line.contains("Hello"), "\(name)")
        }
    }

    @Test func aFailedRestoreWriteIsStillVerified() throws {
        let bench = TextBench("Hello world", caret: 0, length: 5)
        let model = bench.model
        model.after["text-set"] = { model.update { $0.rangeResult = .failed } }
        #expect(try bench.run("!", .end).status == .verified)
        #expect(bench.rig.notes.get.count == 1 && bench.rig.notes.get.first?.hasSuffix(" failed") == true)
    }

    @Test func noRestoreAtSelectionOrWhenTheCaretWasAtTheInsertionPoint() throws {
        let selection = TextBench("ab", caret: 1)
        #expect(try selection.run("x", .selection).status == .verified)
        #expect(selection.model.rangeWrites == ["range-set(1,0)"] && selection.rig.notes.get.isEmpty)  // M35
        let atEnd = TextBench("ab", caret: 2)
        #expect(try atEnd.run("x", .end).status == .verified)
        #expect(atEnd.model.rangeWrites == ["range-set(2,0)"] && atEnd.rig.notes.get.isEmpty)
    }
}
