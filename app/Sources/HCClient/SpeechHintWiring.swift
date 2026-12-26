import Foundation

/// 2026-12-26: the live pieces of the on-device hints (`SpeechHintSource`).
enum SpeechHintWiring {
    /// How often the front app is checked while an utterance is open (no NSWorkspace notifications here:
    /// G-O7 keeps run-loop assumptions out of the client).
    static let frontPollMs = 500

    /// The front app's map labels: the front app's current map (only if one was built), nothing in Private
    /// mode, from a private browsing window (seam review M(b)) or when the front app is unknown.
    static func frontLabels(
        store: MapStore?, front: @escaping @Sendable () -> Int32?, privateOn: @escaping @Sendable () -> Bool,
        privateWindow: @escaping @Sendable (Int32) -> Bool
    ) -> @Sendable () -> [String] {
        { () -> [String] in
            guard !privateOn(), let store, let pid = front(), !privateWindow(pid) else { return [] }
            return SpeechHintSource.labels(store.current(pid))
        }
    }

    /// Runs until cancelled: while `listening()`, reads the front pid every `frontPollMs` and calls `changed`
    /// when it differs from the one seen at the utterance's start. Idle: nothing is read.
    static func watchFront(
        listening: @escaping @Sendable () -> Bool, front: @escaping @Sendable () -> Int32?,
        changed: @escaping @Sendable () -> Void
    ) -> Task<Void, Never> {
        Task.detached(priority: .utility) {
            var watch = FrontWatch()
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(frontPollMs))
                if watch.step(listening: listening(), front: listening() ? front() : nil) { changed() }
            }
        }
    }
}

/// The pure part of the front-app watch: a change is a known pid different from the last known one in the same
/// utterance; going idle forgets it, so the next utterance starts fresh (its start already read the hints).
struct FrontWatch: Equatable {
    var last: Int32?

    mutating func step(listening: Bool, front: Int32?) -> Bool {
        guard listening else {
            last = nil
            return false
        }
        guard let front else { return false }
        defer { last = front }
        return last != nil && last != front
    }
}
