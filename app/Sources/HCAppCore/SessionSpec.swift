import Foundation

/// F101 (§ 3.2, guardrail G-A2): what the app spawns for one session tree: where the brain is and its
/// environment. F120 (ADR 0058, ADR 0063): `live` is true only for a spec built from a `LiveGrant` (the switch
/// model's launch grant or gated click, held by `SessionHost` for the session); its environment then carries
/// the spawn-time Live marker, the brain's only Live input. The public init is always Rehearsal; nothing
/// persists a spec.
public struct SessionSpec: Sendable, Equatable {
    public let brain: BrainLocation
    public let env: BrainEnvironment
    public let live: Bool

    public init(brain: BrainLocation, env: BrainEnvironment) {
        self.brain = brain
        self.env = env.rehearsal()
        live = false
    }

    /// F120: the one Live-capable spec, for a spawn while the session holds a grant.
    init(brain: BrainLocation, env: BrainEnvironment, grant: LiveGrant) {
        self.brain = brain
        self.env = env.live()
        live = true
        _ = grant
    }

    private init(brain: BrainLocation, keptEnv: BrainEnvironment, live: Bool) {
        self.brain = brain
        env = keptEnv
        self.live = live
    }

    /// The brain's argv: `<brain> session` (it takes no arguments; F036's phrase path can't run without one).
    /// F159: a bundled interpreter gets its fixed flags in between (`<python> -I -B -m hc session`).
    public var arguments: [String] { [brain.path] + brain.leading + ["session"] }

    /// F107 (K4): the same spec without its keys, for anything the host keeps after the spawn.
    func withoutKeys() -> SessionSpec { SessionSpec(brain: brain, keptEnv: env.withoutKeys(), live: live) }
}

/// The brain executable `BrainLocator` accepted (its memberwise init is internal: only the locator makes one).
public struct BrainLocation: Sendable, Equatable {
    public let path: String
    /// F159: the bundled interpreter's fixed flags before `session`; empty for a dev `hc` script.
    public internal(set) var leading: [String] = []
}

/// F101 (I9, M17/M43): the brain's whole environment, an allowlist of the app's own plus the two descriptor
/// numbers. Never the app's whole environment; never PYTHON* or DYLD_*.
/// F107 (K1/K2, R6/R7; ADR 0042): plus the provider keys read from the Keychain for this spawn, under their fixed
/// `HC_<PROVIDER>_KEY` names only. The keys are internal, render as `<redacted>` (`strings` included), and reach
/// a C string only in `withEnvp`, which only the launcher calls (G-K2); an `HC_*` key in the app's own
/// environment is never copied.
public struct BrainEnvironment: Sendable, Equatable {
    public static let keep = ["HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE"]
    /// F120: the spawn-time Live marker (hc session's `LIVE_ENV`); set only by `live()`, never copied.
    static let liveMarker = "HC_APP_LIVE"
    public static let channelFD: Int32 = 3
    public static let stopFD: Int32 = 4

    public let values: [String: String]
    let keys: KeySet

    public init(from app: [String: String], keys: KeySet = .empty) {
        var values: [String: String] = [:]
        for key in Self.keep {
            if let value = app[key] { values[key] = value }
        }
        values["HC_APP_FD"] = String(Self.channelFD)
        values["HC_APP_STOP_FD"] = String(Self.stopFD)
        if let client = Self.ownClient { values[Self.clientKey] = client }  // F159: never copied from `app`
        self.values = values
        self.keys = keys
    }

    private init(values: [String: String], keys: KeySet) {
        self.values = values
        self.keys = keys
    }

    func withoutKeys() -> BrainEnvironment { BrainEnvironment(values: values, keys: .empty) }

    /// F120: the same environment with the Live marker (only `SessionSpec`'s grant init calls it).
    fileprivate func live() -> BrainEnvironment {
        var copy = values
        copy[Self.liveMarker] = "1"
        return BrainEnvironment(values: copy, keys: keys)
    }

    /// F120: the same environment without the Live marker (every Rehearsal spec).
    fileprivate func rehearsal() -> BrainEnvironment {
        var copy = values
        copy[Self.liveMarker] = nil
        return BrainEnvironment(values: copy, keys: keys)
    }

    /// `KEY=value` strings, sorted (stable for tests); a key shows as `HC_X_KEY=<redacted>`. Never the envp.
    public var strings: [String] {
        let plain = values.keys.sorted().map { "\($0)=\(values[$0]!)" }
        return plain + keys.providers.map { $0.envName + "=<redacted>" }
    }

    /// The real envp (NULL-terminated) for `body`; every buffer is wiped, then freed, when `body` returns.
    /// `wipe` is a test seam (internal): it defaults to `Self.wipe` and is called once per buffer, with its full
    /// size, before the buffer is freed (mutant 14).
    func withEnvp<R>(
        wipe: (UnsafeMutablePointer<CChar>, Int) -> Void = BrainEnvironment.wipe,
        _ body: ([UnsafeMutablePointer<CChar>?]) throws -> R
    ) rethrows -> R {
        var buffers: [(UnsafeMutablePointer<CChar>, Int)] = []
        defer {
            for (pointer, count) in buffers {
                wipe(pointer, count)
                free(pointer)
            }
        }
        for name in values.keys.sorted() {
            buffers.append(Self.copy(Array((name + "=" + values[name]!).utf8)))
        }
        for provider in keys.providers {
            let prefix = Array((provider.envName + "=").utf8)
            keys.keys[provider]!.withCString { value in
                let count = strlen(value)
                let line =
                    prefix + UnsafeBufferPointer(start: value, count: count).map { UInt8(bitPattern: $0) }
                buffers.append(Self.copy(line))
            }
        }
        return try body(buffers.map { Optional($0.0) } + [nil])
    }

    /// A malloc'd NUL-terminated copy of `bytes`, and its size.
    private static func copy(_ bytes: [UInt8]) -> (UnsafeMutablePointer<CChar>, Int) {
        let count = bytes.count + 1
        let pointer = malloc(count)!.bindMemory(to: CChar.self, capacity: count)
        for (index, byte) in bytes.enumerated() { pointer[index] = CChar(bitPattern: byte) }
        pointer[bytes.count] = 0
        return (pointer, count)
    }

    /// Zeroes `count` bytes with `memset_s`, which the compiler may not elide.
    static func wipe(_ pointer: UnsafeMutablePointer<CChar>, _ count: Int) {
        _ = memset_s(pointer, count, 0, count)
    }
}
