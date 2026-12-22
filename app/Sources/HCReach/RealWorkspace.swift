import AppKit
import ApplicationServices
import CoreGraphics
import Foundation
import HCProtocol

// The real `WorkspaceBackend`. Compiled and type-checked; never called by tests (needs the window server
// and Accessibility). Reports raw facts only; `Reach.check` makes every decision. Read-only: it never
// raises, moves, shows, hides, launches or activates anything, and never reads window titles.
//
// Signals (checked 2026-12-16 against the macOS 15.5 SDK headers CoreGraphics/CGWindow.h,
// HIServices/AXUIElement.h, AXAttributeConstants.h and AppKit/NSRunningApplication.h; host macOS 27.2.1,
// the client's floor is macOS 26):
// - Running apps: NSRunningApplication(processIdentifier:), runningApplications(withBundleIdentifier:),
//   isTerminated, bundleIdentifier, localizedName, launchDate.
//   https://developer.apple.com/documentation/appkit/nsrunningapplication
// - Windows: CGWindowListCopyWindowInfo([.optionAll, .excludeDesktopElements], kCGNullWindowID); per
//   entry kCGWindowOwnerPID (Int32, entries of other processes are dropped), kCGWindowLayer (Int32, 0 =
//   normal app windows), kCGWindowIsOnscreen (CFBoolean; absent = not on screen), kCGWindowBounds
//   (CGRect dictionary, origin top-left of the main display). Not deprecated in the 15.5 SDK header.
//   https://developer.apple.com/documentation/coregraphics/cgwindowlistcopywindowinfo(_:_:)
// - Minimized: kAXMinimizedAttribute ("AXMinimized") on each of the app's AX windows.
//   https://developer.apple.com/documentation/applicationservices/1462085-axuielementcopyattributevalue
// - Fullscreen: the "AXFullScreen" window attribute. It has no public constant (only
//   kAXFullScreenButtonAttribute is in AXAttributeConstants.h), so it is read by name and may be absent.
// - windowStates: AXUIElementSetMessagingTimeout is per element (the default is about 6 s), so the
//   150 ms timeout is set on the app element and on each window element before it is read, and all
//   window reads share a 300 ms budget; windows not read are left out (unknown). Reach.check only asks
//   for them when the outcome is not already ok.
//   https://developer.apple.com/documentation/applicationservices/1459345-axuielementsetmessagingtimeout
// - AX windows carry no window-server id, so Reach.check matches AX state to a CG window by identical
//   bounds (AX position + size use the same top-left global space). No unique match → nil (unknown).
//   Finding 2: an app off the current Space exposes zero AX windows, so minimized / fullscreen are often
//   unknown (nil) exactly when they matter; `Reach.check` then fails closed to off_space.
// - Stage Manager: there is no public API (https://developer.apple.com/forums/thread/719087); the
//   setting is the `GloballyEnabled` key of the `com.apple.WindowManager` preferences domain (what
//   `defaults read com.apple.WindowManager GloballyEnabled` prints), read with CFPreferencesCopyAppValue.
//   https://developer.apple.com/documentation/corefoundation/cfpreferencescopyappvalue(_:_:)
//   Missing or non-boolean → nil (unknown).

public struct RealWorkspace: WorkspaceBackend {
    public init() {}

    public func runningApp(pid: Int32) -> RunningApp? {
        guard let app = NSRunningApplication(processIdentifier: pid), !app.isTerminated else { return nil }
        return Self.fact(app)
    }

    public func runningApps(bundleID: String) -> [RunningApp] {
        NSRunningApplication.runningApplications(withBundleIdentifier: bundleID)
            .filter { !$0.isTerminated }.map(Self.fact)
    }

    public func windows(pid: Int32) -> [WindowFacts]? {
        let options: CGWindowListOption = [.optionAll, .excludeDesktopElements]
        guard let list = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] else {
            return nil
        }
        var facts: [WindowFacts] = []
        for entry in list {
            guard let owner = (entry[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value, owner == pid,
                let layer = (entry[kCGWindowLayer as String] as? NSNumber)?.intValue,
                let boundsDict = entry[kCGWindowBounds as String] as? NSDictionary,
                let bounds = CGRect(dictionaryRepresentation: boundsDict as CFDictionary)
            else { continue }
            let onScreen = (entry[kCGWindowIsOnscreen as String] as? NSNumber)?.boolValue ?? false
            let alpha = (entry[kCGWindowAlpha as String] as? NSNumber)?.doubleValue
            facts.append(
                WindowFacts(
                    ownerPID: owner, onScreen: onScreen, layer: layer, bounds: Self.rect(bounds),
                    alpha: alpha.flatMap { $0.isFinite ? $0 : nil }))
        }
        return facts
    }

    /// pointer-click (ADR 0071): every on-screen window of every app, front to back (the window server's order
    /// with `.optionOnScreenOnly`; same entry fields as `windows(pid:)`). Nil when the list can't be read.
    public func windowsFrontToBack() -> [WindowFacts]? {
        let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
        guard let list = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] else {
            return nil
        }
        return list.compactMap { entry in
            guard let owner = (entry[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value,
                let layer = (entry[kCGWindowLayer as String] as? NSNumber)?.intValue,
                let boundsDict = entry[kCGWindowBounds as String] as? NSDictionary,
                let bounds = CGRect(dictionaryRepresentation: boundsDict as CFDictionary)
            else { return nil }
            let alpha = (entry[kCGWindowAlpha as String] as? NSNumber)?.doubleValue
            return WindowFacts(
                ownerPID: owner, onScreen: true, layer: layer, bounds: Self.rect(bounds),
                alpha: alpha.flatMap { $0.isFinite ? $0 : nil })
        }
    }

    /// F179 (d): active display frames (CGGetActiveDisplayList + CGDisplayBounds, macOS 10.0+, not
    /// deprecated, no permission; https://developer.apple.com/documentation/coregraphics/cggetactivedisplaylist(_:_:_:)).
    /// Same global top-left space as kCGWindowBounds. Any error or no display: nil (no stage evidence).
    public func displays() -> [Rect]? {
        var count: UInt32 = 0
        guard CGGetActiveDisplayList(0, nil, &count) == .success, count > 0, count <= 64 else { return nil }
        var ids = [CGDirectDisplayID](repeating: 0, count: Int(count))
        guard CGGetActiveDisplayList(count, &ids, &count) == .success, count > 0 else { return nil }
        return ids.prefix(Int(count)).map { Self.rect(CGDisplayBounds($0)) }
    }

    public func windowStates(pid: Int32, timeout: Double, budget: Double) -> [AXWindowState] {
        AXWindowStates.read(pid: pid, timeout: timeout, budget: budget)
    }

    public func stageManagerActive() -> Bool? {
        let value: CFPropertyList? = CFPreferencesCopyAppValue(
            "GloballyEnabled" as CFString, "com.apple.WindowManager" as CFString)
        return (value as? NSNumber)?.boolValue
    }

    private static func fact(_ app: NSRunningApplication) -> RunningApp {
        RunningApp(
            pid: app.processIdentifier, bundleID: app.bundleIdentifier, name: app.localizedName ?? "",
            launchDate: app.launchDate, bundlePath: app.bundleURL?.path)
    }

    static func rect(_ r: CGRect) -> Rect {
        Rect(
            x: Int(r.origin.x.rounded()), y: Int(r.origin.y.rounded()), w: Int(r.size.width.rounded()),
            h: Int(r.size.height.rounded()))
    }
}

/// Minimized / fullscreen state of an app's AX windows. Read-only. The messaging timeout is per element
/// (AXUIElement.h: setting it on one object "sets it only for that object"), so it is set on the app
/// element and again on each window element before that window is read; the whole read stops after
/// `budget` seconds (`WindowStateReads.collect`). Any failure → unknown (nil).
/// F023 Rev 2 item 4: each attribute is read on its own so `collect` checks the budget before every read,
/// and kAXErrorCannotComplete (-25204, the timeout; a dead app returns it too) stops the whole read.
/// https://developer.apple.com/documentation/applicationservices/axerror/cannotcomplete
enum AXWindowStates {
    static func read(pid: Int32, timeout: Double, budget: Double) -> [AXWindowState] {
        let start = ProcessInfo.processInfo.systemUptime
        let app = AXUIElementCreateApplication(pid)
        guard AXUIElementSetMessagingTimeout(app, Float(timeout)) == .success,
            case .value(let list) = copy(app, kAXWindowsAttribute),
            let windows = list as? [AXUIElement]
        else { return [] }
        return WindowStateReads.collect(
            windows, timeout: timeout, budget: budget, start: start,
            now: { ProcessInfo.processInfo.systemUptime },
            setTimeout: { window, seconds in
                AXUIElementSetMessagingTimeout(window, Float(seconds)) == .success
            },
            read: { window, attr in
                switch attr {
                case .position: point(copy(window, kAXPositionAttribute))
                case .size: size(copy(window, kAXSizeAttribute))
                case .minimized: flag(copy(window, kAXMinimizedAttribute))
                case .fullscreen: flag(copy(window, "AXFullScreen"))
                }
            })
    }

    private enum Copied {
        case value(CFTypeRef)
        case failed
        case timedOut
    }

    private static func copy(_ element: AXUIElement, _ attribute: String) -> Copied {
        var value: CFTypeRef?
        let error = AXUIElementCopyAttributeValue(element, attribute as CFString, &value)
        if error == .cannotComplete { return .timedOut }
        guard error == .success, let value else { return .failed }
        return .value(value)
    }

    private static func flag(_ copied: Copied) -> WindowRead {
        switch copied {
        case .timedOut: return .timedOut
        case .failed: return .unknown
        case .value(let value):
            guard CFGetTypeID(value) == CFBooleanGetTypeID() else { return .unknown }
            return .flag(CFBooleanGetValue(unsafeDowncast(value, to: CFBoolean.self)))
        }
    }

    private static func point(_ copied: Copied) -> WindowRead {
        var point = CGPoint.zero
        switch axValue(copied, .cgPoint, &point) {
        case .timedOut?: return .timedOut
        case .flag(true)?: return .point(Double(point.x), Double(point.y))
        default: return .unknown
        }
    }

    private static func size(_ copied: Copied) -> WindowRead {
        var extent = CGSize.zero
        switch axValue(copied, .cgSize, &extent) {
        case .timedOut?: return .timedOut
        case .flag(true)?: return .size(Double(extent.width), Double(extent.height))
        default: return .unknown
        }
    }

    /// Unwraps an AXValue of `type` into `out`: `.flag(true)` on success, `.timedOut`, or nil.
    private static func axValue<T: BitwiseCopyable>(_ copied: Copied, _ type: AXValueType, _ out: inout T)
        -> WindowRead?
    {
        switch copied {
        case .timedOut: return .timedOut
        case .failed: return nil
        case .value(let value):
            guard CFGetTypeID(value) == AXValueGetTypeID() else { return nil }
            let axValue = unsafeDowncast(value, to: AXValue.self)
            guard AXValueGetType(axValue) == type, AXValueGetValue(axValue, type, &out) else { return nil }
            return .flag(true)
        }
    }
}
