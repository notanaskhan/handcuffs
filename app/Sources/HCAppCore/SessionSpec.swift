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

    func withoutKeys() -> SessionSpec { self }
}

/// The brain executable `BrainLocator` accepted (its memberwise init is internal: only the locator makes one).
public struct BrainLocation: Sendable, Equatable {
    public let path: String
}

/// F101 (I9, M17/M43): the brain's whole environment, an allowlist of the app's own plus the two descriptor
/// numbers. Never the app's whole environment; never PYTHON* or DYLD_*. F107 adds the provider keys here only.
public struct BrainEnvironment: Sendable, Equatable {
    public static let keep = ["HOME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE"]
    public static let channelFD: Int32 = 3
    public static let stopFD: Int32 = 4

    public let values: [String: String]
    let keys: KeySet = .empty

    public init(from app: [String: String], keys: KeySet = .empty) {
        var values: [String: String] = [:]
        for key in Self.keep {
            if let value = app[key] { values[key] = value }
        }
        values["HC_APP_FD"] = String(Self.channelFD)
        values["HC_APP_STOP_FD"] = String(Self.stopFD)
        self.values = values
    }

    /// `KEY=value` strings, sorted (stable for tests).
    public var strings: [String] { values.keys.sorted().map { "\($0)=\(values[$0]!)" } }

    func withEnvp<R>(_ body: ([UnsafeMutablePointer<CChar>?]) throws -> R) rethrows -> R {
        let envp = strings.map { strdup($0) } + [nil]
        defer { for pointer in envp { free(pointer) } }
        return try body(envp)
    }

    static func wipe(_ pointer: UnsafeMutablePointer<CChar>, _ count: Int) {}
}
