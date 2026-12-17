import Foundation
import HCProtocol
import HCReach

/// The process an observation verified (pid, bundle id, launch date), kept by `ObserveService` so the act
/// path can tell a reused pid (F179 R9).
public struct VerifiedApp: Sendable, Equatable {
    public let pid: Int32
    public let bundleID: String
    public let launchDate: Date?

    public init(pid: Int32, bundleID: String, launchDate: Date?) {
        self.pid = pid
        self.bundleID = bundleID
        self.launchDate = launchDate
    }
}

/// F179 (d): the reach check right before every act, fresh each time (no stored result anywhere in this
/// type: guardrail G8). It runs `Reach.check` (window-server stage evidence, AX only narrowing) for the act's
/// pid and bundle, and the pid's launch date must be the one the session's last observation verified.
/// Anything else is unreachable; the act handler then answers `refused/unreachable` and posts nothing.
public enum PreActReach {
    public enum Outcome: Sendable, Equatable {
        case reachable
        /// A content-free code for the client event log: a reach code, or `no_pid`, `unverified`,
        /// `pid_reused`, `not_trusted`.
        case unreachable(String)

        public var code: String {
            switch self {
            case .reachable: "ok"
            case .unreachable(let code): code
            }
        }
    }

    public static func decide(
        app: AppTarget, verified: VerifiedApp?, check: (Int32?, String) throws(ReachError) -> ReachResult
    ) -> Outcome {
        guard let raw = app.pid, let pid = Int32(exactly: raw) else { return .unreachable("no_pid") }
        // An unknown launch date can't rule out pid reuse (security review LOW): unverified too.
        guard let verified, verified.pid == pid, verified.bundleID == app.bundleId, verified.launchDate != nil
        else { return .unreachable("unverified") }
        let result: ReachResult
        do {
            result = try check(pid, app.bundleId)
        } catch {
            return .unreachable("not_trusted")
        }
        guard result.code == .ok, result.pid == pid else { return .unreachable(result.code.rawValue) }
        guard result.launchDate == verified.launchDate else { return .unreachable("pid_reused") }
        return .reachable
    }
}
