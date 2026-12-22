import Testing

@testable import HCAppCore

/// launch-live (human 2026-12-22, "open youtube in chrome" typed with Cursor in front): the panel said
/// "Opening Grok Build" and ended "I couldn't see Grok Build's window". A launch line names the app being
/// opened (the brain sends its bundle id), never the task's own app; once a step runs in another app (the task
/// moved there), the ending names that app.
@Suite struct StepFeedAppTests {
    typealias G = GraphiteModelTests
    static let cursor = "com.todesktop.230313mzl4w4u92"

    static func feed() -> StepFeed {
        let names = [cursor: "Grok Build", "com.google.Chrome": "Google Chrome"]
        let feed = StepFeed(names: { names[$0] })
        feed.started(id: G.id, text: "open youtube in chrome", appName: "Grok Build", appBundle: cursor)
        return feed
    }

    static func failed(_ reason: AppChannelCodec.Reason, app: String, worked: String? = nil)
        -> StepFeed.Ending
    {
        .failed(
            HumanError.of(
                .init(task: G.id, agent: "agt_cli", outcome: .failed, reason: reason, planned: 2, denied: 0),
                app: app, worked: worked))
    }

    @Test func aLaunchLineNamesTheLaunchedApp() {
        let feed = Self.feed()
        feed.task(G.progress(1, .launch), mode: .live, now: 1)
        #expect(feed.steps.map(\.text) == ["Opening Google Chrome…"])
    }

    @Test func aLaunchLineNeverNamesTheTasksOwnApp() {
        let feed = Self.feed()
        feed.task(G.progress(1, .launch, app: Self.cursor), mode: .live, now: 1)
        #expect(feed.steps.map(\.text) == ["Opening the app…"])
    }

    @Test func theEndingNamesTheAppTheTaskMovedTo() {
        let feed = Self.feed()
        feed.task(G.progress(1, .launch), mode: .live, now: 1)
        feed.task(G.progress(2, .keys), mode: .live, now: 2)
        feed.task(G.result(.failed, .unreachable), mode: .live, now: 3)
        // interact: the launch went through, so the ending says so (never "Nothing was done.")
        #expect(
            feed.ending == Self.failed(.unreachable, app: "Google Chrome", worked: "Opened Google Chrome"))
    }

    @Test func theEndingKeepsTheTaskAppWhileNothingMoved() {
        let feed = Self.feed()
        feed.task(G.progress(1, .keys, app: Self.cursor), mode: .live, now: 1)
        feed.task(G.result(.failed, .unreachable), mode: .live, now: 2)
        #expect(feed.ending == Self.failed(.unreachable, app: "Grok Build"))
    }
}
