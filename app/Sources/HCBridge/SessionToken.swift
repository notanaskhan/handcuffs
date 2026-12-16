import Darwin

/// A secret string (the session token or the ticket key). `description`, `debugDescription` and `dump`
/// (Mirror) all redact it; the value is reachable only through `withValue`.
public struct RedactedSecret: Sendable, Equatable, CustomStringConvertible, CustomDebugStringConvertible,
    CustomReflectable
{
    private let value: String

    init(_ value: String) {
        self.value = value
    }

    public func withValue<R>(_ body: (String) throws -> R) rethrows -> R {
        try body(value)
    }

    public var description: String { "<redacted>" }
    public var debugDescription: String { "<redacted>" }
    public var customMirror: Mirror { Mirror(self, children: [], displayStyle: .struct) }
}

/// The per-launch session token the brain passes in `HC_SESSION_TOKEN` (ADR 0003).
public struct SessionToken: Sendable, Equatable, CustomStringConvertible, CustomDebugStringConvertible,
    CustomReflectable
{
    public static let variable = "HC_SESSION_TOKEN"

    let secret: RedactedSecret

    /// Validates without touching the environment (tests, and the inherited-fd path later).
    public init(validating value: String) throws(BridgeError) {
        guard Self.isHex64(value) else { throw .badToken }
        secret = RedactedSecret(value)
    }

    /// Reads `HC_SESSION_TOKEN` and removes it from the process environment, valid or not, so no child
    /// process inherits it. Call first thing in `main`, before any thread exists: `unsetenv` is not
    /// thread-safe (POSIX).
    public static func take() throws(BridgeError) -> SessionToken {
        let value = getenv(variable).map { String(cString: $0) }
        return try take(environment: value.map { [variable: $0] } ?? [:], unset: { _ = unsetenv($0) })
    }

    /// `take()` with the environment and `unsetenv` injected.
    public static func take(environment: [String: String], unset: (String) -> Void) throws(BridgeError)
        -> SessionToken
    {
        let value = environment[variable]
        unset(variable)
        guard let value else { throw .missingToken }
        return try SessionToken(validating: value)
    }

    static func isHex64(_ value: String) -> Bool {
        let bytes = Array(value.utf8)
        return bytes.count == 64
            && bytes.allSatisfy { (0x30...0x39).contains($0) || (0x61...0x66).contains($0) }
    }

    public var description: String { "SessionToken(<redacted>)" }
    public var debugDescription: String { description }
    public var customMirror: Mirror { Mirror(self, children: [], displayStyle: .struct) }
}
