/// Wire protocol major version shared with the brain (plan.md section 3).
public enum ProtocolVersion {
    public static let major = 1
    /// Lockstep with the brain's PROTOCOL_MINOR (F136): brain and client ship together; minors must match.
    // 26 live map lists: map.lists, map_element.group, map_result.groups / texts (§ 10.3)
    // 25 live map: map / map_result, input.member map_act, args.map, input_result.map (docs/engine)
    // 24 input_result.stale_why: the stale refusal's sub-cause
    // 23 cloud speech: listen.stream, audio_begin / audio_frame / audio_end (ADR 0088)
    // 22 integrations: input.member integration, args/result integration, reason no_access (ADR 0085)
    // 21 voice: listen_status.echo (20 changed, 19 site, 18 files, 17 media/window)
    public static let minor = 30
}
