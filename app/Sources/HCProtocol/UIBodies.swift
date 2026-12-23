// Client UI and focus bodies (defs.schema.json): overlay, confirm_show, confirm_reply, focus_changed,
// user_activity.

public struct OverlayBody: Codable, Sendable, Equatable {
    @Nullable public var cursor: Point?
    @Nullable public var notice: String?
    public var colour: String
    @Nullable public var avatar: String?
}

public enum ConfirmTier: String, Codable, Sendable {
    case must
    case headsUp = "heads_up"
}

public struct ConfirmShowBody: Codable, Sendable, Equatable {
    public var confirmId: String
    public var actionId: String
    public var tier: ConfirmTier
    public var agentName: String
    public var appName: String
    @Nullable public var targetLabel: String?
    @Nullable public var text: String?
    /// Set for heads_up, null for must (schema rule).
    @Nullable public var countdownMs: Int?
    public var timeoutMs: Int
}

public enum ConfirmAnswer: String, Codable, Sendable {
    case yes, no, now, cancel, expired
}

public struct ConfirmReplyBody: Codable, Sendable, Equatable {
    public var confirmId: String
    public var answer: ConfirmAnswer
}

public struct FocusChangedBody: Codable, Sendable, Equatable {
    @Nullable public var fromBundleId: String?
    public var toBundleId: String
}

public enum ActivityKind: String, Codable, Sendable {
    case key, mouse
}

public struct UserActivityBody: Codable, Sendable, Equatable {
    public var bundleId: String
    public var kind: ActivityKind

    public init(bundleId: String, kind: ActivityKind) {
        self.bundleId = bundleId
        self.kind = kind
    }
}
