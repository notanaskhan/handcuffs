// F191 (protocol v1.12, ADR 0061): the app catalog request and its answer. Agent-scoped. Names are untrusted
// and unrestricted on the wire (the brain scrubs them); no paths, icons or versions. Reprs print counts only
// (Redaction.swift): names and bundle ids are personal data and never logged.

/// brain → client: list the apps this task may open or switch to. `privateApp` is always nil from the brain;
/// a request naming an app latches the client's Private mode latch (like `observe`) and is refused.
public struct AppsBody: Codable, Sendable, Equatable {
    @Nullable public var privateApp: String?

    public init(privateApp: String?) {
        self.privateApp = privateApp
    }
}

public enum AppsStatus: String, Codable, Sendable {
    case listed, refused
}

public enum AppsRefusal: String, Codable, Sendable {
    case privateMode = "private_mode"
}

/// One app: installed under LaunchTrust's roots, running as a regular app, or both.
public struct CatalogEntry: Codable, Sendable, Equatable {
    public static let nameMax = 128
    public static let pidsMax = 16
    public var bundleId: String
    /// At most 128 Unicode scalars, or nil when unknown.
    @Nullable public var name: String?
    /// Ascending, unique, at most 16.
    public var pids: [Int64]
    public var installed: Bool

    public init(bundleId: String, name: String?, pids: [Int64], installed: Bool) {
        self.bundleId = bundleId
        self.name = name
        self.pids = pids
        self.installed = installed
    }
}

/// client → brain: `listed` (at most 2,000 entries, sorted by bundle id) or `refused/private_mode` (none).
public struct AppsResultBody: Codable, Sendable, Equatable {
    public static let appsMax = 2000
    /// The envelope id of the `apps` this answers.
    public var replyTo: String
    public var status: AppsStatus
    @Nullable public var reason: AppsRefusal?
    public var truncated: Bool
    public var apps: [CatalogEntry]

    public init(
        replyTo: String, status: AppsStatus, reason: AppsRefusal?, truncated: Bool, apps: [CatalogEntry]
    ) {
        self.replyTo = replyTo
        self.status = status
        self.reason = reason
        self.truncated = truncated
        self.apps = apps
    }

    /// The refusal for `replyTo` (Private mode): no apps, not truncated.
    public static func refused(replyTo: String) -> AppsResultBody {
        AppsResultBody(replyTo: replyTo, status: .refused, reason: .privateMode, truncated: false, apps: [])
    }
}
