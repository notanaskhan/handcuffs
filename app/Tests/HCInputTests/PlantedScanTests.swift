import Foundation
import Testing

/// Security re-check: bypasses the posting scan must catch (strings kept in Sources, banned
/// side doors, regex literals).
extension HCInputTests {
    private static func sourceHits(_ text: String, path: String = "HCClient/A.swift") -> [String] {
        ScanRules.sourceHits([SourceFile(path: path, text: text)])
    }

    private static func testHits(_ text: String, path: String = "HCClientTests/A.swift") -> [String] {
        ScanRules.testHits([SourceFile(path: path, text: text)])
    }

    @Test func postingSymbolInsideAStringInSourcesIsAHit() {
        #expect(Self.sourceHits("let name = \"CGEventPostToPid\"") == ["HCClient/A.swift: CGEventPost"])
        #expect(Self.sourceHits("let n = \"postToPid\"").contains("HCClient/A.swift: postToPid"))
        // Comments are still stripped in Sources, and tests keep string stripping.
        #expect(Self.sourceHits("// postToPid").isEmpty)
        #expect(Self.testHits("let name = \"postToPid\"").isEmpty)
    }

    @Test func plantedSilgenNameIsCaught() {
        let text = "@_silgen_name(\"CGEventPostToPid\") func p(_ e: OpaquePointer, _ pid: Int32)"
        #expect(Self.sourceHits(text).contains("HCClient/A.swift: @_silgen_name"))
        #expect(Self.testHits(text).contains("HCClientTests/A.swift: @_silgen_name"))
    }

    @Test func plantedDlsymIsCaught() {
        let text = "let h = dlopen(nil, 0); let f = dlsym(h, \"CGEventPostToPid\")"
        let hits = Self.sourceHits(text)
        #expect(hits.contains("HCClient/A.swift: dlsym"))
        #expect(hits.contains("HCClient/A.swift: dlopen"))
        #expect(Self.testHits(text).contains("HCClientTests/A.swift: dlsym"))
    }

    @Test func plantedAppleScriptAndOsascriptAreCaught() {
        #expect(
            Self.sourceHits("let s = NSAppleScript(source: x)").contains("HCClient/A.swift: NSAppleScript"))
        #expect(
            Self.testHits("let s = NSAppleScript(source: x)").contains("HCClientTests/A.swift: NSAppleScript")
        )
        #expect(
            Self.sourceHits("p.executableURL = URL(fileURLWithPath: \"/usr/bin/osascript\")").contains(
                "HCClient/A.swift: osascript"))
    }

    @Test func plantedEventSourceAndOtherSideDoorsAreCaught() {
        let cases = [
            ("let e = CGEvent(source: nil)", "CGEvent(source:"),
            ("IOHIDPostEvent(c, t, l, d, v, f, o)", "IOHIDPostEvent"),
            ("CGPostKeyboardEvent(0, 1, true)", "CGPost"),
            ("e.setIntegerValueField(.keyboardEventAutorepeat, value: 1)", "setIntegerValueField"),
        ]
        for (text, token) in cases {
            #expect(Self.sourceHits(text).contains("HCClient/A.swift: \(token)"), "\(text)")
            #expect(Self.testHits(text).contains("HCClientTests/A.swift: \(token)"), "\(text)")
        }
    }

    @Test func bannedTokensAreAllowedOnlyInTheRealSinkAndTheDecoderTest() {
        let banned = "let e = CGEvent(source: nil); dlsym(h, s)"
        #expect(Self.sourceHits(banned, path: ScanRules.realPath).isEmpty)
        #expect(Self.sourceHits(banned, path: ScanRules.wiringPath).count == 2)
        let decoder = "event.setIntegerValueField(.keyboardEventAutorepeat, value: 1)"
        #expect(Self.testHits(decoder, path: ScanRules.decoderTest).isEmpty)
        #expect(
            Self.testHits("dlsym(h, s)", path: ScanRules.decoderTest) == ["\(ScanRules.decoderTest): dlsym"])
    }

    @Test func plantedQuoteInsideARegexLiteralCannotHideACall() {
        let text = "let r = /\"/; e.postToPid(1)"
        #expect(Self.sourceHits(text).contains("HCClient/A.swift: postToPid"))
        #expect(Self.testHits(text).contains("HCClientTests/A.swift: postToPid"))
        let extended = "let r = #/\"/#; e.postToPid(1)"
        #expect(Self.testHits(extended).contains("HCClientTests/A.swift: postToPid"))
        let multiline = "let r = #/\n  \" x\n/#\ne.postToPid(1)"
        #expect(Self.testHits(multiline).contains("HCClientTests/A.swift: postToPid"))
    }

    @Test func divisionIsNotARegexLiteral() {
        let text = "let a = b / c; let s = \"x\"; e.postToPid(1) / 2"
        #expect(Self.testHits(text).contains("HCClientTests/A.swift: postToPid"))
        #expect(Self.testHits("let a = (b) / c / d").isEmpty)
        // A regex holding a posting name is only text: in tests it is stripped like a string.
        #expect(Self.testHits("x.wholeMatch(of: /postToPid/)").isEmpty)
    }

    // MARK: - Evaluator notes on b513f00: implicit-self / backticked post, EventSink conformances

    @Test func plantedEventSinkExtensionWithImplicitSelfPostIsCaught() {
        let text = "extension EventSink { func zzSend(_ e: InputEvent) throws { try post(e) } }"
        let hits = Self.sourceHits(text)
        #expect(hits.contains("HCClient/A.swift: EventSink conformance"))
        #expect(hits.contains("HCClient/A.swift: post("))
        #expect(Self.testHits(text).contains("HCClientTests/A.swift: post("))
    }

    @Test func plantedBacktickedPostIsCaught() {
        for text in ["try s.`post`(e)", "try `post`(e)", "try post (e)", "let f = { try post(e) }"] {
            #expect(Self.sourceHits(text).contains("HCClient/A.swift: post("), "\(text)")
            #expect(Self.testHits(text).contains("HCClientTests/A.swift: post("), "\(text)")
        }
    }

    @Test func postInsideLongerIdentifiersIsNotACall() {
        for text in ["repost(e)", "post_(e)", "postal(e)", "x.postToNext", "func zzpost(_ e: Int) {}"] {
            #expect(!Self.sourceHits(text).contains("HCClient/A.swift: post("), "\(text)")
        }
    }

    @Test func postCallsAreAllowedOnlyInTheSinkFiles() {
        let declaration = "public func post(_ event: InputEvent) throws { try inner.post(event) }"
        for path in [ScanRules.ledgerPath, ScanRules.sinkPath, ScanRules.realPath] {
            #expect(!Self.sourceHits(declaration, path: path).contains("\(path): post("), "\(path)")
        }
        // A sink declaration alone (`func post(`) is not a call, in any target.
        #expect(Self.sourceHits("func post(_ event: InputEvent) throws {}").isEmpty)
    }

    @Test func eventSinkConformancesOutsideHCInputAreCaught() {
        let cases = [
            "struct Spy: EventSink { }",
            "final class Spy: NSObject, EventSink, @unchecked Sendable {}",
            "extension Foo: HCInput.EventSink {}",
            "protocol Loud: EventSink {}",
            "actor A: Sendable,\n EventSink {}",
        ]
        for text in cases {
            #expect(Self.sourceHits(text).contains("HCClient/A.swift: EventSink conformance"), "\(text)")
            #expect(Self.testHits(text).contains("HCClientTests/A.swift: EventSink conformance"), "\(text)")
            #expect(
                !Self.sourceHits(text, path: "HCInputTestSupport/X.swift")
                    .contains("HCInputTestSupport/X.swift: EventSink conformance"))
        }
        // Using the type is fine; only conforming or extending is flagged.
        #expect(
            Self.sourceHits("func make(sink: EventSink) -> HeldLedger { HeldLedger(sink: sink) }").isEmpty)
        #expect(Self.sourceHits("let s: any EventSink = sink").isEmpty)
    }
}
