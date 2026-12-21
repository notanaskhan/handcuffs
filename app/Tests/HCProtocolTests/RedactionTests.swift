import Foundation
import Testing

@testable import HCProtocol

/// hello.token, hello_ok.ticket_key and the act/bring_forward ticket never show up when a message or body
/// is printed, reflected or dumped (security review, F003).
@Suite struct RedactionTests {
    static let secret = "5ec7e75ec7e75ec7e75ec7e75ec7e75ec7e75ec7e75ec7e75ec7e75ec7e75ec7"

    func message(_ fixture: String, _ path: [String]) throws -> HCMessage {
        try HCMessage.decode(line: fixtureLine(fixture, setting: path, to: .string(Self.secret)))
    }

    func renderings(_ value: Any) -> [String] {
        var dumped = ""
        dump(value, to: &dumped)
        return [String(describing: value), String(reflecting: value), dumped, "\(value)"]
    }

    @Test(arguments: [
        ("hello", ["body", "token"]), ("hello_ok", ["body", "ticket_key"]),
        ("act--press", ["body", "ticket"]),
        ("bring_forward", ["body", "ticket"]),
    ])
    func secretsAreRedacted(_ fixture: String, _ path: [String]) throws {
        let message = try message(fixture, path)
        #expect(try String(decoding: message.encodeCanonical(), as: UTF8.self).contains(Self.secret))
        let body: Any =
            switch message.body {
            case .hello(let body): body
            case .helloOk(let body): body
            case .act(let body): body
            case .bringForward(let body): body
            default: message.body
            }
        for value in [message, message.body, body] as [Any] {
            for text in renderings(value) {
                #expect(!text.contains(Self.secret) && !text.contains("5ec7e7"), "\(text)")
                #expect(text.contains("redacted"))
            }
        }
    }

    @Test func nonSecretFieldsStayVisible() throws {
        let message = try message("hello", ["body", "token"])
        let text = String(describing: message)
        #expect(text.contains("hello") && text.contains(message.id) && text.contains("agt_session"))
    }
}

/// F191 D15: an `apps_result` prints, reflects and dumps counts only: never a name or a bundle id.
extension RedactionTests {
    @Test func appsResultPrintsCounts() throws {
        let url = Repo.fixtures.appendingPathComponent("valid/apps_result--listed.json")
        let message = try HCMessage.decode(line: Repo.data(url))
        guard case .appsResult(let body) = message.body else {
            throw HCProtocolError(stage: .model, keyword: "test")
        }
        for value in [message, message.body, body, body.apps[1]] as [Any] {
            for text in renderings(value) {
                for secret in ["Safari", "Chrome", "com.apple", "com.google"] {
                    #expect(!text.contains(secret), "\(text)")
                }
            }
        }
        #expect(String(describing: body).contains("apps: 2"))
    }
}
