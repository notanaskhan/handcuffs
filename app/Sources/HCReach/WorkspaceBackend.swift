import Foundation
import HCProtocol

// HCReach (F026): a read-only reachability report per observation (plan.md § 5, spike background.md
// findings 2, 12, 15). It depends on HCProtocol only, never HCAccess (plan.md § 2.2). Nothing here acts
// on, raises or moves a window.

/// The wire reach code. The enum itself lives in HCProtocol (`Reach`); this alias names it for readers.
public typealias ReachCode = Reach

/// One running process, as the OS reports it. Raw facts only.
public struct RunningApp: Sendable, Equatable {
    public var pid: Int32
    /// nil when the process has no bundle (never matches a requested bundle id).
    public var bundleID: String?
    public var name: String
    /// When the process launched (NSRunningApplication.launchDate), nil when unknown. Carried in
    /// `ReachResult` so later steps can detect pid reuse.
    public var launchDate: Date?
    /// The app bundle's path (NSRunningApplication.bundleURL), nil when unknown. F065 looks inside it for
    /// the Electron framework, read-only.
    public var bundlePath: String?

    public init(
        pid: Int32, bundleID: String?, name: String, launchDate: Date? = nil, bundlePath: String? = nil
    ) {
        self.pid = pid
        self.bundleID = bundleID
        self.name = name
        self.launchDate = launchDate
        self.bundlePath = bundlePath
    }
}

/// One window owned by a process, as the window server reports it.
public struct WindowFacts: Sendable, Equatable {
    public var ownerPID: Int32
    public var onScreen: Bool
    /// Window-server layer; 0 is the normal application window layer.
    public var layer: Int
    public var bounds: Rect
    /// `kCGWindowAlpha` (0...1), nil when absent or unreadable; nil is never stage evidence (F179 (d)).
    public var alpha: Double?

    public init(ownerPID: Int32, onScreen: Bool, layer: Int, bounds: Rect, alpha: Double?) {
        self.ownerPID = ownerPID
        self.onScreen = onScreen
        self.layer = layer
        self.bounds = bounds
        self.alpha = alpha
    }
}

/// AX state of one of the app's AX windows. Every field is `nil` when it could not be read; `nil` is
/// never evidence for any code. `Reach.check` matches it to a CG window by identical bounds.
public struct AXWindowState: Sendable, Equatable {
    public var bounds: Rect?
    public var minimized: Bool?
    public var fullscreen: Bool?

    public init(bounds: Rect?, minimized: Bool?, fullscreen: Bool?) {
        self.bounds = bounds
        self.minimized = minimized
        self.fullscreen = fullscreen
    }
}

/// The read-only OS seam. Implementations report facts and make no decisions; `Reach.check` decides.
public protocol WorkspaceBackend {
    /// The live process with this pid, or nil if none (or it has terminated).
    func runningApp(pid: Int32) -> RunningApp?
    /// Every live process with this bundle id.
    func runningApps(bundleID: String) -> [RunningApp]
    /// Windows owned by `pid`, or nil when the window list is unavailable.
    func windows(pid: Int32) -> [WindowFacts]?
    /// Whether Stage Manager is on, or nil when unknown. A preference any same-user process can write: never
    /// the only reason for `ok` (F179 (d): the strip test runs whatever it says).
    func stageManagerActive() -> Bool?
    /// Frames of the active displays in the same global top-left space as window bounds, or nil when they
    /// can't be read (then nothing is stage evidence).
    func displays() -> [Rect]?
    /// AX state of the app's windows. Must apply `timeout` (seconds) as the messaging timeout on the app
    /// element and on **each** window element before reading it (the timeout is per element), and stop
    /// reading once `budget` seconds have passed: windows not read are left out (unknown). Only called
    /// when the outcome is not already `ok`.
    func windowStates(pid: Int32, timeout: Double, budget: Double) -> [AXWindowState]
}

/// One AX attribute `WindowStateReads.collect` reads per window, in this order.
public enum WindowAttr: CaseIterable, Sendable {
    case position, size, minimized, fullscreen
}

/// One attribute read's outcome, as raw facts. `timedOut` is kAXErrorCannotComplete (a hung or dead app).
public enum WindowRead: Sendable, Equatable {
    case point(Double, Double)
    case size(Double, Double)
    case flag(Bool)
    /// Unsupported, no value, wrong type or any other failure.
    case unknown
    case timedOut
}

/// The time-boxed per-window read loop shared by real backends, kept free of AX so tests can drive it.
public enum WindowStateReads {
    /// For each window in order: apply `timeout` with `setTimeout` (skip the window if that fails), then
    /// read each `WindowAttr`. The budget (`budget` seconds since `start`) is checked before the
    /// set-timeout call and before **every** attribute read; the first `timedOut` read stops everything.
    /// A window cut short is kept with the fields it got (the rest nil, i.e. unknown). Worst case:
    /// `budget` + one call (≤ one `timeout`). F023 Rev 2 item 4.
    public static func collect<Window>(
        _ windows: [Window], timeout: Double, budget: Double, start: Double, now: () -> Double,
        setTimeout: (Window, Double) -> Bool, read: (Window, WindowAttr) -> WindowRead
    ) -> [AXWindowState] {
        var states: [AXWindowState] = []
        for window in windows {
            guard now() - start < budget else { break }
            guard setTimeout(window, timeout) else { continue }
            var reads: [WindowAttr: WindowRead] = [:]
            var stop = false
            for attr in WindowAttr.allCases {
                guard now() - start < budget else {
                    stop = true
                    break
                }
                let outcome = read(window, attr)
                if outcome == .timedOut {
                    stop = true
                    break
                }
                reads[attr] = outcome
            }
            if !reads.isEmpty { states.append(state(reads)) }
            if stop { break }
        }
        return states
    }

    /// Bounds need a finite position and a finite, non-negative size within ±1,000,000; else nil.
    static func state(_ reads: [WindowAttr: WindowRead]) -> AXWindowState {
        var bounds: Rect?
        if case .point(let x, let y)? = reads[.position], case .size(let w, let h)? = reads[.size],
            let rx = coordinate(x), let ry = coordinate(y), let rw = coordinate(w), let rh = coordinate(h),
            rw >= 0, rh >= 0
        {
            bounds = Rect(x: rx, y: ry, w: rw, h: rh)
        }
        return AXWindowState(
            bounds: bounds, minimized: flag(reads[.minimized]), fullscreen: flag(reads[.fullscreen]))
    }

    private static func coordinate(_ value: Double) -> Int? {
        guard value.isFinite, abs(value) <= 1_000_000 else { return nil }
        return Int(value.rounded())
    }

    private static func flag(_ read: WindowRead?) -> Bool? {
        if case .flag(let value)? = read { value } else { nil }
    }
}

/// Why an AX window count failed.
public enum AXCountError: Error, Equatable, Sendable {
    /// This process is not trusted for Accessibility: `kAXErrorAPIDisabled`, or any failure while the trust
    /// check says untrusted (macOS 27.2 returns other codes to an untrusted caller).
    case apiDisabled
    /// Any other `AXError` raw value.
    case failed(Int32)
}

/// Counts an app's AX windows (`kAXWindowsAttribute`). Its own tiny seam so HCReach needs no HCAccess.
public protocol AXWindowCounter {
    /// Must apply `timeout` (seconds) as the app element's messaging timeout before reading.
    func axWindowCount(pid: Int32, timeout: Double) throws(AXCountError) -> Int
}

/// Errors `Reach.check` refuses to map to a reach code.
public enum ReachError: Error, Equatable, Sendable {
    /// Accessibility is not granted. The caller shows the "grant Accessibility" message (F029).
    case accessibilityNotTrusted
}
