import CoreGraphics
import Testing

@testable import HCAppCore

/// Graphite (human 2026-12-22, docs/design.md direction A): the display name, the step feed, the Tile's state
/// rule, the caption and the panel's placement, on plain values (no AppKit, no clock but the one passed in).
@Suite struct GraphiteModelTests {
    static let id = "tsk_0000000000000001"

    static func progress(
        _ step: Int, _ verb: AppChannelCodec.Verb, _ kind: AppChannelCodec.Kind = .acting,
        label: String? = nil,
        app: String = "com.google.Chrome", task: String = id
    ) -> TaskEvent {
        .brain(
            .progress(
                .init(
                    task: task, agent: "agt_cli", app: app, step: step, verb: verb, kind: kind, label: label))
        )
    }

    static func result(
        _ outcome: AppChannelCodec.Outcome, _ reason: AppChannelCodec.Reason? = nil, task: String = id
    ) -> TaskEvent {
        .brain(
            .result(
                .init(task: task, agent: "agt_cli", outcome: outcome, reason: reason, planned: 2, denied: 0)))
    }

    static func feed() -> StepFeed {
        let feed = StepFeed(names: { $0 == "com.google.Chrome" ? "Google Chrome" : nil })
        feed.started(id: id, text: "Play lo-fi music on YouTube", appName: "Google Chrome")
        return feed
    }

    // --- the name ----------------------------------------------------------------------------------------

    @Test func theBuiltInAgentIsShownAsHouseflyAndOthersKeepTheirNames() {
        #expect(AgentName.defaultName == "Housefly")
        #expect(AgentName.shown(id: "agt_cli", name: "cli") == AgentName.current)
        #expect(AgentName.shown(id: nil, name: "cli") == AgentName.current)
        #expect(AgentName.shown(id: "agt_mail", name: "Mailer") == "Mailer")
        #expect(AgentName.shown(id: "agt_mail", name: nil) == nil)
        #expect(AppText.placeholder(agent: nil) == "What should \(AgentName.current) do?")
    }

    @Test func aConfiguredNameIsCleanedOrIgnored() {
        #expect(AgentName.clean(nil) == nil)
        #expect(AgentName.clean("  \u{202E}  ") == nil)
        #expect(AgentName.clean("Nova\nBot") == "Nova Bot")
        // cut to the cap, plus "…"
        #expect(AgentName.clean(String(repeating: "x", count: 40))?.count == AgentName.maxLength + 1)
    }

    // --- step text ---------------------------------------------------------------------------------------

    @Test func stepsReadAsPresentContinuousWithQuotedLabels() {
        func line(_ verb: AppChannelCodec.Verb, _ kind: AppChannelCodec.Kind, _ label: String?) -> String {
            StepText.line(
                .init(
                    task: Self.id, agent: "agt_cli", app: "a.b", step: 1, verb: verb, kind: kind, label: label
                ),
                app: "Chrome")
        }
        #expect(line(.launch, .acting, nil) == "Opening Chrome…")
        #expect(line(.tap, .acting, "Send") == "Clicking “Send”…")
        #expect(line(.put, .acting, "Search") == "Typing into “Search”…")
        #expect(line(.keys, .acting, nil) == "Pressing keys in Chrome…")
        #expect(line(.tap, .wouldDo, "Send") == "Would click “Send”")
        #expect(line(.tap, .denied, "Buy") == "Not allowed: click “Buy”")
        #expect(line(.tap, .asking, "Send") == "Waiting for your OK to click “Send”")
        #expect(line(.tap, .acting, "a\u{202E}b\nc") == "Clicking “ab c”…")
        #expect(StepText.done(task: "Play lo-fi music") == "Done: play lo-fi music")
        #expect(StepText.done(task: "OK the alert") == "Done: OK the alert")
    }

    @Test func everyFailureIsOneHumanSentenceWithoutCodes() {
        for reason in AppChannelCodec.Reason.allCases {
            let r = AppChannelCodec.TaskResult(
                task: Self.id, agent: "agt_cli", outcome: .failed, reason: reason, planned: 0, denied: 0)
            let error = HumanError.of(r, app: "Chrome")
            #expect(error.sentence.hasSuffix(".") && !error.sentence.contains("_"), "\(reason)")
            #expect(!error.detail.contains("_"), "\(reason)")
        }
        let unreachable = AppChannelCodec.TaskResult(
            task: Self.id, agent: "agt_cli", outcome: .failed, reason: .unreachable, planned: 0, denied: 0)
        #expect(HumanError.of(unreachable, app: "Chrome").sentence == "I couldn't bring up Chrome’s window.")
        // reach-any (app channel 1.9): asked to reopen, waited, still no window.
        let noWindow = AppChannelCodec.TaskResult(
            task: Self.id, agent: "agt_cli", outcome: .failed, reason: .noWindow, planned: 1, denied: 0)
        #expect(HumanError.of(noWindow, app: "Granola").sentence == "Granola didn't open a window.")
        #expect(HumanError.of(noWindow, app: nil).sentence == "The app didn't open a window.")
    }

    // --- the feed ----------------------------------------------------------------------------------------

    @Test func stepsTickOffAndTheRunEndsDone() {
        let feed = Self.feed()
        #expect(feed.running && feed.steps.isEmpty && feed.visible(now: 0))
        feed.task(Self.progress(1, .launch), mode: .live, now: 1)
        feed.task(Self.progress(2, .put, label: "Search"), mode: .live, now: 2)
        #expect(feed.steps.map(\.status) == [.done, .current])
        #expect(
            feed.steps[0].text == "Opening Google Chrome" && feed.acting(now: 2.5) && !feed.acting(now: 4))
        feed.task(Self.progress(1, .tap, task: "tsk_0000000000000009"), mode: .live, now: 3)  // another task
        #expect(feed.steps.count == 2)
        feed.task(Self.result(.done), mode: .live, now: 5)
        #expect(feed.ending == .done(summary: "Done: play lo-fi music on YouTube", undo: false))
        #expect(feed.steps.map(\.status) == [.done, .done] && !feed.running)
        #expect(
            feed.visible(now: 5 + StepFeed.doneSeconds - 0.1) && !feed.visible(now: 5 + StepFeed.doneSeconds))
    }

    @Test func rehearsalNeverSaysDone() {
        let feed = Self.feed()
        feed.task(Self.progress(1, .tap, .wouldDo, label: "Go"), mode: .rehearsal, now: 1)
        feed.task(Self.result(.done), mode: .rehearsal, now: 2)
        #expect(feed.steps.map(\.status) == [.planned])
        guard case .note(let line)? = feed.ending else {
            Issue.record("not a note")
            return
        }
        #expect(line.contains("Rehearsal") && !line.contains("Done"))
    }

    @Test func failuresStopsAndLostTreesEndHonestly() {
        let failed = Self.feed()
        failed.task(Self.progress(1, .find, label: "Search"), mode: .live, now: 1)
        failed.task(Self.result(.failed, .unreachable), mode: .live, now: 2)
        #expect(failed.steps.map(\.status) == [.unfinished])
        #expect(
            failed.ending
                == .failed(
                    HumanError.of(
                        .init(
                            task: Self.id, agent: "agt_cli", outcome: .failed,
                            reason: .unreachable, planned: 2, denied: 0), app: "Google Chrome")))
        let stopped = Self.feed()
        stopped.stopped(now: 1)
        #expect(stopped.ending == .stopped)
        stopped.task(Self.result(.done), mode: .live, now: 2)  // nothing after the end
        #expect(stopped.ending == .stopped)
        let lost = Self.feed()
        lost.task(.treeEnded(.error, stopIssued: false), mode: .live, now: 1)
        #expect(lost.ending == .failed(.endedEarly))
        let escaped = Self.feed()
        escaped.task(.treeEnded(.stopped, stopIssued: false), mode: .live, now: 1)
        #expect(escaped.ending == .stopped)
        escaped.dismiss()
        #expect(!escaped.visible(now: 1.1))
    }

    // --- the Tile ----------------------------------------------------------------------------------------

    @Test func theTileFollowsTheSignalsInPriorityOrder() {
        let feed = Self.feed()
        func tile(
            _ phase: SessionHost.Phase = .ready, mic: MicIndicator.State = .off, card: Bool = false,
            now: Double
        ) -> TileState {
            TileState.of(phase: phase, mic: mic, cardUp: card, feed: feed, now: now)
        }
        #expect(tile(now: 0) == .thinking)
        feed.task(Self.progress(1, .launch), mode: .live, now: 1)
        #expect(tile(.working(app: "Chrome"), now: 1.5) == .acting)
        #expect(tile(.working(app: "Chrome"), now: 3) == .thinking)
        #expect(tile(card: true, now: 3) == .needsYou)
        #expect(tile(mic: .listening, card: true, now: 3) == .listening)
        #expect(tile(.stopping, now: 3) == .stopped)
        feed.task(Self.result(.done), mode: .live, now: 4)
        #expect(tile(now: 5) == .done && tile(now: 4 + StepFeed.doneSeconds) == .idle)
        #expect(TileState.of(phase: .ready, mic: .off, cardUp: false, feed: nil, now: 0) == .idle)
        #expect(
            TileState.of(phase: .working(app: "x"), mic: .off, cardUp: false, feed: nil, now: 0) == .thinking)
    }

    // --- caption, board, placement -------------------------------------------------------------------------

    @Test func theCaptionShowsOnlyWhileTheMicIsOpenAndOnlyItsTail() {
        #expect(Caption(mic: .off, heard: "hello") == nil)
        #expect(Caption(mic: .opening, heard: nil)?.text == StepText.listening)
        #expect(Caption(mic: .listening, heard: "play \u{202E}music")?.text == "play music")
        let long = Caption(mic: .listening, heard: String(repeating: "word ", count: 40))
        #expect(long?.text.hasPrefix("…") == true && long!.text.count == Caption.shownTail + 1)
    }

    /// Hands-free listening (ADR 0068 amendments): the hint names the key, the transcript keeps its newest words
    /// however long it gets, and the last 10 s of the cap count down.
    @Test func theCaptionHintsTheKeysAndCountsDownToTheCap() {
        let since = 50.0
        func caption(_ heard: String?, at elapsed: Double, mic: MicIndicator.State = .listening) -> Caption? {
            Caption(mic: mic, heard: heard, hint: nil, now: since + elapsed, key: "⌃⌥V", since: since)
        }
        let quiet = caption(nil, at: 1)
        #expect(
            quiet?.text == "Listening — just talk; ⌃⌥V to stop listening, Esc to cancel"
                && quiet?.prompt == nil)
        let words = caption("book a table", at: 1)
        #expect(words?.text == "book a table" && words?.hasWords == true)
        #expect(words?.prompt == "Listening — just talk; ⌃⌥V to stop listening, Esc to cancel")
        #expect(caption("book", at: PTTWatchdog.capSeconds - 10.5)?.prompt == words?.prompt)
        #expect(
            caption("book", at: PTTWatchdog.capSeconds - 10)?.prompt
                == "Sending in 10 s — pause to send now")
        #expect(
            caption("book", at: PTTWatchdog.capSeconds - 8.2)?.prompt
                == "Sending in 9 s — pause to send now")
        #expect(
            caption("book", at: PTTWatchdog.capSeconds + 3)?.prompt
                == "Sending in 1 s — pause to send now")
        #expect(
            caption(nil, at: PTTWatchdog.capSeconds - 5)?.prompt == "Sending in 5 s — pause to send now")
        let finishing = caption("book a table", at: 30, mic: .finishing)
        #expect(finishing?.text == "book a table" && finishing?.prompt == nil)
        #expect(caption(nil, at: 30, mic: .finishing)?.text == AppText.finishing)
        #expect(
            Caption(mic: .listening, heard: nil, hint: nil, now: 1, key: "", since: 0)?.text
                == "Listening — just talk, Esc to cancel")
    }

    @Test func aLongTranscriptKeepsItsNewestWordsAndDropsControls() {
        let long = String(repeating: "early words ", count: 300) + "the \u{202E}newest\u{0007} words"
        let shown = Caption(mic: .listening, heard: long, hint: nil, now: 0, key: "⌃⌥V", since: 0)
        #expect(shown?.text.hasPrefix("…") == true && shown?.text.hasSuffix("the newest words") == true)
        #expect(shown?.text.count == Caption.shownTail + 1)
        #expect(shown?.text.unicodeScalars.contains { AppText.isHidden($0) } == false)
    }

    @Test func theBoardIsEmptyWhenNothingIsGoingOn() {
        let idle = StepBoard(feed: nil, agent: nil, tile: .idle, caption: nil, now: 0)
        #expect(idle.isEmpty && idle.agent == AgentName.current)
        let feed = Self.feed()
        feed.task(Self.result(.done), mode: .live, now: 1)
        let done = StepBoard(feed: feed, agent: "Housefly", tile: .done, caption: nil, now: 4)
        #expect(!done.isEmpty && done.remaining == 0.5)
        #expect(StepBoard(feed: feed, agent: "Housefly", tile: .idle, caption: nil, now: 8).isEmpty)
    }

    @Test func thePanelMovesToTheOtherCornerRatherThanCoverTheTarget() {
        let screen = CGRect(x: 0, y: 0, width: 1440, height: 875)
        let size = CGSize(width: 344, height: 200)
        #expect(PanelPlacement.corner(size: size, visible: screen, avoid: nil) == .right)
        let right = PanelPlacement.frame(.right, size: size, visible: screen)
        #expect(right.maxX == 1432 && right.maxY == 867)
        let window = CGRect(x: 900, y: 300, width: 540, height: 575)  // top-right window
        #expect(PanelPlacement.corner(size: size, visible: screen, avoid: window) == .left)
        let wide = CGRect(x: 0, y: 0, width: 1440, height: 875)  // covers both: stays put
        #expect(PanelPlacement.corner(size: size, visible: screen, avoid: wide) == .right)
        let leftish = CGRect(x: 0, y: 500, width: 1200, height: 375)  // covers more of the left corner
        #expect(PanelPlacement.corner(size: size, visible: screen, avoid: leftish) == .right)
        #expect(
            PanelPlacement.appKit(CGRect(x: 10, y: 20, width: 100, height: 50), primaryHeight: 900)
                == CGRect(x: 10, y: 830, width: 100, height: 50))
    }
}
