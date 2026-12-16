import HCProtocol

/// Whether to walk, and the observation body that carries the reach code (defs.schema.json observation).
public enum ObservationGate {
    /// Walk the AX tree only when the app is reachable.
    public static func shouldWalk(_ code: ReachCode) -> Bool {
        code == .ok
    }

    /// Builds an observation body that always satisfies the schema's cross-field rules.
    ///
    /// - `app.bundleId` comes from `reach` (the bundle it was verified against). If the caller's
    ///   `app.bundleId` differs, the body is `not_running` with a null pid for the caller's bundle.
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
        // A result checked for another bundle verifies nothing about this app: report it not running.
        let reach =
            app.bundleId == reach.bundleID
            ? reach : ReachResult(code: .notRunning, pid: nil, bundleID: app.bundleId, launchDate: nil)
        let verified = AppRef(
            bundleId: reach.bundleID, pid: reach.code == .notRunning ? nil : reach.pid.map(Int.init),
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
