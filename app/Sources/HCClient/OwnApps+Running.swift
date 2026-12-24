import AppKit
import Darwin

extension OwnApps {
    /// How far up this process's ancestry the menu-bar app may be (app → brain (uv / python) → client).
    static let ancestryDepth = 4

    /// Security pass MEDIUM (a): the menu-bar app is the ancestor of this client that runs as `appBundleID`, never
    /// just any process claiming that bundle id (any local app can). Read once per `current()`, at the start.
    /// https://developer.apple.com/documentation/appkit/nsrunningapplication/init(processidentifier:)
    public static func runningAppPIDs() -> Set<Int32> {
        appPIDs(ancestors: ancestors(of: getpid())) {
            NSRunningApplication(processIdentifier: $0)?.bundleIdentifier
        }
    }

    /// The ancestors (nearest first) whose bundle id is ours. Pure (tests pass fakes).
    static func appPIDs(ancestors: [Int32], bundleOf: (Int32) -> String?) -> Set<Int32> {
        Set(ancestors.filter { bundleOf($0) == appBundleID })
    }

    /// Parent, grandparent, … (at most `ancestryDepth`, stopping at launchd), from `sysctl(KERN_PROC_PID)`.
    /// https://developer.apple.com/library/archive/documentation/System/Conceptual/ManPages_iPhoneOS/man3/sysctl.3.html
    static func ancestors(of pid: Int32) -> [Int32] {
        var out: [Int32] = []
        var current = pid
        for _ in 0..<ancestryDepth {
            var info = kinfo_proc()
            var size = MemoryLayout<kinfo_proc>.stride
            var mib: [Int32] = [CTL_KERN, KERN_PROC, KERN_PROC_PID, current]
            guard sysctl(&mib, 4, &info, &size, nil, 0) == 0, size > 0 else { break }
            let parent = info.kp_eproc.e_ppid
            guard parent > 1 else { break }
            out.append(parent)
            current = parent
        }
        return out
    }
}
