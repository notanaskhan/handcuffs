import Dispatch
import Foundation
import HCAudio
import HCProtocol

/// ADR 0088: the bounded queue between the controller's cloud tap and the brain socket.
///
/// - `accept` is called under the controller lock: it only appends and schedules (never sends, never blocks).
/// - At most `capacity` frames wait; a new frame beyond that drops the oldest waiting frame (counted per
///   utterance and reported in `audio_end.dropped`). `audio_begin` / `audio_end` are never dropped.
/// - The drain runs on its own serial queue and holds off while the bridge's unsent output is over
///   `maxBacklogBytes`, so audio never crowds out the 0.5 s heartbeat or any other message.
/// - `audio_begin` carries `keyterms()` (cached app and first names; computed elsewhere, never here).
/// Audio and keyterms are never logged or stored.
public final class CloudAudioSender: @unchecked Sendable {
    public static let capacity = 50  // 4 s of 80 ms frames
    public static let maxBacklogBytes = 256 * 1024
    public static let retry: DispatchTimeInterval = .milliseconds(20)

    let queue = DispatchQueue(label: "handcuffs.voice.cloud", qos: .userInitiated)
    private let send: @Sendable (HCMessage) -> Bool
    private let backlog: @Sendable () -> Int
    private let keyterms: @Sendable () -> [String]
    private let uptimeNs: @Sendable () -> Int64
    private let lock = NSLock()
    private var items: [CloudAudioEvent] = []
    private var frames = 0
    private var dropped: [String: Int] = [:]
    private var draining = false
    /// Messages sent and frames dropped so far (tests; counts only).
    public private(set) var sentCount = 0

    public init(
        send: @escaping @Sendable (HCMessage) -> Bool, backlog: @escaping @Sendable () -> Int,
        keyterms: @escaping @Sendable () -> [String], uptimeNs: @escaping @Sendable () -> Int64
    ) {
        self.send = send
        self.backlog = backlog
        self.keyterms = keyterms
        self.uptimeNs = uptimeNs
    }

    public var droppedTotal: Int { lock.withLock { dropped.values.reduce(0, +) } }
    public var waiting: Int { lock.withLock { items.count } }

    public func accept(_ event: CloudAudioEvent) {
        if case .abort(let id) = event {  // H1: none of a cancelled utterance's queued audio goes out
            lock.withLock {
                items.removeAll { Self.utterance($0) == id }
                frames = items.filter(Self.isFrame).count
                dropped[id] = nil
            }
            return
        }
        let schedule: Bool = lock.withLock {
            if case .frame(let id, _, _) = event {
                if frames >= Self.capacity, let oldest = items.firstIndex(where: Self.isFrame) {
                    if case .frame(let oldId, _, _) = items[oldest] { dropped[oldId, default: 0] += 1 }
                    items.remove(at: oldest)
                    frames -= 1
                }
                _ = id
                frames += 1
            }
            items.append(event)
            if draining { return false }
            draining = true
            return true
        }
        if schedule { queue.async { [weak self] in self?.drain() } }
    }

    static func utterance(_ event: CloudAudioEvent) -> String {
        switch event {
        case .begin(let id), .frame(let id, _, _), .end(let id), .abort(let id): id
        }
    }

    static func isFrame(_ event: CloudAudioEvent) -> Bool {
        if case .frame = event { return true }
        return false
    }

    /// Tests: run the queue until it is idle.
    public func flush() { queue.sync {} }

    private func drain() {
        dispatchPrecondition(condition: .onQueue(queue))
        while true {
            if backlog() > Self.maxBacklogBytes {
                queue.asyncAfter(deadline: .now() + Self.retry) { [weak self] in self?.drain() }
                return
            }
            let next: CloudAudioEvent? = lock.withLock {
                guard !items.isEmpty else {
                    draining = false
                    return nil
                }
                let event = items.removeFirst()
                if Self.isFrame(event) { frames -= 1 }
                return event
            }
            guard let next else { return }
            if let message = message(for: next), send(message) {
                lock.withLock { sentCount += 1 }
            }
        }
    }

    private func message(for event: CloudAudioEvent) -> HCMessage? {
        let ts = uptimeNs()
        switch event {
        case .begin(let id):
            let terms = Array(Self.clean(keyterms()).prefix(AudioBeginBody.maxKeyterms))
            return .audio(tsNs: ts, body: .audioBegin(AudioBeginBody(utteranceId: id, keyterms: terms)))
        case .frame(let id, let seq, let pcm):
            guard !pcm.isEmpty, pcm.count <= AudioFrameBody.maxBytes, pcm.count % 2 == 0,
                seq <= AudioFrameBody.maxSeq
            else { return nil }
            return .audio(tsNs: ts, body: .audioFrame(AudioFrameBody(utteranceId: id, seq: seq, bytes: pcm)))
        case .abort: return nil
        case .end(let id):
            let count = lock.withLock { dropped.removeValue(forKey: id) ?? 0 }
            return .audio(
                tsNs: ts,
                body: .audioEnd(AudioEndBody(utteranceId: id, dropped: min(count, AudioFrameBody.maxSeq))))
        }
    }

    /// One-line, 1–40 characters, no control characters, distinct (case-insensitive): the wire's keyterm rule.
    static func clean(_ terms: [String]) -> [String] {
        var seen = Set<String>()
        var out: [String] = []
        for term in terms {
            let text = term.split(whereSeparator: { $0 == " " }).joined(separator: " ")
            guard (1...AudioBeginBody.maxKeytermLength).contains(text.count),
                text.unicodeScalars.allSatisfy({ $0.value >= 0x20 && $0.value != 0x7F }),
                seen.insert(text.lowercased()).inserted
            else { continue }
            out.append(text)
        }
        return out
    }
}

/// ADR 0088: cloud speech keyterms: the assistant's name (`SpeechHints.assistantName`), installed app names,
/// then (only with Contacts granted) up to `maxNames` first names; at most 50. Refreshed in the background at most every `refreshSeconds`;
/// `current()` never blocks (the cached list: only the name until the first refresh).
public final class KeytermSource: @unchecked Sendable {
    public static let maxNames = 15
    public static let refreshSeconds: UInt64 = 300
    private let queue = DispatchQueue(label: "handcuffs.voice.keyterms", qos: .utility)
    private let apps: @Sendable () -> [String]
    private let names: @Sendable (Int) -> [String]
    /// Security pass: Contacts access, read at every `current()`, so a revoke takes the names out at once.
    private let contactsAllowed: @Sendable () -> Bool
    private let nowNs: @Sendable () -> UInt64
    private let lock = NSLock()
    private var cachedApps: [String] = []
    private var cachedNames: [String] = []
    private var refreshedNs: UInt64?
    private var refreshing = false

    public init(
        apps: @escaping @Sendable () -> [String], names: @escaping @Sendable (Int) -> [String],
        contactsAllowed: @escaping @Sendable () -> Bool = { true },
        nowNs: @escaping @Sendable () -> UInt64 = { DispatchTime.now().uptimeNanoseconds }
    ) {
        self.apps = apps
        self.names = names
        self.contactsAllowed = contactsAllowed
        self.nowNs = nowNs
    }

    public func current() -> [String] {
        let (apps, people) = parts()
        let combined = CloudAudioSender.clean(
            Array(([SpeechHints.assistantName] + apps).prefix(AudioBeginBody.maxKeyterms - people.count))
                + people)
        return Array(combined.prefix(AudioBeginBody.maxKeyterms))
    }

    /// The cached app names (up to 100) and, only while Contacts is granted, first names (up to `maxNames`),
    /// uncleaned; starts a refresh when stale. The on-device hints (`SpeechHintSource`) read this too.
    public func parts() -> (apps: [String], names: [String]) {
        let allowed = contactsAllowed()
        let (apps, names, stale): ([String], [String], Bool) = lock.withLock {
            let stale =
                !refreshing
                && (refreshedNs.map { nowNs() &- $0 > Self.refreshSeconds * 1_000_000_000 } ?? true)
            if stale { refreshing = true }
            if !allowed { cachedNames = [] }
            return (cachedApps, cachedNames, stale)
        }
        if stale { queue.async { [weak self] in self?.refresh() } }
        return (apps, allowed ? Array(names.prefix(Self.maxNames)) : [])
    }

    /// Tests: wait for a refresh in flight.
    public func settle() { queue.sync {} }

    private func refresh() {
        let people = contactsAllowed() ? names(Self.maxNames) : []
        let appNames = apps()
        lock.withLock {
            cachedApps = Array(appNames.prefix(AudioBeginBody.maxKeyterms * 2))
            cachedNames = Array(people.prefix(Self.maxNames))
            refreshedNs = nowNs()
            refreshing = false
        }
    }
}
