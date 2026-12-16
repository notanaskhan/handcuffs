import HCProtocol

/// Red stub: implemented in the next commit.
public enum ObservationGate {
    public static func shouldWalk(_ code: ReachCode) -> Bool {
        true
    }

    public static func assemble(
        gen: Int64, app: AppRef, reach: ReachResult, window: WindowInfo?, capability: ObservationCapability,
        elements: [Element], truncated: Bool, walkUs: Int64
    ) -> ObservationBody {
        ObservationBody(
            gen: gen, app: app, window: window, reach: reach.code, capability: capability, elements: elements,
            truncated: truncated, walkUs: walkUs)
    }
}
