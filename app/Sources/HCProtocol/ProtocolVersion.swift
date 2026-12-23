/// Wire protocol major version shared with the brain (plan.md section 3).
public enum ProtocolVersion {
    public static let major = 1
    /// Lockstep with the brain's PROTOCOL_MINOR (F136): brain and client ship together; minors must match.
    public static let minor = 19  // v0.2 merge: hit_facts.site (18 files, 17 media/window, 16 vision-p2)
}
