/// Graphite: everything the floating column under the menu bar shows at one moment, as plain values (the
/// SwiftUI view in HCAppUI only draws it). The caption sits on top while push-to-talk is held; the task card
/// (header, task, steps, then the done / note / stopped / error row) shows while the feed is visible.
public struct StepBoard: Sendable, Equatable {
    public let agent: String
    public let tile: TileState
    public let caption: Caption?
    public let task: String?
    public let steps: [StepFeed.Step]
    public let ending: StepFeed.Ending?
    /// 1 → 0 over the done row's life (the 2 pt bar that drains); nil when there is no done row.
    public let remaining: Double?

    public init(
        agent: String, tile: TileState, caption: Caption?, task: String?, steps: [StepFeed.Step],
        ending: StepFeed.Ending?, remaining: Double? = nil
    ) {
        self.agent = agent
        self.tile = tile
        self.caption = caption
        self.task = task
        self.steps = steps
        self.ending = ending
        self.remaining = remaining
    }

    public init(feed: StepFeed?, agent: String?, tile: TileState, caption: Caption?, now: Double) {
        let shown = feed.map { $0.visible(now: now) } ?? false
        var remaining: Double?
        if shown, let feed, case .done? = feed.ending, let endedAt = feed.endedAt {
            remaining = max(0, min(1, 1 - (now - endedAt) / StepFeed.doneSeconds))
        }
        self.init(
            agent: AppText.header(agent: agent), tile: tile, caption: caption, task: shown ? feed?.task : nil,
            steps: shown ? feed?.steps ?? [] : [], ending: shown ? feed?.ending : nil, remaining: remaining)
    }

    /// Whether the column has anything to show (the panel is ordered out when not).
    public var isEmpty: Bool { caption == nil && task == nil }

    /// Compact trail (general-agent.md § 9, ADR 0068 amendment 2026-12-24: one progress display, no reasoning
    /// window): one line per step, only the newest `trailRows`; older ones collapse away.
    public static let trailRows = 3

    /// The rows the panel draws.
    public var trail: [StepFeed.Step] { Array(steps.suffix(Self.trailRows)) }
}
