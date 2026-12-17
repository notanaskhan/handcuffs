/// F180 (contract § 3.1, test step 6; launch.md L17): the last tasks, in memory only. Newest first, at most
/// `capacity`. Each entry keeps the cleaned task text, the target app's name and the outcome once it is known.
/// Nothing here is written anywhere: the history is gone when the app quits (persisted history is F118).
public struct TaskHistory: Sendable, Equatable {
    public static let capacity = 10

    public struct Entry: Sendable, Equatable {
        public let taskID: String
        public let text: String
        public let appName: String
        public var outcome: AppChannelCodec.Outcome?
        public var endedWithoutResult = false
    }

    public private(set) var entries: [Entry] = []

    public init() {}

    public mutating func add(taskID: String, text: String, appName: String) {
        entries.insert(Entry(taskID: taskID, text: TaskInput.clean(text), appName: appName), at: 0)
        if entries.count > Self.capacity { entries.removeLast(entries.count - Self.capacity) }
    }

    public mutating func finish(taskID: String, outcome: AppChannelCodec.Outcome?) {
        guard let index = entries.firstIndex(where: { $0.taskID == taskID }) else { return }
        entries[index].outcome = outcome
        entries[index].endedWithoutResult = outcome == nil
    }

    /// One display row: sanitised text and app name inside a fixed template.
    public static func row(_ entry: Entry) -> String {
        let outcome: String
        switch entry.outcome {
        case .done?: outcome = "planned"
        case .partial?: outcome = "partly planned"
        case .failed?: outcome = "could not do it"
        case .stopped?: outcome = "stopped"
        case .cancelled?: outcome = "cancelled"
        case nil: outcome = entry.endedWithoutResult ? "ended" : "…"
        }
        return "\(AppText.sanitise(entry.text)) · \(AppText.sanitise(entry.appName)) · \(outcome)"
    }
}
