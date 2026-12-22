import Testing

@testable import HCAppCore

/// interact (human 2026-12-22, app channel 1.10): live, Granola: "Clicking “Search”" ✓, "Waiting for Granola" ✓,
/// "⊘ Not allowed: look", then "The model didn't answer properly. Nothing was done." The ending must say what
/// went through and what didn't; reading is never "not allowed".
@Suite struct TruthfulEndingTests {
    typealias G = GraphiteModelTests

    static func failed(_ reason: AppChannelCodec.Reason?) -> TaskEvent {
        .brain(
            .result(
                .init(task: G.id, agent: "agt_cli", outcome: .failed, reason: reason, planned: 2, denied: 0)))
    }

    @Test func afterAStepWentThroughTheEndingNeverSaysNothingWasDone() {
        let feed = G.feed()
        feed.task(G.progress(1, .keys), mode: .live, now: 1)
        feed.task(G.progress(2, .wait), mode: .live, now: 2)
        feed.task(Self.failed(.gaveUp), mode: .live, now: 3)
        guard case .failed(let error)? = feed.ending else { return #expect(Bool(false)) }
        #expect(!error.detail.contains("Nothing was done"))
        #expect(error.detail == "Pressed keys in Google Chrome; nothing after that ran.")
    }

    @Test func whatWorkedAndWhatDidntAreBothSaid() {
        let feed = G.feed()
        feed.task(G.progress(1, .tap, label: "Search"), mode: .live, now: 1)
        feed.task(G.progress(2, .wait), mode: .live, now: 2)
        feed.task(G.progress(3, .put, .failed), mode: .live, now: 3)  // `put focus`: no label
        feed.task(Self.failed(.stepsFailed), mode: .live, now: 4)
        guard case .failed(let error)? = feed.ending else { return #expect(Bool(false)) }
        #expect(error.sentence == "Clicked “Search” in Google Chrome, but couldn't type into it.")
        #expect(feed.steps.map(\.status) == [.done, .done, .failed])  // its own line, the tap kept its check
    }

    @Test func aCutOffReplyIsNotTheAppsFault() {
        let feed = G.feed()
        feed.task(G.progress(1, .launch, app: "com.google.Chrome"), mode: .live, now: 1)
        feed.task(G.progress(2, .look), mode: .live, now: 2)
        feed.task(Self.failed(.replyCutOff), mode: .live, now: 3)
        guard case .failed(let error)? = feed.ending else { return #expect(Bool(false)) }
        #expect(error.sentence == "The model's reply was cut off.")
        #expect(error.detail == "Opened Google Chrome; nothing after that ran.")
    }

    @Test func withNothingDoneTheOldLinesStay() {
        let r = AppChannelCodec.TaskResult(
            task: G.id, agent: "agt_cli", outcome: .failed, reason: .replyUnreadable, planned: 0, denied: 0)
        #expect(HumanError.of(r, app: "Granola").sentence == "The model's reply had nothing I could run.")
        #expect(HumanError.of(r, app: "Granola").detail == "Nothing was done. Try again.")
    }

    @Test func aReadIsNeverNotAllowed() {
        for verb: AppChannelCodec.Verb in [.look, .find, .wait, .say] {
            let p = AppChannelCodec.Progress(
                task: G.id, agent: "agt_cli", app: "com.granola.app", step: 4, verb: verb, kind: .denied,
                label: nil)
            #expect(!StepText.line(p, app: "Granola").contains("Not allowed"))
            #expect(!TaskLines.progress(p).contains("Not allowed"))
        }
    }

    @Test func theNewReasonsDecode() {
        #expect(AppChannelCodec.Reason(rawValue: "reply_cut_off") == .replyCutOff)
        #expect(AppChannelCodec.Reason(rawValue: "reply_unreadable") == .replyUnreadable)
    }
}
