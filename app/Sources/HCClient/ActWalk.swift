import HCAccess

/// F050 (docs/sprints/F050.md § 1 G1, ADR 0038): the act path's fresh walk of the target app, right before an
/// act. The same `Walker` and `Fingerprint` as the observe service, so a row the brain judged has the same
/// fingerprint here unless the element changed (row 14 re-resolves the target by fingerprint, exactly once).
/// `ActWiring` is its one production caller (guardrail ReverifyGuardrailTests); tests drive it on fakes.
public enum ActWalk {
    /// Every walked row with its element, or nil when the walk was cut by `isCancelled` (the stop latch) or
    /// its rows and elements don't line up. Never a partial table.
    public static func rows(
        pid: Int32, backend: some AXBackend, isCancelled: @escaping () -> Bool
    ) -> [ActWorld.WalkedRow]? {
        let walked = Walker.walk(pid: pid, backend: backend, isCancelled: isCancelled)
        guard !walked.cancelled, walked.nodes.count == walked.rows.count else { return nil }
        return zip(walked.rows, walked.nodes).map { row, node in
            ActWorld.WalkedRow(
                node: node, fingerprint: Fingerprint.make(FingerprintInput(row: row)), role: row.role,
                secure: row.secure, label: row.label, inWeb: row.inWeb == true)
        }
    }
}
