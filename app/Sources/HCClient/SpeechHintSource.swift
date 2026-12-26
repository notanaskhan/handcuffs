import Foundation
import HCAudio

/// 2026-12-26 (human: on-device speech gets names wrong): the on-device recognizer's hint words, built at each
/// listen start from the same cached app names and Contacts first names as the cloud keyterms (ADR 0088; names
/// only while Contacts is already granted, never a prompt) plus the front app's visible control labels from its
/// live map. Labels are data, used only as recognition hints on this Mac. Nothing here is logged but counts,
/// and only when they change.
public final class SpeechHintSource: @unchecked Sendable {
    private let terms: @Sendable () -> (apps: [String], names: [String])
    private let labels: @Sendable () -> [String]
    private let onCounts: @Sendable (SpeechHints.Counts) -> Void
    private let lock = NSLock()
    private var lastCounts: SpeechHints.Counts?

    public init(
        terms: @escaping @Sendable () -> (apps: [String], names: [String]),
        labels: @escaping @Sendable () -> [String],
        onCounts: @escaping @Sendable (SpeechHints.Counts) -> Void = { _ in }
    ) {
        self.terms = terms
        self.labels = labels
        self.onCounts = onCounts
    }

    public func current() -> [String] {
        let (apps, names) = terms()
        let hints = SpeechHints.build(
            apps: [SpeechHints.assistantName] + apps, names: names, labels: labels())
        let changed: Bool = lock.withLock {
            guard lastCounts != hints.counts else { return false }
            lastCounts = hints.counts
            return true
        }
        if changed { onCounts(hints.counts) }
        return hints.words
    }

    /// Labels worth hearing from one map: named by the app (not inferred), not a secure field, one word or a
    /// two-word name, and naming no send, payment, delete or transfer (seam review M(e): a hint must never
    /// pull a mishearing toward an effectful command), in map order. `SpeechHints` cleans, dedupes and caps.
    static func labels(_ snapshot: MapSnapshot?) -> [String] {
        guard let snapshot else { return [] }
        return snapshot.elements.compactMap { element in
            guard !element.isSensitive, !element.labelIsInferred, let label = element.label, hintable(label)
            else { return nil }
            return label
        }
    }

    /// Send, pay, spend, delete and transfer words (English; whole words, case folded).
    static let effectfulWords: Set<String> = [
        "send", "post", "publish", "submit", "reply", "forward", "share", "pay", "payment", "buy", "purchase",
        "order", "checkout", "book", "subscribe", "donate", "tip", "delete", "remove", "erase", "trash",
        "discard",
        "transfer", "wire", "withdraw", "confirm",
    ]

    static func hintable(_ label: String) -> Bool {
        let words = label.lowercased().split(whereSeparator: { !$0.isLetter && !$0.isNumber })
        guard !words.isEmpty, words.count <= 2 else { return false }
        return !words.contains { effectfulWords.contains(String($0)) }
    }
}

/// The front app's labels, bound late: the voice wiring starts before the live map exists.
final class LateLabels: @unchecked Sendable {
    private let lock = NSLock()
    private var read: (@Sendable () -> [String])?

    func set(_ read: @escaping @Sendable () -> [String]) { lock.withLock { self.read = read } }

    func current() -> [String] { lock.withLock { read }?() ?? [] }
}
