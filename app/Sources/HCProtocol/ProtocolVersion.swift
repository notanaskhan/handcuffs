/// Wire protocol major version shared with the brain (plan.md section 3).
public enum ProtocolVersion {
    public static let major = 1
    /// Lockstep with the brain's PROTOCOL_MINOR (F136): brain and client ship together; minors must match.
    public static let minor = 18  // file-tools: the `files` member (vision-p2 16; 17 is media/window tools)
}
