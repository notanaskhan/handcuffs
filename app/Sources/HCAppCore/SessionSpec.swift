import Foundation

/// F101 (§ 3.2, guardrail G-A2): what the app spawns for one session tree. Exactly two fields: where the brain
/// is and its environment. There is no Live field: F120 adds one, built only by its confirmation flow.
public struct SessionSpec: Sendable, Equatable {
    public let brain: BrainLocation
    public let env: BrainEnvironment

    public init(brain: BrainLocation, env: BrainEnvironment) {
        self.brain = brain
        self.env = env
    }

    /// The brain's argv: `<brain> session` (it takes no arguments; F036's phrase path can't run without one).
    public var arguments: [String] { [brain.path, "session"] }

    /// F107 (K4): the same spec without its keys, for anything the host keeps after the spawn.
    func withoutKeys() -> SessionSpec { SessionSpec(brain: brain, env: env.withoutKeys()) }
}

/// The brain executable `BrainLocator` accepted (its memberwise init is internal: only the locator makes one).
public struct BrainLocation: Sendable, Equatable {
    public let path: String
}

/// F101 (I9, M17/M43): the brain's whole environment, an allowlist of the app's own plus the two descriptor
/// numbers. Never the app's whole environment; never PYTHON* or DYLD_*.
/// F107 (K1/K2, R6/R7; ADR 0042): plus the provider keys read from the Keychain for this spawn, under their fixed
/// `HC_<PROVIDER>_KEY` names only. The keys are internal, render as `<redacted>` (`strings` included), and reach
/// a C string only in `withEnvp`, which only the launcher calls (G-K2); an `HC_*` key in the app's own
/// environment is never copied.
public struct BrainEnvironment: Sendable, Equatable {
    public static let keep = ["HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE"]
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
        self.values = values
        self.keys = keys
    }

    private init(values: [String: String]) {
        self.values = values
        keys = .empty
    }

    func withoutKeys() -> BrainEnvironment { BrainEnvironment(values: values) }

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
                Self.wipe(pointer, count)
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
