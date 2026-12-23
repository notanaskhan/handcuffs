import AppKit
import ApplicationServices
import CoreGraphics
import Foundation

// The frontmost app, read fresh (F052, ADR 0024). Compiled and type-checked; never called by tests (needs
// Accessibility and the window server). Read-only: no window titles, no names, pids only.
//
// - AX focused application: AXUIElementCreateSystemWide + kAXFocusedApplicationAttribute + AXUIElementGetPid.
//   **No messaging timeout is ever set on the system-wide element**: AXUIElement.h (SDK 27.3) says passing it
//   to AXUIElementSetMessagingTimeout sets the timeout "globally for this process". Instead the read runs on
//   one reader queue and is abandoned after `deadline`; while it's still outstanding every new read returns
//   nil at once, so at most one thread is ever stuck (the global default timeout frees it eventually).
//   https://developer.apple.com/documentation/applicationservices/1462095-axuielementcreatesystemwide
//   https://developer.apple.com/documentation/applicationservices/kaxfocusedapplicationattribute
// - NSWorkspace.shared.frontmostApplication: for the probe's comparison only. NSRunningApplication's docs say
//   time-varying properties "persist until the next turn of the main run loop", so it may be stale; since
//   F069 hc-client turns an AppKit main loop when its overlay is on (fresher then) and none when it is off
//   (ADR 0049). The deciding read is the AX focused app either way.
//   https://developer.apple.com/documentation/appkit/nsworkspace/frontmostapplication
// - The owner pid of the first layer-0 entry of CGWindowListCopyWindowInfo(.optionOnScreenOnly), for the
//   probe's comparison only. Only kCGWindowLayer and kCGWindowOwnerPID are read.
//   https://developer.apple.com/documentation/coregraphics/cgwindowlistcopywindowinfo(_:_:)

/// Reads the frontmost app. One instance per process is enough; it is thread-safe.
public final class RealFrontmost: @unchecked Sendable {
    public static let deadline: DispatchTimeInterval = .milliseconds(50)

    private let queue = DispatchQueue(label: "handcuffs.frontmost", qos: .userInteractive)
    private let lock = NSLock()
    /// True while a read is outstanding (possibly abandoned).
    private var busy = false

    public init() {}

    /// The AX focused application's pid, or nil (unknown) on any error, a missed deadline, or while an
    /// earlier read is still outstanding.
    public func ax() -> Int32? {
        let claimed: Bool = lock.withLock {
            if busy { return false }
            busy = true
            return true
        }
        guard claimed else { return nil }
        let done = DispatchSemaphore(value: 0)
        let box = PidBox()
        queue.async {
            box.set(Self.readFocusedPID())
            self.lock.withLock { self.busy = false }
            done.signal()
        }
        guard done.wait(timeout: .now() + Self.deadline) == .success else { return nil }
        return box.get()
    }

    /// 2026-12-23 (Granola): Electron apps may not answer the system-wide AX focused-app read, which left the
    /// vision path with no front app (typing refused, `gate.ticket_refused`). The fallback: the owner of the
    /// frontmost on-screen layer-0 window, skipping `own` (our panels). Not NSWorkspace: it can be stale here.
    public func axOrWindow(own: Set<Int32>) -> Int32? {
        ax() ?? Self.frontWindowOwner(skipping: own)
    }

    /// All three sources, for the batch A probe.
    public func report() -> FrontmostReport {
        FrontmostReport(
            ax: ax(), workspace: NSWorkspace.shared.frontmostApplication?.processIdentifier,
            window: Self.frontWindowOwner())
    }

    private static func readFocusedPID() -> Int32? {
        let systemWide = AXUIElementCreateSystemWide()
        var value: CFTypeRef?
        guard
            AXUIElementCopyAttributeValue(systemWide, kAXFocusedApplicationAttribute as CFString, &value)
                == .success,
            let value, CFGetTypeID(value) == AXUIElementGetTypeID()
        else { return nil }
        var pid: pid_t = 0
        guard AXUIElementGetPid(unsafeDowncast(value, to: AXUIElement.self), &pid) == .success, pid > 0 else {
            return nil
        }
        return pid
    }

    private static func frontWindowOwner(skipping own: Set<Int32> = []) -> Int32? {
        let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
        guard let list = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [[String: Any]] else {
            return nil
        }
        for entry in list where (entry[kCGWindowLayer as String] as? NSNumber)?.intValue == 0 {
            let owner = (entry[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value
            if let owner, own.contains(owner) { continue }
            return owner
        }
        return nil
    }
}

/// One pid handed from the reader queue to the waiting caller.
private final class PidBox: @unchecked Sendable {
    private let lock = NSLock()
    private var pid: Int32?

    func set(_ value: Int32?) { lock.withLock { pid = value } }
    func get() -> Int32? { lock.withLock { pid } }
}
