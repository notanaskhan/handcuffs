import Foundation
import HCAccess
import HCClient
import HCInput
import HCProtocol
import HCStop
import Testing

/// keystroke-typing (F184 test steps 1-9, widened for multi-line editors, human 2026-12-22).
@Suite struct TextTypeTests {
    /// Step 1: a web search field that ignores AX writes even when focused gets "cats" as Unicode key events.
    @Test func anIgnoredWriteIsTypedAsUnicodeKeys() throws {
        let bench = TypeBench()
        let outcome = try bench.insert("cats")
        #expect(outcome.status == .verified && outcome.reason == nil)
        #expect(bench.model.value == "cats" && bench.model.textWrites == 1)
        #expect(outcome.range == InsertedRange(location: 0, length: 4))
        let events = bench.rig.sink.events
        #expect(events.count == 2 && events[0].down && !events[1].down)
        #expect(events.allSatisfy { $0.input == .key(TextType.carrierKey) && $0.pid == ActRig.pid })
        #expect(events.allSatisfy { $0.text == Array("cats".utf16) && $0.flags.isEmpty })
        #expect(bench.rig.ledger.held.isEmpty && bench.app.bareReturns == 0)
    }

    /// Step 2: a write read back changed but wrong is a mismatch; nothing is typed on top of it.
    @Test func aPartialWriteIsNeverTypedOver() throws {
        let bench = TypeBench("ab", role: "AXTextField", ignoresAX: false)
        bench.model.writesAt = 0
        let outcome = try bench.insert("cd")
        #expect(outcome.status == .failed && outcome.reason == .mismatch)
        #expect(bench.rig.sink.attempts == 0)
    }

    @Test func aFailedWriteThatChangedNothingIsTyped() throws {
        let bench = TypeBench("ab", role: "AXTextField", ignoresAX: false)
        bench.model.textResult = .failed
        #expect(try bench.insert("cd").status == .verified)
        #expect(bench.model.value == "abcd")
    }

    @Test func aTimedOutWriteIsNeverTypedOver() throws {
        let bench = TypeBench("ab", role: "AXTextField", ignoresAX: false)
        bench.model.textResult = .timedOut
        #expect(try bench.insert("cd").status == .unverifiable)
        #expect(bench.rig.sink.attempts == 0)
    }

    @Test func aFieldWithoutASettableTextIsTypedWithoutAWrite() throws {
        let bench = TypeBench("ab", role: "AXTextArea", ignoresAX: false)
        bench.model.textSettable = false
        #expect(try bench.insert(" cd").status == .verified)
        #expect(bench.model.value == "ab cd" && bench.model.textWrites == 0)
    }

    /// Step 3: fixed refusals, zero posts.
    @Test(arguments: [
        "a\tb", "a\u{1}b", "a\u{7F}b", "a\u{85}b", "a\u{202E}b", "a\u{2066}b", "a\u{200F}b", "a\rb",
        "a\u{2028}b", String(repeating: "x", count: TextType.lengthCap + 1),
    ])
    func forbiddenTextIsNeverTyped(_ text: String) throws {
        let bench = TypeBench("", role: "AXTextArea")
        let outcome = try bench.insert(text)
        #expect(outcome.status == .failed)
        #expect(bench.rig.sink.attempts == 0)
    }

    @Test func aLineBreakIntoASingleLineFieldIsRefused() throws {
        let bench = TypeBench("", role: "AXSearchField")
        let outcome = try bench.insert("a\nb")
        #expect(outcome.status == .failed && outcome.reason == .unsupported)
        #expect(bench.rig.sink.attempts == 0)
    }

    @Test func aSecureOrNonEditableTargetIsNeverTyped() throws {
        let secure = TypeBench()
        secure.rig.fake.rows?[1].secure = true
        #expect(try secure.insert("cats").reason == .secureField)
        #expect(secure.rig.sink.attempts == 0)
        let button = TypeBench(role: "AXButton")
        #expect(try button.insert("cats").status == .failed)
        #expect(button.rig.sink.attempts == 0)
    }

    /// Multi-line editors: `\n` is Shift+Return (never a bare Return), and the field gets every line.
    @Test func linesAreTypedWithShiftReturn() throws {
        let bench = TypeBench("", role: "AXTextArea")
        let outcome = try bench.insert("Hi Sam,\n\nSee you\nthere")
        #expect(outcome.status == .verified)
        #expect(bench.model.value == "Hi Sam,\n\nSee you\nthere")
        #expect(bench.app.bareReturns == 0 && bench.rig.ledger.held.isEmpty)
        let returns = bench.downs.filter { $0.input == .key(TextType.returnKey) }
        #expect(returns.count == 3 && returns.allSatisfy { $0.flags == [.shift] })
        #expect(bench.typedStream == "Hi Sam,\n\nSee you\nthere")
    }

    /// Speed: text goes in chunks of at most 20 UTF-16 units, never splitting a grapheme cluster.
    @Test func chunksKeepGraphemeClustersWhole() throws {
        let thumbs = "👍🏽"  // 4 UTF-16 units, one cluster
        let text = String(repeating: "a", count: 18) + thumbs + "e\u{301}"
        let chunks = try #require(TextType.chunks(text, role: "AXTextField"))
        #expect(chunks.count == 2)
        #expect(chunks[0] == .text(Array(String(repeating: "a", count: 18).utf16)))
        #expect(chunks[1] == .text(Array((thumbs + "e\u{301}").utf16)))
        let flag = String(repeating: "👨‍👩‍👧‍👦", count: 3)  // 11 units each: one per event
        #expect(TextType.chunks(flag, role: "AXTextField")?.count == 3)
    }

    @Test func aLongTextIsFastAndExact() throws {
        let bench = TypeBench("", role: "AXTextArea")
        let text = String(repeating: "The quick brown fox. ", count: 20)  // 420 units
        #expect(try bench.insert(text).status == .verified)
        #expect(bench.model.value == text)
        #expect(bench.downs.count == 21)  // 20-unit events
    }

    /// Step 7: the read-back compares NFC (a rich editor that composes é).
    @Test func theReadBackComparesNFC() throws {
        let bench = TypeBench("", role: "AXTextArea")
        let model = bench.model
        bench.app.afterKey = { _ in model.replaceValue(model.value.precomposedStringWithCanonicalMapping) }
        let outcome = try bench.insert("cafe\u{301} 👍🏽")
        #expect(outcome.status == .verified && outcome.range == nil)  // folded: no proven range
    }

    @Test func aRichEditorsNonBreakingSpaceStillVerifies() throws {
        let bench = TypeBench("", role: "AXTextArea")
        let model = bench.model
        bench.app.afterKey = { _ in
            model.replaceValue(model.value.replacingOccurrences(of: " ", with: "\u{A0}"))
        }
        #expect(try bench.insert("see you soon").status == .verified)
    }

    /// An app that ignores the Unicode string types the keycode's letter: typing stops after the first chunk.
    @Test func anAppThatTranslatesTheKeycodeStopsAfterOneChunk() throws {
        let bench = TypeBench("", role: "AXTextArea")
        bench.app.translatesKeycode = true
        let outcome = try bench.insert(String(repeating: "z", count: 50))
        #expect(outcome.status == .unverifiable)
        #expect(bench.downs.count == 1 && bench.rig.ledger.held.isEmpty)
    }

    /// Step 4: the focus moves after the 3rd event; the 4th never goes out, nothing stays held.
    @Test func aFocusMoveStopsTypingBeforeTheNextKey() throws {
        let bench = TypeBench("", role: "AXTextArea")
        let fake = bench.rig.fake
        bench.app.afterKey = { count in if count == 3 { fake.focus = .element(node(1), owner: ActRig.pid) } }
        let outcome = try bench.insert(String(repeating: "abcde", count: 20))  // 5 events
        #expect(outcome.status == .unverifiable && outcome.actUs != nil)
        #expect(bench.downs.count == 3 && bench.rig.ledger.held.isEmpty)
        #expect(bench.rig.notes.get.contains { $0.hasSuffix("3/5 chunks") })
    }

    @Test func theFrontmostAppChangingStopsTyping() throws {
        let bench = TypeBench("", role: "AXTextArea")
        let fake = bench.rig.fake
        bench.app.afterKey = { _ in fake.frontmost = 777 }
        #expect(try bench.insert(String(repeating: "x", count: 60)).status == .unverifiable)
        #expect(bench.downs.count == 1)
    }

    /// Step 5: a stop mid-word: no further downs, every held key released, ledger empty.
    @Test(arguments: [1, 2, 3, 4])
    func aStopMidTypingReleasesEverything(_ step: Int) throws {
        let bench = TypeBench("", role: "AXTextArea")
        let rig = bench.rig
        let latch = rig.latch
        let ledger = rig.ledger
        rig.between = { at in
            if at == step {
                latch.trigger(reason: .doubleEsc)
                ledger.releaseAll()
            }
        }
        let outcome = try bench.insert("Hi\nthere and more")  // text, shift, return, text
        #expect(outcome.status == .unverifiable || outcome.reason == .stopped)
        #expect(rig.ledger.held.isEmpty)
        let downs = bench.downs.count
        #expect(downs <= (step + 1) / 2 + 1)
        let ups = rig.sink.events.filter { !$0.down }.count
        #expect(ups == downs)
    }

    /// Step 6: Secure Event Input or a frontmost change before the first key: refused, nothing posted.
    @Test func secureInputBeforeTheFirstKeyRefuses() throws {
        let bench = TypeBench()
        let fake = bench.rig.fake
        bench.model.after["text-set"] = { fake.secureInput = true }
        #expect(try bench.insert("cats").reason == .secureField)
        #expect(bench.rig.sink.attempts == 0)
        let moved = TypeBench()
        let other = moved.rig.fake
        moved.model.after["text-set"] = { other.frontmost = 777 }
        let outcome = try moved.insert("cats")
        #expect(outcome.status == .refused && outcome.reason == .focusChanged)
        #expect(moved.rig.sink.attempts == 0)
    }

    /// A caret moved off the insertion point after the write: the write's own answer, nothing typed.
    @Test func aMovedCaretIsNeverTypedAt() throws {
        let bench = TypeBench("abc", role: "AXTextField")
        let model = bench.model
        bench.model.after["text-set"] = { model.select(0, 0) }
        #expect(try bench.insert("d").reason == .noEffect)
        #expect(bench.rig.sink.attempts == 0)
    }

    /// Step 9: exactly the gated text goes out, for random allowed strings.
    @Test func theTypedStreamIsExactlyTheText() throws {
        var rng = SystemRandomNumberGenerator()
        let alphabet: [String] = ["a", "Z", " ", "é", "e\u{301}", "👍🏽", "中", "\n", "-", "\"", "ß", "🇦🇪"]
        for _ in 0..<40 {
            let text = (0..<Int.random(in: 1...60, using: &rng)).map { _ in
                alphabet.randomElement(using: &rng)!
            }
            .joined()
            let bench = TypeBench("", role: "AXTextArea")
            #expect(try bench.insert(text).status == .verified)
            #expect(Array(bench.typedStream.utf16) == Array(text.utf16))
            #expect(bench.app.bareReturns == 0)
        }
    }

    /// `set` (put … replace) falls back too: the typing replaces the selected value.
    @Test func setTypesOverTheSelectedValue() throws {
        let bench = TypeBench("old words", role: "AXSearchField")
        let outcome = try bench.set("cats")
        #expect(outcome.status == .verified)
        #expect(bench.model.value == "cats")
    }

    @Test func setAcceptsAnInlineCompletionAfterTyping() throws {
        let bench = TypeBench("", role: "AXTextField")
        let model = bench.model
        bench.app.afterKey = { _ in
            model.type("/feed")
            model.select(11, 5)
        }
        #expect(try bench.set("youtube.com").status == .verified)
    }
}

/// keystroke-typing security pass (HIGH, LOWs).
@Suite struct TextTypeReviewTests {
    /// HIGH: a put into a terminal or an IDE is never typed as keys (a terminal runs what it gets).
    @Test(arguments: [
        "com.apple.Terminal", "com.googlecode.iterm2", "com.microsoft.VSCode", "com.jetbrains.pycharm",
    ])
    func terminalsAndIDEsAreNeverTyped(_ bundle: String) throws {
        let bench = TypeBench()
        var message = try bench.rig.act(
            .insert(text: "y", at: .end), target: TypeBench.target, focusFp: TypeBench.target)
        guard case .act(var body) = message.body else { throw LiveRigError.noAct }
        body.app.bundleId = bundle
        message.body = .act(body)
        let outcome = bench.rig.answer(message)
        #expect(outcome.status == .failed && outcome.reason == .noEffect)
        #expect(bench.rig.sink.attempts == 0)
        #expect(!TextType.typingAllowed(in: bundle.uppercased()))
        #expect(
            TextType.typingAllowed(in: "com.google.Chrome") && TextType.typingAllowed(in: "com.jetbrainsx"))
    }

    /// The list is exactly risk.toml's high-risk apps (drift).
    @Test func theNoTypingListIsRiskTomlsHighRiskList() throws {
        let url = ClientPaths.app.deletingLastPathComponent()
            .appendingPathComponent("brain/hc/safety/rules/risk.toml")
        let toml = try String(contentsOf: url, encoding: .utf8)
        let section = try #require(toml.components(separatedBy: "[high_risk_app]").last)
        let list = try #require(section.components(separatedBy: "bundles = [").dropFirst().first)
        let body = try #require(list.components(separatedBy: "\n]").first)
        let ids = body.split(separator: "\n").map { $0.trimmingCharacters(in: .whitespaces) }
            .filter { $0.hasPrefix("\"") }.map {
                $0.trimmingCharacters(in: CharacterSet(charactersIn: "\","))
            }
        #expect(ids.count >= 20)
        #expect(ids == TextType.noTypingBundles)
    }

    @Test(arguments: ["a\u{200B}b", "a\u{2060}b", "a\u{FEFF}b", "a\u{E0041}b"])
    func invisibleFormatCharactersAreNeverTyped(_ text: String) throws {
        #expect(TextType.chunks(text, role: "AXTextArea") == nil)
        #expect(TextType.chunks("👨‍👩‍👧", role: "AXTextArea") != nil)  // ZWJ inside emoji
    }

    /// LOW: a late AX write that lands while the fallback waits is never typed over.
    @Test(arguments: [("cats", ActStatus.verified), ("cat", ActStatus.failed)])
    func aLateWriteIsNeverTypedTwice(_ landed: String, _ status: ActStatus) throws {
        let bench = TypeBench("", role: "AXTextArea")
        let model = bench.model
        let once = Box(false)
        bench.rig.fake.hooks["sleep"] = {
            var first = false
            once.update { done in
                first = !done
                done = true
            }
            if first { model.type(landed) }  // shows during the settle wait
        }
        #expect(try bench.insert("cats").status == status)
        #expect(bench.rig.sink.attempts == 0 && bench.model.value == landed)
    }
}
