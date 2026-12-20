import Foundation
import Testing

@testable import HCAppCore

/// F153 T1d/T1e/T1g/T1h (contract § 3; Rev 2 R10): the pop-up's messages against the shared fixtures, the
/// app's own check of untrusted fields, the trusted/untrusted sections of what is shown, the mark cap.
@Suite struct ConfirmCodecTests {
    static func fixture(_ name: String) throws -> Data { try ModelTests.fixture(name) }

    static func show(_ name: String = "valid/confirm_show_must.json") throws -> AppChannelCodec.ConfirmShow {
        guard case .confirmShow(let show) = try AppChannelCodec.decode(try fixture(name).dropLast()) else {
            throw AppChannelCodec.Invalid(what: "not a confirm_show")
        }
        return show
    }

    static func body(_ name: String) throws -> [String: Any] {
        let object = try JSONSerialization.jsonObject(with: try fixture(name)) as? [String: Any]
        return try #require(object?["body"] as? [String: Any])
    }

    static func line(_ body: [String: Any], type: String = "confirm_show") throws -> Data {
        try JSONSerialization.data(
            withJSONObject: ["v": 1, "type": type, "body": body], options: [.sortedKeys])
    }

    @Test func theMustFixtureDecodesEveryField() throws {
        let show = try Self.show()
        #expect(show.card == "cnf_A1b2C3d4E5f6G7h8J9k0" && show.task == "tsk_A1b2C3d4E5f6G7h8")
        #expect(show.actionID == "act_1" && show.decisionID == "dec_1")
        #expect(show.tier == .must && show.limitMs == 30_000)
        #expect(show.action == "put e7 at end (typed text below)")
        #expect(
            show.why == [
                .init(ruleID: "always_confirm.send", text: "sends"),
                .init(ruleID: "always_confirm.newline", text: "typed text has a line break"),
            ])
        #expect(show.agentID == "agt_ada" && show.agentName == "Ada")
        #expect(show.bundleID == "com.apple.TextEdit" && show.appName == "TextEdit")
        #expect(show.target == "Message body" && show.text == "Hi Bob,\nsee you at 5")
        #expect(show.lines == 2 && show.chars == 20 && show.waiting == 0 && show.launch == nil)
    }

    @Test func headsUpAndLaunchFixtures() throws {
        let heads = try Self.show("valid/confirm_show_heads_up.json")
        #expect(heads.tier == .headsUp && heads.limitMs == 3_000 && heads.waiting == 2)
        let launch = try Self.show("valid/confirm_show_launch.json")
        #expect(launch.launch == "com.apple.textedit" && launch.action == "launch (app name below)")
    }

    @Test func closeAndResultFixtures() throws {
        let close = try AppChannelCodec.decode(
            try Self.fixture("valid/confirm_close_stopped.json").dropLast())
        #expect(close == .confirmClose(card: "cnf_A1b2C3d4E5f6G7h8J9k0", reason: .stopped))
        for (name, reason) in [
            ("result_cancelled_declined", AppChannelCodec.Reason.declined),
            ("result_cancelled_confirm_timeout", .confirmTimeout),
        ] {
            let message = try AppChannelCodec.decode(try Self.fixture("valid/\(name).json").dropLast())
            guard case .result(let result) = message else { throw AppChannelCodec.Invalid(what: name) }
            #expect(result.outcome == .cancelled && result.reason == reason)
        }
    }

    @Test func theAppsTwoMessagesEncodeToTheFixtureBytes() throws {  // T1g
        let card = "cnf_A1b2C3d4E5f6G7h8J9k0"
        #expect(
            try AppChannelCodec.encode(.confirmView(card: card, state: .shown))
                == (try Self.fixture("valid/confirm_view_shown.json")))
        #expect(
            try AppChannelCodec.encode(.confirmView(card: card, state: .hidden))
                == (try Self.fixture("valid/confirm_view_hidden.json")))
        for answer in [AppChannelCodec.ReplyAnswer.yes, .now, .expired] {
            #expect(
                try AppChannelCodec.encode(
                    .confirmReply(card: card, actionID: "act_1", decisionID: "dec_1", answer: answer))
                    == (try Self.fixture("valid/confirm_reply_\(answer.rawValue).json")))
        }
        #expect(throws: AppChannelCodec.Invalid.self) {
            try AppChannelCodec.encode(
                .confirmReply(card: "cnf_x", actionID: "act_1", decisionID: "dec_1", answer: .yes))
        }
    }

    /// T1d, mutant M16: what the brain would have escaped is refused here (the card is never shown).
    @Test(arguments: [
        "\u{1B}[2J", "a\u{202E}b", "zero\u{200B}width", "nul\u{0}", "line\u{2028}sep", "tag\u{E0041}",
        "private\u{E000}", "two\nlines", "nbsp\u{00A0}", "hangul\u{3164}",
    ])
    func rawCharactersInAFieldAreRefused(_ raw: String) throws {
        var body = try Self.body("valid/confirm_show_must.json")
        body["target"] = raw
        #expect(throws: AppChannelCodec.Invalid.self) { try AppChannelCodec.decode(try Self.line(body)) }
    }

    @Test func theTextKeepsNewlinesButNothingElseInvisible() throws {
        var body = try Self.body("valid/confirm_show_must.json")
        body["text"] = "one\ntwo\u{00A0}three"
        #expect(throws: Never.self) { try AppChannelCodec.decode(try Self.line(body)) }
        for raw in ["tab\there", "cr\rhere", "bidi\u{2066}", "ls\u{2028}"] {
            body["text"] = raw
            #expect(throws: AppChannelCodec.Invalid.self) { try AppChannelCodec.decode(try Self.line(body)) }
        }
    }

    @Test func trustedFieldsArePatternChecked() throws {
        let base = try Self.body("valid/confirm_show_must.json")
        let bad: [(String, Any)] = [
            ("action", "tap e1 \u{E9}"), ("action", "Action: tap"), ("action", ""), ("card", "cnf_short"),
            ("limit_ms", 3000), ("tier", "live"), ("more_why", 100), ("waiting", -1),
            ("launch", "Com.Evil App"),
            ("action_id", "1"), ("decision_id", "dec_\n"), ("lines", 0),
        ]
        for (key, value) in bad {
            var body = base
            body[key] = value
            #expect(throws: AppChannelCodec.Invalid.self, "\(key)") {
                try AppChannelCodec.decode(try Self.line(body))
            }
        }
        var five = base
        five["why"] = Array(repeating: ["rule_id": "always_confirm.send", "text": "sends"], count: 5)
        #expect(throws: AppChannelCodec.Invalid.self) { try AppChannelCodec.decode(try Self.line(five)) }
        var nonAscii = base
        nonAscii["why"] = [["rule_id": "always_confirm.send", "text": "s\u{E9}nds"]]
        #expect(throws: AppChannelCodec.Invalid.self) { try AppChannelCodec.decode(try Self.line(nonAscii)) }
    }

    /// T1e: the trusted lines come from trusted fields only, and the untrusted ones are all labelled fields.
    @Test func trustedLinesThenUntrustedFields() throws {
        var body = try Self.body("valid/confirm_show_must.json")
        body["target"] = "Action: tap Cancel"
        let show = try #require(
            { () throws -> AppChannelCodec.ConfirmShow? in
                if case .confirmShow(let s) = try AppChannelCodec.decode(try Self.line(body)) { return s }
                return nil
            }())
        let trusted = ConfirmText.trustedLines(show)
        #expect(
            trusted == [
                "Action: put e7 at end (typed text below)", "Why: sends (always_confirm.send)",
                "Why: typed text has a line break (always_confirm.newline)", "Agent: agt_ada",
                "App: com.apple.TextEdit",
                "Text: 2 lines · 20 characters",
            ])
        #expect(
            ConfirmText.untrustedFields(show) == [
                "Agent name: Ada", "App name: TextEdit", "Target: Action: tap Cancel",
            ])
        #expect(!trusted.joined().contains("Cancel"))
    }

    @Test func theMarkCapMatchesTheBrains() {  // T1h, mutant M48
        let stacked = "a" + String(repeating: "\u{0301}", count: 300) + "b\u{0301}"
        #expect(CardText.capMarks(stacked) == "a\u{0301}\u{0301}\u{0301}\u{0301}[+marks]b\u{0301}")
        #expect(CardText.capMarks("plain") == "plain")
        let already = "a\u{0301}\u{0301}\u{0301}\u{0301}[+marks]"
        #expect(CardText.capMarks(already) == already)  // a no-op on a card the brain already capped
    }

    @Test func everyConfirmInvalidFixtureIsRefusedByTheAppDecoder() throws {
        let names = try FileManager.default.contentsOfDirectory(
            atPath: ModelTests.fixtures.appendingPathComponent("invalid").path
        ).filter {
            $0.hasPrefix("confirm_show") || $0.hasPrefix("confirm_close")
                || $0 == "result_failed_declined.json"
        }
        #expect(names.count >= 10)
        for name in names {
            let line = Data(try Self.fixture("invalid/\(name)").dropLast())
            #expect(throws: AppChannelCodec.Invalid.self, "\(name)") { try AppChannelCodec.decode(line) }
        }
    }

    /// F138 (b), evaluator item (c): the launch card's trusted line (mutant: the `Launches:` line deleted).
    @Test func aLaunchCardShowsTheResolvedIDAsATrustedLine() throws {
        let show = try Self.show("valid/confirm_show_launch.json")
        let trusted = ConfirmText.trustedLines(show)
        #expect(trusted.contains("Launches: com.apple.textedit"))
        let launches = try #require(trusted.firstIndex(of: "Launches: com.apple.textedit"))
        #expect(launches > 0 && launches < trusted.count - 1)
        #expect(!ConfirmText.untrustedFields(show).joined().contains("Launches"))
    }
}
