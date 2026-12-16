import HCProtocol

/// Whether to walk, and the observation body that carries the reach code (defs.schema.json observation).
public enum ObservationGate {
    /// Walk the AX tree only when the app is reachable.
    public static func shouldWalk(_ code: ReachCode) -> Bool {
        code == .ok
    }

    /// Builds an observation body that always satisfies the schema's cross-field rules.
    ///
    /// - `app.pid` is always `reach.pid` (the verified pid), never the one supplied in `app`; so it is
    ///   null for `not_running` and for a fail-closed ambiguous lookup.
    /// - For any non-ok code the walk is dropped: `elements: []`, `window: null`, `truncated: false`,
    ///   `walk_us: 0`, and `capability: "ax_partial"`. The brain must ignore `capability` unless
    ///   `reach == ok`, so no vision path starts for an unreachable app (F029 note).
    /// - `gen` comes from the caller: every observation, reachable or not, consumes one from HCClient's
    ///   single counter (F025).
    public static func assemble(
        gen: Int64, app: AppRef, reach: ReachResult, window: WindowInfo?, capability: ObservationCapability,
        elements: [Element], truncated: Bool, walkUs: Int64
    ) -> ObservationBody {
        let verified = AppRef(
            bundleId: app.bundleId, pid: reach.code == .notRunning ? nil : reach.pid.map(Int.init),
            name: app.name)
        guard shouldWalk(reach.code) else {
            return ObservationBody(
                gen: gen, app: verified, window: nil, reach: reach.code, capability: .axPartial, elements: [],
                truncated: false, walkUs: 0)
        }
        return ObservationBody(
            gen: gen, app: verified, window: window, reach: reach.code, capability: capability,
            elements: elements, truncated: truncated, walkUs: walkUs)
    }
}
