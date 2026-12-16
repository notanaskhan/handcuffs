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
//   isTerminated, bundleIdentifier, localizedName.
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
// - AX windows carry no window-server id, so AX state is matched to a CG window by identical bounds
//   (AX position + size use the same top-left global space). No unique match → nil (unknown).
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
            facts.append(
                WindowFacts(ownerPID: owner, onScreen: onScreen, layer: layer, bounds: Self.rect(bounds)))
        }
        let states = AXWindowStates.read(pid: pid)
        return facts.map { fact in
            let matches = states.filter { $0.bounds == fact.bounds }
            guard matches.count == 1 else { return fact }
            var matched = fact
            matched.minimized = matches[0].minimized
            matched.fullscreen = matches[0].fullscreen
            return matched
        }
    }

    public func stageManagerActive() -> Bool? {
        let value: CFPropertyList? = CFPreferencesCopyAppValue(
            "GloballyEnabled" as CFString, "com.apple.WindowManager" as CFString)
        return (value as? NSNumber)?.boolValue
    }

    private static func fact(_ app: NSRunningApplication) -> RunningApp {
        RunningApp(pid: app.processIdentifier, bundleID: app.bundleIdentifier, name: app.localizedName ?? "")
    }

    static func rect(_ r: CGRect) -> Rect {
        Rect(
            x: Int(r.origin.x.rounded()), y: Int(r.origin.y.rounded()), w: Int(r.size.width.rounded()),
            h: Int(r.size.height.rounded()))
    }
}

/// Minimized / fullscreen state of an app's AX windows, keyed by bounds. Read-only AX reads under the
/// same 150 ms messaging timeout as the window count; any failure yields no states (unknown).
enum AXWindowStates {
    struct State {
        var bounds: Rect
        var minimized: Bool?
        var fullscreen: Bool?
    }

    static func read(pid: Int32) -> [State] {
        let app = AXUIElementCreateApplication(pid)
        guard AXUIElementSetMessagingTimeout(app, Float(Reach.axMessagingTimeout)) == .success,
            let windows = copy(app, kAXWindowsAttribute) as? [AXUIElement]
        else { return [] }
        return windows.compactMap { window in
            guard let bounds = bounds(window) else { return nil }
            return State(
                bounds: bounds, minimized: bool(copy(window, kAXMinimizedAttribute)),
                fullscreen: bool(copy(window, "AXFullScreen")))
        }
    }

    private static func copy(_ element: AXUIElement, _ attribute: String) -> CFTypeRef? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, attribute as CFString, &value) == .success else {
            return nil
        }
        return value
    }

    private static func bool(_ value: CFTypeRef?) -> Bool? {
        guard let value, CFGetTypeID(value) == CFBooleanGetTypeID() else { return nil }
        return CFBooleanGetValue((value as! CFBoolean))
    }

    private static func bounds(_ window: AXUIElement) -> Rect? {
        guard let position = copy(window, kAXPositionAttribute), let size = copy(window, kAXSizeAttribute),
            CFGetTypeID(position) == AXValueGetTypeID(), CFGetTypeID(size) == AXValueGetTypeID()
        else { return nil }
        var point = CGPoint.zero
        var extent = CGSize.zero
        guard AXValueGetValue(position as! AXValue, .cgPoint, &point),
            AXValueGetValue(size as! AXValue, .cgSize, &extent)
        else { return nil }
        return RealWorkspace.rect(CGRect(origin: point, size: extent))
    }
}
