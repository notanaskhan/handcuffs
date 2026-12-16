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

/// The per-launch session token the brain writes to an inherited pipe named by `HC_SESSION_TOKEN_FD`
/// (ADR 0003, ADR 0004). It never travels in the environment.
public struct SessionToken: Sendable, Equatable, CustomStringConvertible, CustomDebugStringConvertible,
    CustomReflectable
{
    /// Names an inherited file descriptor holding the token. The number is not secret; the token never
    /// goes through the environment, because macOS shows a process's original exec environment to
    /// same-user processes (`ps -E`) even after `unsetenv` (ADR 0004).
    public static let variable = "HC_SESSION_TOKEN_FD"
    /// 64 hex characters plus an optional `\n`.
    static let maxBytes = 65

    let secret: RedactedSecret

    /// Validates without touching the environment or any descriptor.
    public init(validating value: String) throws(BridgeError) {
        guard Self.isHex64(value) else { throw .badToken }
        secret = RedactedSecret(value)
    }

    /// Reads the token from the descriptor named by `HC_SESSION_TOKEN_FD`, closes it, and removes the
    /// variable, valid or not. Call first thing in `main`, before any thread exists: `unsetenv` is not
    /// thread-safe (POSIX).
    public static func take() throws(BridgeError) -> SessionToken {
        let value = getenv(variable).map { String(cString: $0) }
        return try take(environment: value.map { [variable: $0] } ?? [:], unset: { _ = unsetenv($0) })
    }

    /// `take()` with the environment and `unsetenv` injected. The descriptor is real.
    public static func take(environment: [String: String], unset: (String) -> Void) throws(BridgeError)
        -> SessionToken
    {
        let value = environment[variable]
        unset(variable)
        guard let value else { throw .missingToken }
        guard let fd = parseFD(value) else { throw .badTokenFD }
        defer { Darwin.close(fd) }
        let bytes = try readToken(fd)
        let body = bytes.last == 0x0A ? Array(bytes.dropLast()) : bytes
        guard body.count == 64, let text = String(validating: body, as: UTF8.self) else { throw .badToken }
        return try SessionToken(validating: text)
    }

    /// A plain decimal descriptor number, 3 or more (never stdin/stdout/stderr).
    static func parseFD(_ value: String) -> Int32? {
        let digits = Array(value.utf8)
        guard (1...9).contains(digits.count), digits.allSatisfy({ (0x30...0x39).contains($0) }),
            let fd = Int32(value), fd >= 3
        else { return nil }
        return fd
    }

    /// Up to 65 bytes, stopping at EOF. A descriptor that can't be read is `.badTokenFD`.
    private static func readToken(_ fd: Int32) throws(BridgeError) -> [UInt8] {
        var buffer = [UInt8](repeating: 0, count: maxBytes)
        var count = 0
        while count < maxBytes {
            let got = buffer.withUnsafeMutableBytes {
                Darwin.read(fd, $0.baseAddress! + count, maxBytes - count)
            }
            if got > 0 {
                count += got
            } else if got == 0 {
                break
            } else if errno != EINTR {
                throw .badTokenFD
            }
        }
        return Array(buffer[0..<count])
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
