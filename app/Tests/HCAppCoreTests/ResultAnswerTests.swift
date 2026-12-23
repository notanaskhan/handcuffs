import Foundation
import Testing

@testable import HCAppCore

/// App channel 1.13 (launch v0.1): `result.answer`, the model's closing sentence, only with `done` / `partial`;
/// the panel shows it sanitised in place of the generic "Done" line. Untrusted text: display only.
@Suite struct ResultAnswerTests {
    static func line(_ outcome: String, _ extra: String) -> Data {
        Data(
            (#"{"v":1,"type":"result","body":{"agent":"agt_cli","denied":0,"outcome":""# + outcome
                + #"","planned":1,"reason":null,"task":"tsk_A1b2C3d4E5f6G7h8""# + extra + "}}").utf8)
    }

    static func result(_ data: Data) throws -> AppChannelCodec.TaskResult? {
        guard case .result(let r) = try AppChannelCodec.decode(data) else { return nil }
        return r
    }

    @Test func aDoneResultCarriesItsAnswer() throws {
        let said = #","answer":"The Burj Khalifa is 828 m tall.""#
        let r = try #require(try Self.result(Self.line("done", said)))
        #expect(r.answer == "The Burj Khalifa is 828 m tall.")
        #expect(TaskLines.result(r, mode: .live) == "The Burj Khalifa is 828 m tall.")
    }

    @Test func noAnswerKeepsTheFixedLine() throws {
        let r = try #require(try Self.result(Self.line("done", "")))
        #expect(r.answer == nil && TaskLines.answer(r) == nil)
    }

    @Test func anAnswerOnAnyOtherOutcomeIsRefused() {
        #expect(throws: (any Error).self) {
            _ = try Self.result(Self.line("stopped", #","answer":"hi""#))
        }
    }

    @Test func anEmptyOrUncleanOrLongAnswerIsRefused() {
        for bad in [#""""#, #""a\u0007b""#, "\"" + String(repeating: "x", count: 401) + "\""] {
            #expect(throws: (any Error).self) { _ = try Self.result(Self.line("done", #","answer":"# + bad)) }
        }
    }
}
