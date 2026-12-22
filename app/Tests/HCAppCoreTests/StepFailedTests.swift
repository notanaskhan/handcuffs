import Testing

@testable import HCAppCore

/// chrome-typing (app channel 1.8): live, "open youtube in a new tab" in Chrome showed "✓ Typing into Google
/// Chrome" three times and ended "Partly finished: 3 not allowed." The client had failed each `put … replace`
/// (`set` was unsupported); nothing was denied. A step the app couldn't do never keeps a check, and the end line
/// says the steps didn't go through.
@Suite struct StepFailedTests {
    typealias G = GraphiteModelTests

    static func result(_ outcome: AppChannelCodec.Outcome, _ reason: AppChannelCodec.Reason?, denied: Int)
        -> AppChannelCodec.TaskResult
    {
        .init(task: G.id, agent: "agt_cli", outcome: outcome, reason: reason, planned: 1, denied: denied)
    }

    @Test func aFailedStepReplacesItsActingLineWithACross() {
        let feed = G.feed()
        feed.task(G.progress(1, .keys), mode: .live, now: 1)
        feed.task(G.progress(2, .put, label: "Address and search bar"), mode: .live, now: 2)
        feed.task(G.progress(2, .put, .failed, label: "Address and search bar"), mode: .live, now: 2.1)
        #expect(feed.steps.map(\.status) == [.done, .failed])
        #expect(feed.steps[1].text == "Couldn't type into “Address and search bar”")
        feed.task(G.progress(3, .look), mode: .live, now: 3)  // the next step leaves the cross alone
        #expect(feed.steps.map(\.status) == [.done, .failed, .current])
        feed.task(.brain(.result(Self.result(.partial, .stepsFailed, denied: 1))), mode: .live, now: 4)
        #expect(!feed.steps.contains { $0.status == .done && $0.text.hasPrefix("Couldn't") })
        #expect(feed.ending == .note("Partly finished: 1 step didn't go through."))
    }

    @Test func aFailedLineWithNoCurrentStepIsAddedNotLost() {
        let feed = G.feed()
        feed.task(G.progress(1, .tap, .failed, label: "Go"), mode: .live, now: 1)
        #expect(feed.steps.map(\.status) == [.failed])
    }

    @Test func theBarLinesSayDidntGoThroughNotNotAllowed() {
        let line = TaskLines.progress(
            .init(
                task: G.id, agent: "agt_cli", app: "com.google.Chrome", step: 2, verb: .put, kind: .failed,
                label: "Address and search bar"))
        #expect(line == "2. Didn't go through: type into \"Address and search bar\"")
        #expect(
            TaskLines.result(Self.result(.partial, .stepsFailed, denied: 3), mode: .live)
                == "Partly finished: 3 steps didn't go through.")
        #expect(
            TaskLines.result(Self.result(.partial, nil, denied: 3), mode: .live)
                == "Partly finished: 3 not allowed.")
    }

    @Test func theCodecTakesTheFailedKind() throws {
        #expect(AppChannelCodec.Kind(rawValue: "failed") == .failed)
    }
}
