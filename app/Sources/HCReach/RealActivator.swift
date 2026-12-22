import AppKit
import Foundation

// The only code in the repo that asks macOS to activate an app (F052, ADR 0024). Compiled and
// type-checked; never called by tests. It never launches, unhides, un-minimizes or moves anything, and never
// changes a setting (guardrail: BringForwardScan). Its first rung raises through Accessibility (RealAXRaise).
//
// The ladder (human decision 2026-12-22, ADR 0024 amendment): Accessibility `AXFrontmost` first (live: macOS
// refused the plain request from the background), then activate(options: []), then activate(from:options: []).
// Cooperative activation (macOS 14+, checked 2026-12-17 against the doc JSON and the SDK 27.3 headers):
// - activate(from:options:): "Attempts to activate the application … Returns true if the request is allowed
//   by the system … doesn't guarantee app activation. For cooperative activation, the other application
//   should call yieldActivation(to:) or equivalent prior."
//   https://developer.apple.com/documentation/appkit/nsrunningapplication/activate(from:options:)
// - activate(options:): false "if the application has quit, or is not a type of application than can be
//   activated". https://developer.apple.com/documentation/appkit/nsrunningapplication/activate(options:)
// - activateIgnoringOtherApps "is deprecated in macOS 14 and will have no effect"; options are always [].
//   https://developer.apple.com/documentation/appkit/nsapplication/activationoptions/activateignoringotherapps
// - Facts: NSRunningApplication(processIdentifier:), isTerminated, isHidden, activationPolicy, launchDate.
//   https://developer.apple.com/documentation/appkit/nsrunningapplication

/// The real `ActivationBackend`.
public struct RealActivator: ActivationBackend {
    private let reader: RealFrontmost
    private let appFront: RealAppFront

    public init(frontmost: RealFrontmost = RealFrontmost(), appFront: RealAppFront = RealAppFront()) {
        reader = frontmost
        self.appFront = appFront
    }

    public func frontmost() -> Int32? { reader.ax() }

    public func report() -> FrontmostReport { reader.report() }

    public func isFrontmost(pid: Int32) -> Bool? { appFront.isFrontmost(pid: pid) }

    public func facts(pid: Int32) -> ActivationFacts? {
        guard let app = NSRunningApplication(processIdentifier: pid) else { return nil }
        return ActivationFacts(
            pid: app.processIdentifier, bundleID: app.bundleIdentifier, launchDate: app.launchDate,
            terminated: app.isTerminated, hidden: app.isHidden, regular: app.activationPolicy == .regular)
    }

    public func activate(pid: Int32, from source: Int32) -> ActivationRung {
        guard let (target, from) = Self.pair(pid, source) else { return .denied }
        if RealAXRaise.raise(pid: target.processIdentifier) { return .axFrontmost }
        // Batch A (ADR 0024 Evidence): plain worked 3/3 from a background process; from-source never did.
        if Self.plain(target) { return .plain }
        return Self.fromSource(target, from) ? .fromSource : .denied
    }

    public func probe(pid: Int32, from source: Int32, rung: ActivationRung) -> Bool {
        guard let (target, from) = Self.pair(pid, source) else { return false }
        switch rung {
        case .axFrontmost: return RealAXRaise.raise(pid: target.processIdentifier)
        case .fromSource: return Self.fromSource(target, from)
        case .plain: return Self.plain(target)
        case .denied: return false
        }
    }

    /// Both processes live and distinct.
    private static func pair(_ pid: Int32, _ source: Int32) -> (NSRunningApplication, NSRunningApplication)? {
        guard pid != source, let target = NSRunningApplication(processIdentifier: pid), !target.isTerminated,
            let from = NSRunningApplication(processIdentifier: source), !from.isTerminated
        else { return nil }
        return (target, from)
    }

    /// Rung 1, the one call site of its API.
    private static func fromSource(_ target: NSRunningApplication, _ source: NSRunningApplication) -> Bool {
        target.activate(from: source, options: [])
    }

    /// Rung 2, the one call site of its API.
    private static func plain(_ target: NSRunningApplication) -> Bool {
        target.activate(options: [])
    }
}
