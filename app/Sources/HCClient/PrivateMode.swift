import HCProtocol

/// Private mode on the client (F042, spec US-12 and S-13): only one app may be observed.
///
/// The brain refuses every other target first. This latch is the client's own check, so a forged or buggy
/// observe still reads nothing. It starts from `HC_PRIVATE_APP`, which the brain sets at spawn only for a
/// private run:
/// - absent → `off`;
/// - a bundle id → `app`;
/// - anything else → `invalid`, which refuses every request (fail closed).
///
/// With no env value, the first request that carries `private_app` latches it for the life of the process
/// (an invalid value latches `invalid`). Nothing ever unlatches it. Once latched, a request is admitted
/// only when both its `private_app` and its target bundle id are exactly the latched app. Bundle ids
/// compare byte for byte, with no casefolding and no Unicode equivalence: one rule, as in the brain.
///
/// F049's act handler must consult this same latch to refuse acts on any other app or pid.
public struct PrivateLatch: Sendable, Equatable {
    public enum State: Sendable, Equatable {
        case off
        case app(String)
        case invalid
    }

    public static let environmentKey = "HC_PRIVATE_APP"
    public private(set) var state: State

    public init() {
        state = .off
    }

    public init(environment: [String: String]) {
        guard let value = environment[Self.environmentKey] else {
            state = .off
            return
        }
        state = Self.isBundleID(value) ? .app(value) : .invalid
    }

    /// The latched app, if any.
    public var app: String? {
        if case .app(let only) = state { return only }
        return nil
    }

    /// Whether `request` may be observed. A request carrying `private_app` while `off` latches it first.
    public mutating func admits(_ request: ObserveBody) -> Bool {
        if case .off = state {
            guard let wanted = request.privateApp else { return true }
            state = Self.isBundleID(wanted) ? .app(wanted) : .invalid
        }
        guard case .app(let only) = state, let wanted = request.privateApp else { return false }
        return Self.same(wanted, only) && Self.same(request.app.bundleId, only)
    }

    /// F191: a request that names `wanted` while `off` latches it (a bad id latches `invalid`), as `admits`
    /// does for an observe. Never unlatches.
    public mutating func latch(_ wanted: String) {
        guard case .off = state else { return }
        state = Self.isBundleID(wanted) ? .app(wanted) : .invalid
    }

    /// Byte-for-byte equality (Swift's `==` on String uses canonical equivalence).
    public static func same(_ lhs: String, _ rhs: String) -> Bool {
        lhs.utf8.elementsEqual(rhs.utf8)
    }

    /// The schema's `bundle_id`: 1 to 255 of `A-Z a-z 0-9 . -`, nothing else (no newline).
    public static func isBundleID(_ text: String) -> Bool {
        let bytes = Array(text.utf8)
        guard (1...255).contains(bytes.count) else { return false }
        return bytes.allSatisfy { byte in
            (0x41...0x5A).contains(byte) || (0x61...0x7A).contains(byte) || (0x30...0x39).contains(byte)
                || byte == 0x2E || byte == 0x2D
        }
    }
}
