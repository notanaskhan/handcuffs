import Foundation

/// v1.24: why the client's pre-post check refused a step as `stale` (closed values only, never screen text), so
/// live failures are diagnosable from the steps log.
public enum StaleWhy: String, Codable, Sendable, CaseIterable {
    /// typing or keys: another app is in front
    case frontChanged = "front_changed"
    /// another app's window (or none) is under the point, or the judged pid / owner differs
    case appAtPoint = "app_at_point"
    /// the step's fingerprint no hit-test of this client judged, and the exact rule failed
    case fingerprintUnjudged = "fingerprint_unjudged"
    /// the judged element is gone and nothing stands in for it
    case judgedGoneNoTwin = "judged_gone_no_twin"
    /// two or more elements could stand in for the judged one
    case twinAmbiguous = "twin_ambiguous"
    /// the judged element's role, label, modal container or window changed
    case factsChanged = "facts_changed"
    /// the page holding it is on another host
    case siteChanged = "site_changed"
    /// another element sits between the point and the judged one (a control revealed inside it)
    case notUnder = "not_under"
    /// the judged element moved further than it may be followed
    case moved
    /// the keyboard focus is not the judged element
    case focusChanged = "focus_changed"
}
