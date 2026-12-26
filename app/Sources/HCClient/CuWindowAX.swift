import AppKit
import Foundation

/// sys-controls (ADR 0078): the real `CuWindows`. Built only by `CuWiring`; compiled, never run by tests. The one
/// AX write call (`write`) sets only the target app's focused (else main) window's position, size, minimized
/// (true) or full screen (FlagScan pins it). Every element gets a messaging timeout before it is read or written.
///
/// Apple docs (checked 2026-12-24; SDK 27.3 headers):
/// https://developer.apple.com/documentation/applicationservices/1460434-axuielementsetattributevalue
/// https://developer.apple.com/documentation/applicationservices/kaxfocusedwindowattribute
/// https://developer.apple.com/documentation/applicationservices/kaxmainwindowattribute
/// https://developer.apple.com/documentation/applicationservices/kaxpositionattribute
/// https://developer.apple.com/documentation/applicationservices/kaxsizeattribute
/// https://developer.apple.com/documentation/applicationservices/kaxminimizedattribute ("currently minimized in
/// the Dock")
/// "AXFullScreen" has no public constant (AXAttributeConstants.h has only kAXFullScreenButtonAttribute); AppKit
/// windows expose it settable, read by name like HCReach's RealWorkspace (verify on the VM).
/// https://developer.apple.com/documentation/appkit/nsrunningapplication/hide() (macOS 10.6+)
/// https://developer.apple.com/documentation/appkit/nsrunningapplication/activationpolicy
/// https://developer.apple.com/documentation/appkit/nsscreen/visibleframe
enum CuWindowAX {
    static let timeout: Float = 0.25
    static let fullScreen = "AXFullScreen"

    /// `pressMinimize` is the act path's press seam (CuWiring): this file makes no perform call.
    static func live(pressMinimize: @escaping @Sendable (Int32) -> Bool) -> CuWindows {
        CuWindows(
            runningPid: runningPid, regularApps: regularApps, window: state, displays: displays,
            setFrame: setFrame, setFullScreen: setFullScreen, minimize: minimize, hide: hide,
            minimizedCount: minimizedCount, pressMinimize: pressMinimize)
    }

    /// fix-actions: how many of the app's windows (kAXWindowsAttribute, at most 64) read AXMinimized true.
    static func minimizedCount(_ pid: Int32) -> Int? {
        let app = AXUIElementCreateApplication(pid)
        guard AXUIElementSetMessagingTimeout(app, timeout) == .success,
            let list = copy(app, kAXWindowsAttribute), CFGetTypeID(list) == CFArrayGetTypeID()
        else { return nil }
        let windows = (list as! [AnyObject]).prefix(64)
        return windows.reduce(0) { count, item in
            guard CFGetTypeID(item) == AXUIElementGetTypeID() else { return count }
            return count + ((copy(item as! AXUIElement, kAXMinimizedAttribute) as? Bool) == true ? 1 : 0)
        }
    }

    static func runningPid(_ bundleID: String) -> Int32? {
        NSRunningApplication.runningApplications(withBundleIdentifier: bundleID)
            .first { $0.activationPolicy == .regular && !$0.isTerminated }?.processIdentifier
    }

    static func regularApps() -> [CuApp] {
        NSWorkspace.shared.runningApplications
            .filter { $0.activationPolicy == .regular && !$0.isTerminated }
            .map { CuApp(pid: $0.processIdentifier, bundleID: $0.bundleIdentifier, name: $0.localizedName) }
    }

    static func hide(_ pid: Int32) -> Bool { NSRunningApplication(processIdentifier: pid)?.hide() ?? false }

    static func state(_ pid: Int32) -> CuWindowState? {
        guard let window = focusedWindow(pid) else { return nil }
        var point = CGPoint(x: 0, y: 0)
        var size = CGSize(width: 0, height: 0)
        guard let position = copy(window, kAXPositionAttribute), CFGetTypeID(position) == AXValueGetTypeID(),
            AXValueGetValue(position as! AXValue, .cgPoint, &point),
            let extent = copy(window, kAXSizeAttribute), CFGetTypeID(extent) == AXValueGetTypeID(),
            AXValueGetValue(extent as! AXValue, .cgSize, &size)
        else { return nil }
        let full = copy(window, fullScreen) as? Bool
        return CuWindowState(
            frame: CuRect(x: point.x, y: point.y, w: size.width, h: size.height), fullScreen: full)
    }

    static func setFrame(_ pid: Int32, _ rect: CuRect) -> Bool {
        guard let window = focusedWindow(pid) else { return false }
        var point = CGPoint(x: rect.x, y: rect.y)
        var size = CGSize(width: rect.w, height: rect.h)
        guard let position = AXValueCreate(.cgPoint, &point), let extent = AXValueCreate(.cgSize, &size)
        else {
            return false
        }
        // fix-actions: size, position, then size again (a size that doesn't fit where the window is gets clamped
        // by the system before the move: "side by side" left a window at its old width)
        let resize = { write(window, kAXSizeAttribute as CFString, extent) }
        _ = resize()
        let moved = write(window, kAXPositionAttribute as CFString, position)
        return moved && resize()
    }

    static func setFullScreen(_ pid: Int32, _ on: Bool) -> Bool {
        guard let window = focusedWindow(pid) else { return false }
        let value: CFBoolean = on ? kCFBooleanTrue : kCFBooleanFalse
        return write(window, fullScreen as CFString, value)
    }

    static func minimize(_ pid: Int32) -> Bool {
        guard let window = focusedWindow(pid) else { return false }
        return write(window, kAXMinimizedAttribute as CFString, kCFBooleanTrue)
    }

    /// The displays in global top-left points. `NSScreen.screens` is not main-actor isolated in the SDK (Swift 6
    /// compiles it from the computer-use queue), and the act path does no main-queue work (G-O8).
    static func displays() -> [CuDisplay] {
        let all = NSScreen.screens
        guard let main = all.first else { return [] }
        func rect(_ r: CGRect) -> CuRect { CuRect(x: r.origin.x, y: r.origin.y, w: r.width, h: r.height) }
        return all.map {
            CuDisplay.fromCocoa(
                frame: rect($0.frame), visible: rect($0.visibleFrame), mainHeight: main.frame.height)
        }
    }

    private static func focusedWindow(_ pid: Int32) -> AXUIElement? {
        let app = AXUIElementCreateApplication(pid)
        guard AXUIElementSetMessagingTimeout(app, timeout) == .success else { return nil }
        for attribute in [kAXFocusedWindowAttribute, kAXMainWindowAttribute] {
            guard let value = copy(app, attribute), CFGetTypeID(value) == AXUIElementGetTypeID() else {
                continue
            }
            let window = value as! AXUIElement
            return AXUIElementSetMessagingTimeout(window, timeout) == .success ? window : nil
        }
        return nil
    }

    private static func copy(_ element: AXUIElement, _ attribute: String) -> CFTypeRef? {
        var value: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, attribute as CFString, &value) == .success else {
            return nil
        }
        return value
    }

    /// The one AX write.
    private static func write(_ window: AXUIElement, _ attribute: CFString, _ value: CFTypeRef) -> Bool {
        AXUIElementSetAttributeValue(window, attribute, value) == .success
    }
}
