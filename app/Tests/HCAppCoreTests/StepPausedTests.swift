import Testing

@testable import HCAppCore

/// vision-p2 (app channel 1.11): the computer-use loop yields to the user's own mouse or keyboard. The panel
/// shows one transient "Paused — you're using the Mac" line (never a step, never a check), which the next step
/// line replaces.
@Suite struct StepPausedTests {
    typealias G = GraphiteModelTests

    @Test func thePausedLineIsTransientAndNeverACheck() {
        let feed = G.feed()
        feed.task(G.progress(1, .tap, label: "Search"), mode: .live, now: 1)
        feed.task(G.progress(2, .wait, .paused), mode: .live, now: 2)
        feed.task(G.progress(2, .wait, .paused), mode: .live, now: 2.5)  // shown once
        #expect(feed.steps.map(\.text).last == "Paused — you're using the Mac")
        #expect(feed.steps.count == 2 && feed.steps.last?.status == .unfinished)
        feed.task(G.progress(2, .put, label: "Search"), mode: .live, now: 5)
        #expect(!feed.steps.contains { $0.text == StepText.paused })
        #expect(feed.steps.map(\.status) == [.done, .current])
    }

    @Test func theBarAndTheCodecKnowPaused() {
        #expect(AppChannelCodec.Kind(rawValue: "paused") == .paused)
        let line = TaskLines.progress(
            .init(
                task: G.id, agent: "agt_cli", app: "com.apple.Safari", step: 3, verb: .wait, kind: .paused,
                label: nil))
        #expect(line == "Paused — you're using the Mac")
    }
}
