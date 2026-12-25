import ApplicationServices
import Foundation

// 2026-12-25 (live: a click-through always-on-top window of another app made every click under it refused):
// which app owns the point, for OwnWindows.clickTarget to pass over click-through windows. It returns only a
// pid, never an element (nothing from another app is ever judged or acted on), and is read-only.
public struct RealAXPointOwner: Sendable {
    public init() {}

    /// The pid owning the element the system-wide hit test finds at (x, y), or nil (nothing, an error, a
    /// timeout). The system-wide test follows the window server's hit test, which skips windows that ignore the
    /// mouse (measured 2026-12-25, macOS 27.2: a transparent layer-20 notification window over Chrome answered
    /// Chrome; 0-70 ms). AXUIElementCreateSystemWide (macOS 10.2+) and AXUIElementGetPid (macOS 10.2+):
    /// https://developer.apple.com/documentation/applicationservices/1462095-axuielementcreatesystemwide
    /// https://developer.apple.com/documentation/applicationservices/1459131-axuielementgetpid
    public func pid(x: Double, y: Double, timeout: Double) -> Int32? {
        guard x.isFinite, y.isFinite, timeout > 0 else { return nil }
        // No messaging timeout on the system-wide element (it would change every AX call of this process, the
        // stop path's included: BringForwardScan); the query runs off this thread under our own deadline and a
        // late answer counts as none (the window list then decides: fails closed).
        let answer = Answer()
        let done = DispatchSemaphore(value: 0)
        DispatchQueue.global(qos: .userInitiated).async {
            var found: AXUIElement?
            var pid: pid_t = 0
            if AXUIElementCopyElementAtPosition(AXUIElementCreateSystemWide(), Float(x), Float(y), &found)
                == .success, let found, AXUIElementGetPid(found, &pid) == .success, pid > 0
            {
                answer.set(pid)
            }
            done.signal()
        }
        guard done.wait(timeout: .now() + timeout) == .success else { return nil }
        return answer.get()
    }

    private final class Answer: @unchecked Sendable {
        private let lock = NSLock()
        private var pid: Int32?
        func set(_ value: Int32) {
            lock.lock()
            pid = value
            lock.unlock()
        }
        func get() -> Int32? {
            lock.lock()
            defer { lock.unlock() }
            return pid
        }
    }
}
